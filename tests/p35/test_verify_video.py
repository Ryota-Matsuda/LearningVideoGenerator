"""P3.5 tests with simulated media tools and P3 responses."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import verify_video as video


class VideoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.script = self.root / "input.json"
        self.scene = dict(id=2, start_sec=0, end_sec=6, narration="テスト。")
        self.silent = self.root / "video.mp4"
        self.silent.write_bytes(b"video")
        self.stream = dict(codec_type="video", codec_name="h264", nb_read_frames="144",
                           start_time="0", duration="6.000000")
        self.audio = dict(codec_type="audio", codec_name="aac", channels=1, sample_rate="48000",
                          start_time="0", duration="6.000000")
        self.save([self.scene])

    def save(self, scenes):
        self.script.write_text(json.dumps(dict(scenes=scenes)), encoding="utf-8")

    def test_one_full_scene(self):
        self.assertEqual(video.read_scene(self.script, self.stream), self.scene)
        for scenes in ([], [self.scene] * 2, [dict(self.scene, start_sec=1)],
                       [dict(self.scene, end_sec=7)]):
            self.save(scenes)
            with self.assertRaises(ValueError):
                video.read_scene(self.script, self.stream)

    def test_input_must_be_silent(self):
        meta = json.dumps(dict(streams=[self.stream, self.audio]))
        with patch.object(video, "execute", return_value=meta), self.assertRaises(ValueError):
            video.media_info(self.silent, False)

    def test_long_speech_is_rejected_before_mux(self):
        args = unittest.mock.Mock(files=self.root, output=self.root, script=self.script, wheels=None)
        speech = self.root / "verify_speech.py"
        speech.touch()
        folder = self.root / "speech"
        folder.mkdir()
        wav = folder / "scene_2.wav"
        wav.write_bytes(b"pcm")
        row = dict(scene_id=2, sha256=video.sha256(wav), non_silent=True, duration_sec=6.18)
        data = dict(status="success", scenes=[row], input_sha256=video.sha256(self.script))
        result = subprocess.CompletedProcess([], 0, json.dumps(data))
        with patch.object(video, "SPEECH_SHA256", video.sha256(speech)), \
                patch.object(subprocess, "run", return_value=result), \
                self.assertRaisesRegex(ValueError, "切り詰めず"):
            video.synthesize(args, self.scene, dict(input_sha256=data["input_sha256"]))

    def test_changed_video_is_rejected(self):
        with patch.object(video, "media_info", return_value=[self.stream, self.audio]), \
                patch.object(video, "video_hash", side_effect=["first", "second"]), \
                self.assertRaisesRegex(ValueError, "映像"):
            video.verify(self.silent, self.silent, self.stream, {})

    def test_silent_short_or_shifted_aac_is_rejected(self):
        for pcm, offset in [(bytes(576000), "0"), (b"short", "0"), (b"test" * 144000, "1")]:
            with self.subTest(offset=offset, length=len(pcm)), \
                    patch.object(video, "media_info", return_value=[
                        self.stream, dict(self.audio, start_time=offset)]), \
                    patch.object(video, "video_hash", return_value="same"), \
                    patch.object(video, "ffmpeg", side_effect=[b"", pcm]), \
                    self.assertRaises(ValueError):
                video.verify(self.silent, self.silent, self.stream, {})

    def test_verification_failure_does_not_publish_video(self):
        out = self.root / "result"
        argv = ["verify_video.py", "--video", str(self.silent), "--script", str(self.script),
                "--output", str(out)]
        with patch.object(sys, "argv", argv), patch.object(sys, "stdout", io.StringIO()) as log, \
                patch.object(video, "media_info", return_value=[self.stream]), \
                patch.object(video, "synthesize", return_value=self.root / "scene.wav"), \
                patch.object(video, "ffmpeg", side_effect=lambda *args: args[-1].touch()), \
                patch.object(video, "verify", side_effect=ValueError("bad audio")):
            self.assertEqual(video.main(), 1)
        data = json.loads(log.getvalue())
        self.assertEqual(data["stage"], "verify")
        self.assertIn("bad audio", data["message"])
        self.assertEqual(data, json.loads((out / "result.json").read_text(encoding="utf-8")))
        self.assertFalse((out / "p35.mp4").exists())

    def test_success_copies_video_and_pads_only_audio(self):
        args = unittest.mock.Mock(script=self.script, video=self.silent, output=self.root)
        report = {}
        with patch.object(video, "media_info", side_effect=[[self.stream], [self.stream, self.audio]]), \
                patch.object(video, "synthesize", return_value=self.root / "scene.wav"), \
                patch.object(video, "video_hash", return_value="same"), \
                patch.object(video, "ffmpeg", side_effect=[b"", b"", b"\x01\x00" * 288768]) as ff:
            (self.root / "pending.mp4").touch()
            video.run(args, report)
        cmd = ff.call_args_list[0].args
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "copy")
        self.assertIn("apad=whole_dur=6.000000", cmd)
        self.assertNotIn("-shortest", cmd)
        self.assertTrue(Path(report["output"]).exists())
        self.assertTrue(report["video_copy_verified"])
        self.assertTrue(report["non_silent"])


if __name__ == "__main__":
    unittest.main()
