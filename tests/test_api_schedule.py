"""API tests for the schedule and show-state endpoints — Sprint 3,
worker A (scheduler + show states).

Drives ``bridge.app`` through Flask's test client: no lights,
network, or Music Assistant. Test-data isolation follows
``test_api_sequences.py``: every test rebinds ``bridge.DATA_DIR``
to a fresh temporary directory and re-creates
``bridge.schedule_store`` / ``bridge.scheduler`` /
``bridge.show_state`` against it, and clears ``bridge.devices``.
The scheduler's callbacks are stubs that record starts/stops
without touching engines; the state machine is built without
light callbacks, so state transitions never send UDP.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import datetime
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridge
from scheduler import ScheduleStore, Scheduler, get_tzinfo, sun_time
from show_state import ShowStateMachine

TZ = get_tzinfo("America/New_York")


def _entry_payload(**overrides):
    payload = {
        "name": "December evenings",
        "show_id": "show-1",
        "start": {"type": "sunset", "offset_min": -30},
        "stop": {"type": "time", "time": "23:00"},
        "days": "all",
        "date_from": "2026-12-01",
        "date_to": "2026-12-31",
    }
    payload.update(overrides)
    return payload


class StubShow:
    """Scheduler callbacks that never touch the bridge engines."""

    def __init__(self):
        self.starts = []
        self.stops = 0
        self.running = False

    def start_show(self, show_id):
        self.starts.append(show_id)
        self.running = True
        return True

    def stop_show(self):
        self.stops += 1
        self.running = False

    def is_running(self):
        return self.running


class ScheduleApiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        bridge.DATA_DIR = self._tmp.name
        bridge.schedule_store = ScheduleStore(
            os.path.join(self._tmp.name, "schedule.json"))
        self.stub = StubShow()
        bridge.scheduler = Scheduler(bridge.schedule_store,
                                     self.stub.start_show,
                                     self.stub.stop_show,
                                     self.stub.is_running)
        bridge.show_state = ShowStateMachine()
        bridge.devices.clear()
        bridge.rooms.clear()
        bridge.zones.clear()
        self.client = bridge.app.test_client()

    def tearDown(self):
        try:
            bridge.sequence_engine.stop()
            bridge.show_runner.stop()
            bridge.music_sync.stop()
            bridge.engine.stop()
            bridge.effects.stop_all()
            bridge.scheduler.stop()
        finally:
            self._tmp.cleanup()

    # -- helpers ------------------------------------------------------
    def _create_entry(self, **overrides):
        resp = self.client.post("/api/schedule",
                                json=_entry_payload(**overrides))
        self.assertEqual(resp.status_code, 201, resp.get_json())
        return resp.get_json()

    # -- schedule CRUD --------------------------------------------------
    def test_schedule_empty(self):
        resp = self.client.get("/api/schedule")
        self.assertEqual(resp.status_code, 200)
        doc = resp.get_json()
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["entries"], [])
        self.assertFalse(doc["disarmed"])
        self.assertIsNone(doc["manual_hold_until"])
        self.assertEqual(doc["config"]["timezone"], "America/New_York")

    def test_create_entry(self):
        entry = self._create_entry()
        self.assertTrue(entry["id"].startswith("sched-"))
        self.assertEqual(entry["start"]["type"], "sunset")
        self.assertEqual(entry["start"]["offset_min"], -30)
        self.assertEqual(entry["days"], [0, 1, 2, 3, 4, 5, 6])

    def test_create_invalid_is_400(self):
        resp = self.client.post("/api/schedule",
                                json=_entry_payload(name=""))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("name", resp.get_json()["error"])
        resp = self.client.post(
            "/api/schedule",
            json=_entry_payload(start={"type": "time", "time": "99:99"}))
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/schedule", json={"name": "x"})
        self.assertEqual(resp.status_code, 400)

    def test_get_update_delete_entry(self):
        entry = self._create_entry()
        eid = entry["id"]
        resp = self.client.get("/api/schedule/%s" % eid)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["name"], "December evenings")
        resp = self.client.put("/api/schedule/%s" % eid,
                               json={"name": "Renamed"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["name"], "Renamed")
        resp = self.client.put("/api/schedule/%s" % eid,
                               json={"stop": {"type": "time",
                                             "time": "25:00"}})
        self.assertEqual(resp.status_code, 400)
        resp = self.client.delete("/api/schedule/%s" % eid)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"ok": True})
        resp = self.client.get("/api/schedule/%s" % eid)
        self.assertEqual(resp.status_code, 404)

    def test_unknown_entry_is_404(self):
        self.assertEqual(
            self.client.get("/api/schedule/sched-nope").status_code, 404)
        self.assertEqual(
            self.client.put("/api/schedule/sched-nope",
                            json={"name": "X"}).status_code, 404)
        self.assertEqual(
            self.client.delete("/api/schedule/sched-nope").status_code, 404)

    def test_next_no_entries(self):
        resp = self.client.get("/api/schedule/next")
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.get_json()["next"])
        self.assertFalse(resp.get_json()["disarmed"])

    def test_next_with_entry(self):
        self._create_entry()
        resp = self.client.get("/api/schedule/next")
        self.assertEqual(resp.status_code, 200)
        nxt = resp.get_json()["next"]
        self.assertIsNotNone(nxt)
        self.assertEqual(nxt["action"], "start")
        self.assertEqual(nxt["show_id"], "show-1")
        self.assertIn("T", nxt["at"])

    def test_enable_disable(self):
        resp = self.client.post("/api/schedule/disable")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["disarmed"])
        self.assertTrue(bridge.schedule_store.disarmed)
        resp = self.client.post("/api/schedule/enable")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.get_json()["disarmed"])
        self.assertIsNone(resp.get_json()["manual_hold_until"])
        self.assertFalse(bridge.schedule_store.disarmed)

    def test_enable_clears_hold(self):
        self._create_entry()
        bridge.scheduler.manual_stop(
            datetime.datetime(2026, 12, 1, 20, 0, tzinfo=TZ))
        self.assertIsNotNone(bridge.schedule_store.manual_hold_until)
        resp = self.client.post("/api/schedule/enable")
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(bridge.schedule_store.manual_hold_until)

    # -- show state -------------------------------------------------------
    def test_show_state_get(self):
        resp = self.client.get("/api/show-state")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["state"], "off")

    def test_show_state_legal_moves(self):
        for target in ("attract", "show", "attract", "off"):
            resp = self.client.post("/api/show-state",
                                    json={"state": target})
            self.assertEqual(resp.status_code, 200, resp.get_json())
            self.assertEqual(resp.get_json()["state"], target)

    def test_show_state_bad_values_are_400(self):
        for bad in ({"state": "dancing"}, {"state": ""}, {}, {"state": 3}):
            resp = self.client.post("/api/show-state", json=bad)
            self.assertEqual(resp.status_code, 400, bad)
        # State unchanged after the bad requests.
        self.assertEqual(self.client.get("/api/show-state")
                         .get_json()["state"], "off")

    def test_show_state_same_state_is_ok(self):
        resp = self.client.post("/api/show-state", json={"state": "off"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["state"], "off")

    # -- status -------------------------------------------------------------
    def test_status_includes_schedule_and_show_state(self):
        self._create_entry()
        resp = self.client.get("/api/status")
        self.assertEqual(resp.status_code, 200)
        doc = resp.get_json()
        self.assertIn("schedule", doc)
        self.assertIn("show_state", doc)
        self.assertEqual(doc["schedule"]["entries"], 1)
        self.assertEqual(doc["schedule"]["next"]["action"], "start")
        self.assertEqual(doc["show_state"]["state"], "off")

    # -- wiring: stops record a manual hold ---------------------------------
    def test_sequence_stop_records_manual_hold(self):
        # No date range, so the next start exists whenever the suite runs.
        self._create_entry(date_from=None, date_to=None)
        # Drive the scheduler into the window so a hold has a next start.
        bridge.scheduler.tick(
            datetime.datetime(2026, 12, 1, 19, 0, tzinfo=TZ))
        self.assertEqual(self.stub.starts, ["show-1"])
        before = datetime.datetime.now(TZ)
        resp = self.client.post("/api/sequences/stop")
        self.assertEqual(resp.status_code, 200)
        hold = bridge.schedule_store.manual_hold_until
        self.assertIsNotNone(hold)
        hold_dt = datetime.datetime.fromisoformat(hold)
        # The hold is the next scheduled start after the real now:
        # sunset minus 30 minutes on its date, whenever that is.
        self.assertGreater(hold_dt, before)
        sunset = sun_time("sunset", hold_dt.date(),
                          39.13235, -77.70795, TZ)
        self.assertEqual(hold_dt,
                         sunset - datetime.timedelta(minutes=30))

    def test_show_stop_records_manual_hold(self):
        self._create_entry(date_from=None, date_to=None)
        bridge.scheduler.tick(
            datetime.datetime(2026, 12, 1, 19, 0, tzinfo=TZ))
        before = datetime.datetime.now(TZ)
        resp = self.client.post("/api/shows/stop")
        self.assertEqual(resp.status_code, 200)
        hold = bridge.schedule_store.manual_hold_until
        self.assertIsNotNone(hold)
        hold_dt = datetime.datetime.fromisoformat(hold)
        self.assertGreater(hold_dt, before)
        sunset = sun_time("sunset", hold_dt.date(),
                          39.13235, -77.70795, TZ)
        self.assertEqual(hold_dt,
                         sunset - datetime.timedelta(minutes=30))

    def test_stop_routes_still_return_ok_with_no_schedule(self):
        self.assertEqual(self.client.post("/api/sequences/stop")
                         .status_code, 200)
        self.assertEqual(self.client.post("/api/shows/stop")
                         .status_code, 200)
        self.assertEqual(self.client.post("/api/music-sync/stop")
                         .status_code, 200)
        self.assertEqual(self.client.post("/api/scenes/stop")
                         .status_code, 200)


if __name__ == "__main__":
    unittest.main()
