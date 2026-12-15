"""P4: check the original six-second P3.5 fixture and a recorded MP4 pair."""

import argparse
import hashlib
import importlib.util
import json
import platform
import re
import sys
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

SILENT = "b10af5da5622df9426dd2b6a2565774d46ed1f7b7aeb365433cf9cf8660b69db"
SCRIPT = "1d2a684721800342abd76b2b5213a454a4a7549e8febbf641dfd50766adab1bc"
HELPER = "37c628bcecc41b8ebdf20f8b3390f8ce27fdd72b603e2ce2b9dcd9f1545ac078"


def load_p35():
    # ChatGPT keeps registered scripts together. In the repo P3.5 is a sibling.
    here = Path(__file__).resolve().parent
    helper = here / "verify_video.py"
    if not helper.is_file():
        helper = here.parent / "p35" / "verify_video.py"
    if hashlib.sha256(helper.read_bytes()).hexdigest() != HELPER:
        raise ValueError("P3.5の verify_video.py と一致しません。")
    spec = importlib.util.spec_from_file_location("verify_video", helper)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


p35 = load_p35()


def match_record(args, report):
    record = json.loads(args.result.read_text(encoding="utf-8"))
    if (record["phase"] != "P3.5" or record["status"] != "success"
            or record["stage"] != "complete" or record["scene_id"] != 2
            or record["video_copy_verified"] is not True or record["non_silent"] is not True):
        raise ValueError("場面2のP3.5成功記録が必要です。")
    report.update(source_os=record["os"], source_timestamp=record["timestamp"],
                  scene_id=record["scene_id"], input_sha256=record["input_sha256"],
                  result_sha256=p35.sha256(args.result), silent_sha256=p35.sha256(args.video),
                  output_sha256=p35.sha256(args.mp4))
    if not (report["silent_sha256"] == record["silent_sha256"] == SILENT
            and record["input_sha256"] == SCRIPT
            and report["output_sha256"] == record["output_sha256"]):
        raise ValueError("原稿、無音MP4または完成MP4のSHA-256が試料・実行記録と一致しません。")
    return record


def inspect_frames(path):
    # Keep native PTS. The rawvideo encoder's output time base can round a small shift.
    data = json.loads(p35.execute([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "v:0",
        "-show_entries", "format=start_time,duration:stream=time_base,pix_fmt:frame=pts",
        "-of", "json", path.resolve()]))
    stream, = data["streams"]
    pts = [frame["pts"] for frame in data["frames"]]
    raw = p35.ffmpeg(path, "-map", "0:v:0", "-vsync", "0",
                     "-f", "framehash", "-hash", "sha256", "-")
    hashes = [line.rsplit(",", 1)[-1].strip() for line in raw.decode("ascii").splitlines()
              if line and not line.startswith("#")]
    if len(pts) != 144 or len(hashes) != 144 or not all(
            re.fullmatch("[0-9a-f]{64}", digest) for digest in hashes):
        raise ValueError(f"全144フレームのPTSと画素ハッシュが必要です。{path.name}")
    return dict(container=data["format"], **stream, pts=pts, frame_sha256=hashes)


def compare_frames(before, after):
    for row in (before, after):
        info = row["container"]
        if Fraction(info["start_time"]) != 0 or Fraction(info["duration"]) != 6:
            raise ValueError("MP4の開始時刻または再生時間が変わりました。")
        if row["pix_fmt"] != "yuv420p":
            raise ValueError("画素形式が変わりました。")
        unit = Fraction(row["time_base"])
        for index, pts in enumerate(row["pts"]):
            if pts * unit != Fraction(index, 24):
                raise ValueError(f"フレーム{index}の表示時刻が {index}/24 秒と一致しません。")
    for index, (left, right) in enumerate(zip(before["frame_sha256"], after["frame_sha256"],
                                              strict=True)):
        if left != right:
            raise ValueError(f"フレーム{index}の画素が変わりました。")


def run(args, report):
    report["stage"] = "match"
    record = match_record(args, report)
    report["stage"] = "decode"
    video, = p35.media_info(args.video, False)
    report["input_video"] = video
    p35.verify(args.mp4, args.video, video, report)
    if video != record["input_video"] or report["streams"] != record["streams"]:
        raise ValueError("映像・音声の測定値がP3.5の実行記録と一致しません。")
    report["compressed_video_hash"] = p35.video_hash(args.video)
    report["stage"] = "frames"
    report["before"] = inspect_frames(args.video)
    report["after"] = inspect_frames(args.mp4)
    compare_frames(report["before"], report["after"])
    report.update(matched_frames=len(report["before"]["pts"]), status="success", stage="complete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("video", "mp4", "result", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    report = dict(phase="P4", os=platform.system(), python=platform.python_version(),
                  timestamp=datetime.now(timezone.utc).isoformat(), stage="output")
    try:
        args.output.mkdir(parents=True, exist_ok=False)
        with (args.output / "quality.json").open("x", encoding="utf-8") as stream:
            try:
                run(args, report)
            except Exception as exc:
                report.update(status="error", message=f"{type(exc).__name__}: {exc}")
            json.dump(report, stream, ensure_ascii=False, indent=2)
    except OSError as exc:
        report.update(status="error", stage="output", message=str(exc))
    print(json.dumps({k: v for k, v in report.items() if k not in ("before", "after")},
                     ensure_ascii=False))
    return 0 if report["status"] == "success" else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
