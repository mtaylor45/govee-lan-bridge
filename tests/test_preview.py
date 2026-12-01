"""Tests for preview.py (Sprint 4, worker A).

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from preview import Previewer, build_preview_frame

RED = (255, 0, 0)
GREEN = (0, 255, 0)
BLUE = (0, 0, 255)


class BuildPreviewFrameTestCase(unittest.TestCase):
    def test_zero_devices_zero_layout_is_idle(self):
        frame = build_preview_frame({}, None, [])
        self.assertEqual(frame, {"devices": {}, "source": "idle",
                                 "frame_id": 0})
        frame = build_preview_frame({}, {"version": 1,
                                         "outline": {"type": "rectangle",
                                                     "width": 100,
                                                     "height": 60},
                                         "regions": [], "lights": {}},
                                    [])
        self.assertEqual(frame, {"devices": {}, "source": "idle",
                                 "frame_id": 0})

    def test_music_sync_beats_sequence(self):
        frames = {"music_sync": {"dev-1": RED},
                  "sequence": {"dev-1": GREEN},
                  "scene": {"dev-1": BLUE}}
        out = build_preview_frame(frames, None, ["dev-1"])
        self.assertEqual(out["source"], "music_sync")
        self.assertEqual(out["devices"], {"dev-1": [255, 0, 0]})

    def test_sequence_beats_scene(self):
        frames = {"sequence": {"dev-1": GREEN}, "scene": {"dev-1": BLUE}}
        out = build_preview_frame(frames, None, ["dev-1"])
        self.assertEqual(out["source"], "sequence")
        self.assertEqual(out["devices"], {"dev-1": [0, 255, 0]})

    def test_show_beats_scene(self):
        frames = {"show": {"dev-1": GREEN}, "scene": {"dev-1": BLUE}}
        out = build_preview_frame(frames, None, ["dev-1"])
        self.assertEqual(out["source"], "show")

    def test_sequence_beats_show_when_both_present(self):
        # One tier, sequence checked first; both carry the same
        # SequenceEngine frame in practice.
        frames = {"sequence": {"dev-1": GREEN}, "show": {"dev-1": RED}}
        out = build_preview_frame(frames, None, ["dev-1"])
        self.assertEqual(out["source"], "sequence")

    def test_scene_beats_effects(self):
        frames = {"scene": {"dev-1": BLUE}, "effects": {"dev-1": RED}}
        out = build_preview_frame(frames, None, ["dev-1"])
        self.assertEqual(out["source"], "scene")

    def test_effects_beats_idle(self):
        frames = {"effects": {"dev-1": RED}}
        out = build_preview_frame(frames, None, ["dev-1"])
        self.assertEqual(out["source"], "effects")
        self.assertEqual(out["devices"], {"dev-1": [255, 0, 0]})

    def test_empty_frames_fall_through_to_idle(self):
        frames = {"music_sync": {}, "sequence": {}, "scene": {}}
        out = build_preview_frame(frames, None, ["dev-1"])
        self.assertEqual(out["source"], "idle")
        self.assertEqual(out["devices"], {"dev-1": None})

    def test_null_for_devices_with_no_colour(self):
        frames = {"scene": {"dev-1": BLUE}}
        out = build_preview_frame(frames, None, ["dev-1", "dev-2"])
        self.assertEqual(out["devices"],
                         {"dev-1": [0, 0, 255], "dev-2": None})

    def test_frame_id_only_increments_on_change(self):
        frames = {"scene": {"dev-1": BLUE}}
        first = build_preview_frame(frames, None, ["dev-1"])
        self.assertEqual(first["frame_id"], 0)
        same = build_preview_frame(frames, None, ["dev-1"], prev=first)
        self.assertEqual(same["frame_id"], 0)
        self.assertEqual(same["devices"], first["devices"])
        changed = build_preview_frame({"scene": {"dev-1": RED}}, None,
                                      ["dev-1"], prev=same)
        self.assertEqual(changed["frame_id"], 1)
        changed_again = build_preview_frame({"scene": {"dev-1": GREEN}},
                                            None, ["dev-1"], prev=changed)
        self.assertEqual(changed_again["frame_id"], 2)
        # A source change with identical colours is not a colour
        # change: the id stays, the source field still reports it.
        resourced = build_preview_frame(
            {"music_sync": {"dev-1": GREEN}}, None, ["dev-1"],
            prev=changed_again)
        self.assertEqual(resourced["frame_id"], 2)
        self.assertEqual(resourced["source"], "music_sync")

    def test_frame_id_increments_when_device_set_changes(self):
        first = build_preview_frame({"scene": {"dev-1": BLUE}}, None,
                                    ["dev-1"])
        second = build_preview_frame({"scene": {"dev-1": BLUE}}, None,
                                     ["dev-1", "dev-2"], prev=first)
        self.assertEqual(second["frame_id"], 1)
        self.assertEqual(second["devices"]["dev-2"], None)

    def test_tuple_colours_become_lists(self):
        out = build_preview_frame({"scene": {"dev-1": (10, 20, 30)}}, None,
                                  ["dev-1"])
        self.assertEqual(out["devices"]["dev-1"], [10, 20, 30])

    def test_invalid_colours_are_ignored(self):
        frames = {"scene": {"dev-1": "red", "dev-2": (1, 2)}}
        out = build_preview_frame(frames, None, ["dev-1", "dev-2"])
        # No valid colour anywhere: the scene frame is empty, so the
        # source falls through to idle and both devices are null.
        self.assertEqual(out["source"], "idle")
        self.assertEqual(out["devices"], {"dev-1": None, "dev-2": None})

    def test_layout_lights_join_device_universe(self):
        layout = {"version": 1, "regions": [],
                  "lights": {"dev-9": {"x": 5, "y": 5, "zone_id": None}}}
        out = build_preview_frame({"scene": {"dev-9": RED}}, layout,
                                  ["dev-1"])
        self.assertEqual(out["devices"],
                         {"dev-1": None, "dev-9": [255, 0, 0]})

    def test_layout_store_accepted_as_layout(self):
        class FakeStore:
            def get(self):
                return {"version": 1, "regions": [],
                        "lights": {"dev-9": {"x": 5, "y": 5,
                                             "zone_id": None}}}
        out = build_preview_frame({}, FakeStore(), [])
        self.assertEqual(out["devices"], {"dev-9": None})

    def test_devices_as_dicts_and_mapping(self):
        out = build_preview_frame({"scene": {"dev-1": RED}}, None,
                                  [{"id": "dev-1", "name": "Porch"}])
        self.assertEqual(out["devices"], {"dev-1": [255, 0, 0]})
        out = build_preview_frame({"scene": {"dev-1": RED}}, None,
                                  {"dev-1": {"ip": "127.0.0.1"}})
        self.assertEqual(out["devices"], {"dev-1": [255, 0, 0]})

    def test_frame_colours_outside_universe_ignored(self):
        out = build_preview_frame({"scene": {"ghost": RED}}, None,
                                  ["dev-1"])
        self.assertEqual(out["devices"], {"dev-1": None})
        # The ghost colour still makes the scene the active source.
        self.assertEqual(out["source"], "scene")


class PreviewerTestCase(unittest.TestCase):
    def test_previewer_increments_across_calls(self):
        pv = Previewer()
        first = pv.build({"scene": {"dev-1": BLUE}}, None, ["dev-1"])
        self.assertEqual(first["frame_id"], 0)
        second = pv.build({"scene": {"dev-1": BLUE}}, None, ["dev-1"])
        self.assertEqual(second["frame_id"], 0)
        third = pv.build({"scene": {"dev-1": RED}}, None, ["dev-1"])
        self.assertEqual(third["frame_id"], 1)
        self.assertIs(pv.last, third)

    def test_previewer_reset(self):
        pv = Previewer()
        pv.build({"scene": {"dev-1": BLUE}}, None, ["dev-1"])
        pv.reset()
        self.assertIsNone(pv.last)
        frame = pv.build({"scene": {"dev-1": BLUE}}, None, ["dev-1"])
        self.assertEqual(frame["frame_id"], 0)

    def test_previewer_never_sends(self):
        # The module imports nothing that can reach the lights; the
        # build call takes plain dicts and returns plain dicts.
        pv = Previewer()
        frame = pv.build({"music_sync": {"dev-1": RED}}, None, ["dev-1"])
        self.assertEqual(frame["devices"], {"dev-1": [255, 0, 0]})


if __name__ == "__main__":
    unittest.main()
