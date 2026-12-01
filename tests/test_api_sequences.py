"""API smoke tests for sequences, shows, patterns and transitions.

Sprint 2, worker D (bridge.py integration). Uses Flask's test client
against ``bridge.app`` — no lights, no network, no Music Assistant.

Test-data isolation: every test rebinds ``bridge.DATA_DIR`` to a fresh
temporary directory and re-creates ``bridge.sequences_store``,
``bridge.shows_store`` and ``bridge.presets_store`` against it, and
clears ``bridge.rooms`` / ``bridge.zones`` / ``bridge.devices``. The
routes read those module globals at call time, so rebinding works.

Payload-shape note: sequences.py / shows.py (worker A) define the
exact sequence/show document shapes, and they were still being built
in parallel when this file was written. The payloads below follow the
sprint plan ("tracks (one per zone/room), steps with start bar,
duration, pattern, palette, speed, intensity") and the preset
conventions, and ``_create_sequence`` / ``_create_show`` try a short
ordered list of field-name variants, using the first one the store
accepts. If none validates, the test fails naming every shape tried —
that means worker A's schema differs, not that the API is broken.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridge
from presets import PresetsStore
from sequences import SequencesStore
from shows import ShowsStore


def _steps(start_key="start_bar", dur_key="bars", overlap=False):
    steps = [
        {start_key: 0, dur_key: 4, "pattern": "pulse",
         "palette": ["#ff0000", "#00ff00"], "speed": 1.0,
         "intensity": 0.8},
        {start_key: 4, dur_key: 4, "pattern": "chase",
         "palette": ["#0000ff", "#ffffff"], "speed": 1.0,
         "intensity": 0.8},
    ]
    if overlap:
        # Second step starts inside the first (bars 0-4): must be a 400.
        steps[1] = {start_key: 2, dur_key: 4, "pattern": "chase",
                    "palette": ["#0000ff", "#ffffff"], "speed": 1.0,
                    "intensity": 0.8}
    return steps


def _seq_payloads(name="Test Sequence", tags=None, overlap=False):
    """Candidate sequence payloads, most likely shape first."""
    out = []
    for start_key, dur_key in (("start_bar", "bars"),
                               ("start_bar", "duration_bars"),
                               ("start_bar", "duration"),
                               ("start", "bars")):
        out.append({
            "name": name,
            "tracks": [
                {"name": "All", "target_type": "all",
                 "steps": _steps(start_key, dur_key, overlap)},
            ],
            "tags": tags if tags is not None else ["test"],
        })
    return out


def _show_payloads(seq_id, name="Test Show", tags=None):
    """Candidate show payloads, most likely shape first."""
    out = []
    for item in ({"sequence_id": seq_id},
                 {"type": "sequence", "sequence_id": seq_id}):
        out.append({
            "name": name,
            "items": [item],
            "tags": tags if tags is not None else ["test"],
        })
    return out


class SequenceApiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        bridge.DATA_DIR = self._tmp.name
        bridge.sequences_store = SequencesStore(
            os.path.join(self._tmp.name, "sequences"))
        bridge.shows_store = ShowsStore(
            os.path.join(self._tmp.name, "shows.json"))
        bridge.presets_store = PresetsStore(
            os.path.join(self._tmp.name, "presets.json"))
        bridge.rooms.clear()
        bridge.zones.clear()
        bridge.devices.clear()
        self.client = bridge.app.test_client()

    def tearDown(self):
        try:
            bridge.sequence_engine.stop()
            bridge.show_runner.stop()
            bridge.music_sync.stop()
            bridge.engine.stop()
            bridge.effects.stop_all()
        finally:
            self._tmp.cleanup()

    # -- helpers ------------------------------------------------------
    def _create_sequence(self, name="Test Sequence", tags=None,
                         overlap=False):
        """Create a sequence, trying the candidate shapes in order."""
        tried = []
        for payload in _seq_payloads(name, tags, overlap):
            resp = self.client.post("/api/sequences", json=payload)
            if resp.status_code == 201:
                return resp.get_json()
            tried.append(resp.get_json())
        self.fail("no sequence payload shape validated: %r" % (tried,))

    def _create_show(self, seq_id, name="Test Show", tags=None):
        tried = []
        for payload in _show_payloads(seq_id, name, tags):
            resp = self.client.post("/api/shows", json=payload)
            if resp.status_code == 201:
                return resp.get_json()
            tried.append(resp.get_json())
        self.fail("no show payload shape validated: %r" % (tried,))

    # -- sequences: CRUD ----------------------------------------------
    def test_create_sequence_201(self):
        seq = self._create_sequence()
        self.assertTrue(seq["id"].startswith("seq-"))
        self.assertEqual(seq["name"], "Test Sequence")

    def test_create_bad_sequence_overlapping_steps_400(self):
        resp = self.client.post(
            "/api/sequences",
            json=_seq_payloads("Overlapping", overlap=True)[0])
        self.assertEqual(resp.status_code, 400)
        self.assertIn("error", resp.get_json())

    def test_get_list_tags(self):
        seq = self._create_sequence(tags=["christmas", "test"])
        got = self.client.get("/api/sequences/%s" % seq["id"])
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.get_json()["id"], seq["id"])
        listed = self.client.get("/api/sequences")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual([s["id"] for s in listed.get_json()],
                         [seq["id"]])
        tags = self.client.get("/api/sequences/tags")
        self.assertEqual(tags.status_code, 200)
        self.assertIn("christmas", tags.get_json())

    def test_update_sequence(self):
        seq = self._create_sequence()
        resp = self.client.put("/api/sequences/%s" % seq["id"],
                               json={"name": "Renamed"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["name"], "Renamed")

    def test_delete_sequence(self):
        seq = self._create_sequence()
        resp = self.client.delete("/api/sequences/%s" % seq["id"])
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            self.client.get("/api/sequences/%s" % seq["id"]).status_code,
            404)

    def test_unknown_sequence_404(self):
        self.assertEqual(
            self.client.get("/api/sequences/seq-nope").status_code, 404)
        self.assertEqual(
            self.client.post("/api/sequences/seq-nope/play",
                             json={}).status_code, 404)
        self.assertEqual(
            self.client.delete("/api/sequences/seq-nope").status_code,
            404)

    def test_favorite_and_tag_filters(self):
        a = self._create_sequence("Fav One", tags=["party"])
        b = self._create_sequence("Plain Two", tags=["calm"])
        resp = self.client.post(
            "/api/sequences/%s/favorite" % a["id"],
            json={"favorite": True})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["favorite"])
        by_tag = self.client.get("/api/sequences?tag=party")
        self.assertEqual([s["id"] for s in by_tag.get_json()], [a["id"]])
        by_tag = self.client.get("/api/sequences?tag=calm")
        self.assertEqual([s["id"] for s in by_tag.get_json()], [b["id"]])
        favs = self.client.get("/api/sequences?favorite=true")
        self.assertEqual([s["id"] for s in favs.get_json()], [a["id"]])

    def test_duplicate_new_id(self):
        seq = self._create_sequence()
        resp = self.client.post(
            "/api/sequences/%s/duplicate" % seq["id"], json={})
        self.assertEqual(resp.status_code, 201)
        dup = resp.get_json()
        self.assertNotEqual(dup["id"], seq["id"])
        self.assertEqual(dup["name"], seq["name"] + " copy")

    def test_export_import_round_trip(self):
        seq = self._create_sequence()
        exported = self.client.get(
            "/api/sequences/%s/export" % seq["id"])
        self.assertEqual(exported.status_code, 200)
        data = exported.get_json()
        self.assertEqual(data["id"], seq["id"])
        self.client.delete("/api/sequences/%s" % seq["id"])
        imported = self.client.post("/api/sequences/import", json=data)
        self.assertEqual(imported.status_code, 201)
        back = imported.get_json()
        self.assertEqual(back["name"], seq["name"])
        got = self.client.get("/api/sequences/%s" % back["id"])
        self.assertEqual(got.status_code, 200)

    # -- sequences: playback ------------------------------------------
    def test_play_and_status_running(self):
        seq = self._create_sequence()
        resp = self.client.post("/api/sequences/%s/play" % seq["id"],
                                json={})
        self.assertEqual(resp.status_code, 200)
        status = self.client.get("/api/sequences/status").get_json()
        self.assertTrue(status["running"])
        self.assertEqual(status["sequence_id"], seq["id"])
        for field in ("bar", "beat", "bpm"):
            self.assertIn(field, status)
        self.assertEqual(self.client.get("/api/status")
                         .get_json()["sequences"]["sequence_id"],
                         seq["id"])

    def test_stop(self):
        seq = self._create_sequence()
        self.client.post("/api/sequences/%s/play" % seq["id"], json={})
        resp = self.client.post("/api/sequences/stop", json={})
        self.assertEqual(resp.status_code, 200)
        status = self.client.get("/api/sequences/status").get_json()
        self.assertFalse(status["running"])

    def test_stop_by_id(self):
        seq = self._create_sequence()
        self.client.post("/api/sequences/%s/play" % seq["id"], json={})
        resp = self.client.post("/api/sequences/%s/stop" % seq["id"],
                                json={})
        self.assertEqual(resp.status_code, 200)
        status = self.client.get("/api/sequences/status").get_json()
        self.assertFalse(status["running"])

    def test_stop_by_id_unknown_is_404(self):
        resp = self.client.post("/api/sequences/nope/stop", json={})
        self.assertEqual(resp.status_code, 404)

    def test_play_with_crossfade_200(self):
        seq = self._create_sequence()
        resp = self.client.post(
            "/api/sequences/%s/play" % seq["id"],
            json={"transition": {"type": "crossfade", "beats": 2}})
        self.assertEqual(resp.status_code, 200)

    def test_play_with_cut_transition_200(self):
        seq = self._create_sequence()
        resp = self.client.post(
            "/api/sequences/%s/play" % seq["id"],
            json={"transition": {"type": "cut"}})
        self.assertEqual(resp.status_code, 200)

    def test_play_invalid_transition_400(self):
        seq = self._create_sequence()
        for bad in ({"type": "wipe"},
                    {"type": "crossfade", "beats": 9},
                    {"type": "crossfade", "beats": 0},
                    {"type": "crossfade", "beats": "fast"}):
            resp = self.client.post(
                "/api/sequences/%s/play" % seq["id"],
                json={"transition": bad})
            self.assertEqual(resp.status_code, 400, bad)
            self.assertIn("error", resp.get_json())

    def test_scene_start_invalid_transition_400(self):
        resp = self.client.post(
            "/api/scenes/start",
            json={"scene": "classic-christmas",
                  "transition": {"type": "crossfade", "beats": 99}})
        self.assertEqual(resp.status_code, 400)

    # -- patterns -------------------------------------------------------
    def test_patterns_endpoint(self):
        resp = self.client.get("/api/patterns")
        self.assertEqual(resp.status_code, 200)
        patterns = resp.get_json()
        names = [p["name"] for p in patterns]
        self.assertEqual(names, sorted(names))
        for name in ("pulse", "chase", "meteor", "rainbow"):
            self.assertIn(name, names)
        for p in patterns:
            self.assertIn("description", p)
            self.assertIn("flashing", p)
            self.assertIn("beat_driven", p)

    # -- shows ----------------------------------------------------------
    def test_create_show_201(self):
        seq = self._create_sequence()
        show = self._create_show(seq["id"])
        self.assertEqual(show["name"], "Test Show")

    def test_show_crud(self):
        seq = self._create_sequence()
        show = self._create_show(seq["id"])
        got = self.client.get("/api/shows/%s" % show["id"])
        self.assertEqual(got.status_code, 200)
        resp = self.client.put("/api/shows/%s" % show["id"],
                               json={"name": "Renamed Show"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["name"], "Renamed Show")
        self.assertEqual(
            self.client.delete("/api/shows/%s" % show["id"]).status_code,
            200)
        self.assertEqual(
            self.client.get("/api/shows/%s" % show["id"]).status_code,
            404)

    def test_show_start_unknown_404(self):
        resp = self.client.post("/api/shows/show-nope/start", json={})
        self.assertEqual(resp.status_code, 404)

    def test_show_status_not_running(self):
        seq = self._create_sequence()
        show = self._create_show(seq["id"])
        status = self.client.get(
            "/api/shows/%s/status" % show["id"]).get_json()
        self.assertFalse(status["running"])
        self.assertEqual(status["show_id"], show["id"])

    def test_show_start_running_lights_only(self):
        # Music Assistant is not connected in tests, so the song part
        # must degrade to lights-only — the show still runs.
        seq = self._create_sequence()
        show = self._create_show(seq["id"])
        resp = self.client.post("/api/shows/%s/start" % show["id"],
                                json={})
        self.assertEqual(resp.status_code, 200)
        status = self.client.get("/api/shows/status").get_json()
        self.assertTrue(status["running"])
        self.assertEqual(status["show_id"], show["id"])
        self.assertEqual(self.client.get("/api/status")
                         .get_json()["shows"]["show_id"], show["id"])

    def test_show_stop(self):
        seq = self._create_sequence()
        show = self._create_show(seq["id"])
        self.client.post("/api/shows/%s/start" % show["id"], json={})
        resp = self.client.post("/api/shows/stop", json={})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(
            self.client.get("/api/shows/status").get_json()["running"])

    def test_show_start_with_crossfade_200(self):
        seq = self._create_sequence()
        show = self._create_show(seq["id"])
        resp = self.client.post(
            "/api/shows/%s/start" % show["id"],
            json={"transition": {"type": "crossfade", "beats": 2}})
        self.assertEqual(resp.status_code, 200)

    def test_show_with_unknown_sequence_warns_not_500(self):
        # Create the show against a real sequence, then delete the
        # sequence out from under it: the runner must warn, not crash.
        seq = self._create_sequence()
        show = self._create_show(seq["id"])
        self.client.delete("/api/sequences/%s" % seq["id"])
        resp = self.client.post("/api/shows/%s/start" % show["id"],
                                json={})
        self.assertEqual(resp.status_code, 200)
        status = self.client.get("/api/shows/status").get_json()
        self.assertTrue(status.get("warning"),
                        "expected a warning in show status: %r" % (status,))

    # -- existing endpoints still work ----------------------------------
    def test_existing_endpoints(self):
        scenes = self.client.get("/api/scenes")
        self.assertEqual(scenes.status_code, 200)
        self.assertTrue(len(scenes.get_json()) >= 1)
        status = self.client.get("/api/status")
        self.assertEqual(status.status_code, 200)
        body = status.get_json()
        for key in ("devices", "scene", "effects", "rooms", "zones",
                    "sync", "music_sync", "ma", "presets",
                    "sequences", "shows"):
            self.assertIn(key, body, key)


if __name__ == "__main__":
    unittest.main()
