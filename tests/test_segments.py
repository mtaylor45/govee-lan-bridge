"""Tests for segments.py (per-light control) and its bridge routes.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import base64
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import segments as seg  # noqa: E402


class FramingTestCase(unittest.TestCase):
    # Worked examples from docs/segment-control-spike.md §3.
    def test_arm_frame_matches_spike(self):
        self.assertEqual(seg.arm_frame(True).hex(), "bb0001b1010a")
        self.assertEqual(base64.b64encode(seg.arm_frame(True)).decode(),
                         "uwABsQEK")

    def test_colors_frame_matches_spike(self):
        f = seg.colors_frame([(255, 0, 0), (0, 255, 0), (0, 0, 255)])
        self.assertEqual(base64.b64encode(f).decode(),
                         "uwALsAAD/wAAAP8AAAD//A==")

    def test_cmd_razer_envelope(self):
        cmd = seg.cmd_razer(seg.arm_frame(False))
        self.assertEqual(cmd["msg"]["cmd"], "razer")
        raw = base64.b64decode(cmd["msg"]["data"]["pt"])
        self.assertEqual(raw[:5], bytes([0xBB, 0, 1, 0xB1, 0]))

    def test_frame_caps_segment_count(self):
        f = seg.colors_frame([(1, 2, 3)] * 400)
        self.assertEqual(f[5], 255)


def P(**kw):
    return seg.normalise_params(kw)


class RenderTestCase(unittest.TestCase):
    def test_every_effect_returns_n_colours(self):
        for eff in seg.EFFECTS:
            for n in (1, 4, 8, 120):
                for t in (0, 0.37, 5.2, 99.9):
                    out = seg.render(eff, n, t, P(bounce=True))
                    self.assertEqual(len(out), n, (eff, n, t))
                    for c in out:
                        self.assertEqual(len(c), 3)
                        self.assertTrue(all(0 <= v <= 255 for v in c))

    def test_zero_lights(self):
        self.assertEqual(seg.render("chase", 0, 1, P()), [])

    def test_chase_moves_one_light_per_step(self):
        p = P(colors=["#ff0000"], size=1, gap=3, tail=0, speed=1)
        f0 = seg.render("chase", 8, 0, p)
        f1 = seg.render("chase", 8, 1, p)
        self.assertEqual([i for i, c in enumerate(f0) if c != (0, 0, 0)],
                         [0, 4])
        self.assertEqual([i for i, c in enumerate(f1) if c != (0, 0, 0)],
                         [1, 5])

    def test_chase_reverse_runs_the_other_way(self):
        p = P(colors=["#ff0000"], size=1, gap=7, tail=0, speed=1,
              reverse=True)
        f1 = seg.render("chase", 8, 1, p)
        self.assertEqual([i for i, c in enumerate(f1) if c != (0, 0, 0)],
                         [6])

    def test_chase_tail_trails_behind(self):
        p = P(colors=["#ff0000"], size=1, gap=3, tail=2, speed=1)
        f = seg.render("chase", 4, 0, p)
        self.assertEqual(f[0], (255, 0, 0))
        self.assertGreater(f[3][0], f[2][0])   # brighter nearer the head
        self.assertEqual(f[1], (0, 0, 0))

    def test_static_paints_pixels(self):
        p = P(pixels=["#ff0000", "#00ff00"])
        self.assertEqual(seg.render("static", 3, 0, p),
                         [(255, 0, 0), (0, 255, 0), (0, 0, 0)])

    def test_gradient_static_endpoints(self):
        p = P(colors=["#000000", "#ffffff"], speed=0)
        f = seg.render("gradient", 5, 0, p)
        self.assertEqual(f[0], (0, 0, 0))
        self.assertEqual(f[-1], (255, 255, 255))

    def test_comet_bounce_stays_in_range(self):
        p = P(colors=["#ffffff"], size=2, speed=1, bounce=True)
        heads = []
        for step in range(10):
            f = seg.render("comet", 4, step, p)
            heads.append(f.index((255, 255, 255)))
        self.assertEqual(heads[:7], [0, 1, 2, 3, 2, 1, 0])

    def test_theater_spacing(self):
        p = P(colors=["#ffffff"], gap=2, speed=1)
        f = seg.render("theater", 9, 0, p)
        self.assertEqual([i for i, c in enumerate(f) if c != (0, 0, 0)],
                         [0, 3, 6])

    def test_normalise_clamps(self):
        p = P(speed=999, size=0, gap=-4, colors=["nope"], bg=None)
        self.assertEqual(p["speed"], 60.0)
        self.assertEqual(p["size"], 1)
        self.assertEqual(p["gap"], 0)
        self.assertEqual(p["colors"], [(255, 255, 255)])
        self.assertEqual(p["bg"], (0, 0, 0))


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "segments.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_set_get_persist_delete(self):
        st = seg.SegmentConfigStore(self.path)
        cfg, err = st.set("d1", {"kind": "ground", "count": 8})
        self.assertIsNone(err)
        self.assertEqual(cfg["count"], 8)
        self.assertEqual(seg.SegmentConfigStore(self.path).get("d1")["kind"],
                         "ground")
        self.assertTrue(st.delete("d1"))
        self.assertIsNone(seg.SegmentConfigStore(self.path).get("d1"))

    def test_validation(self):
        st = seg.SegmentConfigStore(self.path)
        self.assertIsNotNone(st.set("d", {"kind": "spot", "count": 99})[1])
        self.assertIsNotNone(st.set("d", {"kind": "nope"})[1])
        self.assertIsNotNone(st.set("d", {"kind": "permanent",
                                          "count": "x"})[1])
        cfg, err = st.set("d", {"kind": "permanent", "count": 120})
        self.assertIsNone(err)


class FakeTransport:
    def __init__(self):
        self.sent = []

    def arm(self, ip, on=True):
        self.sent.append(("arm", ip, on))

    def frame(self, ip, colors, gradient=False):
        self.sent.append(("frame", ip, list(colors)))


class EngineTestCase(unittest.TestCase):
    def setUp(self):
        self.cfg = {"a": {"count": 4, "reverse": False},
                    "b": {"count": 2, "reverse": True}}
        self.t = FakeTransport()
        self.now = [100.0]
        self.eng = seg.SegmentEngine(
            self.t, lambda d: {"a": "1.1.1.1", "b": "2.2.2.2"}.get(d),
            self.cfg.get, clock=lambda: self.now[0], start_threads=False)

    def test_play_arms_and_sends_first_frame(self):
        st, err = self.eng.play(["a"], "solid", {"colors": ["#ff0000"]})
        self.assertIsNone(err)
        self.assertIn(("arm", "1.1.1.1", True), self.t.sent)
        self.assertIn(("frame", "1.1.1.1", [(255, 0, 0)] * 4), self.t.sent)
        self.assertEqual(st["a"]["effect"], "solid")

    def test_unconfigured_device_rejected(self):
        _, err = self.eng.play(["zzz"], "solid", {})
        self.assertIn("no light layout", err)

    def test_unknown_effect_rejected(self):
        _, err = self.eng.play(["a"], "warp", {})
        self.assertIn("unknown effect", err)

    def test_chain_splits_one_frame_and_honours_reverse(self):
        p = {"colors": ["#ff0000"], "size": 1, "gap": 5, "tail": 0,
             "speed": 1}
        self.eng.play(["a", "b"], "chase", p, chain=True)
        run = next(iter(self.eng._runs.values()))
        frames = self.eng.frames_for(run, 4)   # head at chained index 4
        self.assertEqual(frames["a"], [(0, 0, 0)] * 4)
        # index 4 is b's first logical light; b is reversed physically.
        self.assertEqual(frames["b"], [(0, 0, 0), (255, 0, 0)])

    def test_release_disarms_and_clears(self):
        self.eng.play(["a"], "solid", {})
        self.t.sent.clear()
        self.assertTrue(self.eng.release("a"))
        self.assertEqual(self.t.sent, [("arm", "1.1.1.1", False)])
        self.assertEqual(self.eng.status(), {})
        self.assertFalse(self.eng.release("a"))

    def test_new_run_takes_device_from_old_run(self):
        self.eng.play(["a", "b"], "chase", {}, chain=True)
        self.eng.play(["a"], "solid", {})
        st = self.eng.status()
        self.assertEqual(st["a"]["effect"], "solid")
        self.assertEqual(st["b"]["devices"], ["b"])

    def test_rearm_after_interval(self):
        self.eng.play(["a"], "chase", {})
        run = next(iter(self.eng._runs.values()))
        self.t.sent.clear()
        self.now[0] += 1
        self.eng._tick(run)
        self.assertFalse(any(s[0] == "arm" for s in self.t.sent))
        self.now[0] += 5
        self.eng._tick(run)
        self.assertTrue(any(s[0] == "arm" for s in self.t.sent))

    def test_last_frame_is_average(self):
        self.eng.paint("a", ["#ff0000", "#ff0000", "#000000", "#000000"])
        self.assertEqual(self.eng.last_frame["a"], (127, 0, 0))


class ApiTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import bridge
        cls.bridge = bridge

    def setUp(self):
        b = self.bridge
        self.tmp = tempfile.TemporaryDirectory()
        self._old_store = b.segment_store
        b.segment_store = seg.SegmentConfigStore(
            os.path.join(self.tmp.name, "segments.json"))
        self.transport = FakeTransport()
        self._old_engine = b.segment_engine
        b.segment_engine = seg.SegmentEngine(
            self.transport, b._device_ip, b.segment_store.get,
            start_threads=False)
        self._old_udp = b.udp_send
        self.udp = []
        b.udp_send = lambda ip, payload, **kw: self.udp.append((ip, payload))
        with b.devices_lock:
            self._old_devices = dict(b.devices)
            b.devices.clear()
            b.devices["dev1"] = {"id": "dev1", "ip": "10.0.0.5",
                                 "model": "H706A", "name": "Roof"}
        self.client = b.app.test_client()

    def tearDown(self):
        b = self.bridge
        b.segment_store = self._old_store
        b.segment_engine = self._old_engine
        b.udp_send = self._old_udp
        with b.devices_lock:
            b.devices.clear()
            b.devices.update(self._old_devices)
        self.tmp.cleanup()

    def test_devices_include_segment_fields(self):
        d = self.client.get("/api/devices").get_json()[0]
        self.assertIsNone(d["segments"])
        self.assertEqual(d["segment_hint"], "permanent")

    def test_config_play_stop_flow(self):
        r = self.client.put("/api/devices/dev1/segments/config",
                            json={"kind": "permanent", "count": 120})
        self.assertEqual(r.status_code, 200)
        r = self.client.post("/api/segments/play", json={
            "device_ids": ["dev1"], "effect": "chase",
            "params": {"colors": ["#ff0000", "#00ff00"]}})
        self.assertEqual(r.status_code, 200, r.get_json())
        st = self.client.get("/api/segments").get_json()
        self.assertEqual(st["status"]["dev1"]["effect"], "chase")
        self.assertIn("chase", st["effects"])
        # A whole-device colour hands the light back.
        self.client.post("/api/devices/dev1/color",
                         json={"r": 1, "g": 2, "b": 3})
        self.assertEqual(self.client.get("/api/segments").get_json()
                         ["status"], {})

    def test_play_unconfigured_is_400(self):
        r = self.client.post("/api/segments/play", json={
            "device_ids": ["dev1"], "effect": "chase"})
        self.assertEqual(r.status_code, 400)

    def test_bad_config_is_400_and_unknown_device_404(self):
        r = self.client.put("/api/devices/dev1/segments/config",
                            json={"kind": "spot", "count": 500})
        self.assertEqual(r.status_code, 400)
        r = self.client.put("/api/devices/nope/segments/config",
                            json={"kind": "spot", "count": 4})
        self.assertEqual(r.status_code, 404)

    def test_paint_and_identify(self):
        self.client.put("/api/devices/dev1/segments/config",
                        json={"kind": "spot", "count": 4})
        r = self.client.post("/api/devices/dev1/segments/paint",
                             json={"pixels": ["#ff0000"] * 4})
        self.assertEqual(r.status_code, 200)
        r = self.client.post("/api/devices/dev1/segments/identify")
        self.assertEqual(r.status_code, 200)
        px = r.get_json()["status"]["dev1"]["params"]["pixels"]
        self.assertEqual(px[0], "#ff0000")
        self.assertEqual(px[-1], "#0000ff")

    def test_emergency_stop_ends_segment_runs(self):
        self.client.put("/api/devices/dev1/segments/config",
                        json={"kind": "spot", "count": 4})
        self.client.post("/api/segments/play", json={
            "device_ids": ["dev1"], "effect": "rainbow"})
        self.client.post("/api/emergency-stop")
        self.assertEqual(self.bridge.segment_engine.status(), {})


if __name__ == "__main__":
    unittest.main()
