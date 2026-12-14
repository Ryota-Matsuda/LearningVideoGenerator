"""P3: offline, untrimmed scene WAVs and an optional pronunciation probe."""

import argparse
import contextlib
import hashlib
import io
import json
import math
import os
import platform
import subprocess
import sys
import time
import wave
from datetime import datetime, timezone
from pathlib import Path

INSTALLER_SHA256 = "1e73d478518b01e5c95036a3ab0becb87d73155ec17703b8b1d4c37cf8ab9ca7"
PACKAGES = ("pyopenjtalk_plus", "sudachipy", "sudachidict_core")
PROBE = "何を買いますか。何円ですか。"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def find_wheels(folder):
    wheels = []
    for name in PACKAGES:
        matches = list(folder.glob(name + "-*.whl"))
        if len(matches) != 1:
            raise ValueError(f"{name} のwheelが{len(matches)}本あります。1本指定してください。")
        wheels.append(matches[0])
    return wheels


def prepare(args, report):
    """Reuse the pinned P2-D installer, with a separate P3 cache."""
    installer = args.files / "verify_offline.py"
    if sha256(installer) != INSTALLER_SHA256:
        raise ValueError("verify_offline.py のSHA-256がP2-Dと一致しません。")
    wheels = args.wheels or find_wheels(args.files)
    cache = Path(".p3-work/cache").resolve()
    result = subprocess.run(
        [sys.executable, "-B", "-P", installer, "--group", "audio",
         "--config", args.files / "dependencies.json", "--cache", cache, "--wheels", *wheels],
        stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=260)
    data = json.loads(result.stdout)
    report["environment"] = data
    if result.returncode or data["status"] != "success" or not data["wheels_verified"]:
        raise ValueError(f"P2-D {data['stage']}: {data.get('message', '照合失敗')}")
    # P2-D keys its target by the verified wheels, ABI and OS.
    key = hashlib.sha256(json.dumps(data["wheels"], sort_keys=True).encode()).hexdigest()[:12]
    return cache / f"audio-{sys.implementation.cache_tag}-{sys.platform}-{key}"


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise PermissionError("P3 offline synthesis")


def load_mei(target, environment):
    """Build a text -> (mono PCM16 LE, rate) callable for this process."""
    sys.path.insert(0, str(target))
    import numpy as np
    import pyopenjtalk as jt

    root = target / "pyopenjtalk"
    voice = root / "htsvoice/mei_normal.htsvoice"
    if (Path(jt.__file__).resolve().parent != root
            or Path(os.fsdecode(jt.DEFAULT_HTS_VOICE)).resolve() != voice
            or sha256(voice) != environment["loaded"]["mei_sha256"]
            or Path(os.fsdecode(jt.OPEN_JTALK_DICT_DIR)).resolve() != root / "dictionary"):
        raise ValueError("P2-Dで確認したエンジン、辞書、Meiと一致しません。")

    def synthesize(text):
        samples, rate = jt.tts(text)
        if rate != 48000 or samples.ndim != 1 or not np.isfinite(samples).all():
            raise ValueError("Meiの周波数、波形の形状またはサンプル値が不正です。")
        # HTSEngine returns float64 in 16-bit amplitude units.
        pcm = np.clip(np.rint(samples), -32768, 32767).astype("<i2")
        return pcm.tobytes(), int(rate)

    return synthesize


