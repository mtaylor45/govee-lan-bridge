"""Tests for sequences.py — validation, migration, store CRUD.

Run from the project root:  python3 -m unittest discover -s tests -v

If the real patterns.py module is not present yet (worker B builds
it in parallel), a minimal stub implementing the patterns contract
is installed in sys.modules for local verification only.
"""

import json
import os
import sys
import tempfile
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

from sequences import SequencesStore, validate_sequence  # noqa: E402


def make_sequence(**overrides):
    seq = {
        "name": "Christmas Opener",
        "bpm": 120,
        "bars": 32,
        "tags": ["christmas"],
        "favorite": False,
        "tracks": [
            {"id": "track-a", "target_type": "zone", "target_id": "zone-1",
             "offset_beats": 0, "mirror_of": None, "mirror_mode": "reverse",
             "alternate": False,
             "steps": [
                 {"start_bar": 0, "bars": 8, "pattern": "chase",
                  "palette": ["#ff0000", "#00ff00"], "speed": 1.0,
                  "intensity": 0.8, "params": {}},
                 {"start_bar": 8, "bars": 8, "pattern": "pulse",
                  "palette": ["#0000ff"], "speed": 1.0,
                  "intensity": 0.8, "params": {}},
             ]},
        ],
    }
    seq.update(overrides)
    return seq


