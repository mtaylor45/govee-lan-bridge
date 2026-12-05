"""API tests for the Sprint 4 routes (layout, preview, custom scenes,
guest page) — bridge.py integration via Flask's test client.

These tests are BLOCKED on the bridge patch in
``docs/sprint4-bridge-patch.md``: until the coordinator applies it,
``bridge`` has no ``layout_store`` / ``custom_scenes_store`` /
``previewer`` globals and no Sprint 4 routes, so the whole module
skips (it does not fail the suite). Once the patch is applied the
skip lifts and the tests run for real.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridge
from custom_scenes import CustomScenesStore
from layout import LayoutStore
from preview import Previewer

# The Sprint 4 bridge patch (docs/sprint4-bridge-patch.md) adds these
# module globals to bridge.py. Until it is applied, skip the module.
PATCHED = (hasattr(bridge, "layout_store")
           and hasattr(bridge, "custom_scenes_store")
           and hasattr(bridge, "previewer")
           and hasattr(bridge, "_layout_zone_sync"))

GUEST_HTML = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "static", "guest.html")


def _zone_payload(name="Front"):
    return {"name": name}


def _layout_doc(zone_id):
    return {"version": 1,
            "outline": {"type": "rectangle", "width": 100, "height": 60},
            "regions": [{"id": "r-front", "name": "Front", "zone_id": zone_id,
                         "shape": {"type": "rect", "x": 0, "y": 0,
                                   "w": 50, "h": 100}}],
            "lights": {}}


@unittest.skipUnless(PATCHED,
                     "Sprint 4 bridge patch not applied yet "
                     "(docs/sprint4-bridge-patch.md)")
class LayoutApiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        bridge.DATA_DIR = self._tmp.name
        bridge.STORE_PATH = os.path.join(self._tmp.name, "store.json")
        bridge.layout_store = LayoutStore(
            os.path.join(self._tmp.name, "layout.json"),
            zone_sync=bridge._layout_zone_sync)
        bridge.custom_scenes_store = CustomScenesStore(
            os.path.join(self._tmp.name, "custom_scenes.json"))
        bridge.previewer = Previewer()
        bridge.rooms.clear()
        bridge.zones.clear()
        bridge.devices.clear()
        bridge.devices["dev-1"] = {"id": "dev-1", "ip": "127.0.0.1",
                                   "model": "test", "name": "Test 1"}
        bridge.devices["dev-2"] = {"id": "dev-2", "ip": "127.0.0.1",
                                   "model": "test", "name": "Test 2"}
        self.client = bridge.app.test_client()
        self._orig_udp_send = bridge.udp_send
        self._orig_engine_send = bridge.engine._send

    def tearDown(self):
        try:
            bridge.engine.stop()
            bridge.engine._last_frame = {}
            bridge.engine._send = self._orig_engine_send
            bridge.music_sync.stop()
            bridge.music_sync._last_frame = {}
            bridge.music_sync._running = False
            bridge.udp_send = self._orig_udp_send
        finally:
            self._tmp.cleanup()

    def _make_zone(self, name="Front"):
        resp = self.client.post("/api/zones", json=_zone_payload(name))
        self.assertEqual(resp.status_code, 200, resp.get_json())
        return resp.get_json()

    # -- GET / PUT /api/layout --------------------------------------
    def test_get_layout_default(self):
        resp = self.client.get("/api/layout")
        self.assertEqual(resp.status_code, 200)
        doc = resp.get_json()
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["regions"], [])
        self.assertEqual(doc["lights"], {})

    def test_put_layout_round_trip(self):
        zone = self._make_zone()
        resp = self.client.put("/api/layout", json=_layout_doc(zone["id"]))
        self.assertEqual(resp.status_code, 200, resp.get_json())
        doc = resp.get_json()
        self.assertEqual(doc["regions"][0]["zone_id"], zone["id"])
        again = self.client.get("/api/layout")
        self.assertEqual(again.get_json(), doc)

    def test_put_layout_bad_version_is_400(self):
        doc = _layout_doc("zone-1")
        doc["version"] = 2
        resp = self.client.put("/api/layout", json=doc)
        self.assertEqual(resp.status_code, 400)

    def test_put_layout_bad_coords_is_400(self):
        doc = _layout_doc("zone-1")
        doc["lights"] = {"dev-1": {"x": 150, "y": 10, "zone_id": None}}
        resp = self.client.put("/api/layout", json=doc)
        self.assertEqual(resp.status_code, 400)

    def test_put_layout_non_object_is_400(self):
        resp = self.client.put("/api/layout", json=["not", "a", "layout"])
        self.assertEqual(resp.status_code, 400)

    # -- POST /api/layout/lights/<dev>/place ------------------------
    def test_place_inside_region_joins_zone(self):
        zone = self._make_zone()
        self.client.put("/api/layout", json=_layout_doc(zone["id"]))
        resp = self.client.post("/api/layout/lights/dev-1/place",
                                json={"x": 10, "y": 10})
        self.assertEqual(resp.status_code, 200, resp.get_json())
        body = resp.get_json()
        self.assertEqual(body, {"dev_id": "dev-1", "x": 10.0, "y": 10.0,
                                "zone_id": zone["id"],
                                "zone_name": "Front"})
        zones = self.client.get("/api/zones").get_json()
        self.assertIn("dev-1", zones[0]["device_ids"])

    def test_place_outside_leaves_unzoned_but_kept(self):
        zone = self._make_zone()
        self.client.put("/api/layout", json=_layout_doc(zone["id"]))
        self.client.post("/api/layout/lights/dev-1/place",
                         json={"x": 10, "y": 10})
        resp = self.client.post("/api/layout/lights/dev-1/place",
                                json={"x": 90, "y": 10})
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertIsNone(body["zone_id"])
        self.assertIsNone(body["zone_name"])
        zones = self.client.get("/api/zones").get_json()
        self.assertNotIn("dev-1", zones[0]["device_ids"])
        layout = self.client.get("/api/layout").get_json()
        self.assertEqual(layout["lights"]["dev-1"],
                         {"x": 90.0, "y": 10.0, "zone_id": None})

    def test_place_unknown_device_is_404(self):
        resp = self.client.post("/api/layout/lights/nope/place",
                                json={"x": 10, "y": 10})
        self.assertEqual(resp.status_code, 404)

    def test_place_out_of_range_is_400(self):
        for coords in ({"x": 101, "y": 10}, {"x": 10, "y": -1},
                       {"x": "left", "y": 10}, {"y": 10}):
            resp = self.client.post("/api/layout/lights/dev-1/place",
                                    json=coords)
            self.assertEqual(resp.status_code, 400, coords)

    # -- GET /api/layout/zones --------------------------------------
    def test_layout_zones_attach_regions(self):
        zone = self._make_zone()
        other = self._make_zone("Back")
        self.client.put("/api/layout", json=_layout_doc(zone["id"]))
        resp = self.client.get("/api/layout/zones")
        self.assertEqual(resp.status_code, 200)
        by_id = {z["id"]: z for z in resp.get_json()}
        self.assertEqual(by_id[zone["id"]]["region"]["id"], "r-front")
        self.assertIsNone(by_id[other["id"]]["region"])

    # -- GET /api/preview -------------------------------------------
    def test_preview_zero_devices_is_idle(self):
        bridge.devices.clear()
        resp = self.client.get("/api/preview")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(),
                         {"devices": {}, "source": "idle", "frame_id": 0})

    def test_preview_scene_frame_and_frame_id(self):
        bridge.engine._active = {"id": "sunset-glow"}
        bridge.engine._last_frame = {"dev-1": (0, 0, 255),
                                     "dev-2": (255, 0, 0)}
        first = self.client.get("/api/preview").get_json()
        self.assertEqual(first["source"], "scene")
        self.assertEqual(first["devices"],
                         {"dev-1": [0, 0, 255], "dev-2": [255, 0, 0]})
        self.assertEqual(first["frame_id"], 0)
        same = self.client.get("/api/preview").get_json()
        self.assertEqual(same["frame_id"], 0)
        bridge.engine._last_frame = {"dev-1": (0, 255, 0),
                                     "dev-2": (255, 0, 0)}
        changed = self.client.get("/api/preview").get_json()
        self.assertEqual(changed["frame_id"], 1)
        self.assertEqual(changed["devices"]["dev-1"], [0, 255, 0])

    def test_preview_music_sync_beats_scene(self):
        bridge.engine._active = {"id": "sunset-glow"}
        bridge.engine._last_frame = {"dev-1": (0, 0, 255)}
        bridge.music_sync._running = True
        bridge.music_sync._last_frame = {"dev-1": (255, 0, 0)}
        out = self.client.get("/api/preview").get_json()
        self.assertEqual(out["source"], "music_sync")
        self.assertEqual(out["devices"]["dev-1"], [255, 0, 0])

    def test_preview_null_for_missing_device(self):
        bridge.engine._active = {"id": "sunset-glow"}
        bridge.engine._last_frame = {"dev-1": (0, 0, 255)}
        out = self.client.get("/api/preview").get_json()
        self.assertEqual(out["devices"]["dev-2"], None)


@unittest.skipUnless(PATCHED,
                     "Sprint 4 bridge patch not applied yet "
                     "(docs/sprint4-bridge-patch.md)")
class CustomScenesApiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        bridge.DATA_DIR = self._tmp.name
        bridge.STORE_PATH = os.path.join(self._tmp.name, "store.json")
        bridge.layout_store = LayoutStore(
            os.path.join(self._tmp.name, "layout.json"),
            zone_sync=bridge._layout_zone_sync)
        bridge.custom_scenes_store = CustomScenesStore(
            os.path.join(self._tmp.name, "custom_scenes.json"))
        bridge.previewer = Previewer()
        bridge.rooms.clear()
        bridge.zones.clear()
        bridge.devices.clear()
        bridge.devices["dev-1"] = {"id": "dev-1", "ip": "127.0.0.1",
                                   "model": "test", "name": "Test 1"}
        self.client = bridge.app.test_client()
        self._orig_udp_send = bridge.udp_send
        self._orig_engine_send = bridge.engine._send

    def tearDown(self):
        try:
            bridge.engine.stop()
            bridge.engine._last_frame = {}
            bridge.engine._send = self._orig_engine_send
            bridge.music_sync.stop()
            bridge.udp_send = self._orig_udp_send
        finally:
            self._tmp.cleanup()

    def _create_custom(self, **overrides):
        payload = {"name": "Porch Party", "pattern": "chase",
                   "palette": [[255, 30, 30], [255, 255, 255]],
                   "speed": 1.0, "intensity": 0.8, "category": "party"}
        payload.update(overrides)
        resp = self.client.post("/api/scenes", json=payload)
        self.assertEqual(resp.status_code, 201, resp.get_json())
        return resp.get_json()

    def test_scenes_list_includes_customs_flagged(self):
        custom = self._create_custom()
        out = self.client.get("/api/scenes").get_json()
        builtins = [s for s in out if not s.get("custom")]
        customs = [s for s in out if s.get("custom")]
        self.assertEqual(len(builtins), len(bridge.SCENES))
        self.assertEqual(len(customs), 1)
        self.assertEqual(customs[0]["id"], custom["id"])
        self.assertEqual(customs[0]["palette"], ["#ff1e1e", "#ffffff"])

    def test_create_bad_pattern_is_400(self):
        resp = self.client.post("/api/scenes",
                                json={"name": "Bad", "pattern": "disco",
                                      "palette": [[255, 0, 0]]})
        self.assertEqual(resp.status_code, 400)

    def test_create_bad_palette_is_400(self):
        resp = self.client.post("/api/scenes",
                                json={"name": "Bad", "pattern": "chase",
                                      "palette": [[256, 0, 0]]})
        self.assertEqual(resp.status_code, 400)

    def test_create_bad_speed_is_400(self):
        resp = self.client.post("/api/scenes",
                                json={"name": "Bad", "pattern": "chase",
                                      "palette": [[255, 0, 0]],
                                      "speed": 2.0})
        self.assertEqual(resp.status_code, 400)

    def test_update_custom(self):
        custom = self._create_custom()
        resp = self.client.put("/api/scenes/%s" % custom["id"],
                               json={"name": "Porch Party 2"})
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertEqual(resp.get_json()["name"], "Porch Party 2")
        self.assertEqual(resp.get_json()["pattern"], "chase")

    def test_update_builtin_is_404(self):
        resp = self.client.put("/api/scenes/haunted-mansion",
                               json={"name": "Nope"})
        self.assertEqual(resp.status_code, 404)

    def test_delete_custom(self):
        custom = self._create_custom()
        resp = self.client.delete("/api/scenes/%s" % custom["id"])
        self.assertEqual(resp.status_code, 200)
        out = self.client.get("/api/scenes").get_json()
        self.assertNotIn(custom["id"], [s["id"] for s in out])

    def test_delete_builtin_is_404(self):
        resp = self.client.delete("/api/scenes/haunted-mansion")
        self.assertEqual(resp.status_code, 404)
        # The built-in is still listed.
        out = self.client.get("/api/scenes").get_json()
        self.assertIn("haunted-mansion", [s["id"] for s in out])

    def test_start_custom_scene(self):
        custom = self._create_custom()
        bridge.udp_send = lambda *a, **k: None
        bridge.engine._send = lambda *a, **k: None
        resp = self.client.post("/api/scenes/start",
                                json={"scene": custom["id"]})
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertEqual(resp.get_json(), {"ok": True,
                                           "scene": custom["id"]})
        self.assertEqual(bridge.engine.status()["active"], custom["id"])

    def test_start_unknown_scene_is_404(self):
        resp = self.client.post("/api/scenes/start",
                                json={"scene": "no-such-scene"})
        self.assertEqual(resp.status_code, 404)


@unittest.skipUnless(PATCHED,
                     "Sprint 4 bridge patch not applied yet "
                     "(docs/sprint4-bridge-patch.md)")
class GuestAndStatusApiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        bridge.DATA_DIR = self._tmp.name
        bridge.STORE_PATH = os.path.join(self._tmp.name, "store.json")
        bridge.layout_store = LayoutStore(
            os.path.join(self._tmp.name, "layout.json"),
            zone_sync=bridge._layout_zone_sync)
        bridge.custom_scenes_store = CustomScenesStore(
            os.path.join(self._tmp.name, "custom_scenes.json"))
        bridge.previewer = Previewer()
        bridge.rooms.clear()
        bridge.zones.clear()
        bridge.devices.clear()
        self.client = bridge.app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

    @unittest.skipUnless(os.path.exists(GUEST_HTML),
                         "static/guest.html not created yet (UI worker)")
    def test_guest_page(self):
        resp = self.client.get("/guest")
        self.assertEqual(resp.status_code, 200)

    def test_status_includes_layout_and_custom_scenes(self):
        resp = self.client.get("/api/status")
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertIn("layout", body)
        self.assertEqual(body["layout"]["regions"], 0)
        self.assertEqual(body["layout"]["lights"], 0)
        self.assertIn("custom_scenes", body)
        self.assertEqual(body["custom_scenes"], 0)
        self.assertIn("preview", body)
        self.assertEqual(body["preview"]["source"], "idle")


class LayoutBackgroundApiTestCase(LayoutApiTestCase):
    # -- POST / GET / DELETE /api/layout/background -----------------
    def _upload(self, name="house.jpg", payload=b"\xff\xd8\xff\xe0fake-jpeg"):
        return self.client.post(
            "/api/layout/background",
            data={"photo": (io.BytesIO(payload), name)},
            content_type="multipart/form-data")

    def test_get_background_404_when_none(self):
        resp = self.client.get("/api/layout/background")
        self.assertEqual(resp.status_code, 404)

    def test_upload_and_get_round_trip(self):
        resp = self._upload()
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertEqual(resp.get_json()["background"],
                         "layout-background.jpg")
        path = os.path.join(self._tmp.name, "layout-background.jpg")
        self.assertTrue(os.path.isfile(path))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"\xff\xd8\xff\xe0fake-jpeg")
        doc = self.client.get("/api/layout").get_json()
        self.assertEqual(doc["background"], "layout-background.jpg")
        got = self.client.get("/api/layout/background")
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.data, b"\xff\xd8\xff\xe0fake-jpeg")
        self.assertIn("image/jpeg", got.content_type)

    def test_upload_rejects_wrong_extension_and_missing_file(self):
        resp = self._upload(name="house.txt", payload=b"not an image")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/layout/background",
                                data={}, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 400)

    def test_delete_clears_background(self):
        self.assertEqual(self._upload().status_code, 200)
        resp = self.client.delete("/api/layout/background")
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertIsNone(
            self.client.get("/api/layout").get_json()["background"])
        self.assertEqual(
            self.client.get("/api/layout/background").status_code, 404)
        self.assertFalse(os.path.exists(
            os.path.join(self._tmp.name, "layout-background.jpg")))


class ManualDevicesApiTestCase(LayoutApiTestCase):
    # -- manually-added devices persist across restarts -----------
    def test_manual_add_writes_file(self):
        bridge.udp_send = lambda *a, **k: None
        resp = self.client.post("/api/devices/add",
                                json={"ip": "192.168.10.21",
                                      "name": "Porch"})
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertEqual(resp.get_json()["model"], "manual")
        path = os.path.join(self._tmp.name, "manual_devices.json")
        self.assertTrue(os.path.isfile(path))
        with open(path) as fh:
            saved = json.load(fh)
        self.assertEqual(saved, [{"ip": "192.168.10.21",
                                  "name": "Porch"}])

    def test_manual_devices_reload(self):
        bridge.udp_send = lambda *a, **k: None
        with open(os.path.join(self._tmp.name, "manual_devices.json"),
                  "w") as fh:
            json.dump([{"ip": "192.168.10.21", "name": "Porch"},
                       {"ip": "192.168.10.22", "name": "Yard"}], fh)
        bridge.devices.clear()
        restored = bridge._load_manual_devices()
        self.assertEqual(len(restored), 2)
        self.assertIn("192.168.10.21", bridge.devices)
        self.assertEqual(bridge.devices["192.168.10.21"]["name"], "Porch")
        self.assertEqual(bridge.devices["192.168.10.22"]["model"], "manual")

    def test_manual_devices_reload_missing_file_is_empty(self):
        bridge.devices.clear()
        self.assertEqual(bridge._load_manual_devices(), [])
        self.assertEqual(bridge.devices, {})


if __name__ == "__main__":
    unittest.main()
