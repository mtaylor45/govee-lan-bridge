"""Tests for the Sprint 5 bridge patch (docs/sprint5-patches/
worker-a-patch.md) — fire-and-forget UDP for the emergency-stop
path, and EffectEngine.last_frame for the preview.

These tests are BLOCKED on the bridge patch: until the coordinator
applies it, ``bridge.udp_send`` has no ``wait_reply`` parameter and
``EffectEngine`` has no ``last_frame``, so the classes skip (they
do not fail the suite). Once the patch is applied the skips lift
and the tests run for real.

Run from the project root:  python3 -m unittest discover -s tests -v

No lights or network needed: the socket layer is stubbed, so a
"device that never replies" is a fake whose recvfrom sleeps.
"""

import inspect
import json
import os
import socket
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridge  # noqa: E402
from preview import Previewer  # noqa: E402

# The Sprint 5 bridge patch (docs/sprint5-patches/worker-a-patch.md)
# adds these to bridge.py. Until it is applied, skip.
UDP_FF = "wait_reply" in inspect.signature(bridge.udp_send).parameters
EFFECTS_FRAME = hasattr(bridge.EffectEngine(lambda *a: None),
                        "last_frame")
try:
    _PREVIEW_SRC = inspect.getsource(bridge._preview_frames)
except (TypeError, OSError):
    _PREVIEW_SRC = ""
PREVIEW_EFFECTS = "effects.status" in _PREVIEW_SRC


class _FakeSocket:
    """Stand-in for socket.socket: records sends; recvfrom behaves
    as the test configures (reply / timeout / sleep forever)."""

    def __init__(self, recvfrom_fn):
        self._recvfrom_fn = recvfrom_fn
        self.sent = []
        self.recvfrom_calls = 0

    def settimeout(self, timeout):
        pass

    def sendto(self, data, addr):
        self.sent.append((data, addr))

    def recvfrom(self, n):
        self.recvfrom_calls += 1
        return self._recvfrom_fn(n)

    def close(self):
        pass


def _never_replies(n):
    """A device that never answers: block long enough that any
    test waiting on it would blow its budget."""
    time.sleep(30)
    return b"", ("127.0.0.1", 4003)


