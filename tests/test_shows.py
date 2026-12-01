"""Tests for shows.py — validation, store, ShowRunner.

Run from the project root:  python3 -m unittest discover -s tests -v

The runner is tested against stub SequenceEngine / Music Assistant
clients kept in this file; the real stores run against temporary
directories, never the real data/ dir.
"""

import os
import sys
import tempfile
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

from sequences import SequencesStore  # noqa: E402
from shows import ShowRunner, ShowsStore, validate_show  # noqa: E402
from transitions import Crossfade  # noqa: E402


def wait_until(predicate, timeout=3.0, interval=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def make_sequence_data(name, bars=4):
    return {
        "name": name, "bpm": 120, "bars": bars, "tags": [], "favorite": False,
        "tracks": [{"id": "track-a", "target_type": "all", "steps": [
            {"start_bar": 0, "bars": bars, "pattern": "chase",
             "palette": ["#ff0000"]}]}],
    }


def make_show_data(items, **overrides):
    show = {"name": "Christmas Eve Show", "loop": True, "items": items,
            "tags": [], "favorite": False}
    show.update(overrides)
    return show


# ---------------------------------------------------------------------------
# stubs
# ---------------------------------------------------------------------------

class StubEngine:
    """SequenceEngine stand-in: the test moves its bar by hand."""

    def __init__(self):
        self.starts = []
        self.stops = 0
        self.bar = 0
        self.sequence_id = None
        self.total_bars = 4
        self._last = {}

    def start(self, sequence, transition=None, loop=True):
        self.starts.append({"sequence": sequence, "transition": transition,
                            "loop": loop})
        self.sequence_id = sequence.get("id")
        self.total_bars = sequence.get("bars", 4)
        self.bar = 0
        self._last = {"dev-1": (10, 20, 30)}

    def stop(self):
        self.stops += 1

    def status(self):
        return {"running": True, "sequence_id": self.sequence_id,
                "bar": self.bar, "beat": 0, "bpm": 120,
                "total_bars": self.total_bars}

    @property
    def last_frame(self):
        return dict(self._last)


class StubMA:
    def __init__(self, connected=True):
        self.connected = connected
        self.played = []
        self.paused = []

    def status(self):
        return {"connected": self.connected}

    def play_media(self, player, uri, name=None):
        self.played.append((player, uri, name))
        return True

    def pause(self, player):
        self.paused.append(player)
        return True


class StubClock:
    bpm = 120.0


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

class TestValidateShow(unittest.TestCase):
    def test_good_show_passes(self):
        cleaned, err = validate_show(make_show_data([
            {"sequence_id": "seq-aaa",
             "song": {"uri": "spotify://playlist/x", "name": "Xmas",
                      "player": "Kitchen"}},
        ]))
        self.assertIsNone(err)
        self.assertTrue(cleaned["loop"])
        self.assertEqual(cleaned["items"][0]["sequence_id"], "seq-aaa")

    def test_missing_name_rejected(self):
        data = make_show_data([{"sequence_id": "seq-aaa"}])
        del data["name"]
        _cleaned, err = validate_show(data)
        self.assertIsNotNone(err)

    def test_missing_items_rejected(self):
        _cleaned, err = validate_show(make_show_data([]))
        self.assertIsNotNone(err)
        _cleaned, err = validate_show({"name": "X"})
        self.assertIsNotNone(err)

    def test_bad_item_rejected(self):
        _cleaned, err = validate_show(make_show_data([{"song": {}}]))
        self.assertIsNotNone(err)
        _cleaned, err = validate_show(make_show_data(["seq-aaa"]))
        self.assertIsNotNone(err)

    def test_song_must_be_a_dict(self):
        _cleaned, err = validate_show(make_show_data([
            {"sequence_id": "seq-aaa", "song": "spotify://x"}]))
        self.assertIsNotNone(err)

    def test_song_fields_all_optional(self):
        cleaned, err = validate_show(make_show_data([
            {"sequence_id": "seq-aaa", "song": {"uri": "spotify://x"}}]))
        self.assertIsNone(err)
        self.assertEqual(cleaned["items"][0]["song"]["uri"], "spotify://x")
        self.assertIsNone(cleaned["items"][0]["song"].get("player"))

    def test_loop_defaults_true(self):
        cleaned, err = validate_show(make_show_data(
            [{"sequence_id": "seq-aaa"}], loop=False))
        self.assertIsNone(err)
        self.assertFalse(cleaned["loop"])


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------

class RunnerTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.sequences = SequencesStore(
            os.path.join(self._tmp.name, "sequences"))
        self.shows = ShowsStore(os.path.join(self._tmp.name, "shows.json"))
        self.seq_a, _ = self.sequences.create(make_sequence_data("A"))
        self.seq_b, _ = self.sequences.create(make_sequence_data("B"))
        self.engine = StubEngine()
        self.ma = StubMA()
        self.runner = ShowRunner(self.engine, self.sequences, self.shows,
                                 self.ma, StubClock())

    def tearDown(self):
        self.runner.stop()
        self._tmp.cleanup()

    def _make_show(self, items, **overrides):
        show, err = self.shows.create(make_show_data(items, **overrides))
        self.assertIsNone(err)
        return show

    def test_start_plays_item_zero(self):
        show = self._make_show([
            {"sequence_id": self.seq_a["id"],
             "song": {"uri": "spotify://playlist/a", "name": "Song A",
                      "player": "Kitchen"}},
            {"sequence_id": self.seq_b["id"],
             "song": {"uri": "spotify://playlist/b", "name": "Song B",
                      "player": "Kitchen"}},
        ])
        self.assertTrue(self.runner.start(show["id"]))
        self.assertEqual(len(self.engine.starts), 1)
        self.assertEqual(self.engine.starts[0]["sequence"]["id"],
                         self.seq_a["id"])
        self.assertFalse(self.engine.starts[0]["loop"])
        self.assertEqual(self.ma.played,
                         [("Kitchen", "spotify://playlist/a", "Song A")])
        status = self.runner.status()
        self.assertTrue(status["running"])
        self.assertEqual(status["item_index"], 0)
        self.assertEqual(status["items_total"], 2)
        self.assertEqual(status["current_sequence_id"], self.seq_a["id"])
        self.assertEqual(status["current_song"], "Song A")
        self.assertIsNone(status["warning"])

    def test_advance_moves_to_next_item_with_crossfade(self):
        show = self._make_show([
            {"sequence_id": self.seq_a["id"],
             "song": {"uri": "spotify://playlist/a", "name": "Song A",
                      "player": "Kitchen"}},
            {"sequence_id": self.seq_b["id"],
             "song": {"uri": "spotify://playlist/b", "name": "Song B",
                      "player": "Kitchen"}},
        ])
        self.runner.start(show["id"])
        self.engine.bar = self.engine.total_bars  # sequence A ends
        self.assertTrue(wait_until(
            lambda: len(self.engine.starts) == 2))
        self.assertEqual(self.engine.starts[1]["sequence"]["id"],
                         self.seq_b["id"])
        self.assertIsInstance(self.engine.starts[1]["transition"], Crossfade)
        self.assertEqual(self.engine.starts[1]["transition"].beats, 2.0)
        self.assertEqual(self.ma.played[-1],
                         ("Kitchen", "spotify://playlist/b", "Song B"))
        self.assertEqual(self.runner.status()["item_index"], 1)
        self.assertEqual(self.runner.status()["current_song"], "Song B")

    def test_loop_wraps_and_counts(self):
        show = self._make_show([
            {"sequence_id": self.seq_a["id"]},
            {"sequence_id": self.seq_b["id"]},
        ], loop=True)
        self.runner.start(show["id"])
        self.engine.bar = self.engine.total_bars
        self.assertTrue(wait_until(
            lambda: self.runner.status()["item_index"] == 1))
        self.engine.bar = self.engine.total_bars
        self.assertTrue(wait_until(
            lambda: self.runner.status()["item_index"] == 0
            and self.runner.status()["loop_count"] == 1))
        self.assertTrue(self.runner.status()["running"])

    def test_no_loop_stops_cleanly_at_end(self):
        show = self._make_show([
            {"sequence_id": self.seq_a["id"]},
            {"sequence_id": self.seq_b["id"]},
        ], loop=False)
        self.runner.start(show["id"])
        self.engine.bar = self.engine.total_bars
        self.assertTrue(wait_until(
            lambda: self.runner.status()["item_index"] == 1))
        self.engine.bar = self.engine.total_bars
        self.assertTrue(wait_until(
            lambda: not self.runner.status()["running"]))
        self.assertGreaterEqual(self.engine.stops, 1)

    def test_missing_sequence_skipped(self):
        show = self._make_show([
            {"sequence_id": "seq-does-not-exist"},
            {"sequence_id": self.seq_b["id"]},
        ])
        self.assertTrue(self.runner.start(show["id"]))
        self.assertEqual(self.engine.starts[0]["sequence"]["id"],
                         self.seq_b["id"])
        self.assertEqual(self.runner.status()["item_index"], 1)
        self.assertIsNotNone(self.runner.status()["warning"])

    def test_missing_sequence_skipped_mid_show(self):
        show = self._make_show([
            {"sequence_id": self.seq_a["id"]},
            {"sequence_id": "seq-does-not-exist"},
            {"sequence_id": self.seq_b["id"]},
        ], loop=False)
        self.runner.start(show["id"])
        self.engine.bar = self.engine.total_bars
        self.assertTrue(wait_until(
            lambda: self.runner.status()["item_index"] == 2))
        self.assertEqual(self.engine.starts[-1]["sequence"]["id"],
                         self.seq_b["id"])
        self.assertIsNotNone(self.runner.status()["warning"])

    def test_all_sequences_missing_stops_with_warning(self):
        show = self._make_show([
            {"sequence_id": "seq-nope-1"},
            {"sequence_id": "seq-nope-2"},
        ])
        self.assertFalse(self.runner.start(show["id"]))
        status = self.runner.status()
        self.assertFalse(status["running"])
        self.assertIsNotNone(status["warning"])
        self.assertEqual(self.engine.starts, [])

    def test_unknown_show_raises(self):
        with self.assertRaises(ValueError):
            self.runner.start("show-nope")

    def test_stop_pauses_player_and_engine(self):
        show = self._make_show([
            {"sequence_id": self.seq_a["id"],
             "song": {"uri": "spotify://playlist/a", "name": "Song A",
                      "player": "Kitchen"}},
        ])
        self.runner.start(show["id"])
        stops_before = self.engine.stops
        self.runner.stop()
        status = self.runner.status()
        self.assertFalse(status["running"])
        self.assertEqual(self.engine.stops, stops_before + 1)
        self.assertEqual(self.ma.paused, ["Kitchen"])
        self.runner.stop()  # idempotent

    def test_ma_disconnected_is_lights_only(self):
        self.ma.connected = False
        show = self._make_show([
            {"sequence_id": self.seq_a["id"],
             "song": {"uri": "spotify://playlist/a", "name": "Song A",
                      "player": "Kitchen"}},
        ])
        self.assertTrue(self.runner.start(show["id"]))
        self.assertEqual(self.engine.starts[0]["sequence"]["id"],
                         self.seq_a["id"])
        self.assertEqual(self.ma.played, [])
        status = self.runner.status()
        self.assertTrue(status["running"])
        self.assertIsNotNone(status["warning"])
        self.assertIn("Music Assistant", status["warning"])

    def test_item_without_song_plays_lights_only(self):
        show = self._make_show([{"sequence_id": self.seq_a["id"]}])
        self.assertTrue(self.runner.start(show["id"]))
        self.assertEqual(self.ma.played, [])
        self.assertIsNone(self.runner.status()["current_song"])


class TestShowsStore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = ShowsStore(os.path.join(self._tmp.name, "shows.json"))

    def tearDown(self):
        self._tmp.cleanup()

    def test_crud_and_duplicate(self):
        show, err = self.store.create(make_show_data(
            [{"sequence_id": "seq-a"}], tags=["christmas"]))
        self.assertIsNone(err)
        self.assertTrue(show["id"].startswith("show-"))
        self.assertEqual(self.store.get(show["id"])["name"],
                         "Christmas Eve Show")
        updated, err = self.store.update(show["id"], {"name": "Renamed"})
        self.assertIsNone(err)
        self.assertEqual(updated["name"], "Renamed")
        dup, err = self.store.duplicate(show["id"])
        self.assertIsNone(err)
        self.assertEqual(dup["name"], "Renamed copy")
        self.assertNotEqual(dup["id"], show["id"])
        self.assertEqual(self.store.tags(), ["christmas"])
        self.assertTrue(self.store.delete(show["id"]))
        self.assertEqual(len(self.store.list()), 1)
        fav = self.store.set_favorite(dup["id"], True)
        self.assertTrue(fav["favorite"])
        # Persisted: a fresh store loads it.
        self.assertIsNotNone(
            ShowsStore(os.path.join(self._tmp.name,
                                    "shows.json")).get(dup["id"]))

    def test_create_invalid_rejected(self):
        show, err = self.store.create(make_show_data([]))
        self.assertIsNone(show)
        self.assertIsNotNone(err)


if __name__ == "__main__":
    unittest.main()
