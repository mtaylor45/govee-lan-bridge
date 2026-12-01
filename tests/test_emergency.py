"""Tests for emergency.py — emergency stop + safe state (Sprint 3).

Run from the project root:  python3 -m unittest discover -s tests -v

No lights, network, or engines needed: every test drives
``emergency_stop_all`` against stub callables that record their
invocations (and, where the test wants, raise or hang).
"""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import emergency  # noqa: E402
from emergency import EMERGENCY_COLOR, emergency_stop_all  # noqa: E402


def _recording_ctx(order, fail=None, hang=None):
    """A ctx of stub callables recording invocation order.

    ``fail`` / ``hang`` are names of stop callables that raise /
    sleep 5 s instead of returning.
    """
    fail = set(fail or [])
    hang = set(hang or [])

    def _stop(name):
        def fn():
            order.append(name)
            if name in hang:
                time.sleep(5)
            if name in fail:
                raise RuntimeError("boom in %s" % name)
        return fn

    def _static(rgb):
        order.append("send_static_frame")
        ctx_frames.append(rgb)

    def _disarm():
        order.append("set_scheduler_disarmed")

    ctx_frames = []
    ctx = {
        "stop_scene": _stop("stop_scene"),
        "stop_effects": _stop("stop_effects"),
        "stop_music_sync": _stop("stop_music_sync"),
        "stop_sequence": _stop("stop_sequence"),
        "stop_show": _stop("stop_show"),
        "send_static_frame": _static,
        "set_scheduler_disarmed": _disarm,
    }
    return ctx, ctx_frames


class TestEmergencyStop(unittest.TestCase):
    def test_all_stops_then_static_then_disarm(self):
        order = []
        ctx, frames = _recording_ctx(order)
        summary = emergency_stop_all(ctx)
        for name in ("stop_scene", "stop_effects", "stop_music_sync",
                     "stop_sequence", "stop_show"):
            self.assertIn(name, order, name)
            self.assertIn(name, summary["stopped"], name)
        # Static frame goes out only after every stop was invoked,
        # and the disarm comes last.
        self.assertLess(order.index("stop_show"),
                        order.index("send_static_frame"))
        self.assertEqual(order[-1], "set_scheduler_disarmed")
        self.assertTrue(summary["static_sent"])
        self.assertTrue(summary["disarmed"])
        self.assertEqual(summary["errors"], [])
        self.assertEqual(frames, [EMERGENCY_COLOR])

    def test_summary_shape(self):
        order = []
        ctx, _ = _recording_ctx(order)
        summary = emergency_stop_all(ctx)
        self.assertEqual(set(summary.keys()),
                         {"stopped", "static_sent", "disarmed", "errors"})
        self.assertIsInstance(summary["stopped"], list)
        self.assertIsInstance(summary["errors"], list)

    def test_one_failing_stop_blocks_nothing(self):
        order = []
        ctx, frames = _recording_ctx(order, fail={"stop_music_sync"})
        summary = emergency_stop_all(ctx)
        self.assertNotIn("stop_music_sync", summary["stopped"])
        for name in ("stop_scene", "stop_effects",
                     "stop_sequence", "stop_show"):
            self.assertIn(name, summary["stopped"], name)
        self.assertTrue(summary["static_sent"])
        self.assertTrue(summary["disarmed"])
        self.assertEqual(len(summary["errors"]), 1)
        self.assertIn("stop_music_sync", summary["errors"][0])
        self.assertEqual(frames, [EMERGENCY_COLOR])

    def test_failing_static_frame_still_disarms(self):
        order = []

        def _bad_static(rgb):
            order.append("send_static_frame")
            raise RuntimeError("UDP down")

        ctx, _ = _recording_ctx(order)
        ctx["send_static_frame"] = _bad_static
        summary = emergency_stop_all(ctx)
        self.assertFalse(summary["static_sent"])
        self.assertTrue(summary["disarmed"])
        self.assertEqual(len(summary["stopped"]), 5)
        self.assertTrue(any("send_static_frame" in e
                            for e in summary["errors"]))

    def test_missing_keys_do_not_raise(self):
        summary = emergency_stop_all({})
        self.assertEqual(summary["stopped"], [])
        self.assertFalse(summary["static_sent"])
        self.assertFalse(summary["disarmed"])
        self.assertTrue(any("send_static_frame" in e
                            for e in summary["errors"]))
        self.assertTrue(any("set_scheduler_disarmed" in e
                            for e in summary["errors"]))

    def test_none_ctx_does_not_raise(self):
        summary = emergency_stop_all(None)
        self.assertFalse(summary["static_sent"])
        self.assertFalse(summary["disarmed"])

    def test_completes_under_one_second(self):
        order = []
        ctx, _ = _recording_ctx(order)
        t0 = time.time()
        emergency_stop_all(ctx)
        self.assertLess(time.time() - t0, 1.0)

    def test_stuck_engine_thread_does_not_block_the_stop(self):
        # A stop callable that hangs (engine thread stuck in a join):
        # the stop must still land — static frame out, scheduler
        # disarmed — in under 1 s, with the hang recorded.
        order = []
        ctx, frames = _recording_ctx(order, hang={"stop_music_sync"})
        t0 = time.time()
        summary = emergency_stop_all(ctx)
        elapsed = time.time() - t0
        self.assertLess(elapsed, 1.0, "elapsed %.2fs" % elapsed)
        self.assertTrue(summary["static_sent"])
        self.assertTrue(summary["disarmed"])
        self.assertEqual(frames, [EMERGENCY_COLOR])
        self.assertTrue(any("stop_music_sync" in e
                            and "timed out" in e
                            for e in summary["errors"]))

    def test_calm_static_frame_is_warm_not_white(self):
        self.assertEqual(EMERGENCY_COLOR, (255, 208, 118))
        r, g, b = EMERGENCY_COLOR
        self.assertGreater(r, g)
        self.assertGreater(g, b)          # warm gold, not white
        self.assertLess(b, 200)           # modest, not full-bright


if __name__ == "__main__":
    unittest.main()