def _wait_until(predicate, timeout=3.0, interval=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


@unittest.skipUnless(UDP_FF,
                     "Sprint 5 bridge patch not applied yet "
                     "(docs/sprint5-patches/worker-a-patch.md §1)")
class TestUdpFireAndForget(unittest.TestCase):
    def test_fire_and_forget_never_waits_for_reply(self):
        fake = _FakeSocket(_never_replies)
        with mock.patch.object(socket, "socket",
                               lambda *a, **k: fake):
            t0 = time.time()
            result = bridge.udp_send(
                "127.0.0.1", {"msg": {"cmd": "turn", "data": {"value": 1}}},
                timeout=5.0, wait_reply=False)
            elapsed = time.time() - t0
        self.assertIsNone(result)
        self.assertLess(elapsed, 0.5)
        self.assertEqual(fake.recvfrom_calls, 0)
        self.assertEqual(len(fake.sent), 1)
        data, addr = fake.sent[0]
        self.assertEqual(addr, ("127.0.0.1", bridge.DEVICE_PORT))
        self.assertEqual(json.loads(data.decode("utf-8"))["msg"]["cmd"],
                         "turn")

    def test_default_still_waits_and_returns_reply(self):
        reply = json.dumps({"msg": {"cmd": "devStatus",
                                    "data": {}}}).encode("utf-8")

        def _reply(n):
            return reply, ("127.0.0.1", 4003)

        fake = _FakeSocket(_reply)
        with mock.patch.object(socket, "socket",
                               lambda *a, **k: fake):
            result = bridge.udp_send("127.0.0.1", {"msg": {"cmd": "devStatus",
                                                           "data": {}}})
        self.assertEqual(result, {"msg": {"cmd": "devStatus", "data": {}}})
        self.assertEqual(fake.recvfrom_calls, 1)

    def test_default_timeout_still_returns_none(self):
        def _timeout(n):
            raise socket.timeout()

        fake = _FakeSocket(_timeout)
        with mock.patch.object(socket, "socket",
                               lambda *a, **k: fake):
            result = bridge.udp_send("127.0.0.1", {"msg": {"cmd": "turn",
                                                           "data": {"value": 1}}},
                                     timeout=0.1)
        self.assertIsNone(result)

    def test_emergency_static_frame_is_fast_with_silent_device(self):
        """The known exposure: with a device present that never
        replies, the stop's static frame must land well inside the
        1 s acceptance — it used to wait out a 0.5 s reply timeout
        per send (turn + colour per light)."""
        fake = _FakeSocket(_never_replies)
        saved_devices = bridge.devices
        bridge.devices = {"d1": {"id": "d1", "ip": "127.0.0.1",
                                 "model": "test", "name": "Silent"}}
        try:
            with mock.patch.object(socket, "socket",
                                   lambda *a, **k: fake):
                t0 = time.time()
                bridge._emergency_static_frame((255, 208, 118))
                elapsed = time.time() - t0
        finally:
            bridge.devices = saved_devices
        self.assertLess(elapsed, 0.5)
        self.assertEqual(fake.recvfrom_calls, 0)
        # Turn-on + colour, one of each, to the silent device.
        self.assertEqual(len(fake.sent), 2)
        cmds = [json.loads(d.decode("utf-8"))["msg"]["cmd"]
                for d, _ in fake.sent]
        self.assertEqual(cmds, ["turn", "colorwc"])


@unittest.skipUnless(EFFECTS_FRAME,
                     "Sprint 5 bridge patch not applied yet "
                     "(docs/sprint5-patches/worker-a-patch.md §3)")
class TestEffectEngineLastFrame(unittest.TestCase):
    def test_last_frame_tracks_candle(self):
        sends = []
        lock = threading.Lock()

        def _send(dev, r, g, b):
            with lock:
                sends.append((dev, r, g, b))

        engine = bridge.EffectEngine(_send)
        try:
            engine.start("d1", "candle")
            self.assertTrue(_wait_until(
                lambda: "d1" in engine.last_frame))
            frame = engine.last_frame
            self.assertEqual(set(frame), {"d1"})
            r, g, b = frame["d1"]
            for c in (r, g, b):
                self.assertIsInstance(c, int)
                self.assertGreaterEqual(c, 0)
                self.assertLessEqual(c, 255)
            # The recorded frame is what was actually sent.
            with lock:
                self.assertIn(("d1", r, g, b), sends)
            self.assertEqual(engine.status(), {"d1": "candle"})
            engine.stop("d1")
            self.assertNotIn("d1", engine.last_frame)
        finally:
            engine.stop("d1")

    def test_last_frame_is_a_copy(self):
        engine = bridge.EffectEngine(lambda *a: None)
        try:
            engine.start("d1", "fireplace")
            self.assertTrue(_wait_until(
                lambda: "d1" in engine.last_frame))
            frame = engine.last_frame
            frame["d1"] = (0, 0, 0)
            self.assertNotEqual(engine.last_frame["d1"], (0, 0, 0))
        finally:
            engine.stop("d1")


@unittest.skipUnless(PREVIEW_EFFECTS,
                     "Sprint 5 bridge patch not applied yet "
                     "(docs/sprint5-patches/worker-a-patch.md §4)")
class TestPreviewEffectsTier(unittest.TestCase):
    def test_preview_reports_effects_not_idle(self):
        """The Sprint 4 gap: while a candle/fireplace effect runs,
        the preview fell through to idle. With EffectEngine.last_frame
        wired into _preview_frames, the source is 'effects'."""
        sends = []

        def _send(dev, r, g, b):
            sends.append((dev, r, g, b))

        effects = bridge.EffectEngine(_send)
        saved = bridge.effects
        bridge.effects = effects
        try:
            effects.start("d1", "candle")
            self.assertTrue(_wait_until(
                lambda: "d1" in effects.last_frame))
            frames = bridge._preview_frames()
            self.assertIn("d1", frames["effects"])
            self.assertEqual(frames["effects"]["d1"],
                             effects.last_frame["d1"])
            preview = Previewer().build(frames, {}, ["d1"])
            self.assertEqual(preview["source"], "effects")
            self.assertEqual(preview["devices"]["d1"],
                             list(effects.last_frame["d1"]))
        finally:
            effects.stop("d1")
            bridge.effects = saved


if __name__ == "__main__":
    unittest.main()
