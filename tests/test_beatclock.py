"""Tests for audio/beatclock.py — the beat clock's lock behaviour.

A track locks the clock only when the clock has a BPM source: aubio
analysis of a local file, a BPM override, or metadata BPM. MA tracks
carry none of those (no ``local_path``, no BPM in metadata), so a
plain MA track must NOT lock — that is the v1.1.5 bug: strobe and
beat effects were dead for every MA track until a BPM reached the
clock as ``bpm_override``.
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from audio.beatclock import BeatClock  # noqa: E402


def _track(**over):
    track = {"track_id": "spotify://track/abc",
             "progress_ms": 5000, "is_playing": True}
    track.update(over)
    return track


class BeatClockLockTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = BeatClock(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_plain_ma_track_does_not_lock(self):
        source = self.clock.set_track(_track())
        self.assertIsNone(source)
        self.assertIsNone(self.clock.bpm)
        self.assertFalse(self.clock.is_locked())

    def test_bpm_override_locks(self):
        source = self.clock.set_track(_track(), bpm_override=128)
        self.assertEqual(source, "bpm")
        self.assertEqual(self.clock.bpm, 128)
        self.assertTrue(self.clock.is_locked())

    def test_bpm_override_from_track_metadata(self):
        source = self.clock.set_track(
            _track(metadata={"bpm": 100}))
        self.assertEqual(source, "bpm")
        self.assertEqual(self.clock.bpm, 100)
        self.assertTrue(self.clock.is_locked())

    def test_missing_local_file_does_not_lock(self):
        # local_path with no readable/analysable file is not a source.
        source = self.clock.set_track(
            _track(local_path="/nonexistent/track.mp3"))
        self.assertIsNone(source)
        self.assertFalse(self.clock.is_locked())

    def test_paused_track_does_not_lock_even_with_bpm(self):
        self.clock.set_track(_track(is_playing=False), bpm_override=128)
        self.assertEqual(self.clock.bpm, 128)
        self.assertFalse(self.clock.is_locked())


if __name__ == "__main__":
    unittest.main()
