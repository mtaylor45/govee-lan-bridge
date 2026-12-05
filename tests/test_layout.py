"""Tests for layout.py (Sprint 4, worker A).

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from layout import (LayoutStore, default_layout, point_in_polygon,
                    point_in_rect, point_in_shape, region_containing,
                    validate_layout, zones_with_regions)


def _region(rid="r1", zone="zone-1", shape=None, name="Region"):
    return {"id": rid, "name": name, "zone_id": zone,
            "shape": shape or {"type": "rect", "x": 0, "y": 0,
                               "w": 50, "h": 60}}


def _doc(**overrides):
    doc = {"version": 1,
           "outline": {"type": "rectangle", "width": 100, "height": 60},
           "regions": [_region()],
           "lights": {"dev-1": {"x": 10, "y": 10, "zone_id": "zone-1"}}}
    doc.update(overrides)
    return doc


class ValidateLayoutTestCase(unittest.TestCase):
    def test_good_document_passes(self):
        cleaned, err = validate_layout(_doc())
        self.assertIsNone(err)
        self.assertEqual(cleaned["version"], 1)
        self.assertEqual(cleaned["regions"][0]["shape"]["type"], "rect")
        self.assertEqual(cleaned["lights"]["dev-1"]["x"], 10.0)

    def test_missing_version_filled_in(self):
        doc = _doc()
        del doc["version"]
        cleaned, err = validate_layout(doc)
        self.assertIsNone(err)
        self.assertEqual(cleaned["version"], 1)

    def test_bad_version_rejected(self):
        for bad in (0, 2, 99, "1", None):
            cleaned, err = validate_layout(_doc(version=bad))
            self.assertIsNone(cleaned, bad)
            self.assertIn("version", err, bad)

    def test_not_an_object_rejected(self):
        cleaned, err = validate_layout(["not", "a", "dict"])
        self.assertIsNone(cleaned)
        self.assertIsNotNone(err)

    def test_out_of_range_light_coords_rejected(self):
        for x, y in ((-1, 10), (101, 10), (10, -0.5), (10, 100.5),
                     ("10", 10), (10, None)):
            doc = _doc(lights={"dev-1": {"x": x, "y": y,
                                         "zone_id": None}})
            cleaned, err = validate_layout(doc)
            self.assertIsNone(cleaned, (x, y))
            self.assertIsNotNone(err, (x, y))

    def test_boundary_coords_accepted(self):
        cleaned, err = validate_layout(
            _doc(lights={"a": {"x": 0, "y": 0, "zone_id": None},
                         "b": {"x": 100, "y": 100, "zone_id": None}}))
        self.assertIsNone(err)
        self.assertEqual(cleaned["lights"]["b"], {"x": 100.0, "y": 100.0,
                                                  "zone_id": None})

    def test_duplicate_region_ids_rejected(self):
        doc = _doc(regions=[_region("r1"), _region("r1", zone="zone-2")])
        cleaned, err = validate_layout(doc)
        self.assertIsNone(cleaned)
        self.assertIn("duplicate", err)

    def test_region_needs_zone_id(self):
        region = _region()
        del region["zone_id"]
        cleaned, err = validate_layout(_doc(regions=[region]))
        self.assertIsNone(cleaned)
        self.assertIn("zone_id", err)

    def test_rect_must_fit_inside(self):
        bad = {"type": "rect", "x": 80, "y": 0, "w": 30, "h": 10}
        cleaned, err = validate_layout(_doc(regions=[_region(shape=bad)]))
        self.assertIsNone(cleaned)
        self.assertIsNotNone(err)
        bad2 = {"type": "rect", "x": 0, "y": 0, "w": 0, "h": 10}
        cleaned, err = validate_layout(_doc(regions=[_region(shape=bad2)]))
        self.assertIsNone(cleaned)

    def test_polygon_shape_validated(self):
        good = {"type": "polygon",
                "points": [[0, 0], [50, 0], [50, 50], [0, 50]]}
        cleaned, err = validate_layout(_doc(regions=[_region(shape=good)]))
        self.assertIsNone(err)
        self.assertEqual(cleaned["regions"][0]["shape"]["type"], "polygon")
        too_few = {"type": "polygon", "points": [[0, 0], [50, 0]]}
        cleaned, err = validate_layout(_doc(regions=[_region(shape=too_few)]))
        self.assertIsNone(cleaned)
        out_of_range = {"type": "polygon",
                        "points": [[0, 0], [50, 0], [150, 50]]}
        cleaned, err = validate_layout(
            _doc(regions=[_region(shape=out_of_range)]))
        self.assertIsNone(cleaned)
        unknown = {"type": "circle", "r": 10}
        cleaned, err = validate_layout(_doc(regions=[_region(shape=unknown)]))
        self.assertIsNone(cleaned)

    def test_polygon_outline(self):
        cleaned, err = validate_layout(_doc(outline={
            "type": "polygon",
            "points": [[0, 0], [100, 0], [100, 60], [60, 60], [60, 30],
                       [0, 30]]}))
        self.assertIsNone(err)
        self.assertEqual(cleaned["outline"]["type"], "polygon")

    def test_bad_outline_rejected(self):
        cleaned, err = validate_layout(
            _doc(outline={"type": "rectangle", "width": 0, "height": 60}))
        self.assertIsNone(cleaned)
        cleaned, err = validate_layout(_doc(outline={"type": "oval"}))
        self.assertIsNone(cleaned)

    def test_light_zone_id_must_be_string_or_null(self):
        doc = _doc(lights={"dev-1": {"x": 10, "y": 10, "zone_id": 42}})
        cleaned, err = validate_layout(doc)
        self.assertIsNone(cleaned)


class PointInRegionTestCase(unittest.TestCase):
    def test_point_in_rect(self):
        shape = {"type": "rect", "x": 10, "y": 20, "w": 30, "h": 40}
        self.assertTrue(point_in_rect(10, 20, shape))
        self.assertTrue(point_in_rect(40, 60, shape))  # far corner, on edge
        self.assertTrue(point_in_rect(25, 40, shape))
        self.assertFalse(point_in_rect(9.9, 40, shape))
        self.assertFalse(point_in_rect(25, 60.1, shape))
        self.assertFalse(point_in_rect(41, 40, shape))

    def test_point_in_polygon_square(self):
        pts = [[0, 0], [50, 0], [50, 50], [0, 50]]
        self.assertTrue(point_in_polygon(25, 25, pts))
        self.assertTrue(point_in_polygon(0, 25, pts))   # on edge
        self.assertTrue(point_in_polygon(50, 50, pts))  # corner
        self.assertFalse(point_in_polygon(51, 25, pts))
        self.assertFalse(point_in_polygon(25, -1, pts))

    def test_point_in_polygon_concave(self):
        # L-shape: the top-right notch (x > 50, y < 50) is outside.
        pts = [[0, 0], [50, 0], [50, 50], [100, 50], [100, 100],
               [0, 100]]
        self.assertTrue(point_in_polygon(25, 75, pts))
        self.assertTrue(point_in_polygon(75, 75, pts))
        self.assertFalse(point_in_polygon(75, 25, pts))
        self.assertTrue(point_in_polygon(25, 25, pts))

    def test_point_in_shape_dispatch(self):
        self.assertTrue(point_in_shape(
            5, 5, {"type": "rect", "x": 0, "y": 0, "w": 10, "h": 10}))
        self.assertFalse(point_in_shape(5, 5, {"type": "circle"}))
        self.assertFalse(point_in_shape(5, 5, None))

    def test_region_containing_first_match_wins(self):
        regions = [_region("big", "zone-big",
                           {"type": "rect", "x": 0, "y": 0, "w": 100,
                            "h": 100}),
                   _region("small", "zone-small",
                           {"type": "rect", "x": 0, "y": 0, "w": 10,
                            "h": 10})]
        self.assertEqual(region_containing(5, 5, regions)["id"], "big")
        self.assertEqual(
            region_containing(5, 5, list(reversed(regions)))["id"], "small")
        self.assertIsNone(region_containing(5, 5, []))
        self.assertIsNone(region_containing(5, 5, regions[:0]))


class LayoutStoreTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._tmp.name, "layout.json")
        self.sync_calls = []
        self.store = LayoutStore(
            self.path,
            zone_sync=lambda d, z, rz: self.sync_calls.append((d, z, rz)))

    def tearDown(self):
        self._tmp.cleanup()

    def test_missing_file_is_clean_default(self):
        self.assertEqual(self.store.get(), default_layout())
        self.assertEqual(self.store.load_errors, [])

    def test_corrupt_file_is_clean_default(self):
        with open(self.path, "w") as f:
            f.write("{not json")
        store = LayoutStore(self.path)
        self.assertEqual(store.get(), default_layout())
        self.assertEqual(len(store.load_errors), 1)

    def test_invalid_version_file_is_clean_default(self):
        with open(self.path, "w") as f:
            json.dump({"version": 2, "outline": default_layout()["outline"],
                       "regions": [], "lights": {}}, f)
        store = LayoutStore(self.path)
        self.assertEqual(store.get(), default_layout())
        self.assertEqual(len(store.load_errors), 1)

    def test_put_round_trip(self):
        doc = _doc()
        saved, err = self.store.put(doc)
        self.assertIsNone(err)
        self.assertEqual(saved["lights"]["dev-1"]["zone_id"], "zone-1")
        with open(self.path) as f:
            on_disk = json.load(f)
        self.assertEqual(on_disk["regions"][0]["id"], "r1")
        reloaded = LayoutStore(self.path)
        self.assertEqual(reloaded.get(), saved)

    def test_put_invalid_leaves_store_untouched(self):
        before = self.store.get()
        saved, err = self.store.put(_doc(version=3))
        self.assertIsNone(saved)
        self.assertIsNotNone(err)
        self.assertEqual(self.store.get(), before)

    def test_place_inside_region_joins_zone(self):
        self.store.put(_doc())
        result = self.store.place_light("dev-9", 10, 10)
        self.assertEqual(result, {"dev_id": "dev-9", "x": 10.0, "y": 10.0,
                                  "zone_id": "zone-1"})
        self.assertEqual(self.store.get()["lights"]["dev-9"]["zone_id"],
                         "zone-1")
        self.assertEqual(self.sync_calls,
                         [("dev-9", "zone-1", ["zone-1"])])

    def test_place_outside_leaves_unzoned_but_kept(self):
        self.store.put(_doc())
        result = self.store.place_light("dev-9", 90, 50)
        self.assertEqual(result["zone_id"], None)
        light = self.store.get()["lights"]["dev-9"]
        self.assertEqual(light, {"x": 90.0, "y": 50.0, "zone_id": None})
        self.assertEqual(self.sync_calls,
                         [("dev-9", None, ["zone-1"])])

    def test_place_moves_between_regions(self):
        regions = [_region("r1", "zone-1",
                           {"type": "rect", "x": 0, "y": 0, "w": 50,
                            "h": 100}),
                   _region("r2", "zone-2",
                           {"type": "rect", "x": 50, "y": 0, "w": 50,
                            "h": 100})]
        self.store.put(_doc(regions=regions))
        self.store.place_light("dev-9", 10, 10)
        result = self.store.place_light("dev-9", 90, 10)
        self.assertEqual(result["zone_id"], "zone-2")
        self.assertEqual(self.sync_calls[-1],
                         ("dev-9", "zone-2", ["zone-1", "zone-2"]))

    def test_place_in_polygon_region(self):
        poly = {"type": "polygon",
                "points": [[0, 0], [50, 0], [50, 50], [0, 50]]}
        self.store.put(_doc(regions=[_region(shape=poly)]))
        self.assertEqual(self.store.place_light("dev-9", 25, 25)["zone_id"],
                         "zone-1")
        self.assertIsNone(self.store.place_light("dev-9", 75, 75)["zone_id"])

    def test_place_bad_coords_raises(self):
        self.store.put(_doc())
        for x, y in ((-1, 10), (101, 10), (10, 100.1), ("x", 10)):
            with self.assertRaises(ValueError, msg=(x, y)):
                self.store.place_light("dev-9", x, y)
        self.assertEqual(self.store.get()["lights"], {"dev-1": {
            "x": 10.0, "y": 10.0, "zone_id": "zone-1"}})
        self.assertEqual(self.sync_calls, [])

    def test_place_without_zone_sync_still_saves(self):
        store = LayoutStore(os.path.join(self._tmp.name, "layout2.json"))
        store.put(_doc())
        result = store.place_light("dev-9", 10, 10)
        self.assertEqual(result["zone_id"], "zone-1")

    def test_zones_with_regions(self):
        layout = _doc(regions=[_region("r1", "zone-1")])
        zones = [{"id": "zone-1", "name": "Front", "device_ids": []},
                 {"id": "zone-9", "name": "Back", "device_ids": []}]
        out = zones_with_regions(layout, zones)
        self.assertEqual(out[0]["region"]["id"], "r1")
        self.assertIsNone(out[1]["region"])
        # Inputs are not mutated.
        self.assertNotIn("region", zones[0])
        self.assertEqual(out[0]["name"], "Front")


class LayoutBackgroundTestCase(unittest.TestCase):
    def test_default_has_no_background(self):
        self.assertIsNone(default_layout()["background"])

    def test_good_background_filename_passes(self):
        cleaned, err = validate_layout(_doc(background="layout-background.jpg"))
        self.assertIsNone(err)
        self.assertEqual(cleaned["background"], "layout-background.jpg")

    def test_missing_background_fills_in_none(self):
        cleaned, err = validate_layout(_doc())
        self.assertIsNone(err)
        self.assertIsNone(cleaned["background"])

    def test_background_rejects_paths_and_bad_extensions(self):
        for bad in ("../secret.jpg", "sub/photo.jpg", "photo.bmp",
                    "photo", ".jpg", 12, True):
            cleaned, err = validate_layout(_doc(background=bad))
            self.assertIsNotNone(err, bad)
            self.assertIsNone(cleaned)


if __name__ == "__main__":
    unittest.main()
