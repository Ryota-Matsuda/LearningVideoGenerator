"""P2-D: verify pinned local wheels, install offline and check reuse. Python 3.11+."""

import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

GROUPS = {"tiny": ("tinytag",),
          "audio": ("pyopenjtalk-plus", "sudachipy", "sudachidict-core")}
CONFIG_SHA256 = "55ea78747db657faacaa2574d68fa7f362ffc0c3b4824e93b7c70418f14d6ef1"
VOICE = Path("pyopenjtalk/htsvoice/mei_normal.htsvoice")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def check_wheels(paths, pins):
    """Accept only the exact local distributions selected for this group."""
    checked = {}
    for path in paths:
        name, sep, rest = path.name.partition("-")
        package = name.replace("_", "-").lower()
        if not sep or package not in pins or package in checked:
            raise ValueError("対象外または重複した配布ファイルです。")
        pin = pins[package]
        if not (rest.startswith(pin["version"] + "-") and path.suffix == ".whl"):
            raise ValueError(f"{package} のファイル名または版が異なります。")
        digest = sha256(path)
        if digest not in pin["sha256"]:
            raise ValueError(f"{package} のSHA-256が一致しません。")
        checked[package] = dict(file=path.name, sha256=digest, bytes=path.stat().st_size)
    missing = pins.keys() - checked.keys()
    if missing:
        raise ValueError("不足しているwheel: " + ", ".join(sorted(missing)))
    return checked


def execute(cmd, timeout):
    env = dict(os.environ, PIP_CONFIG_FILE=os.devnull, PIP_NO_INDEX="1")
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                          encoding="utf-8", errors="replace", timeout=timeout, env=env)
    if proc.returncode:
        log = re.sub(r"https?://\S+", "[URL]", proc.stderr)
        raise ValueError(f"exit={proc.returncode} {log.strip()[-700:]}")
    return proc.stdout


def install(target, paths, checked):
    # Recheck hashes in pip itself. No index, dependency resolution or builds.
    req = target.parent / "offline.txt"
    hashes = {item["file"]: item["sha256"] for item in checked.values()}
    req.write_text("\n".join(
        f"{path.resolve().as_uri()} --hash=sha256:{hashes[path.name]}" for path in paths
    ), encoding="ascii")
    execute([sys.executable, "-I", "-B", "-m", "pip", "--isolated",
             "--disable-pip-version-check", "--no-input", "--no-cache-dir", "install",
             "--no-index", "--no-deps", "--only-binary=:all:", "--require-hashes",
             "--no-compile", "--target", target, "-r", req], 180)


# NumPy must come from the current interpreter. Other imports must resolve to
# the directory just prepared, even if another version is on the search path.
PROBE = """
import importlib, json, sys
from importlib.metadata import version
from pathlib import Path

def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise PermissionError("Offline verification")
sys.addaudithook(offline)
target = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(target))
result = {}
for name, expected in json.loads(sys.argv[2]).items():
    module = {"pyopenjtalk-plus": "pyopenjtalk", "sudachidict-core": "sudachidict_core"}.get(name, name)
    loaded = importlib.import_module(module)
    if not Path(loaded.__file__).resolve().is_relative_to(target) or version(name) != expected:
        raise ValueError("Unexpected source or version: " + name)
    result[name] = version(name)
if "tinytag" in result:
    from tinytag import TinyTag
else:
    import numpy
    from pyopenjtalk import OpenJTalk, HTSEngine
    from sudachipy import dictionary
    result["numpy"] = numpy.__version__
    if not callable(HTSEngine):
        raise ValueError("No HTSEngine")
    jtalk = OpenJTalk(dn_mecab=str(target / "pyopenjtalk/dictionary").encode("utf-8"))
    tokenizer = dictionary.Dictionary(dict=str(target / "sudachidict_core/resources/system.dic")).create()
    if not tokenizer.tokenize("日本語"):
        raise ValueError("Sudachi dictionary not usable")
    result.update(open_jtalk_dictionary=True, sudachi_dictionary=True, hts_engine_callable=True)
print("P2D_RESULT=" + json.dumps(result))
"""


