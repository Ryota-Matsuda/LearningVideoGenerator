"""P2: check or prepare isolated dependencies, then exercise the real tools."""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

GROUPS = {
    "library": ("tinytag",),
    "tools": ("ffmpeg-binaries",),
    "model": ("pyopenjtalk-plus", "numpy", "sudachipy", "sudachidict-core"),
}
INDEX = "https://pypi.org/simple"
TOOLS = ("ffmpeg", "ffprobe")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def requirements(config, group):
    """Only produce pinned wheel requirements for the reviewed package names."""
    if config["index"] != INDEX:
        raise ValueError("取得元がPyPIではありません。")
    lines = []
    for name in GROUPS[group]:
        item = config["packages"][name]
        version, hashes = item["version"], item["sha256"]
        if not re.fullmatch(r"\d+(?:\.(?:post)?\d+)*", version):
            raise ValueError(f"{name} のバージョン指定が不正です。")
        if not isinstance(hashes, list) or not hashes or not all(
                re.fullmatch("[a-f0-9]{64}", h) for h in hashes):
            raise ValueError(f"{name} のSHA-256指定が不正です。")
        lines.append(f"{name}=={version}" + "".join(f" --hash=sha256:{h}" for h in hashes))
    return "\n".join(lines) + "\n"


def execute(command, timeout=60):
    result = subprocess.run(command, capture_output=True, encoding="utf-8",
                            errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    if result.returncode:
        # Don't expose index credentials, query parameters or full pip logs.
        diagnostic = re.sub(r"https?://\S+", "[URL]", result.stderr)
        raise ValueError(f"exit={result.returncode} {diagnostic.strip()[-600:]}")
    return result.stdout


def prepare(cache, group, pins, setup):
    key = hashlib.sha256(pins.encode()).hexdigest()[:12]
    target = cache / f"{group}-{sys.implementation.cache_tag}-{sys.platform}-{platform.machine()}-{key}"
    if target.is_dir():
        return target, "reused"
    if not setup:
        raise FileNotFoundError(f"{group} はP2専用の保存先に未導入です。")
    cache.mkdir(parents=True, exist_ok=True)
    # Only publish a complete installation. Never replace an existing directory.
    with tempfile.TemporaryDirectory(dir=cache) as work:
        req = Path(work) / "requirements.txt"
        req.write_text(pins, encoding="ascii")
        dest = Path(work) / "packages"
        execute([sys.executable, "-I", "-B", "-m", "pip", "--isolated",
                 "--disable-pip-version-check", "--no-input", "--no-cache-dir", "install",
                 "--index-url", INDEX, "--require-hashes", "--only-binary=:all:",
                 "--no-deps", "--no-compile", "--retries", "1", "--timeout", "30",
                 "--target", dest, "-r", req], timeout=300)
        dest.rename(target)
    return target, "installed"


def load_package(target, group, config):
    # A fresh process prevents global installations or prior imports masking failures.
    command = [sys.executable, "-I", "-B", "-S", "-c"]
    prefix = "import sys; sys.path.insert(0, sys.argv[1]); "
    if group == "library":
        code = prefix + """
from tinytag import TinyTag
from importlib.metadata import version
print(version('tinytag'))
"""
        version = execute(command + [code, target]).strip()
        if version != config["packages"]["tinytag"]["version"]:
            raise ValueError("TinyTagのバージョンが一致しません。")
        return {"tinytag": version}

    model = config["model"]
    voice = target / "pyopenjtalk" / "htsvoice" / "mei_normal.htsvoice"
    digest = sha256(voice)
    if model["file"] != voice.name or digest != model["sha256"]:
        raise ValueError("モデルのファイル名またはSHA-256が一致しません。")
    code = prefix + """
import os
import numpy, sudachipy, sudachidict_core
from pyopenjtalk import HTSEngine
engine = HTSEngine(os.fsencode(sys.argv[2]))
print(engine.get_sampling_frequency())
"""
    # Optional pronunciation features may print a warning before the result.
    lines = execute(command + [code, target, voice]).splitlines()
    rate = int(lines[-1])
    if rate != 48000:
        raise ValueError(f"モデルのサンプリング周波数が想定外です。{rate} Hz")
    return dict(file=voice.name, bytes=voice.stat().st_size, sha256=digest,
                sample_rate_hz=rate, notices=lines[:-1])


def bundled_tool(target, name):
    # The top-level bin/ may contain a Python launcher with the same name.
    filename = name + (".exe" if os.name == "nt" else "")
    return next((target / "ffmpeg" / "binaries").rglob(filename), None)


def inspect_media(name, executable, video):
    version = execute([executable, "-version"]).splitlines()[0]
    if not version.startswith(name + " version "):
        raise ValueError(f"{name} のバージョンを確認できません。")
    args = [executable, "-v", "error", "-protocol_whitelist", "file", "-f", "mov"]
    if name == "ffmpeg":
        output = execute(args + ["-nostdin", "-xerror", "-i", video, "-map", "0:v:0",
                                 "-vsync", "0", "-progress", "pipe:1", "-f", "null", "-"])
        frames = re.findall(r"^frame=\s*(\d+)", output, re.M)
        if not frames or int(frames[-1]) < 1 or "progress=end" not in output:
            raise ValueError("映像を最後までデコードできませんでした。")
        return dict(version=version, decoded_frames=int(frames[-1]))

    data = json.loads(execute(args + ["-show_entries",
        "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate,nb_frames",
        "-of", "json", video]))
    duration = float(data["format"]["duration"])
    streams = data["streams"]
    videos = [s for s in streams if s["codec_type"] == "video"]
    audio = sum(s["codec_type"] == "audio" for s in streams)
    if len(videos) != 1 or audio or not 11.95 <= duration <= 12.05:
        raise ValueError(f"12秒の無音動画を指定してください。{duration}秒、映像{len(videos)}、音声{audio}")
    return dict(version=version, duration_sec=duration, audio_streams=audio, video=videos[0])


def run():
    parser = Parser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Inspect without installing")
    mode.add_argument("--setup", action="store_true", help="Install missing wheels locally")
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("dependencies.json"))
    parser.add_argument("--cache", type=Path, default=Path(".p2-cache"))
    parser.add_argument("--model", action="store_true", help="Also load the Japanese voice")
    checks = {}
    report = dict(phase="P2", timestamp=datetime.now(timezone.utc).isoformat(),
                  python_version=platform.python_version(), os=platform.system(),
                  machine=platform.machine(), cpu_count=os.cpu_count(), checks=checks)
    try:
        report["pip_version"] = metadata.version("pip")
    except metadata.PackageNotFoundError:
        report["pip_version"] = None

    def attempt(stage, action, hint):
        start = time.monotonic()
        row = checks[stage] = {}
        try:
            result = action()
            row["status"] = "success"
            return result
        except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.TimeoutExpired) as exc:
            row.update(status="error", stage=stage, error_code=stage.upper() + "_ERROR",
                       message=str(exc), suggested_action=hint)
        finally:
            row["seconds"] = round(time.monotonic() - start, 3)

    args = attempt("arguments", parser.parse_args, "--check または --setup と --video を指定してください。")
    if args is None:
        return report
    report.update(mode="setup" if args.setup else "check", model_requested=args.model)
    cache = args.cache.resolve()
    video = args.video.resolve()

    def inputs():
        report.update(script_sha256=sha256(Path(__file__)), config_sha256=sha256(args.config),
                      video_sha256=sha256(video), free_bytes=shutil.disk_usage(Path.cwd()).free)
        if not video.stat().st_size:
            raise ValueError("動画が空です。")
        config = json.loads(args.config.read_text(encoding="utf-8-sig"))
        for group in GROUPS:
            requirements(config, group)
        if not re.fullmatch("[a-f0-9]{64}", config["model"]["sha256"]):
            raise ValueError("モデルのSHA-256指定が不正です。")
        return config

    config = attempt("input", inputs, "同梱の動画と dependencies.json を確認してください。")
    if config is None:
        return report

    def package(group):
        row = checks[group]
        pins = requirements(config, group)
        row["versions"] = {k: config["packages"][k]["version"] for k in GROUPS[group]}
        start = time.monotonic()
        target, row["source"] = prepare(cache, group, pins, args.setup)
        row["prepare_sec"] = round(time.monotonic() - start, 3)
        if group != "tools":
            row.update(load_package(target, group, config))
        return target

    hint = ("pip、対応wheel、通信、空き容量を確認し、破損時は別の --cache で試してください。"
            if args.setup else "未導入なら同じ指定で --setup を試してください。")
    attempt("library", lambda: package("library"), hint)
    paths = {name: shutil.which(name) for name in TOOLS}
    bundled = None
    if not all(paths.values()):
        bundled = attempt("tools", lambda: package("tools"), hint)

    def media(name):
        path = paths[name]
        if path is None:
            path = bundled_tool(bundled, name) if bundled else None
            if path is None:
                raise FileNotFoundError(f"{name} が見つかりません。")
        checks[name]["source"] = "PATH" if paths[name] else "tools"
        checks[name].update(inspect_media(name, path, video))
        if name == "ffprobe":
            expected = checks[name]["video"].get("nb_frames")
            decoded = checks["ffmpeg"].get("decoded_frames")
            if expected and decoded and int(expected) != decoded:
                raise ValueError(f"フレーム数が不一致です。ffprobe={expected}, FFmpeg={decoded}")

    for name in TOOLS:
        attempt(name, lambda: media(name), "ツールの導入結果と入力動画を確認してください。")
    if args.model:
        attempt("model", lambda: package("model"), hint)
    return report


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    result = run()
    ok = all(row["status"] == "success" for row in result["checks"].values())
    result["status"] = "success" if ok else "error"
    print(json.dumps(result, ensure_ascii=False))
    sys.exit(0 if ok else 1)
