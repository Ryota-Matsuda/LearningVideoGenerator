"""P5: align scene narration, copy H.264, and verify the decoded MP4."""

import hashlib
import importlib.util
import json
import math
import platform
import subprocess
import sys
import time
import wave
from array import array
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

RATE = 48_000
WIDTH = 2
MAX_TEMPO = Fraction(115, 100)
ATEMPO_MARGIN = RATE // 25
AAC_EDGE = 2 * 1024
AAC_SILENCE_PEAK = 32
MIN_CORRELATION = 0.98
P35_SHA256 = "37c628bcecc41b8ebdf20f8b3390f8ce27fdd72b603e2ce2b9dcd9f1545ac078"


def load_helper(path, digest):
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"検証済みの {path.name} と一致しません。")
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HERE = Path(__file__).resolve().parent
p35_path = HERE / "verify_video.py"
if not p35_path.is_file():
    p35_path = HERE.parent / "p35" / "verify_video.py"
p35 = load_helper(p35_path, P35_SHA256)


def scene_slots(scenes, duration):
    slots = []
    previous = Fraction(0)
    for scene in scenes:
        sid = scene["id"]
        start = Fraction(str(scene["start_sec"]))
        end = Fraction(str(scene["end_sec"]))
        if start < previous or end > duration:
            raise ValueError(f"場面{sid}の順序、重複または動画範囲を確認してください。")
        # Use a single sample grid for shared boundaries and the full video.
        first, last = round(start * RATE), round(end * RATE)
        if first == last:
            raise ValueError(f"場面{sid}の区間が1サンプル未満です。")
        slots.append(dict(scene_id=sid, start_sec=float(start), end_sec=float(end),
                          start_sample=first, end_sample=last))
        previous = end
    return slots


def synthesize(args, report):
    folder = args.output / "speech"
    cmd = [sys.executable, "-B", "-P", args.files / "verify_speech.py",
           "--script", args.script, "--output", folder, "--files", args.files]
    if args.wheels:
        cmd.extend(["--wheels", *args.wheels])
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=330)
    if not proc.stdout:
        raise ValueError(f"P3の応答なし exit={proc.returncode}")
    data = json.loads(proc.stdout)
    report["speech"] = data
    if proc.returncode or data["status"] != "success":
        raise ValueError(f"P3 {data['stage']}: {data.get('message', '合成失敗')}")
    ids = [row["scene_id"] for row in data["scenes"]]
    if data["input_sha256"] != report["input_sha256"] or ids != [
            slot["scene_id"] for slot in report["scenes"]]:
        raise ValueError("原稿または場面IDの照合に失敗しました。")
    return [(folder / f"scene_{row['scene_id']}.wav", row) for row in data["scenes"]]


def align_scene(path, source, slot):
    sid = slot["scene_id"]
    if source["non_silent"] is not True or p35.sha256(path) != source["sha256"]:
        raise ValueError(f"場面{sid}のWAVの照合に失敗しました。")
    with wave.open(str(path), "rb") as wav:
        frames = wav.getnframes()
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype(),
                frames) != (1, WIDTH, RATE, "NONE", source["frames"]):
            raise ValueError(f"場面{sid}のWAV形式またはサンプル数が不正です。")
        pcm = wav.readframes(frames)
    if len(pcm) != frames * WIDTH or not any(pcm):
        raise ValueError(f"場面{sid}のWAVが途中で途切れているか無音です。")

    target = slot["end_sample"] - slot["start_sample"]
    required = Fraction(frames, target)
    slot.update(source_samples=frames, target_samples=target,
                source_duration_sec=frames / RATE, target_duration_sec=target / RATE,
                required_tempo=float(max(1, required)))
    if required > MAX_TEMPO:
        raise ValueError(f"場面{sid}の必要話速 {float(required):.4f} 倍は"
                         f"試作の上限 {float(MAX_TEMPO)} 倍を超えます。原稿を短縮してください。")
    tempo = 1.0
    if required > 1:
        # atempo output length can differ slightly from input length / tempo.
        # Try the nominal ratio first, then allow 40 ms of headroom within the cap.
        with_margin = min(MAX_TEMPO, Fraction(frames, max(1, target - ATEMPO_MARGIN)))
        for ratio in dict.fromkeys((required, with_margin)):
            tempo = float(ratio)
            pcm = p35.ffmpeg(path, "-map", "0:a:0", "-af", f"atempo={tempo:.12f}",
                             "-c:a", "pcm_s16le", "-f", "s16le", "-")
            if len(pcm) <= target * WIDTH:
                break
    if len(pcm) > target * WIDTH:
        raise ValueError(f"場面{sid}の音声が調整後も区間を超えました。原稿を短縮してください。")
    if len(pcm) % WIDTH or not any(pcm):
        raise ValueError(f"場面{sid}の同期後の波形が不正です。")
    samples = len(pcm) // WIDTH
    slot.update(applied_tempo=tempo, fitted_samples=samples, padding_samples=target - samples)
    return pcm


