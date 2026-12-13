"""Offline tests for P2-C. Only temporary fixtures and the standard library."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import inspect_environment as survey


CLI = Path(survey.__file__)
CONFIG = CLI.with_name("dependencies.json")


class SurveyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = json.loads(CONFIG.read_text(encoding="utf-8"))

    def cli(self, config, expected=0):
        result = subprocess.run(
            [sys.executable, "-B", "-P", CLI, "--config", config], cwd=self.root,
            env={**os.environ, "PYTHONPATH": str(self.root), "PATH": ""},
            capture_output=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(result.returncode, expected, result.stderr)
        return json.loads(result.stdout)

    def test_invalid_config_prevents_inspection(self):
        config = self.root / "設定 例.json"
        for content in ["{", "{}", "[]"]:
            config.write_text(content, encoding="utf-8")
            report = self.cli(config, expected=1)
            self.assertEqual(report["stage"], "config")
            self.assertNotIn("packages", report)

    def test_cli_separates_metadata_import_and_resources(self):
        # A synthetic Python path emulates preinstalled packages, including a broken one.
        for package in survey.MODULES.values():
            folder = self.root / package
            folder.mkdir()
            (folder / "__init__.py").write_text("", encoding="utf-8")
        (self.root / "tinytag" / "__init__.py").write_text(
            "print('do not include this')\nimport missing_tinytag_dependency_p2\n", encoding="utf-8")
        info = self.root / "TinyTag-2.3.2.dist-info"
        info.mkdir()
        (info / "METADATA").write_text("Name: TinyTag\nVersion: 2.3.2\n", encoding="utf-8")
        (self.root / "pyopenjtalk" / "__init__.py").write_text(
            "class HTSEngine: pass\n", encoding="utf-8")
        report = self.cli(CONFIG)
        self.assertEqual(report["phase"], "P2-C")
        self.assertEqual(report["status"], "success")
        self.assertEqual(report["script_sha256"], survey.sha256(CLI))
        self.assertEqual(report["config_sha256"], survey.sha256(CONFIG))
        self.assertTrue(report["environment"]["writable"])
        self.assertEqual(report["tools"]["ffmpeg"]["status"], "missing")
        self.assertEqual(report["libraries"]["tinytag"]["installed"], "2.3.2")
        self.assertEqual(report["libraries"]["tinytag"]["status"], "import_error")
        self.assertNotIn("do not include this", json.dumps(report))
        self.assertTrue(report["libraries"]["pyopenjtalk-plus"]["hts_engine_callable"])
        self.assertIn("mei", report["mei_plan"]["missing"])
        self.assertFalse((self.root / ".p2-cache").exists())

    def test_missing_module(self):
        with patch.object(survey.importlib.util, "find_spec", return_value=None):
            row, folder = survey.probe("tinytag")
        self.assertEqual(row["status"], "missing")
        self.assertIsNone(folder)

    def test_inventory_keeps_first_distribution(self):
        dists = [SimpleNamespace(metadata={"Name": name}, version=version)
                 for name, version in [("NumPy", "2.2.6"), ("numpy", "2.3.4")]]
        with patch.object(survey.metadata, "distributions", return_value=dists):
            self.assertEqual(survey.inventory(), {"numpy": "2.2.6"})

    def test_import_timeout(self):
        with patch.object(survey.subprocess, "run", side_effect=subprocess.TimeoutExpired("probe", 20)):
            row, _ = survey.probe("json")
        self.assertEqual(row["status"], "unknown")

    def test_tool_start_and_failure(self):
        good = subprocess.CompletedProcess([], 0, "ffprobe version 7.1.5\n", "")
        bad = subprocess.CompletedProcess([], 1, "", "private error")
        with patch.object(survey.shutil, "which", return_value="tool"), \
                patch.object(survey.subprocess, "run", side_effect=[good, bad]):
            self.assertEqual(survey.tool("ffprobe", "-version")["status"], "available")
            self.assertEqual(survey.tool("ffmpeg", "-version"), dict(status="unknown", exit_code=1))

    def test_espeak_japanese_list(self):
        version = subprocess.CompletedProcess([], 0, "eSpeak NG Data at: private", "")
        voices = subprocess.CompletedProcess([], 0, " 5  ja     M  Japanese", "")
        with patch.object(survey.shutil, "which", return_value="espeak-ng"), \
                patch.object(survey.subprocess, "run", side_effect=[version, voices]):
            row = survey.tool("espeak-ng", "--version")
        self.assertTrue(row["ja_listed"])
        self.assertNotIn("private", row["banner"])

    def test_resources_and_plan(self):
        roots = {name: self.root for name in survey.MODULES}
        for path in ["htsvoice/" + survey.VOICE, "dic/sys.dic", "resources/system.dic"]:
            file = self.root / path
            file.parent.mkdir()
            file.write_bytes(b"fixture")
        rows = {name: dict(status="available", installed="1", target="1") for name in roots}
        rows["tinytag"]["status"] = "missing"
        rows["pyopenjtalk-plus"]["hts_engine_callable"] = True
        rows["pyopenjtalk-plus"].update(imported_version="0.4.1-post7",
                                       installed="0.4.1.post7", target="0.4.1.post7")
        digest = hashlib.sha256(b"fixture").hexdigest()
        files = survey.resources(roots, digest)
        self.assertEqual(survey.mei_plan(rows, files)["next_step"], "P2-E")
        license_name = "LICENSE_" + survey.VOICE
        (self.root / "htsvoice" / license_name).touch()
        self.assertIn(survey.VOICE, survey.voice_candidates(roots))
        self.assertNotIn(license_name, survey.voice_candidates(roots))
        with patch.dict(rows["numpy"], imported_version="2"):
            self.assertEqual(survey.mei_plan(rows, files)["review"], ["numpy"])
        wrong = survey.resources(roots, "0" * 64)
        self.assertEqual(survey.mei_plan(rows, wrong)["review"], ["mei"])
        rows["numpy"]["installed"] = "2"
        self.assertEqual(survey.mei_plan(rows, files)["next_step"], "review")
        rows["numpy"]["status"] = "missing"
        self.assertEqual(survey.mei_plan(rows, files)["next_step"], "P2-D")
        rows["pyopenjtalk-plus"]["hts_engine_callable"] = False
        self.assertIn("HTSEngine", survey.mei_plan(rows, files)["review"])


if __name__ == "__main__":
    unittest.main()
