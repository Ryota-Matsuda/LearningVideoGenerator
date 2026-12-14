"""P3 tests use synthetic PCM only. No installed TTS libraries or downloads."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, call, patch

import verify_speech as speech


class SpeechTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.script = self.root / "input.json"
        self.output = self.root / "out"
        self.first = dict(id=4, title="題名", narration=" 千円。 ", start_sec=0, end_sec=1)
        self.second = dict(id=9, title="続き", narration="五円。", start_sec=1, end_sec=4)
        self.save([self.first, self.second])
        self.audio = (b"\x01\x00\xff\xff" * 8000, 8000)
        self.engine = Mock(return_value=self.audio)

    def save(self, scenes):
        self.script.write_text(json.dumps(dict(scenes=scenes)), encoding="utf-8")

    def invoke(self, *options):
        args = ["verify_speech.py", "--script", str(self.script), "--output", str(self.output),
                "--files", str(self.root), *options]

        def prepare(args, report):
            report["environment"] = {}
            print("optional feature unavailable")
            return self.root

        with patch.object(sys, "argv", args), patch.object(sys, "stdout", io.StringIO()) as out, \
                patch.object(speech, "prepare", side_effect=prepare), \
                patch.object(speech, "load_mei", return_value=self.engine):
            code = speech.main()
        report = json.loads(out.getvalue())
        self.assertEqual(code, 0 if report["status"] == "success" else 1)
        if report["stage"] != "output":
            self.assertEqual(report, json.loads((self.output / "result.json").read_text("utf-8")))
        return report

    def test_unmodified_narration_untrimmed_audio_and_separate_probe(self):
        report = self.invoke("--probe")
        self.assertEqual(report["stage"], "complete")
        self.assertEqual(self.engine.call_args_list, [call(" 千円。 "), call("五円。"),
                                                      call("何を買いますか。何円ですか。")])
        self.assertEqual([row["scene_id"] for row in report["scenes"]], [4, 9])
        self.assertIsNone(report["probe"]["scene_id"])
        self.assertEqual(Path(report["probe"]["output"]).name, "probe.wav")
        row = report["scenes"][0]
        self.assertEqual(Path(row["output"]), self.output / "scene_4.wav")
        self.assertEqual((row["duration_sec"], row["sample_rate_hz"], row["channels"]), (2, 8000, 1))
        self.assertTrue(row["non_silent"])
        self.assertIn("optional feature unavailable", report["warnings"])
        self.assertIn("場面4", "".join(report["warnings"]))
        with wave.open(row["output"]) as wav:
            self.assertEqual(wav.readframes(wav.getnframes()), self.audio[0])

    def test_no_probe_by_default_or_overwrite_on_repeat(self):
        self.assertNotIn("probe", self.invoke())
        self.assertFalse((self.output / "probe.wav").exists())
        old = (self.output / "result.json").read_bytes()
        self.assertEqual(self.invoke()["stage"], "output")
        self.assertEqual((self.output / "result.json").read_bytes(), old)
        self.assertEqual(self.engine.call_count, 2)

    def test_invalid_input_before_synthesis(self):
        for change in (dict(id=4), dict(id="../bad"), dict(id=True), dict(narration=" "),
                       dict(narration="a\0b"), dict(start_sec=-1), dict(end_sec=float("inf")),
                       dict(end_sec=1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.save([self.first, {**self.second, **change}])
                speech.read_scenes(self.script)
        self.save([])
        self.assertEqual(self.invoke()["stage"], "input")
        self.engine.assert_not_called()

    def test_engine_failure_keeps_first_scene_and_stops(self):
        self.engine.side_effect = [self.audio, RuntimeError("engine failed")]
        report = self.invoke("--probe")
        self.assertEqual(report["stage"], "audio_generation")
        self.assertEqual(report["scene_id"], 9)
        self.assertIn("engine failed", report["message"])
        self.assertEqual([r["status"] for r in report["scenes"]], ["success", "error"])
        self.assertNotIn("probe", report)

    def test_silence_is_a_check_failure(self):
        self.engine.return_value = (bytes(32), 8000)
        report = self.invoke()
        self.assertEqual(report["stage"], "wav_check")
        self.assertIn("無音", report["message"])
        self.assertEqual(report["scene_id"], 4)

    def test_write_failure(self):
        with patch.object(speech, "write_wav", side_effect=OSError("disk full")):
            report = self.invoke()
        self.assertEqual(report["stage"], "wav_write")
        self.assertIn("disk full", report["message"])

    def test_empty_truncated_wrong_rate_and_stereo(self):
        for name, channels, frames, rate in (("empty", 1, 0, 8000), ("short", 1, 8, 8000),
                                             ("rate", 1, 8, 4000), ("stereo", 2, 8, 8000)):
            path = self.root / name
            with wave.open(str(path), "wb") as wav:
                wav.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
                wav.writeframes(b"\x01\x00" * frames * channels)
            if name == "short":
                path.write_bytes(path.read_bytes()[:-2])
            with self.subTest(name=name), self.assertRaises(ValueError):
                speech.inspect_wav(path, 8000, frames * channels * 2)

    def test_wheels_missing_or_ambiguous(self):
        with self.assertRaises(ValueError):
            speech.find_wheels(self.root)
        for name in speech.PACKAGES:
            (self.root / f"{name}-1.whl").touch()
        self.assertEqual(len(speech.find_wheels(self.root)), 3)
        (self.root / "sudachipy-2.whl").touch()
        with self.assertRaises(ValueError):
            speech.find_wheels(self.root)

    def test_p2_installer_identity_and_failure(self):
        args = Mock(files=self.root, wheels=[Path("a"), Path("b"), Path("c")])
        (self.root / "verify_offline.py").write_bytes(b"changed")
        with patch.object(subprocess, "run") as child, self.assertRaisesRegex(ValueError, "SHA-256"):
            speech.prepare(args, {})
        child.assert_not_called()
        failure = dict(status="error", stage="wheels", message="wrong digest")
        response = subprocess.CompletedProcess([], 1, json.dumps(failure))
        report = {}
        with patch.object(speech, "sha256", return_value=speech.INSTALLER_SHA256), \
                patch.object(subprocess, "run", return_value=response) as child, \
                self.assertRaisesRegex(ValueError, "wrong digest"):
            speech.prepare(args, report)
        self.assertIn(Path(".p3-work/cache").resolve(), child.call_args.args[0])
        self.assertEqual(report["environment"], failure)

    def test_network_guard(self):
        for event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
            with self.assertRaises(PermissionError):
                speech.offline(event, ())


if __name__ == "__main__":
    unittest.main()
