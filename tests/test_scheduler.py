"""Scheduler tests — Sprint 3, worker A (scheduler + show states).

``scheduler.py``: NOAA sunset maths against the published
Purcellville times for 2026-12-01 (sunrise 7:10 AM EST, sunset
4:48 PM EST), entry validation, recurrence / date-range /
override / blackout rules, ``next_run``, the manual hold, the
disarmed flag, and ``tick`` start/stop behaviour through stub
callbacks. No lights, network, or Music Assistant needed.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import datetime
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scheduler import (
    ScheduleStore,
    Scheduler,
    entry_window,
    get_tzinfo,
    sun_time,
    validate_config,
    validate_entry,
    validate_time_spec,
)

TZ = get_tzinfo("America/New_York")


def _dt(year, month, day, hour=0, minute=0):
    return datetime.datetime(year, month, day, hour, minute, tzinfo=TZ)


def _entry(**overrides):
    """A valid entry: every evening 18:00-23:00, show-1."""
    base = {
        "name": "Evenings",
        "enabled": True,
        "show_id": "show-1",
        "start": {"type": "time", "time": "18:00", "offset_min": 0},
        "stop": {"type": "time", "time": "23:00", "offset_min": 0},
        "days": "all",
    }
    base.update(overrides)
    return base


class StubShow:
    """Stand-in for the bridge's show callbacks."""

    def __init__(self):
        self.running = False
        self.starts = []
        self.stops = 0

    def start_show(self, show_id):
        self.starts.append(show_id)
        self.running = True
        return True

    def stop_show(self):
        self.stops += 1
        self.running = False

    def is_running(self):
        return self.running


class SunsetTestCase(unittest.TestCase):
    def test_purcellville_dec_1(self):
        # Published times for Purcellville, VA on 2026-12-01:
        # sunrise 7:10 AM EST, sunset 4:48 PM EST.
        lat, lon = 39.13235, -77.70795
        day = datetime.date(2026, 12, 1)
        sunrise = sun_time("sunrise", day, lat, lon, TZ)
        sunset = sun_time("sunset", day, lat, lon, TZ)
        self.assertIsNotNone(sunrise)
        self.assertIsNotNone(sunset)
        self.assertEqual(sunrise.date(), day)
        self.assertEqual(sunset.date(), day)
        for got, want_h, want_m in ((sunrise, 7, 10), (sunset, 16, 48)):
            diff = abs((got - got.replace(hour=want_h, minute=want_m,
                                          second=0, microsecond=0))
                       .total_seconds())
            self.assertLessEqual(diff, 5 * 60,
                                 "sun time %s is %s, expected ~%02d:%02d"
                                 % (got, got, want_h, want_m))

    def test_sunset_moves_with_season(self):
        lat, lon = 39.13235, -77.70795
        winter = sun_time("sunset", datetime.date(2026, 12, 21),
                          lat, lon, TZ)
        summer = sun_time("sunset", datetime.date(2026, 6, 21),
                          lat, lon, TZ)
        self.assertLess(winter.hour * 60 + winter.minute, 17 * 60)
        self.assertGreater(summer.hour * 60 + summer.minute, 20 * 60)

    def test_sunset_offset(self):
        lat, lon = 39.13235, -77.70795
        day = datetime.date(2026, 12, 1)
        entry = _entry(start={"type": "sunset", "offset_min": -30},
                       stop={"type": "time", "time": "23:00"})
        window = entry_window(entry, day, lat, lon, TZ)
        self.assertIsNotNone(window)
        sunset = sun_time("sunset", day, lat, lon, TZ)
        self.assertEqual(window[0], sunset - datetime.timedelta(minutes=30))

    def test_bad_kind(self):
        with self.assertRaises(ValueError):
            sun_time("noon", datetime.date(2026, 12, 1),
                     39.13235, -77.70795, TZ)


