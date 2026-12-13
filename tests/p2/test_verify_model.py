"""P2-E checks with temporary files and simulated child processes."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import verify_model as model


class ModelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.voice = self.root / "pyopenjtalk/htsvoice/mei_normal.htsvoice"
        self.voice.parent.mkdir(parents=True)
        self.voice.write_bytes(b"model")
        self.digest = model.sha256(self.voice)
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.wheels = [self.root / f"{p}-1.whl" for p in model.PACKAGES]
        for file in self.wheels:
            file.touch()

    def test_registered_files(self):
        self.assertEqual(model.find_wheels(self.root), self.wheels)
        self.wheels[0].unlink()
        with self.assertRaises(ValueError):
            model.find_wheels(self.root)
        self.wheels[0].touch()
        (self.root / "pyopenjtalk_plus-2.whl").touch()
        with self.assertRaises(ValueError):
            model.find_wheels(self.root)

    def test_corruption_blocks_engine(self):
        self.voice.write_bytes(b"damaged")
        with patch.object(model, "launch") as launch, self.assertRaisesRegex(ValueError, "SHA-256"):
            model.load_mei(self.root, self.digest)
        launch.assert_not_called()

    def test_engine_must_report_rate(self):
        for output in ("", "48000", "P2E_RESULT=24000", "P2E_RESULT=48000\nP2E_RESULT=48000"):
            result = subprocess.CompletedProcess([], 0, output, "")
            with patch.object(model, "launch", return_value=result), self.assertRaises(ValueError):
                model.load_mei(self.root, self.digest)
        result = subprocess.CompletedProcess([], 0, "optional warning\nP2E_RESULT=48000\n", "")
        with patch.object(model, "launch", return_value=result):
            row = model.load_mei(self.root, self.digest)
        self.assertEqual(row["notices"], ["optional warning"])
        self.assertEqual(row["sample_rate_hz"], 48000)

    def invoke(self, case, replies, report):
        def child(cmd, timeout):
            if cmd[0] == "-c":
                return subprocess.CompletedProcess([], 0, "P2E_RESULT=48000", "")
            reused = replies.pop(0)
            if reused is None:
                return subprocess.CompletedProcess([], 1, '{"stage":"wheels","status":"error"}', "")
            folder = cmd[cmd.index("--cache") + 1]
            folder.mkdir(exist_ok=True)
            target = folder / f"audio-{sys.implementation.cache_tag}-{sys.platform}-44136fa355b3"
            voice = target / "pyopenjtalk/htsvoice/mei_normal.htsvoice"
            voice.parent.mkdir(parents=True, exist_ok=True)
            voice.write_bytes(b"model")
            data = dict(status="success", script_sha256=model.INSTALLER_SHA256, group="audio",
                        config_sha256=report["config_sha256"], wheels_verified=True, wheels={},
                        loaded=dict(mei_sha256=self.digest), cache_present_before=reused,
                        source="reused" if reused else "installed", pip_invocations=int(not reused))
            return subprocess.CompletedProcess([], 0, json.dumps(data), "")

        args = ["verify_model.py", "--case", case, "--cache", str(self.cache),
                "--wheels", *map(str, self.wheels)]
        with patch.object(sys, "argv", args), patch.object(model, "launch", side_effect=child) as launch:
            model.run(report)
        return [call.args[0] for call in launch.call_args_list if call.args[0][0] != "-c"]

    def test_initial_separates_reuse_and_clean_cache(self):
        report = {"checks": []}
        commands = self.invoke("initial", [False, True, False], report)
        self.assertEqual([r["case"] for r in report["checks"]], ["E01", "E02", "E03"])
        self.assertIn("--reuse-only", commands[1])
        folders = [cmd[cmd.index("--cache") + 1] for cmd in commands]
        self.assertEqual(folders[:2], [self.cache, self.cache])
        self.assertNotEqual(folders[0], folders[2])
        self.assertFalse(folders[2].exists())
        self.assertTrue(self.cache.exists())

    def test_wrong_cache_behaviour_fails(self):
        for responses in ([False, False], [False, True, True]):
            report = {"checks": []}
            with self.assertRaises(ValueError):
                self.invoke("initial", responses, report)
            self.assertEqual(report["checks"][-1]["stage"], "reuse")

    def test_error_stops_sequence_and_preserves_first_result(self):
        report = {"checks": []}
        with self.assertRaises(ValueError):
            self.invoke("initial", [False, None], report)
        first, second = report["checks"]
        self.assertEqual(first["status"], "success")
        self.assertEqual(second["offline_error"]["stage"], "wheels")

    def test_other_chat_can_reuse_or_rebuild(self):
        for case in ("E04", "E05"):
            for reused in (False, True):
                report = {"checks": []}
                self.invoke(case, [reused], report)
                self.assertEqual(report["checks"][0]["case"], case)
                self.assertEqual(report["checks"][0]["status"], "success")


if __name__ == "__main__":
    unittest.main()
