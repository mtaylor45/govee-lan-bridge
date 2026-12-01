"""Tests for music-sync transitions and the widened pattern set.

Run from the project root:  python3 -m unittest discover -s tests -v

Integration tests (not a worker file): MusicSyncEngine accepts the
Sprint 2 patterns (meteor, twinkle, ...) as first-class patterns —
the same PATTERNS tuple the presets and /api/music-sync/start
validate against — and blends an engine-level Crossfade over its
frames instead of hard-cutting, consuming the transition and
keeping on running once it completes. The precise blend maths is
covered by TestCrossfade in test_sequence_engine.py.
"""

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import music_sync  # noqa: E402
from patterns import NEW_PATTERNS  # noqa: E402
from transitions import Crossfade  # noqa: E402


class _StubClock:
    """BeatClock stand-in: never locked, so patterns render from
    their unlocked fallback (no Music Assistant needed)."""

    def __init__(self, bpm=120.0):
        self.bpm = bpm

    def is_locked(self):
        return False

    def phase_at(self, when=None):
        return None, None

    def status(self):
        return {"locked": False, "bpm": self.bpm, "source": "default"}


class _SendRecorder:
    def __init__(self):
        self.sends = []
        self.lock = threading.Lock()

    def __call__(self, device_id, r, g, b):
        with self.lock:
            self.sends.append((device_id, r, g, b))

    def __len__(self):
        with self.lock:
            return len(self.sends)


def _wait_until(predicate, timeout=3.0, interval=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class TestMusicSyncPatterns(unittest.TestCase):
    def setUp(self):
        self.sends = _SendRecorder()
        self.engine = music_sync.MusicSyncEngine(self.sends, _StubClock())

    def tearDown(self):
        self.engine.stop()

    def test_new_patterns_are_first_class(self):
        for pattern in NEW_PATTERNS:
            self.assertIn(pattern, music_sync.PATTERNS, pattern)
            self.engine.start(pattern, {}, ["dev-1"],
                              [(255, 0, 0)])
            self.assertTrue(_wait_until(lambda: len(self.sends) > 0))
            self.assertTrue(self.engine.status()["running"])
            self.engine.stop()
            self.sends.sends.clear()

    def test_unknown_pattern_still_rejected(self):
        with self.assertRaises(ValueError):
            self.engine.start("not-a-pattern", {}, ["dev-1"],
                              [(255, 0, 0)])


class TestMusicSyncTransition(unittest.TestCase):
    def setUp(self):
        self.sends = _SendRecorder()
        self.engine = music_sync.MusicSyncEngine(self.sends, _StubClock())

    def tearDown(self):
        self.engine.stop()

    def test_crossfade_is_consumed_and_engine_keeps_running(self):
        fade = Crossfade({"dev-1": (0, 0, 255)}, beats=1, bpm=120)
        self.engine.start("pulse", {}, ["dev-1"], [(255, 0, 0)],
                          transition=fade)
        self.assertTrue(_wait_until(lambda: len(self.sends) > 0))
        # The blend runs out after its duration (0.5 s at 120 bpm)
        # and the engine clears it and keeps running.
        self.assertTrue(_wait_until(
            lambda: self.engine._transition is None, timeout=3.0))
        self.assertTrue(self.engine.status()["running"])
        sends_before = len(self.sends)
        self.assertTrue(_wait_until(
            lambda: len(self.sends) > sends_before, timeout=2.0))

    def test_crossfade_blends_first_frame_toward_from_frame(self):
        # From-frame is pure blue; the pulse frame is red, so the
        # first blended send must carry a strong blue component
        # (progress ~0) rather than the unblended red.
        fade = Crossfade({"dev-1": (0, 0, 255)}, beats=4, bpm=120)
        self.engine.start("pulse", {}, ["dev-1"], [(255, 0, 0)],
                          transition=fade)
        self.assertTrue(_wait_until(lambda: len(self.sends) > 0))
        _dev, r, g, b = self.sends.sends[0]
        self.assertGreater(b, 100)
        self.assertLess(r, 200)

    def test_stop_clears_transition(self):
        fade = Crossfade({"dev-1": (0, 0, 255)}, beats=4, bpm=120)
        self.engine.start("pulse", {}, ["dev-1"], [(255, 0, 0)],
                          transition=fade)
        self.engine.stop()
        self.assertIsNone(self.engine._transition)
        self.assertFalse(self.engine.status()["running"])


if __name__ == "__main__":
    unittest.main()