class TestValidateSequence(unittest.TestCase):
    def test_good_sequence_passes(self):
        cleaned, err = validate_sequence(make_sequence())
        self.assertIsNone(err)
        self.assertEqual(cleaned["name"], "Christmas Opener")
        self.assertEqual(cleaned["version"], 1)
        self.assertEqual(cleaned["bars"], 32)
        self.assertEqual(len(cleaned["tracks"]), 1)
        self.assertEqual(len(cleaned["tracks"][0]["steps"]), 2)

    def test_missing_name_rejected(self):
        data = make_sequence()
        del data["name"]
        _cleaned, err = validate_sequence(data)
        self.assertIsNotNone(err)
        self.assertIn("name", err)

    def test_blank_name_rejected(self):
        _cleaned, err = validate_sequence(make_sequence(name="   "))
        self.assertIsNotNone(err)

    def test_overlapping_steps_rejected(self):
        data = make_sequence()
        data["tracks"][0]["steps"] = [
            {"start_bar": 0, "bars": 8, "pattern": "chase",
             "palette": ["#ff0000"]},
            {"start_bar": 4, "bars": 8, "pattern": "pulse",
             "palette": ["#00ff00"]},
        ]
        _cleaned, err = validate_sequence(data)
        self.assertIsNotNone(err)
        self.assertIn("track-a", err)
        self.assertIn("4", err)

    def test_adjacent_steps_allowed(self):
        data = make_sequence()
        data["tracks"][0]["steps"] = [
            {"start_bar": 0, "bars": 8, "pattern": "chase",
             "palette": ["#ff0000"]},
            {"start_bar": 8, "bars": 8, "pattern": "pulse",
             "palette": ["#00ff00"]},
        ]
        _cleaned, err = validate_sequence(data)
        self.assertIsNone(err)

    def test_fractional_start_bar_on_beat_grid_passes(self):
        # Timeline drags snap to whole beats (0.25 bar), so a step
        # may start mid-bar; the engine activates it at that beat.
        data = make_sequence()
        data["tracks"][0]["steps"] = [
            {"start_bar": 0, "bars": 4, "pattern": "chase",
             "palette": ["#ff0000"]},
            {"start_bar": 4.5, "bars": 4, "pattern": "pulse",
             "palette": ["#00ff00"]},
        ]
        cleaned, err = validate_sequence(data)
        self.assertIsNone(err)
        self.assertEqual(cleaned["tracks"][0]["steps"][1]["start_bar"], 4.5)

    def test_off_grid_start_bar_rejected(self):
        data = make_sequence()
        data["tracks"][0]["steps"] = [
            {"start_bar": 0.3, "bars": 4, "pattern": "chase",
             "palette": ["#ff0000"]},
        ]
        _cleaned, err = validate_sequence(data)
        self.assertIsNotNone(err)
        self.assertIn("start_bar", err)

    def test_fractional_overlap_rejected(self):
        data = make_sequence()
        data["tracks"][0]["steps"] = [
            {"start_bar": 0, "bars": 4, "pattern": "chase",
             "palette": ["#ff0000"]},
            {"start_bar": 3.5, "bars": 4, "pattern": "pulse",
             "palette": ["#00ff00"]},
        ]
        _cleaned, err = validate_sequence(data)
        self.assertIsNotNone(err)
        self.assertIn("overlap", err)

    def test_bars_derived_rounds_up_past_mid_bar_end(self):
        data = make_sequence()
        data["tracks"][0]["steps"] = [
            {"start_bar": 0, "bars": 4, "pattern": "chase",
             "palette": ["#ff0000"]},
            {"start_bar": 4.5, "bars": 4, "pattern": "pulse",
             "palette": ["#00ff00"]},
        ]
        del data["bars"]
        cleaned, err = validate_sequence(data)
        self.assertIsNone(err)
        # Last step ends at bar 8.5, so the sequence is 9 bars.
        self.assertEqual(cleaned["bars"], 9)

    def test_bad_pattern_rejected(self):
        data = make_sequence()
        data["tracks"][0]["steps"][0]["pattern"] = "not-a-pattern"
        _cleaned, err = validate_sequence(data)
        self.assertIsNotNone(err)
        self.assertIn("pattern", err)

    def test_bad_version_rejected(self):
        _cleaned, err = validate_sequence(make_sequence(version=2))
        self.assertIsNotNone(err)
        self.assertIn("version", err)

    def test_version_zero_accepted_as_v1(self):
        cleaned, err = validate_sequence(make_sequence(version=0))
        self.assertIsNone(err)
        self.assertEqual(cleaned["version"], 1)

    def test_missing_version_accepted_as_v1(self):
        data = make_sequence()
        data.pop("version", None)
        cleaned, err = validate_sequence(data)
        self.assertIsNone(err)
        self.assertEqual(cleaned["version"], 1)

    def test_mirror_of_unknown_track_rejected(self):
        data = make_sequence()
        data["tracks"].append(
            {"id": "track-b", "target_type": "zone", "target_id": "zone-2",
             "mirror_of": "track-nope", "steps": []})
        _cleaned, err = validate_sequence(data)
        self.assertIsNotNone(err)
        self.assertIn("mirror_of", err)

    def test_mirror_of_self_rejected(self):
        data = make_sequence()
        data["tracks"][0]["mirror_of"] = "track-a"
        _cleaned, err = validate_sequence(data)
        self.assertIsNotNone(err)

    def test_mirror_of_valid_track_passes(self):
        data = make_sequence()
        data["tracks"].append(
            {"id": "track-b", "target_type": "zone", "target_id": "zone-2",
             "mirror_of": "track-a", "mirror_mode": "invert", "steps": []})
        cleaned, err = validate_sequence(data)
        self.assertIsNone(err)
        self.assertEqual(cleaned["tracks"][1]["mirror_of"], "track-a")

    def test_bars_shorter_than_steps_rejected(self):
        _cleaned, err = validate_sequence(make_sequence(bars=4))
        self.assertIsNotNone(err)
        self.assertIn("bars", err)

    def test_bars_derived_when_absent(self):
        data = make_sequence()
        del data["bars"]
        cleaned, err = validate_sequence(data)
        self.assertIsNone(err)
        # Last step ends at bar 16.
        self.assertEqual(cleaned["bars"], 16)

    def test_bars_never_below_one(self):
        data = make_sequence()
        data["tracks"][0]["steps"] = []
        del data["bars"]
        cleaned, err = validate_sequence(data)
        self.assertIsNone(err)
        self.assertEqual(cleaned["bars"], 1)

    def test_speed_and_intensity_clamped(self):
        data = make_sequence()
        data["tracks"][0]["steps"][0]["speed"] = 99
        data["tracks"][0]["steps"][0]["intensity"] = -5
        cleaned, err = validate_sequence(data)
        self.assertIsNone(err)
        self.assertEqual(cleaned["tracks"][0]["steps"][0]["speed"], 2.0)
        self.assertEqual(cleaned["tracks"][0]["steps"][0]["intensity"], 0.1)

    def test_bad_target_type_rejected(self):
        data = make_sequence()
        data["tracks"][0]["target_type"] = "house"
        _cleaned, err = validate_sequence(data)
        self.assertIsNotNone(err)

    def test_no_tracks_rejected(self):
        _cleaned, err = validate_sequence(make_sequence(tracks=[]))
        self.assertIsNotNone(err)

    def test_gaps_between_steps_allowed(self):
        data = make_sequence()
        data["tracks"][0]["steps"] = [
            {"start_bar": 0, "bars": 4, "pattern": "chase",
             "palette": ["#ff0000"]},
            {"start_bar": 12, "bars": 4, "pattern": "pulse",
             "palette": ["#00ff00"]},
        ]
        cleaned, err = validate_sequence(data)
        self.assertIsNone(err)
        self.assertEqual(cleaned["bars"], 32)  # explicit bars kept