class ValidationTestCase(unittest.TestCase):
    def test_good_entry_defaults(self):
        cleaned = validate_entry(_entry())
        self.assertEqual(cleaned["days"], [0, 1, 2, 3, 4, 5, 6])
        self.assertTrue(cleaned["enabled"])
        self.assertIsNone(cleaned["date_from"])
        self.assertEqual(cleaned["overrides"], [])
        self.assertEqual(cleaned["blackout_dates"], [])

    def test_days_all_and_list(self):
        self.assertEqual(validate_entry(_entry(days="all"))["days"],
                         [0, 1, 2, 3, 4, 5, 6])
        self.assertEqual(validate_entry(_entry(days=[5, 6, 5]))["days"],
                         [5, 6])

    def test_missing_name(self):
        with self.assertRaises(ValueError):
            validate_entry(_entry(name="  "))

    def test_missing_show_id(self):
        with self.assertRaises(ValueError):
            validate_entry(_entry(show_id=""))

    def test_bad_time(self):
        with self.assertRaises(ValueError):
            validate_entry(_entry(start={"type": "time", "time": "25:00"}))
        with self.assertRaises(ValueError):
            validate_entry(_entry(start={"type": "time", "time": "6pm"}))
        with self.assertRaises(ValueError):
            validate_entry(_entry(start={"type": "dawn"}))

    def test_bad_offset(self):
        with self.assertRaises(ValueError):
            validate_entry(_entry(start={"type": "sunset",
                                         "offset_min": 721}))
        with self.assertRaises(ValueError):
            validate_entry(_entry(start={"type": "sunset",
                                         "offset_min": "soon"}))

    def test_bad_days(self):
        with self.assertRaises(ValueError):
            validate_entry(_entry(days=[7]))
        with self.assertRaises(ValueError):
            validate_entry(_entry(days="weekends"))
        with self.assertRaises(ValueError):
            validate_entry(_entry(days=[]))

    def test_bad_dates(self):
        with self.assertRaises(ValueError):
            validate_entry(_entry(date_from="Dec 1"))
        with self.assertRaises(ValueError):
            validate_entry(_entry(date_from="2026-12-10",
                                  date_to="2026-12-01"))
        with self.assertRaises(ValueError):
            validate_entry(_entry(blackout_dates=["2026-13-01"]))

    def test_bad_override(self):
        with self.assertRaises(ValueError):
            validate_entry(_entry(overrides=[{"date": "2026-12-24",
                                              "action": "maybe"}]))
        with self.assertRaises(ValueError):
            validate_entry(_entry(overrides=[{"date": "24 Dec",
                                              "action": "skip"}]))

    def test_partial_update(self):
        cleaned = validate_entry({"name": "New name"}, partial=True)
        self.assertEqual(cleaned, {"name": "New name"})

    def test_time_spec(self):
        self.assertEqual(
            validate_time_spec({"type": "time", "time": "9:05"}),
            {"type": "time", "time": "09:05", "offset_min": 0})
        self.assertEqual(
            validate_time_spec({"type": "sunset", "offset_min": -15}),
            {"type": "sunset", "time": None, "offset_min": -15})

    def test_config(self):
        self.assertEqual(
            validate_config({"latitude": 39.1, "longitude": -77.7,
                             "timezone": "America/New_York"}),
            {"latitude": 39.1, "longitude": -77.7,
             "timezone": "America/New_York"})
        with self.assertRaises(ValueError):
            validate_config({"latitude": 91, "longitude": 0,
                             "timezone": "America/New_York"})
        with self.assertRaises(ValueError):
            validate_config({"latitude": 0, "longitude": 0,
                             "timezone": ""})