def check_imports(target, versions, config):
    voice_meta = {}
    if "pyopenjtalk-plus" in versions:
        voice = target / VOICE
        digest = sha256(voice)
        if digest != config["model"]["sha256"]:
            raise ValueError("MeiのSHA-256が一致しません。")
        voice_meta = dict(mei_sha256=digest, mei_bytes=voice.stat().st_size)
    output = execute([sys.executable, "-B", "-P", "-c", PROBE, target, json.dumps(versions)], 60)
    for line in reversed(output.splitlines()):
        if line.startswith("P2D_RESULT="):
            return {**json.loads(line.split("=", 1)[1]), **voice_meta}
    raise ValueError("読み込み結果がありません。")


def run(report):
    parser = Parser(description=__doc__)
    parser.add_argument("--group", required=True, choices=GROUPS)
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("dependencies.json"))
    parser.add_argument("--wheels", nargs="+", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path(".p2-cache/p2d"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify-only", action="store_true")
    mode.add_argument("--reuse-only", action="store_true")
    args = parser.parse_args()
    report.update(group=args.group, stage="config", script_sha256=sha256(Path(__file__)),
                  config_sha256=sha256(args.config))
    if report["config_sha256"] != CONFIG_SHA256:
        raise ValueError("P2-Cの設定ファイルとSHA-256が一致しません。")
    config = json.loads(args.config.read_text(encoding="utf-8"))
    pins = {name: config["packages"][name] for name in GROUPS[args.group]}
    versions = {name: item["version"] for name, item in pins.items()}
    report["stage"] = "wheels"
    checked = check_wheels(args.wheels, pins)
    report.update(wheels=checked, wheels_verified=True)
    if args.verify_only:
        report["source"] = "verified_only"
        return

    key = hashlib.sha256(json.dumps(checked, sort_keys=True).encode()).hexdigest()[:12]
    cache = args.cache.resolve()
    target = cache / f"{args.group}-{sys.implementation.cache_tag}-{sys.platform}-{key}"
    report["stage"] = "cache"
    report["cache_present_before"] = target.is_dir()
    if target.is_dir():
        report.update(source="reused", stage="import")
        report["loaded"] = check_imports(target, versions, config)
        return
    if args.reuse_only:
        raise ValueError("再利用できる保存先がありません。再導入は行いません。")
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as work:
        dest = Path(work) / "packages"
        report.update(stage="install", pip_invocations=1)
        install(dest, args.wheels, checked)
        report["stage"] = "import"
        report["loaded"] = check_imports(dest, versions, config)
        report["stage"] = "cache"
        dest.rename(target)
        report["source"] = "installed"


def main():
    start = time.monotonic()
    report = dict(phase="P2-D", stage="arguments", pip_invocations=0,
                  timestamp=datetime.now(timezone.utc).isoformat(), python=platform.python_version(),
                  os=platform.system(), machine=platform.machine())
    try:
        run(report)
        report.update(stage="complete", status="success")
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        stage = report["stage"]
        report.update(status="error", error_code=stage.upper() + "_ERROR",
                      message=str(exc) if not isinstance(exc, subprocess.TimeoutExpired) else "timeout",
                      suggested_action={
                          "arguments": "--group と --wheels を確認してください。",
                          "config": "登録済みの dependencies.json を確認してください。",
                          "wheels": "対象のwheelの名前・取得可否・SHA-256を確認してください。",
                          "install": "pip、対応wheel、空き容量を確認してください。",
                          "import": "読み込み元、辞書、モデル、NumPyとの互換性を確認してください。",
                          "cache": "保存先の指定、書き込み権限、初回の結果を確認してください。",
                      }[stage])
    report["seconds"] = round(time.monotonic() - start, 3)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["status"] == "success" else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