class TestMigrationAndLoad(unittest.TestCase):
    def _write(self, directory, filename, payload):
        path = os.path.join(directory, filename)
        with open(path, "w") as f:
            json.dump(payload, f)
        return path

    def test_v0_file_loads_as_v1_with_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            legacy = {
                "id": "seq-old0001",
                "name": "Legacy",
                "tracks": [
                    {"id": "track-a", "target_type": "all",
                     "steps": [{"start_bar": 0, "bars": 4,
                                "pattern": "pulse",
                                "palette": ["#ffffff"]}]},
                ],
                "created": "2026-01-01T00:00:00",
                "updated": "2026-01-01T00:00:00",
            }
            self._write(d, "seq-old0001.json", legacy)
            store = SequencesStore(d)
            self.assertEqual(store.load_errors, [])
            seq = store.get("seq-old0001")
            self.assertIsNotNone(seq)
            self.assertEqual(seq["version"], 1)
            self.assertIsNone(seq["bpm"])
            self.assertEqual(seq["tags"], [])
            self.assertFalse(seq["favorite"])
            self.assertEqual(seq["tracks"][0]["offset_beats"], 0)
            self.assertIsNone(seq["tracks"][0]["mirror_of"])
            self.assertEqual(seq["tracks"][0]["mirror_mode"], "reverse")
            self.assertFalse(seq["tracks"][0]["alternate"])
            self.assertEqual(seq["tracks"][0]["steps"][0]["params"], {})
            self.assertEqual(seq["bars"], 4)

    def test_version_2_file_skipped_with_load_error(self):
        with tempfile.TemporaryDirectory() as d:
            bad = make_sequence(version=2)
            bad["id"] = "seq-new0001"
            self._write(d, "seq-new0001.json", bad)
            good = make_sequence()
            good["id"] = "seq-good001"
            self._write(d, "seq-good001.json", good)
            store = SequencesStore(d)
            self.assertEqual(len(store.load_errors), 1)
            self.assertIn("version", store.load_errors[0])
            self.assertIsNone(store.get("seq-new0001"))
            # The good file still loads.
            self.assertEqual(len(store.list()), 1)

    def test_corrupt_file_skipped_with_load_error(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "seq-bad0001.json"), "w") as f:
                f.write("{not json")
            store = SequencesStore(d)
            self.assertEqual(len(store.load_errors), 1)
            self.assertEqual(store.list(), [])


