"""Tests for custom_scenes.py (Sprint 4, worker A).

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from custom_scenes import (CustomScenesStore, as_scene, public,
                           validate_custom_scene)


def _scene(**overrides):
    doc = {"name": "Porch Party", "pattern": "chase",
           "palette": [[255, 30, 30], [255, 255, 255]],
           "speed": 1.0, "intensity": 0.8, "category": "party"}
    doc.update(overrides)
    return doc


class ValidateCustomSceneTestCase(unittest.TestCase):
    def test_good_scene_passes_with_defaults(self):
        cleaned, err = validate_custom_scene(
            {"name": "Calm", "pattern": "fade",
             "palette": [[20, 60, 200]]})
        self.assertIsNone(err)
        self.assertEqual(cleaned["speed"], 0.5)
        self.assertEqual(cleaned["intensity"], 0.8)
        self.assertEqual(cleaned["category"], "custom")
        self.assertEqual(cleaned["description"], "")

    def test_all_17_registry_patterns_accepted(self):
        from patterns import ALL_PATTERNS
        self.assertEqual(len(ALL_PATTERNS), 17)
        for pattern in ALL_PATTERNS:
            cleaned, err = validate_custom_scene(
                _scene(pattern=pattern))
            self.assertIsNone(err, pattern)
            self.assertEqual(cleaned["pattern"], pattern)

    def test_bad_pattern_rejected(self):
        for bad in ("disco", "", None, 42):
            cleaned, err = validate_custom_scene(_scene(pattern=bad))
            self.assertIsNone(cleaned, bad)
            self.assertIn("pattern", err, bad)

    def test_bad_palette_rejected(self):
        bad_palettes = [
            [],                                    # empty
            [[255, 0, 0]] * 9,                     # too many
            [[255, 0]],                            # not a triple
            [[255, 0, 0, 0]],                      # not a triple
            [[256, 0, 0]],                         # channel too high
            [[255, -1, 0]],                        # channel negative
            [[255.5, 0, 0]],                       # not an int
            [["255", 0, 0]],                       # not an int
            [True, 0, 0],                          # bool is not an int
            "red",                                 # not a list
            None,
        ]
        for bad in bad_palettes:
            cleaned, err = validate_custom_scene(_scene(palette=bad))
            self.assertIsNone(cleaned, bad)
            self.assertIsNotNone(err, bad)

    def test_palette_boundaries_accepted(self):
        cleaned, err = validate_custom_scene(
            _scene(palette=[[0, 0, 0], [255, 255, 255]]))
        self.assertIsNone(err)
        cleaned, err = validate_custom_scene(
            _scene(palette=[[1, 2, 3]] * 8))
        self.assertIsNone(err)

    def test_bad_speed_rejected(self):
        for bad in (-0.1, 1.1, 2.0, "fast", None, True):
            cleaned, err = validate_custom_scene(_scene(speed=bad))
            self.assertIsNone(cleaned, bad)
            self.assertIn("speed", err, bad)

    def test_bad_intensity_rejected(self):
        for bad in (-0.5, 1.01, "high", None):
            cleaned, err = validate_custom_scene(_scene(intensity=bad))
            self.assertIsNone(cleaned, bad)
            self.assertIn("intensity", err, bad)

    def test_speed_intensity_boundaries_accepted(self):
        cleaned, err = validate_custom_scene(
            _scene(speed=0, intensity=1))
        self.assertIsNone(err)
        self.assertEqual((cleaned["speed"], cleaned["intensity"]),
                         (0.0, 1.0))

    def test_empty_name_rejected(self):
        for bad in ("", "   ", None, 42):
            cleaned, err = validate_custom_scene(_scene(name=bad))
            self.assertIsNone(cleaned, bad)
            self.assertIn("name", err, bad)

    def test_not_an_object_rejected(self):
        cleaned, err = validate_custom_scene("nope")
        self.assertIsNone(cleaned)
        self.assertIsNotNone(err)

    def test_partial_update_validates_only_present_fields(self):
        cleaned, err = validate_custom_scene({"speed": 0.3}, partial=True)
        self.assertIsNone(err)
        self.assertEqual(cleaned, {"speed": 0.3})
        cleaned, err = validate_custom_scene({"pattern": "nope"},
                                             partial=True)
        self.assertIsNone(cleaned)
        self.assertIn("pattern", err)


class CustomScenesStoreTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._tmp.name, "custom_scenes.json")
        self.store = CustomScenesStore(self.path)

    def tearDown(self):
        self._tmp.cleanup()

    def test_missing_file_is_empty(self):
        self.assertEqual(self.store.list(), [])
        self.assertEqual(self.store.load_errors, [])

    def test_corrupt_file_is_empty(self):
        with open(self.path, "w") as f:
            f.write("[broken")
        store = CustomScenesStore(self.path)
        self.assertEqual(store.list(), [])
        self.assertEqual(len(store.load_errors), 1)

    def test_crud_round_trip(self):
        created, err = self.store.create(_scene())
        self.assertIsNone(err)
        self.assertTrue(created["id"].startswith("custom-"))
        self.assertEqual(created["name"], "Porch Party")
        self.assertEqual(created["palette"], [[255, 30, 30],
                                             [255, 255, 255]])
        got = self.store.get(created["id"])
        self.assertEqual(got, created)
        self.assertEqual([s["id"] for s in self.store.list()],
                         [created["id"]])
        updated, err = self.store.update(created["id"],
                                         {"name": "Porch Party 2",
                                          "speed": 0.4})
        self.assertIsNone(err)
        self.assertEqual(updated["name"], "Porch Party 2")
        self.assertEqual(updated["speed"], 0.4)
        self.assertEqual(updated["pattern"], "chase")  # untouched
        self.assertTrue(self.store.delete(created["id"]))
        self.assertIsNone(self.store.get(created["id"]))
        self.assertEqual(self.store.list(), [])

    def test_create_validation_error_stores_nothing(self):
        created, err = self.store.create(_scene(pattern="nope"))
        self.assertIsNone(created)
        self.assertIsNotNone(err)
        self.assertEqual(self.store.list(), [])

    def test_update_unknown_id(self):
        updated, err = self.store.update("custom-missing", {"speed": 0.3})
        self.assertIsNone(updated)
        self.assertEqual(err, "unknown custom scene")

    def test_update_bad_value_leaves_scene_untouched(self):
        created, _ = self.store.create(_scene())
        updated, err = self.store.update(created["id"], {"speed": 5})
        self.assertIsNone(updated)
        self.assertIsNotNone(err)
        self.assertEqual(self.store.get(created["id"])["speed"], 1.0)

    def test_delete_unknown_returns_false(self):
        self.assertFalse(self.store.delete("custom-missing"))

    def test_get_unknown_returns_none(self):
        self.assertIsNone(self.store.get("custom-missing"))

    def test_list_is_name_sorted(self):
        self.store.create(_scene(name="Zebra"))
        self.store.create(_scene(name="apple"))
        self.store.create(_scene(name="Mango"))
        names = [s["name"] for s in self.store.list()]
        self.assertEqual(names, ["apple", "Mango", "Zebra"])

    def test_persistence_round_trip(self):
        created, _ = self.store.create(_scene())
        reloaded = CustomScenesStore(self.path)
        self.assertEqual(reloaded.get(created["id"]), created)

    def test_public_shape_matches_builtin_listing(self):
        created, _ = self.store.create(_scene())
        out = public(created)
        self.assertEqual(out["palette"], ["#ff1e1e", "#ffffff"])
        self.assertTrue(out["custom"])
        self.assertEqual(out["pattern"], "chase")
        self.assertEqual(out["speed"], 1.0)
        self.assertEqual(out["intensity"], 0.8)
        self.assertEqual(out["category"], "party")
        self.assertIn("description", out)

    def test_as_scene_is_engine_ready(self):
        created, _ = self.store.create(_scene())
        scene = as_scene(created)
        self.assertEqual(scene["palette"], [(255, 30, 30), (255, 255, 255)])
        self.assertEqual(scene["pattern"], "chase")
        self.assertEqual(scene["speed"], 1.0)
        self.assertEqual(scene["id"], created["id"])


if __name__ == "__main__":
    unittest.main()
