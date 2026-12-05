"""Tests for the music-sync engine's background analysis (v1.1.6).

aubio analysis of a whole file takes seconds, so it must never run
on the frame loop: on a track change with a local file and no cached
analysis, the engine analyses in a daemon thread and re-sets the
beat clock once it lands. Until then the clock runs on the BPM
fallback. These tests run without aubio installed, so the analysis
fails fast — the threading behaviour is what is under test.
"""
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from music_sync import MusicSyncEngine  # noqa: E402


class StubClock:
    """BeatClock stand-in: records every set_track call."""

    def __init__(self, analysis_dir):
        self.analysis_dir = analysis_dir
        self.calls = []
        self._lock = threading.Lock()

    def set_track(self, track, bpm_override=None, force=False):
        with self._lock:
            self.calls.append({"track": dict(track),
                               "bpm_override": bpm_override,
                               "force": force})
        return "bpm"

    def update_progress(self, progress_ms, is_playing):
        pass

    def clear(self):
        pass

    def is_locked(self):
        return False

    def phase_at(self, when=None):
        return 0.0, 0


class EngineBackgroundAnalysisTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = StubClock(self.tmp.name)
        self.sent = []
        self.track = {
            "track_id": "filesystem://track/Artist/Album/Track.flac",
            "name": "Track",
            "progress_ms": 1000,
            "is_playing": True,
            "duration_ms": 200000,
            "local_path": "/nonexistent/library/Track.flac",
        }
        self.engine = MusicSyncEngine(
            lambda dev, r, g, b: self.sent.append((dev, r, g, b)),
            self.clock,
            track_provider=lambda: dict(self.track))

    def tearDown(self):
        self.engine.stop()
        self.tmp.cleanup()

    def _wait_until(self, predicate, timeout=3.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return predicate()

    def test_background_analysis_re_sets_clock(self):
        self.engine.start("pulse", {}, ["dev1"], [(255, 0, 0)])
        self.assertTrue(self._wait_until(
            lambda: len(self.clock.calls) >= 2),
            "expected an initial set_track plus a background re-set; "
            "got %d calls" % len(self.clock.calls))
        first = self.clock.calls[0]
        self.assertEqual(
            first["track"]["local_path"],
            "/nonexistent/library/Track.flac")
        forced = [c for c in self.clock.calls if c["force"]]
        self.assertTrue(forced,
                        "background re-set must force past the "
                        "same-track early return")

    def test_no_background_analysis_without_local_path(self):
        self.track.pop("local_path")
        self.engine.start("pulse", {}, ["dev1"], [(255, 0, 0)])
        self.assertTrue(self._wait_until(
            lambda: len(self.clock.calls) >= 1))
        time.sleep(0.3)
        self.assertEqual(len(self.clock.calls), 1,
                         "no local file means no analysis thread")


if __name__ == "__main__":
    unittest.main()
