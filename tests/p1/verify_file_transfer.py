"""P1: count narration scenes and verify a byte-for-byte video copy."""

import argparse
import hashlib
import json
import platform
import sys
from pathlib import Path


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def count_scenes(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    scenes = data.get("scenes") if isinstance(data, dict) else None
    if not isinstance(scenes, list):
        raise ValueError("scenes 配列が必要です。")
    return len(scenes)


def copy_verified(src, output):
    # Exclusive creation also protects the inputs if a path is reused.
    digest = hashlib.sha256()
    dst = output.open("xb")
    try:
        with dst:
            for block in iter(lambda: src.read(1024 * 1024), b""):
                digest.update(block)
                dst.write(block)
        if digest.hexdigest() != sha256(output):
            raise ValueError("コピー前後のSHA-256が一致しません。")
    except (OSError, ValueError):
        output.unlink(missing_ok=True)
        raise
    return digest.hexdigest()


def run():
    parser = Parser(description=__doc__)
    for name in ("script", "video", "output"):
        parser.add_argument("--" + name, required=True, type=Path)

    stage = "arguments"
    try:
        args = parser.parse_args()
        stage = "input"
        count = count_scenes(args.script)
        script_hash = sha256(Path(__file__))
        with args.video.open("rb") as source:
            if not source.peek(1):
                raise ValueError("入力動画が空です。")
            stage = "copy"
            video_hash = copy_verified(source, args.output)
    except (OSError, ValueError) as exc:
        code, action = {
            "arguments": ("INVALID_ARGUMENTS", "入力2件と出力先を指定してください。"),
            "input": ("INVALID_INPUT", "UTF-8の原稿JSONと入力ファイルを確認してください。"),
            "copy": ("COPY_ERROR", "入力動画と出力先のパス・空き容量を確認してください。"),
        }[stage]
        if stage == "input" and isinstance(exc, FileNotFoundError):
            code = "INPUT_FILE_NOT_FOUND"
        if isinstance(exc, FileExistsError):
            code, action = "OUTPUT_EXISTS", "未使用の出力ファイル名を指定してください。"
        return dict(status="error", phase="P1", stage=stage, error_code=code,
                    message=str(exc), suggested_action=action)

    return dict(status="success", phase="P1", scene_count=count,
                output=str(args.output), copy_verified=True, video_sha256=video_hash,
                script_sha256=script_hash, python_version=platform.python_version())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    result = run()
    print(json.dumps(result, ensure_ascii=False))
    sys.exit(0 if result["status"] == "success" else 1)
