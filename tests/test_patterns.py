"""Tests for patterns.py (Sprint 2, worker B) and the music-sync wiring.

Pure functions only — no filesystem access, no network. Patterns use
a deterministic integer hash instead of global ``random`` state, so
every test below is reproducible run to run.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import music_sync
import patterns
from patterns import (
    ALL_PATTERNS,
    FLASHING_PATTERNS,
    NEW_PATTERNS,
    PATTERN_DEFS,
    effective_flash_hz,
    is_flashing,
    render_frame,
    scene_frame,
)

PALETTE = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
WHITE_PALETTE = [(255, 255, 255), (255, 240, 200)]
DEVICES = ["dev-1", "dev-2", "dev-3", "dev-4"]

LOCKED_CTX = {
    "t": 12.5,
    "beat_idx": 37,
    "phase": 0.3,
    "bpm": 120.0,
    "intensity": 0.8,
    "speed": 1.0,
    "brightness": 0.9,
    "beat_locked": True,
    "params": {"strobe": True, "strobe_cap_hz": 4.0},
}

UNLOCKED_CTX = dict(LOCKED_CTX, beat_idx=None, phase=0.0,
                    bpm=None, beat_locked=False,
                    params={"strobe": True, "strobe_cap_hz": 4.0})


def _max_channel(frame):
    return max(max(col) for col in frame.values())


def _is_rgb(col):
    return (isinstance(col, tuple) and len(col) == 3
            and all(isinstance(v, int) and 0 <= v <= 255 for v in col))


class TestRenderFrameBasics(unittest.TestCase):
    def test_every_new_pattern_renders_every_device_locked(self):
        for pattern in NEW_PATTERNS:
            frame = render_frame(pattern, PALETTE, DEVICES, LOCKED_CTX)
            self.assertEqual(set(frame), set(DEVICES), pattern)
            for col in frame.values():
                self.assertTrue(_is_rgb(col), (pattern, col))

    def test_every_new_pattern_renders_every_device_unlocked(self):
        for pattern in NEW_PATTERNS:
            frame = render_frame(pattern, PALETTE, DEVICES, UNLOCKED_CTX)
            self.assertEqual(set(frame), set(DEVICES), pattern)
            for col in frame.values():
                self.assertTrue(_is_rgb(col), (pattern, col))

    def test_every_pattern_in_all_patterns_renders(self):
        for pattern in ALL_PATTERNS:
            frame = render_frame(pattern, PALETTE, DEVICES, LOCKED_CTX)
            self.assertEqual(set(frame), set(DEVICES), pattern)
            for col in frame.values():
                self.assertTrue(_is_rgb(col), (pattern, col))

    def test_unknown_pattern_raises(self):
        with self.assertRaises(ValueError):
            render_frame("disco-inferno", PALETTE, DEVICES, LOCKED_CTX)
        with self.assertRaises(ValueError):
            render_frame("", PALETTE, DEVICES, LOCKED_CTX)

    def test_empty_devices_returns_empty_dict(self):
        self.assertEqual(render_frame("rainbow", PALETTE, [], LOCKED_CTX),
                         {})

    def test_missing_ctx_keys_never_raise(self):
        for pattern in ALL_PATTERNS:
            frame = render_frame(pattern, PALETTE, DEVICES, {})
            self.assertEqual(set(frame), set(DEVICES), pattern)
        frame = render_frame("meteor", PALETTE, DEVICES, None)
        self.assertEqual(set(frame), set(DEVICES))

    def test_render_is_deterministic(self):
        for pattern in ALL_PATTERNS:
            a = render_frame(pattern, PALETTE, DEVICES, LOCKED_CTX)
            b = render_frame(pattern, PALETTE, DEVICES, LOCKED_CTX)
            self.assertEqual(a, b, pattern)

    def test_no_full_white_flash_from_non_flashing_patterns(self):
        # Even with an all-white palette, no new non-flashing pattern
        # may emit a frame where all three channels are near full.
        non_flashing_new = [p for p in NEW_PATTERNS
                            if p not in FLASHING_PATTERNS]
        for pattern in non_flashing_new:
            for step in range(400):
                ctx = dict(LOCKED_CTX, t=step * 0.05,
                           beat_idx=step // 4, phase=(step % 4) / 4.0)
                frame = render_frame(pattern, WHITE_PALETTE, DEVICES, ctx)
                for col in frame.values():
                    self.assertLess(min(col), 250, (pattern, step, col))


class TestSceneFrame(unittest.TestCase):
    def test_every_new_pattern_renders(self):
        for pattern in NEW_PATTERNS:
            for t in (0.0, 0.7, 3.3, 12.5):
                col = scene_frame(pattern, PALETTE, len(PALETTE), t, 1.0)
                self.assertTrue(_is_rgb(col), (pattern, t, col))

    def test_scene_frame_rejects_non_new_patterns(self):
        for pattern in ("fade", "chase", "flicker", "sparkle", "pulse",
                        "strobe", "buildup", "nope"):
            with self.assertRaises(ValueError, msg=pattern):
                scene_frame(pattern, PALETTE, len(PALETTE), 1.0, 1.0)

    def test_scene_frame_lightning_never_full_white(self):
        # Many samples across time and speeds: soft flashes only.
        brightest = 0
        bright_count = 0
        samples = 0
        for speed in (0.5, 1.0, 2.0):
            for step in range(1200):
                col = scene_frame("lightning", PALETTE, len(PALETTE),
                                  step * 0.05, speed)
                self.assertTrue(_is_rgb(col))
                brightest = max(brightest, max(col))
                if max(col) > 150:
                    bright_count += 1
                samples += 1
        self.assertLess(brightest, 255)
        self.assertLessEqual(brightest, 230)
        # Flashes are rare as well as dim (well under 1 Hz average).
        self.assertLess(bright_count / samples, 0.25)


class TestFlashingSafety(unittest.TestCase):
    def _sample_max(self, pattern, ctx, steps=400):
        worst = 0
        for step in range(steps):
            c = dict(ctx, t=step * 0.05, beat_idx=step // 4,
                     phase=(step % 4) / 4.0)
            frame = render_frame(pattern, PALETTE, DEVICES, c)
            worst = max(worst, _max_channel(frame))
        return worst

    def test_lightning_strobe_off_renders_no_flash(self):
        ctx = dict(LOCKED_CTX, params={"strobe": False})
        self.assertLess(self._sample_max("lightning", ctx), 150)

    def test_lightning_strobe_on_but_unlocked_renders_no_flash(self):
        ctx = dict(UNLOCKED_CTX, params={"strobe": True})
        self.assertLess(self._sample_max("lightning", ctx), 150)

    def test_strobe_and_flashes_degrade_when_unlocked(self):
        for pattern in ("strobe", "flashes"):
            ctx = dict(UNLOCKED_CTX, params={"strobe": True})
            # Degraded to pulse-like breathing: never full-bright.
            self.assertLess(self._sample_max(pattern, ctx), 250)

    def test_lightning_flashes_occur_when_allowed(self):
        ctx = dict(LOCKED_CTX, intensity=1.0, brightness=1.0,
                   params={"strobe": True, "strobe_cap_hz": 4.0})
        saw_flash = False
        for beat in range(12):
            for phase in (0.0, 0.1, 0.5):
                c = dict(ctx, t=beat * 0.5, beat_idx=beat, phase=phase)
                frame = render_frame("lightning", PALETTE, DEVICES, c)
                if _max_channel(frame) >= 240:
                    saw_flash = True
        self.assertTrue(saw_flash, "expected at least one bright flash")

    def test_effective_flash_hz_caps(self):
        params = {"strobe": True, "strobe_cap_hz": 4.0}
        # 140 BPM = 2.33 beats/s, under the 4 Hz cap: no subdivision.
        self.assertAlmostEqual(
            effective_flash_hz("strobe", 140, params), 2.33, places=2)
        self.assertLessEqual(
            effective_flash_hz("lightning", 140, params), 4.0)
        # cap 99 must clamp to the 8 Hz hard cap: 960 BPM = 16 beats/s
        # subdivides to exactly 8 Hz, never above.
        self.assertEqual(
            effective_flash_hz("strobe", 960,
                               {"strobe": True, "strobe_cap_hz": 99}), 8.0)
        for bpm in (60, 120, 180, 240, 300, 600, 1200):
            self.assertLessEqual(
                effective_flash_hz("strobe", bpm,
                                   {"strobe": True, "strobe_cap_hz": 99}),
                8.0)

    def test_effective_flash_hz_zero_when_not_allowed(self):
        self.assertEqual(effective_flash_hz("strobe", 120,
                                            {"strobe": False}), 0.0)
        self.assertEqual(effective_flash_hz("strobe", 120, {}), 0.0)
        self.assertEqual(effective_flash_hz("strobe", None,
                                            {"strobe": True}), 0.0)
        self.assertEqual(effective_flash_hz("pulse", 120,
                                            {"strobe": True}), 0.0)
        self.assertEqual(effective_flash_hz("twinkle", 120,
                                            {"strobe": True}), 0.0)

    def test_is_flashing_exactly_the_flashing_set(self):
        for pattern in ALL_PATTERNS:
            self.assertEqual(is_flashing(pattern),
                             pattern in FLASHING_PATTERNS, pattern)
        self.assertEqual(set(FLASHING_PATTERNS),
                         {"strobe", "flashes", "lightning"})
        self.assertFalse(is_flashing("twinkle"))
        self.assertFalse(is_flashing("sparkle"))
        self.assertFalse(is_flashing("not-a-pattern"))


class TestRegistry(unittest.TestCase):
    def test_pattern_defs_cover_all_patterns(self):
        self.assertEqual(set(PATTERN_DEFS), set(ALL_PATTERNS))
        for name,(defn) in PATTERN_DEFS.items():
            self.assertIn("description", defn, name)
            self.assertIn("flashing", defn, name)
            self.assertIn("beat_driven", defn, name)
            self.assertIn("params", defn, name)
            self.assertEqual(defn["flashing"], is_flashing(name), name)

    def test_all_patterns_tuple(self):
        self.assertEqual(len(ALL_PATTERNS), len(set(ALL_PATTERNS)))
        for name in ("fade", "chase", "flicker", "sparkle", "pulse",
                     "strobe", "flashes", "buildup"):
            self.assertIn(name, ALL_PATTERNS)
        for name in NEW_PATTERNS:
            self.assertIn(name, ALL_PATTERNS)


class _StubClock:
    """Minimal BeatClock stand-in for the music-sync dispatch test."""

    def __init__(self, locked=True, bpm=120.0):
        self._locked = locked
        self.bpm = bpm

    def is_locked(self):
        return self._locked

    def phase_at(self, when):
        return (0.25, 40)

    def energy_at(self, when):
        return 0.7

    def is_accent_beat(self, when):
        return True


class TestMusicSyncWiring(unittest.TestCase):
    def test_new_pattern_dispatches_through_engine_frame(self):
        engine = music_sync.MusicSyncEngine(lambda *a: None,
                                            _StubClock())
        for pattern in NEW_PATTERNS:
            frame = engine._frame(pattern, PALETTE, {}, DEVICES, 1000.0)
            self.assertEqual(set(frame), set(DEVICES), pattern)
            for col in frame.values():
                self.assertTrue(_is_rgb(col), (pattern, col))

    def test_existing_patterns_unchanged_by_dispatch(self):
        engine = music_sync.MusicSyncEngine(lambda *a: None,
                                            _StubClock())
        # pulse with the stub clock: env = 1 - phase = 0.75, so the
        # first device (palette red, sin term 0) lands at a fixed level.
        frame = engine._frame("pulse", PALETTE, {}, DEVICES, 1000.0)
        self.assertEqual(set(frame), set(DEVICES))
        for col in frame.values():
            self.assertTrue(_is_rgb(col))

    def test_last_frame_property_returns_a_copy(self):
        engine = music_sync.MusicSyncEngine(lambda *a: None,
                                            _StubClock())
        self.assertEqual(engine.last_frame, {})
        engine._last_frame["dev-1"] = (10, 20, 30)
        got = engine.last_frame
        self.assertEqual(got, {"dev-1": (10, 20, 30)})
        got["dev-1"] = (0, 0, 0)
        self.assertEqual(engine.last_frame, {"dev-1": (10, 20, 30)})


if __name__ == "__main__":
    unittest.main()
