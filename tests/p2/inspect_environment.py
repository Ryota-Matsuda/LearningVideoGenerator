"""P2-C: inspect the current Python environment without installing packages (3.11+)."""

import argparse
import hashlib
import importlib.metadata as metadata
import importlib.util
import json
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

MODULES = {
    "pyopenjtalk-plus": "pyopenjtalk",
    "numpy": "numpy",
    "sudachipy": "sudachipy",
    "sudachidict-core": "sudachidict_core",
    "tinytag": "tinytag",
}
TOOLS = {"ffmpeg": "-version", "ffprobe": "-version", "open_jtalk": "-h",
         "espeak": "--version", "espeak-ng": "--version"}
VOICE = "mei_normal.htsvoice"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory():
    packages = {}
    for dist in metadata.distributions():
        name = dist.metadata.get("Name")
        if name:
            # Match import search order when several locations provide the same name.
            packages.setdefault(re.sub(r"[-_.]+", "-", name.lower()), dist.version)
    return dict(sorted(packages.items()))


def environment(packages):
    try:
        with tempfile.TemporaryFile(dir=Path.cwd()) as file:
            file.write(b"P2-C")
            file.flush()
        writable = True
    except OSError:
        writable = False

    # Keep the preferred tag and relevant Linux/Windows tags, not hundreds of tags.
    try:
        from packaging.tags import sys_tags
        tags = [str(tag) for tag in sys_tags()]
        wheel_tags = [t for t in tags if t == tags[0] or t == "py3-none-any" or
                      re.fullmatch(r"cp(313-cp313|310-abi3)-(win_amd64|manylinux_2_(17|24|28)_x86_64)", t)]
    except (ImportError, OSError, ValueError, RuntimeError):
        wheel_tags = None
    try:
        libc = platform.libc_ver() if sys.platform == "linux" else None
    except OSError:
        libc = None
    return dict(os=platform.system(), machine=platform.machine(),
                libc=libc,
                python=platform.python_version(), implementation=platform.python_implementation(),
                pip=packages.get("pip"), platform_tag=sysconfig.get_platform(),
                wheel_tags_sample=wheel_tags, free_bytes=shutil.disk_usage(Path.cwd()).free,
                writable=writable)


def tool(name, option):
    path = shutil.which(name)
    if not path:
        return {"status": "missing"}
    try:
        result = subprocess.run([path, option], capture_output=True, stdin=subprocess.DEVNULL,
                                encoding="utf-8", errors="replace", timeout=10)
        lines = (result.stdout + "\n" + result.stderr).strip().splitlines()
        # Open JTalk may report its version on stderr and return nonzero for help.
        label = "espeak" if name.startswith("espeak") else name.replace("_", " ")
        banner = next((x for x in lines if label in x.lower().replace("_", " ")), "")
        if not banner or (result.returncode and name != "open_jtalk"):
            return dict(status="unknown", exit_code=result.returncode)
        row = dict(status="available", banner=banner.split("Data at:")[0].strip()[:160],
                   exit_code=result.returncode)
        if name.startswith("espeak"):
            voices = subprocess.run([path, "--voices=ja"], capture_output=True,
                                    stdin=subprocess.DEVNULL, encoding="utf-8",
                                    errors="replace", timeout=10)
            row["ja_listed"] = (bool(re.search(r"(?m)^\s*\d+\s+ja(?:\s|-)", voices.stdout))
                                if not voices.returncode else None)
        return row
    except (OSError, subprocess.TimeoutExpired) as exc:
        return dict(status="unknown", error=type(exc).__name__)


# Import only the known modules, in separate processes. A broken native module
# must not prevent the remaining checks. Do not print third-party logs or paths.
PROBE = """
import importlib, json, sys
def offline(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'socket.sendto'):
        raise PermissionError('offline check')
sys.addaudithook(offline)
try:
    module = importlib.import_module(sys.argv[1])
    row = dict(status='available')
    version = getattr(module, '__version__', None)
    if isinstance(version, str):
        row['imported_version'] = version
    if sys.argv[1] == 'pyopenjtalk':
        row['hts_engine_callable'] = callable(getattr(module, 'HTSEngine', None))
except Exception as exc:
    row = dict(status='import_error', error=type(exc).__name__)
    if isinstance(exc, ImportError):
        row['missing_module'] = exc.name
print('P2C_RESULT=' + json.dumps(row))
"""


def probe(module):
    try:
        spec = importlib.util.find_spec(module)
        if spec is None:
            return {"status": "missing"}, None
        folders = spec.submodule_search_locations
        folder = Path(next(iter(folders))) if folders else None
        child = subprocess.run([sys.executable, "-B", "-P", "-c", PROBE, module],
                               capture_output=True, stdin=subprocess.DEVNULL,
                               encoding="utf-8", errors="replace", timeout=20)
        for line in reversed(child.stdout.splitlines()):
            if not child.returncode and line.startswith("P2C_RESULT="):
                return json.loads(line.split("=", 1)[1]), folder
        return dict(status="unknown", exit_code=child.returncode), folder
    except (OSError, ImportError, ValueError, subprocess.TimeoutExpired) as exc:
        return dict(status="unknown", error=type(exc).__name__), None


