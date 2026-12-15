"""Regression tests for P5 scene boundaries and audio placement."""

import random
import struct
import tempfile
import unittest
import wave
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

import verify_sync as sync


def pcm(frames, seed):
    rng = random.Random(seed)
    return struct.pack(f"<{frames}h", *(rng.randint(-800, 800) for _ in range(frames)))


class SyncTests(unittest.TestCase):
    def test_fractional_boundaries_share_a_sample_grid(self):
        slots = sync.scene_slots([dict(id=8, start_sec=0.25, end_sec=1.00002),
                                  dict(id=3, start_sec=1.00002, end_sec=1.75)], Fraction(2))
        self.assertEqual([(r["start_sample"], r["end_sample"]) for r in slots],
                         [(12_000, 48_001), (48_001, 84_000)])

    def test_overlapping_out_of_order_out_of_range_and_subsample_scenes_fail(self):
        first = dict(id=1, start_sec=0.5, end_sec=1)
        for start, end in [(0.9, 1.5), (0, 0.25), (1, 2.01), (1, 1.000001)]:
            with self.subTest(start=start, end=end), self.assertRaisesRegex(ValueError, "場面2"):
                sync.scene_slots([first, dict(id=2, start_sec=start, end_sec=end)], Fraction(2))

    def make_wav(self, frames=4_800):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "voice.wav"
        original = pcm(frames, 1)
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, sync.RATE, 0, "NONE", "not compressed"))
            wav.writeframes(original)
        return path, dict(frames=frames, sha256=sync.p35.sha256(path), non_silent=True), original

    def test_short_speech_is_preserved_and_padding_is_counted(self):
        path, record, original = self.make_wav()
        slot = dict(scene_id=1, start_sample=0, end_sample=5_000)
        with patch.object(sync.p35, "ffmpeg") as ffmpeg:
            self.assertEqual(sync.align_scene(path, record, slot), original)
        ffmpeg.assert_not_called()
        self.assertEqual(slot["padding_samples"], 200)
        self.assertEqual(slot["applied_tempo"], 1)

    def test_over_cap_fails_before_filtering(self):
        path, record, _ = self.make_wav()
        slot = dict(scene_id=1, start_sample=0, end_sample=4_000)
        with patch.object(sync.p35, "ffmpeg") as ffmpeg, self.assertRaisesRegex(ValueError, "上限"):
            sync.align_scene(path, record, slot)
        ffmpeg.assert_not_called()
        self.assertEqual(slot["required_tempo"], 1.2)

    def test_filter_output_is_remeasured_and_never_truncated(self):
        path, record, _ = self.make_wav(48_000)
        slot = dict(scene_id=1, start_sample=0, end_sample=45_000)
        oversized = pcm(45_001, 2)
        fitted = pcm(44_999, 3)
        with patch.object(sync.p35, "ffmpeg", side_effect=[oversized, fitted]) as ffmpeg:
            self.assertEqual(sync.align_scene(path, record, slot), fitted)
        self.assertEqual(ffmpeg.call_count, 2)
        self.assertGreater(slot["applied_tempo"], slot["required_tempo"])
        self.assertLessEqual(slot["applied_tempo"], float(sync.MAX_TEMPO))
        self.assertEqual(slot["padding_samples"], 1)
        with patch.object(sync.p35, "ffmpeg", return_value=oversized), \
                self.assertRaisesRegex(ValueError, "調整後も区間を超え"):
            sync.align_scene(path, record, slot)

    def test_decoded_speech_and_gap_are_checked_at_fixed_positions(self):
        clips = [pcm(64, 1), pcm(64, 2)]
        slots = [dict(scene_id=1, start_sample=0, fitted_samples=64),
                 dict(scene_id=2, start_sample=5_000, fitted_samples=64)]
        decoded = bytearray(clips[0] + bytes(2 * (5_000 - 64)) + clips[1])
        measurements = sync.check_audio(decoded, clips, slots, 5_064)
        self.assertEqual([m["decoded_peak"] for m in measurements], [0])
        self.assertEqual([s["decoded_correlation"] for s in slots], [1, 1])
        decoded[5_000:5_002] = struct.pack("<h", sync.AAC_SILENCE_PEAK + 1)
        with self.assertRaisesRegex(ValueError, "無音区間"):
            sync.check_audio(decoded, clips, slots, 5_064)
        swapped = clips[1] + bytes(2 * (5_000 - 64)) + clips[0]
        with self.assertRaisesRegex(ValueError, "場面1"):
            sync.check_audio(swapped, clips, slots, 5_064)


if __name__ == "__main__":
    unittest.main()
