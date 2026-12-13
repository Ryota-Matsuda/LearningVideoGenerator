"""P2-D regression tests. No downloads, pip installs or real wheels."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import verify_offline as offline


class OfflineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "作業 先"
        self.wheel = self.root / "tinytag-2.3.2-py3-none-any.whl"
        self.wheel.write_bytes(b"fixture")
        self.checked = {"tinytag": {"file": self.wheel.name, "sha256": offline.sha256(self.wheel)}}
        self.args = ["verify_offline.py", "--cache", str(self.cache), "--group", "tiny",
                     "--wheels", str(self.wheel)]

    def invoke(self, report, *extra):
        with patch.object(sys, "argv", self.args + list(extra)):
            offline.run(report)

    def test_invalid_wheels_stop_before_pip(self):
        with patch.object(offline, "execute") as command:
            for bad in [self.wheel, self.root / "tinytag-2.3.2-missing.whl", self.root / "other.whl"]:
                self.args[-1] = str(bad)
                report = {}
                with self.assertRaises((ValueError, FileNotFoundError)):
                    self.invoke(report)
                self.assertEqual(report["stage"], "wheels")
            command.assert_not_called()
        self.assertFalse(self.cache.exists())

    def test_bad_config_never_installs(self):
        config = self.root / "dependencies.json"
        config.write_text("{}", encoding="utf-8")
        with patch.object(offline, "install") as install, self.assertRaises(ValueError):
            self.invoke({}, "--config", str(config))
        install.assert_not_called()

    def test_group_requires_complete_set(self):
        pins = {"tinytag": dict(version="2.3.2", sha256=[offline.sha256(self.wheel)])}
        with self.assertRaises(ValueError):
            offline.check_wheels([self.wheel, self.wheel], pins)
        with self.assertRaises(ValueError):
            offline.check_wheels([self.wheel], dict(pins, numpy={}))

    def test_pip_uses_only_local_files(self):
        with patch.object(offline, "execute") as command:
            offline.install(self.root / "packages", [self.wheel], self.checked)
        args = command.call_args.args[0]
        for flag in ["--no-index", "--require-hashes", "--no-deps", "--only-binary=:all:",
                     "--no-cache-dir", "--disable-pip-version-check"]:
            self.assertIn(flag, args)
        req = args[-1].read_text(encoding="ascii")
        self.assertEqual(req, self.wheel.resolve().as_uri() + " --hash=sha256:" + offline.sha256(self.wheel))

    def test_verify_only_and_reuse_only_do_not_install(self):
        with patch.object(offline, "check_wheels", return_value=self.checked), \
                patch.object(offline, "install") as install:
            report = {}
            self.invoke(report, "--verify-only")
            self.assertEqual(report["source"], "verified_only")
            with self.assertRaises(ValueError):
                self.invoke({}, "--reuse-only")
            install.assert_not_called()
        self.assertFalse(self.cache.exists())

    def test_failed_import_is_not_cached(self):
        with patch.object(offline, "check_wheels", return_value=self.checked), \
                patch.object(offline, "install", side_effect=lambda dest, *_: dest.mkdir()), \
                patch.object(offline, "check_imports", side_effect=ValueError("broken")):
            report = {}
            with self.assertRaises(ValueError):
                self.invoke(report)
            self.assertEqual(report["stage"], "import")
            self.assertEqual(list(self.cache.iterdir()), [])

    def test_second_process_reuses_directory(self):
        with patch.object(offline, "check_wheels", return_value=self.checked), \
                patch.object(offline, "install", side_effect=lambda dest, *_: dest.mkdir()) as install, \
                patch.object(offline, "check_imports", return_value={}) as probe:
            first, second = {}, {}
            self.invoke(first)
            self.invoke(second, "--reuse-only")
            self.assertEqual((first["source"], second["source"]), ("installed", "reused"))
            install.assert_called_once()
            self.assertEqual(probe.call_count, 2)

    def test_model_checked_before_import(self):
        voice = self.root / offline.VOICE
        voice.parent.mkdir(parents=True)
        voice.write_bytes(b"corrupt")
        config = json.loads(Path(offline.__file__).with_name("dependencies.json").read_bytes())
        with patch.object(offline, "execute") as command, self.assertRaises(ValueError):
            offline.check_imports(self.root, {"pyopenjtalk-plus": "0.4.1.post7"}, config)
        command.assert_not_called()
