"""P2-E: load Mei in fresh processes using the unchanged P2-D offline installer."""

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

INSTALLER_SHA256 = "1e73d478518b01e5c95036a3ab0becb87d73155ec17703b8b1d4c37cf8ab9ca7"
PACKAGES = ("pyopenjtalk_plus", "sudachipy", "sudachidict_core")
JST = timezone(timedelta(hours=9))

# Load the actual file in a new interpreter. Do not synthesize audio in P2.
MODEL_CHECK = """
import json, os, sys
from pathlib import Path

def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise PermissionError("Offline verification")
sys.addaudithook(offline)
target = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(target))
import pyopenjtalk
if not Path(pyopenjtalk.__file__).resolve().is_relative_to(target):
    raise ValueError("Unexpected pyopenjtalk source")
engine = pyopenjtalk.HTSEngine(os.fsencode(sys.argv[2]))
print("P2E_RESULT=" + json.dumps(int(engine.get_sampling_frequency())))
"""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def find_wheels(folder):
    paths = []
    for package in PACKAGES:
        matches = list(folder.glob(package + "-*.whl"))
        if len(matches) != 1:
            raise ValueError(f"{package} のwheelが{len(matches)}本あります。1本だけ指定してください。")
        paths.append(matches[0])
    return paths


def launch(args, timeout):
    return subprocess.run([sys.executable, "-B", "-P", *args], capture_output=True,
                          stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace",
                          timeout=timeout)


def load_mei(target, expected):
    voice = target / "pyopenjtalk" / "htsvoice" / "mei_normal.htsvoice"
    digest = sha256(voice)
    if digest != expected:
        raise ValueError("MeiのSHA-256が一致しません。")
    result = launch(["-c", MODEL_CHECK, target, voice], 60)
    if result.returncode:
        lines = result.stderr.strip().splitlines()
        reason = lines[-1][:250] if lines else "応答なし"
        raise ValueError(f"HTSEngine exit={result.returncode} {reason}")
    lines = result.stdout.splitlines()
    rates = [line.split("=", 1)[1] for line in lines if line.startswith("P2E_RESULT=")]
    if rates != ["48000"]:
        raise ValueError(f"HTSEngineの応答が想定外です。{rates}")
    return dict(mei_sha256=digest, mei_bytes=voice.stat().st_size, sample_rate_hz=48000,
                notices=[line for line in lines if not line.startswith("P2E_RESULT=")])


def check_case(report, case, args, wheels, cache):
    start = time.monotonic()
    row = dict(case=case, stage="offline", status="error")
    report["checks"].append(row)
    try:
        cmd = [args.files / "verify_offline.py", "--group", "audio",
               "--config", args.files / "dependencies.json", "--cache", cache, "--wheels", *wheels]
        if case == "E02":
            cmd.append("--reuse-only")
        result = launch(cmd, 260)
        row["offline_exit_code"] = result.returncode
        data = json.loads(result.stdout)
        if result.returncode or data["status"] != "success":
            row["offline_error"] = data
            raise ValueError(f"P2-Dの処理が {data['stage']} で停止しました。")
        if (data["script_sha256"] != INSTALLER_SHA256 or
                data["config_sha256"] != report["config_sha256"] or
                not data["wheels_verified"] or data["group"] != "audio"):
            raise ValueError("P2-Dの入力照合に失敗しました。")
        report.setdefault("wheels", data["wheels"])
        if report["wheels"] != data["wheels"]:
            raise ValueError("試験中に配布ファイルが変わりました。")
        row.update(source=data["source"], pip_invocations=data["pip_invocations"],
                   cache_present_before=data["cache_present_before"], loaded=data["loaded"])
        row["stage"] = "reuse"
        reused = row["cache_present_before"]
        if (row["source"] != ("reused" if reused else "installed") or
                row["pip_invocations"] != (0 if reused else 1) or
                (case == "E02" and not reused) or (case == "E03" and reused)):
            raise ValueError("保存先の状態と導入・再利用の結果が一致しません。")

        # P2-D selects its directory by Python ABI, OS and verified wheel metadata.
        key = hashlib.sha256(json.dumps(data["wheels"], sort_keys=True).encode()).hexdigest()[:12]
        target = cache / f"audio-{sys.implementation.cache_tag}-{sys.platform}-{key}"
        row["stage"] = "model"
        row.update(load_mei(target, data["loaded"]["mei_sha256"]))
        row.update(status="success", stage="complete")
    finally:
        row["seconds"] = round(time.monotonic() - start, 3)


def run(report):
    parser = Parser(description=__doc__)
    parser.add_argument("--case", choices=("initial", "E04", "E05"), default="initial")
    parser.add_argument("--files", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--wheels", type=Path, nargs=3, help="Optional explicit audio wheel paths")
    parser.add_argument("--cache", type=Path, default=Path(".p2-cache/p2e"))
    args = parser.parse_args()
    report.update(stage="inputs", requested=args.case, script_sha256=sha256(Path(__file__)),
                  installer_sha256=sha256(args.files / "verify_offline.py"),
                  config_sha256=sha256(args.files / "dependencies.json"))
    if report["installer_sha256"] != INSTALLER_SHA256:
        raise ValueError("P2-Dで検証した verify_offline.py と一致しません。")
    wheels = args.wheels or find_wheels(args.files)
    cache = args.cache.resolve()
    if args.case == "initial":
        check_case(report, "E01", args, wheels, cache)
        check_case(report, "E02", args, wheels, cache)
        # The E03 cache is disposable. Leave the original for later chats.
        report["stage"] = "new_cache"
        with tempfile.TemporaryDirectory(dir=cache) as fresh:
            check_case(report, "E03", args, wheels, Path(fresh))
    else:
        check_case(report, args.case, args, wheels, cache)


def main():
    report = dict(phase="P2-E", stage="arguments", timestamp_jst=datetime.now(JST).isoformat(),
                  python=platform.python_version(), os=platform.system(), machine=platform.machine(),
                  checks=[])
    try:
        run(report)
        report.update(status="success", stage="complete")
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        if report["checks"] and report["checks"][-1]["status"] == "error":
            report["stage"] = report["checks"][-1]["stage"]
        report.update(status="error", error_code=report["stage"].upper() + "_ERROR",
                      message="timeout" if isinstance(exc, subprocess.TimeoutExpired) else str(exc),
                      suggested_action="登録ファイル、保存先、失敗した工程の記録を確認してください。")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["status"] == "success" else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
