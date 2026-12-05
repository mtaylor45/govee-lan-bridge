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

    # -- cached analysis (v1.1.6): set_track reads the cache only;
    # aubio never runs on the frame loop. ---

    def _write_cache(self, path, bpm=132, beats=(0.5, 1.0, 1.5)):
        from audio.beatclock import analysis_cache_key
        key = analysis_cache_key(path)
        data = {"path": path, "bpm": bpm, "beats": list(beats),
                "energy": [], "duration": 10.0}
        with open(os.path.join(self.tmp.name, key + ".json"), "w") as f:
            import json
            json.dump(data, f)
        return data

    def test_cached_analysis_miss_returns_none(self):
        from audio.beatclock import cached_analysis
        self.assertIsNone(
            cached_analysis("/nonexistent/track.mp3", self.tmp.name))

    def test_cached_analysis_hit(self):
        from audio.beatclock import cached_analysis
        path = os.path.join(self.tmp.name, "track.mp3")
        with open(path, "wb") as f:
            f.write(b"fake audio")
        data = self._write_cache(path)
        self.assertEqual(cached_analysis(path, self.tmp.name), data)

    def test_set_track_uses_cached_analysis(self):
        path = os.path.join(self.tmp.name, "track.mp3")
        with open(path, "wb") as f:
            f.write(b"fake audio")
        self._write_cache(path, bpm=132)
        source = self.clock.set_track(_track(local_path=path))
        self.assertEqual(source, "analysis")
        self.assertEqual(self.clock.bpm, 132)
        self.assertTrue(self.clock.is_locked())

    def test_set_track_local_path_without_cache_falls_back_to_bpm(self):
        # No cache entry: no analysis is attempted inline (that would
        # block the frame loop) — the clock falls back to the BPM.
        path = os.path.join(self.tmp.name, "track.mp3")
        with open(path, "wb") as f:
            f.write(b"fake audio")
        source = self.clock.set_track(_track(local_path=path),
                                      bpm_override=128)
        self.assertEqual(source, "bpm")
        self.assertEqual(self.clock.bpm, 128)

    def test_set_track_force_relocks_from_new_cache(self):
        # The engine's background analysis re-sets the same track
        # once the cache lands; without force the same-track early
        # return would swallow it.
        path = os.path.join(self.tmp.name, "track.mp3")
        with open(path, "wb") as f:
            f.write(b"fake audio")
        track = _track(local_path=path)
        self.assertEqual(self.clock.set_track(track, bpm_override=128),
                         "bpm")
        self._write_cache(path, bpm=132)
        self.assertEqual(self.clock.set_track(track), "bpm")
        self.assertEqual(
            self.clock.set_track(track, force=True), "analysis")
        self.assertEqual(self.clock.bpm, 132)


if __name__ == "__main__":
    unittest.main()
