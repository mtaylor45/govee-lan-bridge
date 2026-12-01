"""Tests for sequence_engine.py and transitions.py.

Run from the project root:  python3 -m unittest discover -s tests -v

A controllable fake BeatClock drives scheduling deterministically
(no wall-clock beat waiting); the internal metronome path is
covered with a fast bpm_override. A fake pattern renderer records
every render call so tests can tell which step is active when.
"""

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import patterns  # noqa: F401  (real module, when present)
except ImportError:
    import types
    _stub = types.ModuleType("patterns")
    _stub.ALL_PATTERNS = ("pulse", "chase", "strobe", "flashes", "buildup",
                          "meteor", "twinkle", "rainbow", "snowfall",
                          "fire", "lightning", "gradient", "breathe")

    def _render(pattern, palette, device_ids, ctx):
        if pattern not in _stub.ALL_PATTERNS:
            raise ValueError("unknown pattern: %s" % pattern)
        colour = palette[0] if palette else (255, 255, 255)
        return {dev: colour for dev in device_ids}

    _stub.render_frame = _render
    sys.modules["patterns"] = _stub

from sequence_engine import SequenceEngine  # noqa: E402
from transitions import Crossfade  # noqa: E402


# ---------------------------------------------------------------------------
# fakes
# ---------------------------------------------------------------------------

class FakeClock:
    """BeatClock stand-in: the test advances beat_idx by hand."""

    def __init__(self, locked=True, bpm=120.0):
        self.locked = locked
        self.beat_idx = 0
        self.phase = 0.0
        self.bpm = bpm

    def is_locked(self):
        return self.locked

    def phase_at(self, when=None):
        if not self.locked:
            return None, None
        return self.phase, self.beat_idx

    def status(self):
        return {"locked": self.locked, "bpm": self.bpm, "source": "bpm"}


class FakeRender:
    """Deterministic pattern renderer: one colour per pattern."""

    COLORS = {"chase": (255, 0, 0), "pulse": (0, 255, 0),
              "strobe": (0, 0, 255), "flashes": (255, 255, 0),
              "buildup": (255, 0, 255)}

    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, pattern, palette, device_ids, ctx):
        with self.lock:
            self.calls.append({"pattern": pattern,
                               "palette": list(palette),
                               "devices": list(device_ids),
                               "ctx": dict(ctx)})
        colour = self.COLORS.get(pattern, (255, 255, 255))
        return {dev: colour for dev in device_ids}

    def calls_for(self, device):
        with self.lock:
            return [c for c in self.calls if device in c["devices"]]


class SendRecorder:
    def __init__(self):
        self.sends = []
        self.lock = threading.Lock()

    def __call__(self, device_id, r, g, b):
        with self.lock:
            self.sends.append((device_id, r, g, b, time.time()))

    def sends_for(self, device):
        with self.lock:
            return [s for s in self.sends if s[0] == device]


def make_sequence(tracks, **overrides):
    seq = {"id": "seq-test01", "name": "Test", "bpm": 120,
           "bars": 8, "tracks": tracks}
    seq.update(overrides)
    return seq


def make_track(track_id, target_id, steps, **overrides):
    track = {"id": track_id, "target_type": "zone", "target_id": target_id,
             "offset_beats": 0, "mirror_of": None, "mirror_mode": "reverse",
             "alternate": False, "steps": steps}
    track.update(overrides)
    return track


def make_step(start_bar, bars, pattern="chase", palette=None, **overrides):
    step = {"start_bar": start_bar, "bars": bars, "pattern": pattern,
            "palette": palette or ["#ff0000"], "speed": 1.0,
            "intensity": 0.8, "params": {}}
    step.update(overrides)
    return step


