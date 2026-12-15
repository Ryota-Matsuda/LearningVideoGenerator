"""Regression checks for the six-second P4 measurement, without media tools."""

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import verify_quality as quality


def frames(ticks=512):
    return dict(container=dict(start_time="0.000000", duration="6.000000"),
                pix_fmt="yuv420p", time_base=f"1/{24*ticks}",
                pts=[index * ticks for index in range(144)],
                frame_sha256=[f"{index:064x}" for index in range(144)])


class QualityTests(unittest.TestCase):
    def test_equivalent_time_bases(self):
        quality.compare_frames(frames(), frames(1000))

    def test_one_tick_shift_with_unchanged_frame_rate(self):
        changed = frames()
        changed["pts"][71] += 1
        with self.assertRaisesRegex(ValueError, "71の表示時刻"):
            quality.compare_frames(frames(), changed)

    def test_last_frame_changed(self):
        changed = frames()
        changed["frame_sha256"][-1] = "f" * 64
        with self.assertRaisesRegex(ValueError, "143の画素"):
            quality.compare_frames(frames(), changed)

    def test_container_drift_and_pixel_format(self):
        for key, value in [("start_time", "0.001"), ("duration", "6.001")]:
            changed = frames()
            changed["container"][key] = value
            with self.assertRaisesRegex(ValueError, "MP4"):
                quality.compare_frames(frames(), changed)
        with self.assertRaisesRegex(ValueError, "画素形式"):
            quality.compare_frames(frames(), dict(frames(), pix_fmt="yuv444p"))

    def test_framehash_and_pts_must_both_be_complete(self):
        expected = frames()
        for n, m in [(144, 144), (143, 144), (144, 143), (143, 143)]:
            probe = dict(format=expected["container"], streams=[dict(time_base="1/12288",
                         pix_fmt="yuv420p")], frames=[dict(pts=t) for t in expected["pts"][:n]])
            raw = "#hash: SHA256\n" + "".join(f"0, 0, 0, 1, 777600, {digest}\n"
                                             for digest in expected["frame_sha256"][:m])
            path = Path("video.mp4")
            with self.subTest(pts=n, hashes=m), \
                    patch.object(quality.p35, "execute", return_value=json.dumps(probe)), \
                    patch.object(quality.p35, "ffmpeg", return_value=raw.encode()):
                if n == m == 144:
                    self.assertEqual(quality.inspect_frames(path), expected)
                else:
                    with self.assertRaisesRegex(ValueError, "144"):
                        quality.inspect_frames(path)

    def test_wrong_pair_fails_before_decode_and_preserves_report(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            result = root / "result.json"
            mp4 = root / "p35.mp4"
            mp4.write_bytes(b"another run")
            silent = Path(__file__).resolve().parents[1] / "fixtures" / "p35_silent.mp4"
            result.write_text(json.dumps(dict(
                phase="P3.5", status="success", stage="complete", scene_id=2, os="Linux",
                timestamp="test", video_copy_verified=True, non_silent=True,
                silent_sha256=quality.SILENT, input_sha256=quality.SCRIPT, output_sha256="0"*64)),
                encoding="utf-8")
            out = root / "out"
            argv = ["verify_quality.py", "--video", str(silent), "--mp4", str(mp4),
                    "--result", str(result), "--output", str(out)]
            with patch.object(sys, "argv", argv), patch.object(sys, "stdout", io.StringIO()), \
                    patch.object(quality.p35, "execute") as execute:
                self.assertEqual(quality.main(), 1)
                log = out / "quality.json"
                data = json.loads(log.read_text(encoding="utf-8"))
                self.assertEqual(data["stage"], "match")
                self.assertIn("SHA-256", data["message"])
                self.assertEqual(quality.main(), 1)
                self.assertEqual(json.loads(log.read_text(encoding="utf-8")), data)
                execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
