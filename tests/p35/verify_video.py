"""P3.5: synthesize one scene with P3, copy H.264 and add AAC. Python 3.11+."""

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SPEECH_SHA256 = "3a9065fbba3670b814182847764a736c6f570a3766c7f5c80f7ba90cc6624c38"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def execute(cmd, timeout=90):
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    if proc.returncode:
        reason = proc.stderr.decode("utf-8", errors="replace").strip()[-500:]
        raise ValueError(f"{cmd[0]} exit={proc.returncode} {reason}")
    return proc.stdout


def media_info(path, with_audio):
    data = json.loads(execute([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-count_frames",
        "-show_entries", "stream=codec_type,codec_name,width,height,avg_frame_rate,"
        "nb_read_frames,duration,start_time,sample_rate,channels", "-of", "json", path.resolve()]))
    streams = data["streams"]
    expected = ["video", "audio"] if with_audio else ["video"]
    if [s["codec_type"] for s in streams] != expected:
        raise ValueError(f"想定するストリーム構成は {expected} です。")
    video = streams[0]
    if (video["codec_name"] != "h264" or int(video["nb_read_frames"]) <= 0 or
            float(video["start_time"]) != 0 or not 0 < float(video["duration"]) <= 60):
        raise ValueError("P3.5では0秒から始まる60秒以内のH.264動画を使用します。")
    return streams


def read_scene(script, video):
    scenes = json.loads(script.read_text(encoding="utf-8"))["scenes"]
    if not isinstance(scenes, list) or len(scenes) != 1:
        raise ValueError("P3.5は1場面の原稿が対象です。")
    scene = scenes[0]
    if scene["start_sec"] != 0 or scene["end_sec"] != float(video["duration"]):
        raise ValueError("場面は0秒から無音動画の末尾まで指定してください。")
    return scene


def synthesize(args, scene, report):
    speech = args.files / "verify_speech.py"
    if sha256(speech) != SPEECH_SHA256:
        raise ValueError("P3で検証した verify_speech.py と一致しません。")
    folder = args.output / "speech"
    cmd = [sys.executable, "-B", "-P", speech, "--script", args.script,
           "--output", folder, "--files", args.files]
    if args.wheels:
        cmd.extend(["--wheels", *args.wheels])
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=330)
    if not proc.stdout:
        raise ValueError(f"P3の応答なし exit={proc.returncode}")
    data = json.loads(proc.stdout)
    report["speech"] = data
    if proc.returncode or data["status"] != "success":
        raise ValueError(f"P3 {data['stage']}: {data.get('message', '合成失敗')}")
    row, = data["scenes"]
    wav = folder / f"scene_{scene['id']}.wav"
    if (data["input_sha256"] != report["input_sha256"] or row["scene_id"] != scene["id"]
            or not row["non_silent"] or row["sha256"] != sha256(wav)):
        raise ValueError("原稿、場面IDまたはWAVの照合に失敗しました。")
    if row["duration_sec"] > scene["end_sec"]:
        raise ValueError("音声が映像を超えています。切り詰めずに停止しました。")
    return wav


def ffmpeg(path, *options):
    return execute(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-n",
                    "-protocol_whitelist", "file", "-i", path.resolve(), *options])


def video_hash(path):
    return ffmpeg(path, "-map", "0:v:0", "-c:v", "copy", "-f", "hash",
                  "-hash", "sha256", "-").decode("ascii").strip()


def verify(path, original, before, report):
    video, audio = media_info(path, True)
    report["streams"] = [video, audio]
    if video != before or video_hash(original) != video_hash(path):
        raise ValueError("映像の仕様または圧縮映像データが変わりました。")
    report["video_copy_verified"] = True
    duration = float(video["duration"])
    if (audio["codec_name"] != "aac" or int(audio["sample_rate"]) != 48000 or
            audio["channels"] != 1 or abs(float(audio["duration"]) - duration) > 1024/48000
            or abs(float(audio["start_time"])) > 1024/48000):
        raise ValueError("AAC音声の形式または時間が不正です。")
    ffmpeg(path, "-map", "0:v:0", "-f", "null", "-")
    pcm = ffmpeg(path, "-map", "0:a:0", "-f", "s16le", "-")
    # A decoder may return padding up to one AAC frame.
    if abs(len(pcm) / 2 - duration * 48000) > 1024 or not any(pcm):
        raise ValueError("デコードした音声の長さが不正、または全体が無音です。")
    report.update(decoded_audio_frames=len(pcm) // 2, non_silent=True)


def run(args, report):
    report["stage"] = "input"
    video, = media_info(args.video, False)
    scene = read_scene(args.script, video)
    report.update(scene_id=scene["id"], input_sha256=sha256(args.script),
                  silent_sha256=sha256(args.video), input_video=video)
    report["stage"] = "speech"
    wav = synthesize(args, scene, report)
    report["stage"] = "compose"
    pending = args.output / "pending.mp4"
    ffmpeg(args.video, "-protocol_whitelist", "file", "-i", wav.resolve(),
           "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
           "-b:a", "128k", "-af", "apad=whole_dur=" + video["duration"],
           "-movflags", "+faststart", pending.resolve())
    report["stage"] = "verify"
    verify(pending, args.video, video, report)
    report["stage"] = "finalize"
    final = args.output / "p35.mp4"
    digest = sha256(pending)
    pending.rename(final)
    report.update(output=str(final), output_sha256=digest, status="success", stage="complete")


def main():
    start = time.monotonic()
    report = dict(phase="P3.5", os=platform.system(), python=platform.python_version(),
                  timestamp=datetime.now(timezone.utc).isoformat(), stage="arguments")
    parser = Parser(description=__doc__)
    for name in ("script", "video", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--files", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--wheels", type=Path, nargs=3)
    destination = None
    try:
        args = parser.parse_args()
        report["stage"] = "output"
        args.output.mkdir(parents=True, exist_ok=False)
        destination = args.output / "result.json"
        run(args, report)
    except Exception as exc:
        report.update(status="error", error_code=report["stage"].upper() + "_ERROR",
                      message=f"{type(exc).__name__}: {exc}")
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
    sys.exit(main())
