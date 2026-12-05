"""Tests for auto_choreo.py (Sprint 3 auto-choreography).

Run from the project root:  python3 -m unittest discover -s tests -v

A synthetic analysis (verse / buildup ramp / drop / chorus) drives
plan generation; a stub engine + stub beat clock drive run().
"""

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from auto_choreo import (  # noqa: E402
    AutoChoreographer, build_plan, plan_for_track)
from patterns import FLASHING_PATTERNS  # noqa: E402


def synth_analysis():
    """72 s at 120 BPM (36 bars): quiet verse, rising buildup ramp,
    loud chorus (the drop), quiet verse, loud chorus again."""
    bpm = 120.0
    bar = 2.0
    dur = 72.0
    beats = [round(i * 0.5, 3) for i in range(int(dur / 0.5))]
    energy = []
    t = 0.0
    while t < dur:
        bar_idx = int(t // bar)
        if bar_idx < 8:
            e = 0.25
        elif bar_idx < 12:
            e = 0.3 + (bar_idx - 8) * 0.12
        elif bar_idx < 20:
            e = 0.9
        elif bar_idx < 28:
            e = 0.25
        else:
            e = 0.9
        energy.append({"t": round(t, 3), "e": round(e, 3)})
        t += 0.125
    return {"bpm": bpm, "beats": beats, "energy": energy, "duration": dur}


# ---------------------------------------------------------------------------
# fakes
# ---------------------------------------------------------------------------

class StubEngine:
    """MusicSyncEngine stand-in: records every start() call."""

    def __init__(self):
        self.starts = []
        self.running = False

    def start(self, pattern, params, device_ids, palette,
              preset_id=None, scene_id=None, transition=None):
        self.starts.append({"pattern": pattern, "params": dict(params),
                            "devices": list(device_ids),
                            "palette": list(palette)})
        self.running = True

    def stop(self):
        self.running = False


class StubClock:
    """BeatClock stand-in: the test advances beat_idx by hand."""

    def __init__(self):
        self.beat_idx = 0
        self.phase = 0.0

    def phase_at(self, when=None):
        return self.phase, self.beat_idx


# ---------------------------------------------------------------------------
# plan generation
# ---------------------------------------------------------------------------

class TestBuildPlanFromAnalysis(unittest.TestCase):
    def test_verse_chorus_drop_mapping(self):
        plan = build_plan(analysis=synth_analysis(), strobe_allowed=True)
        reasons = [(s["start_bar"], s["bars"], s["pattern"], s["reason"])
                   for s in plan]
        self.assertEqual(reasons, [
            (0, 8, "pulse", "verse"),
            (8, 4, "buildup", "buildup"),
            (12, 4, "flashes", "drop"),
            (16, 4, "chase", "chorus"),
            (20, 8, "pulse", "verse"),
            (28, 8, "rainbow", "chorus"),
        ])

    def test_plan_covers_whole_track_no_gaps(self):
        plan = build_plan(analysis=synth_analysis())
        bar = 0
        for seg in plan:
            self.assertEqual(seg["start_bar"], bar)
            self.assertGreater(seg["bars"], 0)
            bar += seg["bars"]
        self.assertEqual(bar, 36)  # 72 s at 120 BPM

    def test_determinism(self):
        a = synth_analysis()
        self.assertEqual(build_plan(analysis=a, strobe_allowed=True),
                         build_plan(analysis=a, strobe_allowed=True))
        self.assertEqual(build_plan(analysis=a),
                         build_plan(analysis=a))

    def test_strobe_opt_in_respected(self):
        # Without the opt-in the drop is a non-flashing pattern and
        # no segment anywhere flashes.
        plan = build_plan(analysis=synth_analysis(), strobe_allowed=False)
        for seg in plan:
            self.assertNotIn(seg["pattern"], FLASHING_PATTERNS)
        drop = [s for s in plan if s["reason"] == "drop"]
        self.assertEqual(len(drop), 1)
        self.assertEqual(drop[0]["pattern"], "chase")
        self.assertEqual(drop[0]["params"], {})
        # With the opt-in the drop flashes, with the cap in params.
        plan = build_plan(analysis=synth_analysis(), strobe_allowed=True)
        drop = [s for s in plan if s["reason"] == "drop"]
        self.assertEqual(drop[0]["pattern"], "flashes")
        self.assertTrue(drop[0]["params"].get("strobe"))
        self.assertEqual(drop[0]["params"]["strobe_cap_hz"], 4.0)

    def test_no_analysis_fallback_alternates_8_bar_blocks(self):
        plan = build_plan(bpm=120, duration=240)
        self.assertEqual(
            [(s["start_bar"], s["bars"], s["pattern"], s["reason"])
             for s in plan[:4]],
            [(0, 8, "pulse", "verse"),
             (8, 8, "chase", "chorus"),
             (16, 8, "pulse", "verse"),
             (24, 8, "rainbow", "chorus")])
        for seg in plan:
            self.assertNotIn(seg["pattern"], FLASHING_PATTERNS)

    def test_fallback_defaults_when_nothing_given(self):
        plan = build_plan()
        self.assertTrue(plan)
        self.assertEqual(plan[0]["pattern"], "pulse")
        # 240 s default at 120 BPM = 120 bars.
        total = sum(s["bars"] for s in plan)
        self.assertEqual(total, 120)

    def test_bad_inputs_rejected(self):
        with self.assertRaises(ValueError):
            build_plan(bpm=0, duration=60)
        with self.assertRaises(ValueError):
            build_plan(bpm=120, duration=0)

    def test_plan_for_track_reads_track_dict(self):
        track = {"track_id": "spotify:track:x", "duration_ms": 72000,
                 "metadata": {"bpm": 120}}
        plan = plan_for_track(track, analysis=synth_analysis(),
                              strobe_allowed=True)
        self.assertEqual(plan[0]["pattern"], "pulse")
        self.assertEqual(sum(s["bars"] for s in plan), 36)


# ---------------------------------------------------------------------------
# run() — pattern switching at bar boundaries
# ---------------------------------------------------------------------------

class TestAutoChoreographerRun(unittest.TestCase):
    def setUp(self):
        self.engine = StubEngine()
        self.clock = StubClock()
        self.choreo = AutoChoreographer()
        self.plan = build_plan(analysis=synth_analysis(),
                               strobe_allowed=True)

    def tearDown(self):
        self.choreo.stop()

    def _wait_for_starts(self, n, timeout=2.0):
        deadline = time.time() + timeout
        while len(self.engine.starts) < n and time.time() < deadline:
            time.sleep(0.01)
        return len(self.engine.starts)

    def test_run_starts_first_segment_then_switches_at_boundaries(self):
        self.choreo.run(self.engine, ["dev1", "dev2"],
                        [(255, 0, 0)], self.clock, self.plan,
                        track_id="track-x", poll_interval=0.01)
        self.assertEqual(self._wait_for_starts(1), 1)
        self.assertEqual(self.engine.starts[0]["pattern"], "pulse")
        # Bar 8 (beat 32): buildup.
        self.clock.beat_idx = 32
        self.assertEqual(self._wait_for_starts(2), 2)
        self.assertEqual(self.engine.starts[1]["pattern"], "buildup")
        # Bar 12 (beat 48): the drop — flashes, strobe opted in.
        self.clock.beat_idx = 48
        self.assertEqual(self._wait_for_starts(3), 3)
        self.assertEqual(self.engine.starts[2]["pattern"], "flashes")
        self.assertTrue(self.engine.starts[2]["params"]["strobe"])
        # Bar 16 (beat 64): chorus.
        self.clock.beat_idx = 64
        self.assertEqual(self._wait_for_starts(4), 4)
        self.assertEqual(self.engine.starts[3]["pattern"], "chase")

    def test_no_switch_within_a_segment(self):
        self.choreo.run(self.engine, ["dev1"], [(255, 0, 0)],
                        self.clock, self.plan, poll_interval=0.01)
        self.assertEqual(self._wait_for_starts(1), 1)
        self.clock.beat_idx = 20  # still bar 5, still verse
        time.sleep(0.15)
        self.assertEqual(len(self.engine.starts), 1)

    def test_status_reports_current_and_next(self):
        self.choreo.run(self.engine, ["dev1"], [(255, 0, 0)],
                        self.clock, self.plan, track_id="track-x",
                        poll_interval=0.01)
        self.assertEqual(self._wait_for_starts(1), 1)
        st = self.choreo.status()
        self.assertTrue(st["active"])
        self.assertEqual(st["track"], "track-x")
        self.assertEqual(st["current"]["pattern"], "pulse")
        self.assertEqual(st["next"]["pattern"], "buildup")
        self.clock.beat_idx = 32
        self.assertEqual(self._wait_for_starts(2), 2)
        st = self.choreo.status()
        self.assertEqual(st["current"]["pattern"], "buildup")
        self.assertEqual(st["next"]["pattern"], "flashes")

    def test_stop_reports_inactive(self):
        self.choreo.run(self.engine, ["dev1"], [(255, 0, 0)],
                        self.clock, self.plan, poll_interval=0.01)
        self.assertEqual(self._wait_for_starts(1), 1)
        self.choreo.stop()
        self.assertFalse(self.choreo.status()["active"])
        self.assertIsNone(self.choreo.status()["current"])

    def test_run_passes_bpm_override_to_engine(self):
        # The beat clock only locks when it has a BPM: MA tracks carry
        # no local_path and no BPM metadata, so the run's BPM must
        # reach the engine as bpm_override on every segment.
        self.choreo.run(self.engine, ["dev1"], [(255, 0, 0)],
                        self.clock, self.plan, track_id="track-x",
                        poll_interval=0.01, bpm=128)
        self.assertEqual(self._wait_for_starts(1), 1)
        self.assertEqual(self.engine.starts[0]["params"]["bpm_override"],
                         128)
        # A later segment switch carries it too.
        self.clock.beat_idx = 32
        self.assertEqual(self._wait_for_starts(2), 2)
        self.assertEqual(self.engine.starts[1]["params"]["bpm_override"],
                         128)

    def test_run_without_bpm_has_no_override(self):
        self.choreo.run(self.engine, ["dev1"], [(255, 0, 0)],
                        self.clock, self.plan, poll_interval=0.01)
        self.assertEqual(self._wait_for_starts(1), 1)
        self.assertNotIn("bpm_override",
                         self.engine.starts[0]["params"])

    def test_empty_plan_rejected(self):
        with self.assertRaises(ValueError):
            self.choreo.run(self.engine, ["dev1"], [(255, 0, 0)],
                            self.clock, [])

    def test_unknown_pattern_in_plan_rejected(self):
        bad = [{"start_bar": 0, "bars": 8, "pattern": "nope",
                "palette": None, "intensity": 0.8, "params": {},
                "reason": "verse"}]
        with self.assertRaises(ValueError):
            self.choreo.run(self.engine, ["dev1"], [(255, 0, 0)],
                            self.clock, bad)


if __name__ == "__main__":
    unittest.main()