def comparison_samples(pcm):
    samples = array("h", pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def check_audio(decoded, clips, slots, total):
    expected_start = 0
    silent_regions = []
    for slot, clip in zip(slots, clips, strict=True):
        start, end = slot["start_sample"], slot["start_sample"] + slot["fitted_samples"]
        silent_regions.append((expected_start, start))
        reference = comparison_samples(clip)
        actual = comparison_samples(decoded[start * WIDTH:end * WIDTH])
        cross = sum(a * b for a, b in zip(reference, actual, strict=True))
        energy = sum(a * a for a in reference) * sum(b * b for b in actual)
        correlation = cross / math.sqrt(energy) if energy else 0
        slot["decoded_correlation"] = correlation
        if correlation < MIN_CORRELATION:
            raise ValueError(f"場面{slot['scene_id']}の音声が指定位置でWAVと一致しません。"
                             f"相関 {correlation:.4f}")
        expected_start = end
    silent_regions.append((expected_start, total))
    measurements = []
    for start, end in silent_regions:
        if start == end:
            continue
        left = start + (AAC_EDGE if start else 0)
        right = end - (AAC_EDGE if end != total else 0)
        quiet = comparison_samples(decoded[left * WIDTH:right * WIDTH])
        peak = max(map(abs, quiet), default=None)
        if peak is not None and peak > AAC_SILENCE_PEAK:
            raise ValueError(f"無音区間 {start / RATE:.3f}〜{end / RATE:.3f} 秒に音があります。")
        measurements.append(dict(start_sample=start, end_sample=end, measured_samples=len(quiet),
                                 decoded_peak=peak))
    return measurements


def video_timing(path):
    data = json.loads(p35.execute([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "v:0",
        "-show_entries", "format=start_time,duration:stream=time_base:frame=pts",
        "-of", "json", path.resolve()]))
    unit = Fraction(data["streams"][0]["time_base"])
    return data["format"], [frame["pts"] * unit for frame in data["frames"]]


def run(args, report):
    report["stage"] = "input"
    speech = load_helper(args.files / "verify_speech.py", p35.SPEECH_SHA256)
    video, = p35.media_info(args.video, False)
    container, pts = video_timing(args.video)
    duration = Fraction(video["duration"])
    if (Fraction(container["start_time"]) != 0 or Fraction(container["duration"]) != duration
            or len(pts) != int(video["nb_read_frames"])):
        raise ValueError("無音MP4の開始、再生時間またはフレーム数が映像と一致しません。")
    slots = scene_slots(speech.read_scenes(args.script), duration)
    total = round(duration * RATE)
    report.update(input_sha256=p35.sha256(args.script), silent_sha256=p35.sha256(args.video),
                  input_video=video, scenes=slots, sample_rate_hz=RATE, max_tempo=float(MAX_TEMPO))

    report["stage"] = "speech"
    sources = synthesize(args, report)
    report["stage"] = "sync"
    timeline = bytearray(total * WIDTH)
    clips = []
    for slot, (path, row) in zip(slots, sources, strict=True):
        report["scene_id"] = slot["scene_id"]
        clip = align_scene(path, row, slot)
        clips.append(clip)
        offset = slot["start_sample"] * WIDTH
        timeline[offset:offset + len(clip)] = clip
    report.pop("scene_id")
    wav = args.output / "timeline.wav"
    speech.write_wav(wav, timeline, RATE)
    report["timeline_samples"] = total

    report["stage"] = "compose"
    pending = args.output / "pending.mp4"
    p35.ffmpeg(args.video, "-protocol_whitelist", "file", "-i", wav.resolve(),
               "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
               "-b:a", "128k", "-movflags", "+faststart", pending.resolve())
    report["stage"] = "verify"
    p35.verify(pending, args.video, video, report)
    if video_timing(pending) != (container, pts):
        raise ValueError("MP4の再生時間または映像の表示時刻が変わりました。")
    if Fraction(report["streams"][1]["start_time"]) != 0:
        raise ValueError("音声トラックの開始時刻が0秒ではありません。")
    decoded = p35.ffmpeg(pending, "-map", "0:a:0", "-f", "s16le", "-")
    if len(decoded) < total * WIDTH:
        raise ValueError("音声を動画の末尾までデコードできません。")
    report["silence"] = check_audio(decoded, clips, slots, total)
    report["matched_frame_pts"] = len(pts)

    report["stage"] = "finalize"
    final = args.output / "p5.mp4"
    digest = p35.sha256(pending)
    pending.rename(final)
    report.update(output=str(final), output_sha256=digest, status="success", stage="complete")


def main():
    start = time.monotonic()
    report = dict(phase="P5", os=platform.system(), python=platform.python_version(),
                  timestamp=datetime.now(timezone.utc).isoformat(), stage="arguments")
    parser = p35.Parser(description=__doc__)
    for name in ("script", "video", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--files", type=Path, default=HERE)
    parser.add_argument("--wheels", type=Path, nargs=3)
    try:
        args = parser.parse_args()
        report["stage"] = "output"
        args.output.mkdir(parents=True, exist_ok=False)
        with (args.output / "result.json").open("x", encoding="utf-8") as stream:
            try:
                run(args, report)
            except Exception as exc:
                report.update(status="error", error_code=report["stage"].upper() + "_ERROR",
                              message=f"{type(exc).__name__}: {exc}")
            report["seconds"] = round(time.monotonic() - start, 3)
            json.dump(report, stream, ensure_ascii=False, indent=2)
    except Exception as exc:
        report.update(status="error", error_code=report["stage"].upper() + "_ERROR",
                      message=f"{type(exc).__name__}: {exc}")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["status"] == "success" else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