def resources(roots, digest):
    """Look only in the selected package locations, not in user directories."""
    files = {}
    for name, package, pattern in [
        ("mei", "pyopenjtalk-plus", "htsvoice/" + VOICE),
        ("open_jtalk_dictionary", "pyopenjtalk-plus", "*/sys.dic"),
        ("sudachi_dictionary", "sudachidict-core", "resources/system.dic"),
    ]:
        root = roots.get(package)
        row = files[name] = {"status": "missing"}
        if root is None:
            continue
        try:
            file = next(root.glob(pattern), None)
            if file:
                row["bytes"] = file.stat().st_size
                row["status"] = "present" if row["bytes"] else "empty"
                if name == "mei":
                    row["sha256"] = sha256(file)
                    if row["sha256"] != digest:
                        row["status"] = "hash_mismatch"
        except OSError as exc:
            row.update(status="unknown", error=type(exc).__name__)
    return files


def voice_candidates(roots):
    """Report filenames only. Presence does not establish language or usability."""
    folders = [Path("/usr/share/hts-voice"), Path("/usr/local/share/hts-voice")]
    if roots.get("pyopenjtalk-plus"):
        folders.append(roots["pyopenjtalk-plus"] / "htsvoice")
    voices = set()
    for folder in folders:
        for pattern in ("*.htsvoice", "*/*.htsvoice"):
            voices.update(file.name for file in folder.glob(pattern)
                          if file.is_file() and not file.name.upper().startswith("LICENSE"))
    return sorted(voices)


def mei_plan(libraries, files):
    missing, review = [], []
    for name, row in libraries.items():
        if name == "tinytag":
            continue
        # pyopenjtalk-plus reports "0.4.1-post7" for distribution "0.4.1.post7".
        imported = row.get("imported_version", row["target"]).replace("-post", ".post")
        if row["status"] == "missing":
            missing.append(name)
        elif (row["status"] != "available" or row["installed"] != row["target"]
              or imported != row["target"]):
            review.append(name)
    jt = libraries["pyopenjtalk-plus"]
    if jt["status"] == "available" and not jt.get("hts_engine_callable"):
        review.append("HTSEngine")
    for name, row in files.items():
        if row["status"] == "missing":
            missing.append(name)
        elif row["status"] != "present":
            review.append(name)
    return dict(missing=missing, review=review,
                next_step="P2-D" if missing else "review" if review else "P2-E")


def inspect(config):
    packages = inventory()
    libraries, roots = {}, {}
    for name, module in MODULES.items():
        row, roots[name] = probe(module)
        row.update(module=module, installed=packages.get(name),
                   target=config["packages"][name]["version"])
        libraries[name] = row
    files = resources(roots, config["model"]["sha256"])
    tools = {name: tool(name, opt) for name, opt in TOOLS.items()}
    candidates = [name for name in packages if re.search(
        r"tts|openjtalk|voicevox|aivis|piper|kokoro|espeak|speech|sherpa|mecab|unidic", name)]
    return dict(environment=environment(packages), tools=tools, packages=packages,
                libraries=libraries, resources=files, candidate_packages=candidates,
                hts_voice_filenames=voice_candidates(roots),
                mei_plan=mei_plan(libraries, files))


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def main():
    start = time.monotonic()
    report = dict(phase="P2-C", timestamp=datetime.now(timezone.utc).isoformat())
    stage = "arguments"
    try:
        parser = Parser(description=__doc__)
        parser.add_argument("--config", type=Path, default=Path(__file__).with_name("dependencies.json"))
        args = parser.parse_args()
        stage = "config"
        report.update(script_sha256=sha256(Path(__file__)), config_sha256=sha256(args.config))
        config = json.loads(args.config.read_text(encoding="utf-8-sig"))
        if config["model"]["file"] != VOICE or not re.fullmatch("[a-f0-9]{64}", config["model"]["sha256"]):
            raise ValueError("Invalid Mei configuration")
        for name in MODULES:
            if not re.fullmatch(r"\d+(?:\.(?:post)?\d+)*", config["packages"][name]["version"]):
                raise ValueError("Invalid package version")
        stage = "inspection"
        report.update(inspect(config), status="success")
    except (OSError, ValueError, TypeError, KeyError, ImportError) as exc:
        report.update(status="error", stage=stage, error_code=stage.upper() + "_ERROR",
                      message=type(exc).__name__, errno=getattr(exc, "errno", None), suggested_action={
                          "arguments": "--config に設定ファイルを指定してください。",
                          "config": "P2-Bの dependencies.json を確認してください。",
                          "inspection": "Python環境と作業フォルダの読み取り権限を確認してください。",
                      }[stage])
    report["seconds"] = round(time.monotonic() - start, 3)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["status"] == "success" else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