class TestSequencesStore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = SequencesStore(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_create_and_get(self):
        seq, err = self.store.create(make_sequence())
        self.assertIsNone(err)
        self.assertTrue(seq["id"].startswith("seq-"))
        self.assertEqual(seq["version"], 1)
        self.assertEqual(self.store.get(seq["id"])["name"],
                         "Christmas Opener")
        # Persisted to disk: a fresh store loads it.
        self.assertIsNotNone(
            SequencesStore(self._tmp.name).get(seq["id"]))

    def test_create_invalid_rejected(self):
        seq, err = self.store.create(make_sequence(name=""))
        self.assertIsNone(seq)
        self.assertIsNotNone(err)

    def test_update(self):
        seq, _ = self.store.create(make_sequence())
        updated, err = self.store.update(seq["id"], {"name": "Renamed",
                                                     "favorite": True})
        self.assertIsNone(err)
        self.assertEqual(updated["name"], "Renamed")
        self.assertTrue(updated["favorite"])
        self.assertEqual(updated["bars"], 32)  # untouched fields kept

    def test_update_unknown(self):
        _seq, err = self.store.update("seq-nope", {"name": "X"})
        self.assertIsNotNone(err)

    def test_update_revalidates_merged_document(self):
        seq, _ = self.store.create(make_sequence())
        # New tracks ending at bar 40 with bars still 32: rejected.
        _upd, err = self.store.update(seq["id"], {
            "tracks": [{"id": "track-a", "target_type": "all", "steps": [
                {"start_bar": 0, "bars": 40, "pattern": "chase",
                 "palette": ["#ff0000"]}]}]})
        self.assertIsNotNone(err)
        self.assertEqual(self.store.get(seq["id"])["bars"], 32)

    def test_delete(self):
        seq, _ = self.store.create(make_sequence())
        self.assertTrue(self.store.delete(seq["id"]))
        self.assertIsNone(self.store.get(seq["id"]))
        self.assertFalse(os.path.exists(
            os.path.join(self._tmp.name, seq["id"] + ".json")))
        self.assertFalse(self.store.delete(seq["id"]))

    def test_set_favorite(self):
        seq, _ = self.store.create(make_sequence())
        out = self.store.set_favorite(seq["id"], True)
        self.assertTrue(out["favorite"])
        self.assertIsNone(self.store.set_favorite("seq-nope", True))

    def test_duplicate(self):
        seq, _ = self.store.create(make_sequence())
        dup, err = self.store.create(make_sequence(name="Other"))
        self.assertIsNone(err)
        copy, err = self.store.duplicate(seq["id"])
        self.assertIsNone(err)
        self.assertNotEqual(copy["id"], seq["id"])
        self.assertEqual(copy["name"], "Christmas Opener copy")
        self.assertEqual(copy["tracks"], seq["tracks"])
        self.assertEqual(len(self.store.list()), 3)
        _dup2, err = self.store.duplicate("seq-nope")
        self.assertIsNotNone(err)

    def test_list_order_favourites_first_then_name(self):
        self.store.create(make_sequence(name="Banana"))
        fav, _ = self.store.create(make_sequence(name="Zebra"))
        self.store.set_favorite(fav["id"], True)
        self.store.create(make_sequence(name="Apple"))
        names = [s["name"] for s in self.store.list()]
        self.assertEqual(names, ["Zebra", "Apple", "Banana"])

    def test_list_tag_and_favorite_filters(self):
        self.store.create(make_sequence(name="A", tags=["christmas"]))
        self.store.create(make_sequence(name="B", tags=["party"]))
        self.assertEqual([s["name"] for s in self.store.list(tag="party")],
                         ["B"])
        self.assertEqual(self.store.list(favorite=True), [])
        self.assertEqual(len(self.store.list(favorite=False)), 2)

    def test_tags(self):
        self.store.create(make_sequence(tags=["christmas", "outdoor"]))
        self.store.create(make_sequence(tags=["christmas"]))
        self.assertEqual(self.store.tags(), ["christmas", "outdoor"])

    def test_export_import_roundtrip(self):
        seq, _ = self.store.create(make_sequence())
        exported = self.store.export(seq["id"])
        self.assertIsNotNone(exported)
        self.assertTrue(self.store.delete(seq["id"]))
        imported, err = self.store.import_data(exported)
        self.assertIsNone(err)
        self.assertNotEqual(imported["id"], seq["id"])
        for key in ("name", "bpm", "bars", "tags", "favorite", "tracks",
                    "version"):
            self.assertEqual(imported[key], seq[key], key)
        # Importing the same export again gets yet another new id.
        imported2, _ = self.store.import_data(exported)
        self.assertNotEqual(imported2["id"], imported["id"])

    def test_import_invalid_rejected(self):
        seq, err = self.store.import_data(make_sequence(name=""))
        self.assertIsNone(seq)
        self.assertIsNotNone(err)

    def test_import_assigns_new_id_even_when_id_present(self):
        seq, _ = self.store.create(make_sequence())
        exported = self.store.export(seq["id"])
        imported, err = self.store.import_data(exported)
        self.assertIsNone(err)
        self.assertNotEqual(imported["id"], exported["id"])


if __name__ == "__main__":
    unittest.main()
