"""CLI checks using temporary binary data. No playable MP4 is required."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import verify_file_transfer as transfer


CLI = Path(__file__).resolve().with_name("verify_file_transfer.py")
TEMPLATE = CLI.parents[2] / "templates" / "narration_template.json"


class FileTransferTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.script = self.folder / "原稿 例.json"
        self.script.write_bytes(TEMPLATE.read_bytes())
        self.video = self.folder / "入力.mp4"
        self.video.write_bytes(b"binary test data")
        self.output = self.folder / "出力 1.mp4"

    def invoke(self, *args, success=False):
        result = subprocess.run(
            [sys.executable, CLI, *args], cwd=self.folder, capture_output=True,
            encoding="utf-8", timeout=15,
        )
        self.assertEqual(result.returncode, 0 if success else 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "success" if success else "error")
        if not success:
            self.assertTrue(report["message"])
            self.assertTrue(report["suggested_action"])
        return report

    def run_transfer(self, success=False):
        return self.invoke("--script", self.script, "--video", self.video,
                           "--output", self.output, success=success)

    def test_template_and_multiple_blocks(self):
        data = bytes(range(256)) * 4097
        self.video.write_bytes(data)
        report = self.run_transfer(success=True)
        self.assertEqual(report["phase"], "P1")
        self.assertEqual(report["scene_count"], 2)
        self.assertEqual(report["output"], str(self.output))
        self.assertEqual(self.output.read_bytes(), data)
        self.assertEqual(self.video.read_bytes(), data)
        self.assertIs(report["copy_verified"], True)
        self.assertEqual(report["video_sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(report["script_sha256"], hashlib.sha256(CLI.read_bytes()).hexdigest())
        self.assertTrue(report["python_version"])

    def test_single_scene(self):
        self.script.write_text('{"scenes":[{"narration":"日本語"}]}', encoding="utf-8")
        self.assertEqual(self.run_transfer(success=True)["scene_count"], 1)

    def test_missing_inputs(self):
        for path in (self.video, self.script):
            with self.subTest(path=path):
                data = path.read_bytes()
                path.unlink()
                result = self.run_transfer()
                self.assertEqual(result["error_code"], "INPUT_FILE_NOT_FOUND")
                self.assertEqual(result["stage"], "input")
                self.assertFalse(self.output.exists())
                path.write_bytes(data)

    def test_invalid_input(self):
        for data in (b"{", b"[]", b"{}", b'{"scenes":{}}', bytes([255])):
            with self.subTest(data=data):
                self.script.write_bytes(data)
                self.assertEqual(self.run_transfer()["error_code"], "INVALID_INPUT")
                self.assertFalse(self.output.exists())

    def test_empty_video(self):
        self.video.write_bytes(b"")
        self.assertEqual(self.run_transfer()["error_code"], "INVALID_INPUT")
        self.assertFalse(self.output.exists())

    def test_existing_file_preserved(self):
        self.output.write_bytes(b"existing")
        for path in (self.output, self.video, self.script):
            with self.subTest(path=path):
                self.output = path
                data = path.read_bytes()
                self.assertEqual(self.run_transfer()["error_code"], "OUTPUT_EXISTS")
                self.assertEqual(path.read_bytes(), data)

    def test_missing_output_directory(self):
        self.output = self.folder / "missing" / "output.mp4"
        self.assertEqual(self.run_transfer()["error_code"], "COPY_ERROR")
        self.assertFalse(self.output.exists())

    def test_hash_mismatch_removes_failed_copy(self):
        with self.video.open("rb") as src, patch.object(transfer, "sha256", return_value="bad"):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                transfer.copy_verified(src, self.output)
        self.assertFalse(self.output.exists())

    def test_missing_arguments(self):
        self.assertEqual(self.invoke()["error_code"], "INVALID_ARGUMENTS")


if __name__ == "__main__":
    unittest.main()