def wait_until(predicate, timeout=3.0, interval=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class EngineTestCase(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.render = FakeRender()
        self.sends = SendRecorder()
        self.resolver_map = {}
        self.engine = SequenceEngine(self.sends, self.clock,
                                     self._resolver,
                                     pattern_render=self.render)

    def tearDown(self):
        self.engine.stop()

    def _resolver(self, track):
        return list(self.resolver_map.get(track.get("target_id"), []))

    def _run_for(self, seconds=0.3):
        time.sleep(seconds)


class TestScheduling(EngineTestCase):
    def test_step_starts_at_start_bar_and_ends_after_duration(self):
        self.resolver_map = {"zone-1": ["dev-a"]}
        seq = make_sequence([
            make_track("track-a", "zone-1", [
                make_step(0, 4, "chase"),
                make_step(4, 4, "pulse"),
            ]),
        ])
        self.engine.start(seq)
        self._run_for(0.3)
        # Bar 0..3: chase is active.
        self.assertTrue(
            any(c["pattern"] == "chase" for c in self.render.calls_for("dev-a")))
        self.assertFalse(
            any(c["pattern"] == "pulse" for c in self.render.calls_for("dev-a")))
        self.clock.beat_idx = 15  # last beat of bar 3
        self._run_for(0.3)
        self.assertFalse(
            any(c["pattern"] == "pulse" for c in self.render.calls_for("dev-a")))
        self.clock.beat_idx = 16  # bar 4: pulse takes over
        self.assertTrue(wait_until(
            lambda: any(c["pattern"] == "pulse"
                        for c in self.render.calls_for("dev-a"))))
        self.assertEqual(self.engine.status()["bar"], 4)

    def test_fractional_start_bar_activates_mid_bar(self):
        # A step starting at bar 2.5 (beat 10) must not fire at bar 2
        # and must fire once the clock reaches beat 10.
        self.resolver_map = {"zone-1": ["dev-a"]}
        seq = make_sequence([
            make_track("track-a", "zone-1", [
                make_step(0, 2, "chase"),
                make_step(2.5, 2, "pulse"),
            ]),
        ], bars=8)
        self.engine.start(seq)
        self.assertTrue(wait_until(
            lambda: len(self.render.calls_for("dev-a")) > 0))
        self.clock.beat_idx = 9  # last beat before the step starts
        self._run_for(0.3)
        self.assertFalse(
            any(c["pattern"] == "pulse"
                for c in self.render.calls_for("dev-a")))
        self.clock.beat_idx = 10  # beat 10 = bar 2.5: pulse takes over
        self.assertTrue(wait_until(
            lambda: any(c["pattern"] == "pulse"
                        for c in self.render.calls_for("dev-a"))))

    def test_mirror_reverse_maps_step_intervals(self):
        # Reverse mirror maps a source step [s, s+b) to
        # [total-s-b, total-s): a step in bars 0-2 of an 8-bar
        # sequence appears on the mirror track in bars 6-8.
        self.resolver_map = {"zone-1": ["dev-a"], "zone-2": ["dev-b"]}
        seq = make_sequence([
            make_track("track-a", "zone-1", [make_step(0, 2, "chase")]),
            make_track("track-b", "zone-2", [],
                       mirror_of="track-a", mirror_mode="reverse"),
        ], bars=8)
        self.engine.start(seq)
        self.assertTrue(wait_until(
            lambda: len(self.render.calls_for("dev-a")) > 0))
        self._run_for(0.3)
        # Bar 0: the mirror shows nothing (its step lives at bar 6).
        self.assertEqual(self.render.calls_for("dev-b"), [])
        self.clock.beat_idx = 24  # bar 6: mirrored step is active
        self.assertTrue(wait_until(
            lambda: len(self.render.calls_for("dev-b")) > 0))
        self.assertEqual(
            self.render.calls_for("dev-b")[-1]["pattern"], "chase")

    def test_step_ctx_carries_beat_and_pattern_params(self):
        self.resolver_map = {"zone-1": ["dev-a"]}
        seq = make_sequence([
            make_track("track-a", "zone-1", [
                make_step(0, 8, "chase", speed=1.5, intensity=0.6),
            ]),
        ])
        self.engine.start(seq)
        # Let the first frame anchor the transport at beat 0 before
        # moving the clock, or the anchor lands on the new beat.
        self.assertTrue(wait_until(
            lambda: len(self.render.calls_for("dev-a")) > 0))
        self.clock.beat_idx = 5
        self.assertTrue(wait_until(
            lambda: any(c["ctx"]["beat_idx"] == 5
                        for c in self.render.calls_for("dev-a"))))
        call = self.render.calls_for("dev-a")[-1]
        self.assertEqual(call["ctx"]["speed"], 1.5)
        self.assertEqual(call["ctx"]["intensity"], 0.6)
        self.assertTrue(call["ctx"]["beat_locked"])
        self.assertEqual(call["ctx"]["bpm"], 120.0)

    def test_offset_beats_delays_track(self):
        self.resolver_map = {"zone-1": ["dev-a"], "zone-2": ["dev-b"]}
        seq = make_sequence([
            make_track("track-a", "zone-1", [make_step(0, 8, "chase")]),
            make_track("track-b", "zone-2", [make_step(0, 8, "pulse")],
                       offset_beats=4),
        ])
        self.engine.start(seq)
        self._run_for(0.3)
        # Track B is delayed one bar: no render call for dev-b yet,
        # but track A is already rendering.
        self.assertTrue(len(self.render.calls_for("dev-a")) > 0)
        self.assertEqual(self.render.calls_for("dev-b"), [])
        self.clock.beat_idx = 4  # one bar later: track B starts
        self.assertTrue(wait_until(
            lambda: len(self.render.calls_for("dev-b")) > 0))

    def test_alternate_tracks_interleave_bars(self):
        self.resolver_map = {"zone-1": ["dev-a"], "zone-2": ["dev-b"]}
        seq = make_sequence([
            make_track("track-a", "zone-1", [make_step(0, 8, "chase")],
                       alternate=True),
            make_track("track-b", "zone-2", [make_step(0, 8, "pulse")],
                       alternate=True),
        ])
        self.engine.start(seq)
        self._run_for(0.3)
        # Bar 0: track A (index 0) plays, track B (index 1) is silent.
        self.assertTrue(len(self.render.calls_for("dev-a")) > 0)
        self.assertEqual(self.render.calls_for("dev-b"), [])
        self.clock.beat_idx = 4  # bar 1: they swap
        self.assertTrue(wait_until(
            lambda: len(self.render.calls_for("dev-b")) > 0))
        before = len(self.render.calls_for("dev-a"))
        self._run_for(0.3)
        self.assertEqual(len(self.render.calls_for("dev-a")), before)
        self.clock.beat_idx = 8  # bar 2: track A plays again
        self.assertTrue(wait_until(
            lambda: len(self.render.calls_for("dev-a")) > before))

    def test_mirror_reverse_plays_source_steps_backwards(self):
        self.resolver_map = {"zone-1": ["dev-a"], "zone-2": ["dev-b"]}
        seq = make_sequence([
            make_track("track-a", "zone-1", [
                make_step(0, 4, "chase"),
                make_step(4, 4, "pulse"),
            ]),
            make_track("track-b", "zone-2", [],
                       mirror_of="track-a", mirror_mode="reverse"),
        ], bars=8)
        self.engine.start(seq)
        self._run_for(0.3)
        # Bar 0, reversed bar axis (7 - 0 = 7): source step at bar 7
        # is "pulse", so the mirror renders pulse.
        self.assertTrue(
            any(c["pattern"] == "pulse" for c in self.render.calls_for("dev-b")))
        self.clock.beat_idx = 16  # bar 4, reversed bar 3: "chase"
        self.assertTrue(wait_until(
            lambda: any(c["pattern"] == "chase"
                        for c in self.render.calls_for("dev-b"))))

    def test_mirror_invert_reverses_palette(self):
        self.resolver_map = {"zone-1": ["dev-a"], "zone-2": ["dev-b"]}
        seq = make_sequence([
            make_track("track-a", "zone-1", [
                make_step(0, 8, "chase", palette=["#ff0000", "#00ff00"]),
            ]),
            make_track("track-b", "zone-2", [],
                       mirror_of="track-a", mirror_mode="invert"),
        ])
        self.engine.start(seq)
        self.assertTrue(wait_until(
            lambda: len(self.render.calls_for("dev-b")) > 0))
        call = self.render.calls_for("dev-b")[0]
        self.assertEqual(call["palette"], [(0, 255, 0), (255, 0, 0)])


class TestMissingAndAmbient(EngineTestCase):
    def test_missing_target_flagged_and_rest_plays(self):
        self.resolver_map = {"zone-1": ["dev-a"]}  # zone-2 is missing
        seq = make_sequence([
            make_track("track-a", "zone-1", [make_step(0, 8, "chase")]),
            make_track("track-b", "zone-2", [make_step(0, 8, "pulse")]),
        ])
        self.engine.start(seq)
        self.assertTrue(wait_until(
            lambda: len(self.sends.sends_for("dev-a")) > 0))
        status = self.engine.status()
        self.assertTrue(status["running"])
        by_id = {t["track_id"]: t for t in status["tracks"]}
        self.assertTrue(by_id["track-b"]["missing"])
        self.assertEqual(by_id["track-b"]["devices"], [])
        self.assertFalse(by_id["track-a"]["missing"])
        self.assertEqual(self.sends.sends_for("dev-b"), [])

    def test_all_tracks_missing_keeps_running(self):
        self.resolver_map = {}
        seq = make_sequence([
            make_track("track-a", "zone-1", [make_step(0, 8, "chase")]),
        ])
        self.engine.start(seq)
        self._run_for(0.3)
        status = self.engine.status()
        self.assertTrue(status["running"])
        self.assertTrue(status["tracks"][0]["missing"])
        self.assertEqual(self.sends.sends, [])

    def test_ambient_fallback_when_no_step_active(self):
        self.resolver_map = {"zone-1": ["dev-a"]}
        seq = make_sequence([
            make_track("track-a", "zone-1", [make_step(4, 4, "chase")]),
        ])
        self.engine.start(seq)
        self.assertTrue(wait_until(
            lambda: len(self.sends.sends_for("dev-a")) > 0))
        # Ambient frames are visible, never dark.
        for _dev, r, g, b, _t in self.sends.sends_for("dev-a"):
            self.assertGreater(r + g + b, 30)
        # No pattern render happened: the step has not started yet.
        self.assertEqual(self.render.calls_for("dev-a"), [])

    def test_unchanged_frame_is_not_resent(self):
        self.resolver_map = {"zone-1": ["dev-a"]}
        seq = make_sequence([
            make_track("track-a", "zone-1", [make_step(0, 8, "chase")]),
        ])
        self.engine.start(seq)
        self._run_for(0.6)
        # The fake renderer returns a constant colour for chase, so
        # the frame never changes and is sent exactly once.
        self.assertEqual(len(self.sends.sends_for("dev-a")), 1)

    def test_render_failure_falls_back_to_ambient(self):
        self.resolver_map = {"zone-1": ["dev-a"]}

        def boom(pattern, palette, device_ids, ctx):
            raise RuntimeError("pattern exploded")

        engine = SequenceEngine(self.sends, self.clock, self._resolver,
                                pattern_render=boom)
        try:
            engine.start(make_sequence([
                make_track("track-a", "zone-1", [make_step(0, 8, "chase")]),
            ]))
            self.assertTrue(wait_until(
                lambda: len(self.sends.sends_for("dev-a")) > 0))
            self.assertTrue(engine.status()["running"])
            for _dev, r, g, b, _t in self.sends.sends_for("dev-a"):
                self.assertGreater(r + g + b, 30)
        finally:
            engine.stop()


class TestTransport(EngineTestCase):
    def test_metronome_when_clock_not_locked(self):
        self.clock.locked = False
        self.resolver_map = {"zone-1": ["dev-a"]}
        seq = make_sequence([
            make_track("track-a", "zone-1", [make_step(0, 8, "chase")]),
        ])
        self.engine.start(seq, bpm_override=600)  # 0.1 s per beat
        self.assertTrue(wait_until(
            lambda: self.engine.status()["bar"] >= 1, timeout=2.0))
        status = self.engine.status()
        self.assertEqual(status["bpm"], 600)
        self.assertEqual(status["bpm_source"], "sequence")
        self.assertFalse(
            any(c["ctx"]["beat_locked"]
                for c in self.render.calls_for("dev-a")))

    def test_loop_false_stops_at_end_holding_final_bar(self):
        self.clock.locked = False
        self.resolver_map = {"zone-1": ["dev-a"]}
        seq = make_sequence([
            make_track("track-a", "zone-1", [make_step(0, 1, "chase")]),
        ], bars=1)
        self.engine.start(seq, bpm_override=600, loop=False)
        self.assertTrue(wait_until(
            lambda: not self.engine.status()["running"], timeout=3.0))
        status = self.engine.status()
        self.assertEqual(status["bar"], 1)
        self.assertEqual(status["total_bars"], 1)

    def test_loop_true_wraps_and_counts_loops(self):
        self.resolver_map = {"zone-1": ["dev-a"]}
        seq = make_sequence([
            make_track("track-a", "zone-1", [make_step(0, 1, "chase")]),
        ], bars=1)
        self.engine.start(seq, loop=True)
        # Let the first frame anchor the transport at beat 0 before
        # moving the clock, or the anchor lands on the new beat.
        self.assertTrue(wait_until(
            lambda: len(self.render.calls_for("dev-a")) > 0))
        self.clock.beat_idx = 4  # one full loop of 1 bar
        self.assertTrue(wait_until(
            lambda: self.engine.status()["loop_count"] >= 1))
        self.assertEqual(self.engine.status()["bar"], 0)
        self.assertTrue(self.engine.status()["running"])

    def test_stop_is_idempotent(self):
        self.resolver_map = {"zone-1": ["dev-a"]}
        self.engine.start(make_sequence([
            make_track("track-a", "zone-1", [make_step(0, 8, "chase")]),
        ]))
        self.engine.stop()
        self.engine.stop()
        self.assertFalse(self.engine.status()["running"])

    def test_last_frame_property(self):
        self.resolver_map = {"zone-1": ["dev-a"]}
        self.engine.start(make_sequence([
            make_track("track-a", "zone-1", [make_step(0, 8, "chase")]),
        ]))
        self.assertTrue(wait_until(lambda: bool(self.engine.last_frame)))
        self.assertEqual(self.engine.last_frame, {"dev-a": (255, 0, 0)})


class TestCrossfade(unittest.TestCase):
    def test_blend_goes_from_old_to_new_over_duration(self):
        now = time.monotonic()
        fade = Crossfade({"dev-a": (255, 0, 0)}, beats=1, bpm=60,
                         start=now)
        self.assertEqual(fade.duration_seconds, 1.0)
        self.assertFalse(fade.done)
        self.assertEqual(fade.blend({"dev-a": (0, 0, 255)}),
                         {"dev-a": (255, 0, 0)})
        half = Crossfade({"dev-a": (255, 0, 0)}, beats=1, bpm=60,
                         start=now - 0.5)
        # Halfway: each channel within 1 of the midpoint (wall-clock
        # time moves a hair between construction and blend()).
        blended = half.blend({"dev-a": (0, 0, 255)})["dev-a"]
        for got, want in zip(blended, (128, 0, 128)):
            self.assertAlmostEqual(got, want, delta=1)
        past = Crossfade({"dev-a": (255, 0, 0)}, beats=1, bpm=60,
                         start=now - 2.0)
        self.assertTrue(past.done)
        self.assertEqual(past.blend({"dev-a": (0, 0, 255)}),
                         {"dev-a": (0, 0, 255)})

    def test_beats_clamped_to_1_to_4(self):
        fade = Crossfade({}, beats=9, bpm=120)
        self.assertEqual(fade.beats, 4.0)
        self.assertEqual(fade.duration_seconds, 2.0)
        fade = Crossfade({}, beats=0, bpm=120)
        self.assertEqual(fade.beats, 1.0)

    def test_missing_devices_never_raise(self):
        fade = Crossfade({"dev-a": (255, 0, 0)}, beats=1, bpm=60)
        out = fade.blend({"dev-b": (0, 255, 0)})
        self.assertEqual(out, {"dev-b": (0, 255, 0)})
        out = fade.blend({})
        self.assertEqual(out, {})

    def test_bad_bpm_rejected(self):
        with self.assertRaises(ValueError):
            Crossfade({}, beats=2, bpm=0)


if __name__ == "__main__":
    unittest.main()
