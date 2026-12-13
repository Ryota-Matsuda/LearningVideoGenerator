"""Offline P2 tests. No pip install, FFmpeg binary, model or real MP4 required."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import verify_environment as env


CLI = Path(env.__file__)
CONFIG = CLI.with_name("dependencies.json")


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "保存 先"
        self.video = self.root / "入力 動画.mp4"
        self.video.write_bytes(b"dummy")
        self.config = json.loads(CONFIG.read_text(encoding="utf-8"))

    def invoke(self, *args):
        result = subprocess.run([sys.executable, "-B", CLI, "--cache", self.cache, *args],
                                cwd=self.root, env={**os.environ, "PATH": ""},
                                encoding="utf-8", capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "error")
        self.assertFalse(self.cache.exists())
        return report

    def test_check_does_not_install(self):
        report = self.invoke("--check", "--model", "--video", self.video)
        self.assertEqual(report["script_sha256"], env.sha256(CLI))
        self.assertEqual(report["config_sha256"], env.sha256(CONFIG))
        self.assertEqual(report["video_sha256"], env.sha256(self.video))
        for name in ("library", "tools", "ffmpeg", "ffprobe", "model"):
            row = report["checks"][name]
            self.assertEqual(row["stage"], name)
            self.assertEqual(row["error_code"], name.upper() + "_ERROR")
            self.assertTrue(row["message"] and row["suggested_action"])

    def test_required_mode(self):
        for modes in ([], ["--check", "--setup"]):
            report = self.invoke("--video", self.video, *modes)
            self.assertEqual(report["checks"]["arguments"]["status"], "error")

    def test_invalid_inputs_prevent_setup(self):
        bad = self.root / "bad.json"
        bad.write_text("{}", encoding="utf-8")
        empty = self.root / "empty"
        empty.touch()
        for video, config in [(self.video, bad), (empty, CONFIG), (bad.with_suffix(".mp4"), CONFIG)]:
            report = self.invoke("--setup", "--video", video, "--config", config)
            self.assertEqual(report["checks"]["input"]["status"], "error")
            self.assertNotIn("library", report["checks"])

    def test_reject_invalid_pins(self):
        for key, value in [("version", "2.3.2\nunreviewed"), ("sha256", []), ("sha256", ["bad"])]:
            with patch.dict(self.config["packages"]["tinytag"], {key: value}):
                with self.assertRaises(ValueError):
                    env.requirements(self.config, "library")
        self.config["index"] = "https://example.org"
        with self.assertRaises(ValueError):
            env.requirements(self.config, "tools")

    def test_setup_reuses_only_matching_pins(self):
        def install(cmd, timeout):
            self.assertIn("--require-hashes", cmd)
            self.assertIn("--no-deps", cmd)
            self.assertIn("--only-binary=:all:", cmd)
            self.assertIn("--no-cache-dir", cmd)
            self.assertIn("--hash=sha256:", cmd[-1].read_text(encoding="ascii"))
            cmd[cmd.index("--target") + 1].mkdir()

        pins = env.requirements(self.config, "library")
        with patch.object(env, "execute", side_effect=install) as pip:
            target, source = env.prepare(self.cache, "library", pins, True)
            self.assertEqual(source, "installed")
            for setup in (True, False):
                self.assertEqual(env.prepare(self.cache, "library", pins, setup), (target, "reused"))
            self.config["packages"]["tinytag"]["version"] = "2.3.3"
            changed = env.requirements(self.config, "library")
            with self.assertRaises(FileNotFoundError):
                env.prepare(self.cache, "library", changed, False)
            pip.assert_called_once()

    def test_failed_install_is_not_reused(self):
        with patch.object(env, "execute", side_effect=ValueError("network unavailable")):
            with self.assertRaises(ValueError):
                env.prepare(self.cache, "tools", "pins", True)
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_native_binary_over_launcher(self):
        name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        launcher = self.root / "bin" / name
        native = self.root / "ffmpeg" / "binaries" / "bin" / name
        for file in (launcher, native):
            file.parent.mkdir(parents=True)
            file.touch()
        self.assertEqual(env.bundled_tool(self.root, "ffmpeg"), native)

    def test_decode_needs_final_progress(self):
        for output in ("frame=2\n", "frame=0\nprogress=end", "progress=end"):
            with patch.object(env, "execute", side_effect=["ffmpeg version 6", output]):
                with self.assertRaises(ValueError):
                    env.inspect_media("ffmpeg", "tool", self.video)
        with patch.object(env, "execute", side_effect=["ffmpeg version 6", "frame=1\nframe=288\nprogress=end"]):
            self.assertEqual(env.inspect_media("ffmpeg", "tool", self.video)["decoded_frames"], 288)

    def test_probe_fixture_properties(self):
        for seconds, streams in [(12, ["video"]), (10, ["video"]), (12, ["audio", "video"]), (12, [])]:
            data = dict(format=dict(duration=seconds), streams=[dict(codec_type=t) for t in streams])
            with patch.object(env, "execute", side_effect=["ffprobe version 6", json.dumps(data)]):
                if seconds == 12 and streams == ["video"]:
                    self.assertEqual(env.inspect_media("ffprobe", "tool", self.video)["audio_streams"], 0)
                else:
                    with self.assertRaises(ValueError):
                        env.inspect_media("ffprobe", "tool", self.video)

    def test_model_integrity_and_warning(self):
        voice = self.root / "pyopenjtalk" / "htsvoice" / "mei_normal.htsvoice"
        voice.parent.mkdir(parents=True)
        voice.write_bytes(b"fixture")
        self.config["model"]["sha256"] = env.sha256(voice)
        with patch.object(env, "execute", return_value="optional feature unavailable\n48000\n") as load:
            report = env.load_package(self.root, "model", self.config)
            self.assertEqual(report["sample_rate_hz"], 48000)
            self.assertEqual(report["notices"], ["optional feature unavailable"])
            voice.write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                env.load_package(self.root, "model", self.config)
            load.assert_called_once()

    def test_path_tools_and_optional_model(self):
        with patch.object(sys, "argv", [str(CLI), "--check", "--video", str(self.video)]), \
                patch.object(env.shutil, "which", side_effect=lambda name: name), \
                patch.object(env, "prepare", return_value=(self.cache, "reused")) as prepare, \
                patch.object(env, "load_package", return_value={}), \
                patch.object(env, "inspect_media", side_effect=[
                    {"decoded_frames": 288}, {"video": {"nb_frames": "289"}}]):
            checks = env.run()["checks"]
            prepare.assert_called_once()
            self.assertNotIn("tools", checks)
            self.assertNotIn("model", checks)
            self.assertEqual(checks["ffmpeg"]["source"], "PATH")
            self.assertEqual(checks["ffprobe"]["status"], "error")

    def test_error_masks_url(self):
        result = subprocess.CompletedProcess([], 1, "", "failed https://user:token@example.org/")
        with patch.object(subprocess, "run", return_value=result):
            with self.assertRaises(ValueError) as error:
                env.execute(["pip"])
        self.assertNotIn("token", str(error.exception))


if __name__ == "__main__":
    unittest.main()
