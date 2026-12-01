"""Tests for the Sprint 5 adaptive frame rate in music_sync.py.

Run from the project root:  python3 -m unittest discover -s tests -v

No lights, network, or Music Assistant needed: the engine runs
against a stub beat clock (never locked, so the ambient fallback
renders) and stub send functions — instant for the fast-link case,
sleeping for the slow-link case.

Design under test (music_sync.py): the frame cap starts at the
historical 15 fps floor and steps up by 2.5 fps after 20 consecutive
frames that finish well inside budget (under 60% of it), toward a
30 fps ceiling; any overrun steps it back down by 5 fps at once.
It never goes below the floor or above the ceiling, and a single
light on a slow link behaves exactly as it did at a fixed 15 fps.
"""

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import music_sync  # noqa: E402
from music_sync import MusicSyncEngine  # noqa: E402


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


class _SlowSend:
    """One slow light: every send costs ``delay`` seconds, like a
    device on a slow link that answers late (or never)."""

    def __init__(self, delay=0.07):
        self.delay = delay
        self.calls = 0
        self.lock = threading.Lock()

    def __call__(self, device_id, r, g, b):
        with self.lock:
            self.calls += 1
        time.sleep(self.delay)


def _wait_until(predicate, timeout=5.0, interval=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class TestAdaptiveCap(unittest.TestCase):
    """_adapt_cap in isolation: deterministic, no wall clock."""

    def setUp(self):
        self.engine = MusicSyncEngine(_SendRecorder(), _StubClock())

    def tearDown(self):
        self.engine.stop()

    def test_starts_at_floor(self):
        self.assertEqual(self.engine.effective_fps, 15.0)
        self.assertEqual(self.engine.fps, 0.0)

    def test_steps_up_after_good_frames(self):
        # 20 frames well inside a 15 fps budget (dt 0.01 < 60% of
        # 1/15) -> one step up to 17.5.
        for _ in range(20):
            self.engine._adapt_cap(0.01, 1.0 / 15.0)
        self.assertEqual(self.engine.effective_fps, 17.5)

    def test_needs_consecutive_good_frames(self):
        for _ in range(19):
            self.engine._adapt_cap(0.01, 1.0 / 15.0)
        # One mid-range frame (inside budget but not "well inside")
        # resets the run — no step up.
        self.engine._adapt_cap(0.05, 1.0 / 15.0)
        self.assertEqual(self.engine.effective_fps, 15.0)

    def test_overrun_steps_down_immediately(self):
        self.engine._fps_cap = 20.0
        self.engine._adapt_cap(0.10, 1.0 / 20.0)
        self.assertEqual(self.engine.effective_fps, 15.0)

    def test_overrun_never_goes_below_floor(self):
        self.engine._adapt_cap(0.50, 1.0 / 15.0)
        self.assertEqual(self.engine.effective_fps, 15.0)

    def test_overrun_resets_good_run(self):
        for _ in range(19):
            self.engine._adapt_cap(0.01, 1.0 / 15.0)
        self.engine._adapt_cap(0.10, 1.0 / 15.0)
        self.assertEqual(self.engine.effective_fps, 15.0)
        # The 19 good frames before the overrun do not count.
        self.engine._adapt_cap(0.01, 1.0 / 15.0)
        self.assertEqual(self.engine.effective_fps, 15.0)

    def test_ceiling_is_a_hard_cap(self):
        self.engine._fps_cap = 30.0
        for _ in range(40):
            self.engine._adapt_cap(0.001, 1.0 / 30.0)
        self.assertEqual(self.engine.effective_fps, 30.0)

    def test_full_ramp_reaches_ceiling(self):
        # 120 good frames: 6 steps of 2.5 from 15 to 30.
        for _ in range(120):
            self.engine._adapt_cap(0.001, 1.0 / self.engine._fps_cap)
        self.assertEqual(self.engine.effective_fps, 30.0)


class TestAdaptiveFpsLive(unittest.TestCase):
    """The running loop: fast link steps up, slow link stays put."""

    def test_fast_link_steps_up_and_reports_fps(self):
        sends = _SendRecorder()
        engine = MusicSyncEngine(sends, _StubClock())
        try:
            engine.start("pulse", {}, ["dev-1"], [(255, 0, 0)])
            stepped_up = _wait_until(
                lambda: engine.effective_fps > 15.0, timeout=5.0)
            self.assertTrue(stepped_up,
                            "cap never stepped up on a fast link")
            self.assertGreater(len(sends), 0)
            st = engine.status()
            self.assertGreater(st["fps"], 10.0)
            self.assertEqual(st["fps_cap"], engine.effective_fps)
            self.assertIn("latency_ms", st)
            self.assertIn("frame_send_ms", st)
            self.assertGreaterEqual(st["fps_cap"], 15.0)
            self.assertLessEqual(st["fps_cap"], 30.0)
        finally:
            engine.stop()

    def test_slow_link_stays_at_floor(self):
        # Three slow lights: a full frame costs ~0.21 s, far over
        # the 15 fps budget — the cap must never leave the floor,
        # i.e. a slow link behaves exactly as it did at fixed 15 fps.
        slow = _SlowSend(delay=0.07)
        engine = MusicSyncEngine(slow, _StubClock())
        try:
            engine.start("pulse", {},
                         ["dev-1", "dev-2", "dev-3"], [(255, 0, 0)])
            time.sleep(2.0)
            self.assertEqual(engine.effective_fps, 15.0)
            st = engine.status()
            self.assertLess(st["fps"], 14.0)
            self.assertGreater(st["frame_send_ms"], 100)
        finally:
            engine.stop()

    def test_stop_reports_zero_fps_and_restart_resets_cap(self):
        sends = _SendRecorder()
        engine = MusicSyncEngine(sends, _StubClock())
        try:
            engine.start("pulse", {}, ["dev-1"], [(255, 0, 0)])
            self.assertTrue(_wait_until(
                lambda: engine.effective_fps > 15.0, timeout=5.0))
            engine.stop()
            st = engine.status()
            self.assertEqual(st["fps"], 0.0)
            self.assertEqual(engine.fps, 0.0)
            # A restart resets the cap to the floor.
            engine.start("pulse", {}, ["dev-1"], [(255, 0, 0)])
            self.assertEqual(engine.effective_fps, 15.0)
            self.assertEqual(engine.status()["fps_cap"], 15.0)
        finally:
            engine.stop()

    def test_status_keys_present_when_stopped(self):
        engine = MusicSyncEngine(_SendRecorder(), _StubClock())
        st = engine.status()
        self.assertEqual(st["fps"], 0.0)
        self.assertEqual(st["fps_cap"], 15.0)
        self.assertIsInstance(st["latency_ms"], int)
        self.assertIsInstance(st["frame_send_ms"], int)


if __name__ == "__main__":
    unittest.main()