class WindowTestCase(unittest.TestCase):
    def test_plain_window(self):
        window = entry_window(_entry(), datetime.date(2026, 12, 1),
                              39.13235, -77.70795, TZ)
        self.assertEqual(window, (_dt(2026, 12, 1, 18, 0),
                                  _dt(2026, 12, 1, 23, 0)))

    def test_overnight_window_rolls_stop(self):
        entry = _entry(start={"type": "time", "time": "22:00"},
                       stop={"type": "time", "time": "02:00"})
        window = entry_window(entry, datetime.date(2026, 12, 1),
                              39.13235, -77.70795, TZ)
        self.assertEqual(window, (_dt(2026, 12, 1, 22, 0),
                                  _dt(2026, 12, 2, 2, 0)))

    def test_weekday_rule(self):
        # 2026-12-05 is a Saturday.
        entry = _entry(days=[0, 1, 2, 3, 4])  # weekdays only
        self.assertIsNone(entry_window(entry, datetime.date(2026, 12, 5),
                                       39.13235, -77.70795, TZ))
        self.assertIsNotNone(entry_window(
            entry, datetime.date(2026, 12, 4), 39.13235, -77.70795, TZ))

    def test_date_range(self):
        entry = _entry(date_from="2026-12-10", date_to="2026-12-20")
        self.assertIsNone(entry_window(entry, datetime.date(2026, 12, 9),
                                       39.13235, -77.70795, TZ))
        self.assertIsNotNone(entry_window(
            entry, datetime.date(2026, 12, 10), 39.13235, -77.70795, TZ))
        self.assertIsNone(entry_window(entry, datetime.date(2026, 12, 21),
                                       39.13235, -77.70795, TZ))

    def test_override_skip(self):
        entry = _entry(overrides=[{"date": "2026-12-01",
                                   "action": "skip"}])
        self.assertIsNone(entry_window(entry, datetime.date(2026, 12, 1),
                                       39.13235, -77.70795, TZ))

    def test_override_start_beats_weekday(self):
        # 2026-12-05 is a Saturday; weekdays-only entry, overridden on.
        entry = _entry(days=[0, 1, 2, 3, 4],
                       overrides=[{"date": "2026-12-05",
                                   "action": "start"}])
        self.assertIsNotNone(entry_window(
            entry, datetime.date(2026, 12, 5), 39.13235, -77.70795, TZ))

    def test_blackout_beats_override_start(self):
        entry = _entry(overrides=[{"date": "2026-12-05",
                                   "action": "start"}],
                       blackout_dates=["2026-12-05"])
        self.assertIsNone(entry_window(entry, datetime.date(2026, 12, 5),
                                       39.13235, -77.70795, TZ))

    def test_blackout_date(self):
        entry = _entry(blackout_dates=["2026-12-01"])
        self.assertIsNone(entry_window(entry, datetime.date(2026, 12, 1),
                                       39.13235, -77.70795, TZ))
        self.assertIsNotNone(entry_window(
            entry, datetime.date(2026, 12, 2), 39.13235, -77.70795, TZ))


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._tmp.name, "schedule.json")
        self.store = ScheduleStore(self.path)

    def tearDown(self):
        self._tmp.cleanup()

    def test_defaults(self):
        self.assertEqual(self.store.config,
                         {"latitude": 39.13235, "longitude": -77.70795,
                          "timezone": "America/New_York"})
        self.assertFalse(self.store.disarmed)
        self.assertIsNone(self.store.manual_hold_until)
        self.assertEqual(self.store.list_entries(), [])

    def test_create_get_update_delete(self):
        entry, err = self.store.create_entry(_entry())
        self.assertIsNone(err)
        self.assertTrue(entry["id"].startswith("sched-"))
        self.assertEqual(self.store.get_entry(entry["id"])["name"],
                         "Evenings")
        updated, err = self.store.update_entry(
            entry["id"], {"name": "Renamed"})
        self.assertIsNone(err)
        self.assertEqual(updated["name"], "Renamed")
        self.assertEqual(updated["show_id"], "show-1")
        self.assertTrue(self.store.delete_entry(entry["id"]))
        self.assertIsNone(self.store.get_entry(entry["id"]))
        self.assertFalse(self.store.delete_entry(entry["id"]))

    def test_create_invalid(self):
        entry, err = self.store.create_entry(_entry(name=""))
        self.assertIsNone(entry)
        self.assertIn("name", err)

    def test_update_unknown(self):
        entry, err = self.store.update_entry("sched-nope",
                                             {"name": "X"})
        self.assertIsNone(entry)
        self.assertEqual(err, "unknown entry")

    def test_update_invalid_merged(self):
        entry, _ = self.store.create_entry(_entry())
        updated, err = self.store.update_entry(
            entry["id"], {"date_from": "2026-12-20",
                          "date_to": "2026-12-01"})
        self.assertIsNone(updated)
        self.assertIn("date_from", err)

    def test_persistence_round_trip(self):
        entry, _ = self.store.create_entry(_entry())
        self.store.set_disarmed(True)
        reloaded = ScheduleStore(self.path)
        self.assertTrue(reloaded.disarmed)
        self.assertEqual(reloaded.get_entry(entry["id"])["show_id"],
                         "show-1")

    def test_corrupt_file_starts_empty(self):
        with open(self.path, "w") as f:
            f.write("{not json")
        reloaded = ScheduleStore(self.path)
        self.assertEqual(reloaded.list_entries(), [])
        self.assertTrue(reloaded.load_errors)

    def test_hold_round_trip(self):
        self.store.set_manual_hold_until(_dt(2026, 12, 2, 18, 0))
        self.assertEqual(self.store.manual_hold_until,
                         "2026-12-02T18:00:00-05:00")
        self.store.clear_hold()
        self.assertIsNone(self.store.manual_hold_until)

    def test_config_update(self):
        cfg = self.store.update_config({"latitude": 40.0})
        self.assertEqual(cfg["latitude"], 40.0)
        self.assertEqual(cfg["timezone"], "America/New_York")
        with self.assertRaises(ValueError):
            self.store.update_config({"latitude": 200})


class SchedulerTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = ScheduleStore(
            os.path.join(self._tmp.name, "schedule.json"))
        self.stub = StubShow()
        self.sched = Scheduler(self.store, self.stub.start_show,
                               self.stub.stop_show, self.stub.is_running)

    def tearDown(self):
        self.sched.stop()
        self._tmp.cleanup()

    def _add(self, **overrides):
        entry, err = self.store.create_entry(_entry(**overrides))
        self.assertIsNone(err)
        return entry

    def test_no_entries_is_noop(self):
        self.assertEqual(self.sched.tick(_dt(2026, 12, 1, 19, 0)), [])
        self.assertEqual(self.sched.next_run(_dt(2026, 12, 1, 19, 0)),
                         None)
        self.assertEqual(self.stub.starts, [])
        self.assertEqual(self.stub.stops, 0)

    def test_tick_starts_inside_window(self):
        self._add()
        actions = self.sched.tick(_dt(2026, 12, 1, 19, 0))
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["action"], "start")
        self.assertEqual(actions[0]["show_id"], "show-1")
        self.assertEqual(self.stub.starts, ["show-1"])

    def test_tick_does_not_restart_running_show(self):
        self._add()
        self.sched.tick(_dt(2026, 12, 1, 19, 0))
        self.assertEqual(self.sched.tick(_dt(2026, 12, 1, 19, 30)), [])
        self.assertEqual(self.stub.starts, ["show-1"])

    def test_tick_does_not_start_before_window(self):
        self._add()
        self.assertEqual(self.sched.tick(_dt(2026, 12, 1, 17, 59)), [])
        self.assertEqual(self.stub.starts, [])

    def test_tick_stops_at_window_end(self):
        self._add()
        self.sched.tick(_dt(2026, 12, 1, 19, 0))
        actions = self.sched.tick(_dt(2026, 12, 1, 23, 0))
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["action"], "stop")
        self.assertFalse(self.stub.running)
        self.assertEqual(self.stub.stops, 1)

    def test_manual_start_does_not_cancel_scheduled_stop(self):
        self._add()
        # The user starts the show by hand at 20:00.
        self.stub.start_show("show-1")
        self.sched.tick(_dt(2026, 12, 1, 20, 0))
        self.assertTrue(self.stub.running)
        # The scheduled 23:00 stop still fires.
        self.sched.tick(_dt(2026, 12, 1, 23, 0))
        self.assertFalse(self.stub.running)
        self.assertEqual(self.stub.stops, 1)

    def test_manual_start_outside_window_is_not_stopped(self):
        self._add()
        # A hand-started show at 14:00, no window active: ticks
        # must not stop it — only a scheduled stop event does.
        self.stub.start_show("show-1")
        self.sched.tick(_dt(2026, 12, 1, 14, 0))
        self.sched.tick(_dt(2026, 12, 1, 14, 1))
        self.assertTrue(self.stub.running)
        self.assertEqual(self.stub.stops, 0)

    def test_manual_stop_sets_hold_until_next_start(self):
        entry = self._add()
        self.sched.tick(_dt(2026, 12, 1, 19, 0))
        self.assertTrue(self.stub.running)
        # The user stops it by hand at 20:00.
        self.stub.stop_show()
        hold = self.sched.manual_stop(_dt(2026, 12, 1, 20, 0))
        self.assertEqual(hold, "2026-12-02T18:00:00-05:00")
        # The scheduler must not restart it for the rest of the window.
        self.assertEqual(self.sched.tick(_dt(2026, 12, 1, 20, 30)), [])
        self.assertEqual(self.stub.starts, ["show-1"])
        # ... but the next evening's start fires.
        self.sched.tick(_dt(2026, 12, 2, 18, 0))
        self.assertEqual(self.stub.starts, ["show-1", "show-1"])
        self.assertIsNone(self.store.manual_hold_until)

    def test_manual_stop_with_no_future_start_sets_no_hold(self):
        self._add(date_from="2026-12-01", date_to="2026-12-01")
        self.assertIsNone(self.sched.manual_stop(_dt(2026, 12, 2, 9, 0)))

    def test_disarmed_suppresses_starts(self):
        self._add()
        self.sched.disable()
        self.assertTrue(self.store.disarmed)
        self.assertEqual(self.sched.tick(_dt(2026, 12, 1, 19, 0)), [])
        self.assertEqual(self.stub.starts, [])
        # Enable clears the disarm; the next tick starts the show.
        self.sched.enable()
        self.assertFalse(self.store.disarmed)
        self.sched.tick(_dt(2026, 12, 1, 19, 30))
        self.assertEqual(self.stub.starts, ["show-1"])

    def test_disabled_entry_never_runs(self):
        self._add(enabled=False)
        self.assertEqual(self.sched.tick(_dt(2026, 12, 1, 19, 0)), [])
        self.assertIsNone(self.sched.next_run(_dt(2026, 12, 1, 12, 0)))

    def test_next_run(self):
        self._add()
        nxt = self.sched.next_run(_dt(2026, 12, 1, 12, 0))
        self.assertEqual(nxt["action"], "start")
        self.assertEqual(nxt["at"], "2026-12-01T18:00:00-05:00")
        self.assertEqual(nxt["show_id"], "show-1")
        nxt = self.sched.next_run(_dt(2026, 12, 1, 19, 0))
        self.assertEqual(nxt["action"], "stop")
        self.assertEqual(nxt["at"], "2026-12-01T23:00:00-05:00")

    def test_next_start_and_next_stop(self):
        # Coordinator addition for the /api/schedule/next top-level
        # fields the UI displays: both are computed independently,
        # so a running show (next event = stop) still reports a
        # next start, and vice versa.
        self._add()
        ns = self.sched.next_start(_dt(2026, 12, 1, 12, 0))
        self.assertEqual(ns["action"], "start")
        self.assertEqual(ns["at"], "2026-12-01T18:00:00-05:00")
        nstop = self.sched.next_stop(_dt(2026, 12, 1, 12, 0))
        self.assertEqual(nstop["action"], "stop")
        self.assertEqual(nstop["at"], "2026-12-01T23:00:00-05:00")
        # Mid-show: next start is tomorrow, next stop is tonight.
        ns = self.sched.next_start(_dt(2026, 12, 1, 19, 0))
        self.assertEqual(ns["at"], "2026-12-02T18:00:00-05:00")
        nstop = self.sched.next_stop(_dt(2026, 12, 1, 19, 0))
        self.assertEqual(nstop["at"], "2026-12-01T23:00:00-05:00")

    def test_next_stop_none_when_no_window(self):
        self._add(date_from="2026-12-01", date_to="2026-12-01")
        self.assertIsNone(self.sched.next_stop(_dt(2026, 12, 2, 9, 0)))
        self.assertIsNone(self.sched.next_start(_dt(2026, 12, 2, 9, 0)))

    def test_next_run_sunset_entry(self):
        self._add(start={"type": "sunset", "offset_min": -30})
        nxt = self.sched.next_run(_dt(2026, 12, 1, 12, 0))
        sunset = sun_time("sunset", datetime.date(2026, 12, 1),
                          39.13235, -77.70795, TZ)
        self.assertEqual(nxt["at"],
                         (sunset - datetime.timedelta(minutes=30))
                         .isoformat())

    def test_next_run_respects_blackout(self):
        self._add(blackout_dates=["2026-12-01"])
        nxt = self.sched.next_run(_dt(2026, 12, 1, 12, 0))
        self.assertEqual(nxt["at"], "2026-12-02T18:00:00-05:00")

    def test_override_stop_fires_stop_without_start(self):
        self._add(overrides=[{"date": "2026-12-01", "action": "stop"}])
        # No start at 18:00...
        self.assertEqual(self.sched.tick(_dt(2026, 12, 1, 18, 30)), [])
        # ...but a hand-started show is stopped at 23:00.
        self.stub.start_show("show-1")
        self.sched.tick(_dt(2026, 12, 1, 22, 0))
        self.assertTrue(self.stub.running)
        self.sched.tick(_dt(2026, 12, 1, 23, 0))
        self.assertFalse(self.stub.running)

    def test_failed_start_not_retried_all_window(self):
        self._add(show_id="show-missing")

        def _fail(show_id):
            return False

        self.sched._start_show = _fail
        self.sched.tick(_dt(2026, 12, 1, 19, 0))
        self.assertEqual(self.sched.tick(_dt(2026, 12, 1, 19, 30)), [])
        # ...but the next evening's window is tried again.
        self.sched.tick(_dt(2026, 12, 2, 18, 0))
        self.assertEqual(self.stub.starts, [])

    def test_active_entry(self):
        self._add()
        self.assertIsNotNone(self.sched.active_entry(_dt(2026, 12, 1, 19, 0)))
        self.assertIsNone(self.sched.active_entry(_dt(2026, 12, 1, 12, 0)))

    def test_overnight_window(self):
        self._add(start={"type": "time", "time": "22:00"},
                  stop={"type": "time", "time": "02:00"})
        self.sched.tick(_dt(2026, 12, 1, 23, 0))
        self.assertEqual(self.stub.starts, ["show-1"])
        self.sched.tick(_dt(2026, 12, 2, 1, 0))
        self.assertTrue(self.stub.running)
        self.sched.tick(_dt(2026, 12, 2, 2, 0))
        self.assertFalse(self.stub.running)

    def test_status(self):
        self._add()
        st = self.sched.status(_dt(2026, 12, 1, 12, 0))
        self.assertEqual(st["entries"], 1)
        self.assertEqual(st["enabled_entries"], 1)
        self.assertFalse(st["disarmed"])
        self.assertIsNone(st["manual_hold_until"])
        self.assertEqual(st["next"]["action"], "start")
        self.assertIsNone(st["active_entry"])
        self.assertFalse(st["running"])  # thread not started

    def test_thread_start_stop(self):
        self._add()
        self.assertTrue(self.sched.start())
        self.assertFalse(self.sched.start())  # already running
        self.assertTrue(self.sched.status()["running"])
        self.sched.stop()
        self.assertFalse(self.sched.status()["running"])


if __name__ == "__main__":
    unittest.main()