def read_scenes(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    scenes = data.get("scenes") if isinstance(data, dict) else None
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("scenes に1場面以上指定してください。")
    seen = set()
    for index, scene in enumerate(scenes):
        sid = scene.get("id") if isinstance(scene, dict) else None
        if type(sid) is not int or sid in seen:
            raise ValueError(f"scenes[{index}].id は重複しない整数で指定してください。")
        seen.add(sid)
        text = scene.get("narration")
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            raise ValueError(f"場面{sid}の narration が不正です。")
        start, end = scene.get("start_sec"), scene.get("end_sec")
        if not all(type(t) in (int, float) and math.isfinite(t) for t in (start, end)) \
                or not 0 <= start < end:
            raise ValueError(f"場面{sid}の時間が不正です。")
    return scenes


def write_wav(path, pcm, rate):
    with path.open("xb") as stream, wave.open(stream, "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(pcm)


def inspect_wav(path, rate, expected_bytes):
    with wave.open(str(path), "rb") as wav:
        channels, width, hz, frames, compression, _ = wav.getparams()
        if (channels, width, hz, compression) != (1, 2, rate, "NONE") or hz <= 0:
            raise ValueError("WAVのチャンネル数、サンプル幅、周波数または形式が不正です。")
        pcm = wav.readframes(frames)
    if len(pcm) != frames * 2 or len(pcm) != expected_bytes:
        raise ValueError("WAVのサンプル数が合成結果と一致しません。")
    if not any(pcm):
        raise ValueError("WAVが空または全サンプルが無音です。")
    return dict(sample_rate_hz=hz, channels=channels, sample_width_bytes=width,
                frames=frames, duration_sec=frames / hz, non_silent=True, sha256=sha256(path))


def render(report, folder, synthesize, text, sid=None, duration=None):
    start = time.monotonic()
    path = folder / ("probe.wav" if sid is None else f"scene_{sid}.wav")
    row = dict(scene_id=sid, output=str(path), status="error", target_duration_sec=duration)
    if sid is None:
        report["probe"] = row
    else:
        report["scenes"].append(row)
    try:
        report["stage"] = "audio_generation"
        pcm, rate = synthesize(text)
        report["stage"] = "wav_write"
        write_wav(path, pcm, rate)
        report["stage"] = "wav_check"
        row.update(inspect_wav(path, rate, len(pcm)))
        if duration is not None and row["duration_sec"] > duration:
            report["warnings"].append(f"場面{sid}は区間を超過。全長を保存しました。")
        row["status"] = "success"
    except Exception:
        report["scene_id"] = sid
        report["output"] = str(path)
        raise
    finally:
        row["seconds"] = round(time.monotonic() - start, 3)


def run(report, args):
    report["stage"] = "input"
    scenes = read_scenes(args.script)
    report["input_sha256"] = sha256(args.script)
    report["stage"] = "environment"
    target = prepare(args, report)
    report["stage"] = "model"
    synthesize = load_mei(target, report["environment"])
    for scene in scenes:
        render(report, args.output, synthesize, scene["narration"], scene["id"],
               scene["end_sec"] - scene["start_sec"])
    if args.probe:
        render(report, args.output, synthesize, PROBE)


def main():
    start = time.monotonic()
    report = dict(phase="P3", stage="arguments", timestamp=datetime.now(timezone.utc).isoformat(),
                  os=platform.system(), python=platform.python_version(), scenes=[], warnings=[])
    parser = Parser(description=__doc__)
    parser.add_argument("--script", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New directory")
    parser.add_argument("--files", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--wheels", type=Path, nargs=3)
    parser.add_argument("--probe", action="store_true")
    log = io.StringIO()
    destination = None
    try:
        args = parser.parse_args()
        report["stage"] = "output"
        args.output.mkdir(parents=True, exist_ok=False)
        destination = args.output / "result.json"
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            run(report, args)
        report.update(status="success", stage="complete")
    except Exception as exc:
        report.update(status="error", error_code=report["stage"].upper() + "_ERROR",
                      message=f"{type(exc).__name__}: {exc}",
                      suggested_action="失敗工程の入力、保存先、登録ファイルを確認してください。")
    report["warnings"].extend(log.getvalue().splitlines())
    report["seconds"] = round(time.monotonic() - start, 3)
    if destination:
        try:
            with destination.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, ensure_ascii=False, indent=2)
        except OSError as exc:
            report.update(status="error", stage="report", error_code="REPORT_ERROR", message=str(exc))
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["status"] == "success" else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.addaudithook(offline)
    sys.exit(main())
