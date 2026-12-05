"""Tests for the holiday content packs under content/ (Sprint 5, worker C).

Every pack file is validated through the same validators the bridge
uses (``validate_sequence`` / ``validate_preset``), so a bad pack can
never ship: a pack that fails validation fails this test file.

Rules enforced here, mirroring the pack READMEs:

* 3-5 sequences per pack, each modest in length (<= 32 bars).
* Only the 17 existing patterns (``patterns.ALL_PATTERNS``) — no new
  ones.
* Every track targets ``"all"`` lights — no hard-coded zone or room
  ids, so a pack loads on a setup whose zones differ.
* Strobing patterns (``strobe`` / ``flashes`` / ``lightning``) appear
  only in the two sequences whose pack README explicitly calls out
  the strobe opt-in, and only with ``params.strobe`` set.
* Each pack ships a ``presets.json`` (valid presets) and a README
  that explains zone mapping.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import glob
import json
import os
import unittest

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from patterns import ALL_PATTERNS, FLASHING_PATTERNS
from presets import validate_preset
from sequences import validate_sequence

CONTENT_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "content")

PACKS = ("christmas", "halloween", "july4th", "hogwarts")

# The only sequences allowed to use a flashing pattern, and the only
# packs whose README calls out the strobe opt-in.
STROBE_SEQUENCES = {
    "halloween-storm-night.json": "halloween",
    "july4th-fireworks.json": "july4th",
}

MAX_PACK_BARS = 32


def _pack_files(pack):
    return sorted(glob.glob(os.path.join(CONTENT_DIR, pack, "*.json")))


class TestContentPacks(unittest.TestCase):
    def test_all_three_packs_exist(self):
        for pack in PACKS:
            self.assertTrue(os.path.isdir(os.path.join(CONTENT_DIR, pack)),
                            pack)

    def test_each_pack_has_readme(self):
        for pack in PACKS:
            readme = os.path.join(CONTENT_DIR, pack, "README.md")
            self.assertTrue(os.path.isfile(readme), readme)
            with open(readme) as f:
                text = f.read()
            self.assertIn("target_type", text,
                          "%s README must explain zone mapping" % pack)
            self.assertIn("all", text)

    def test_each_pack_has_3_to_5_sequences(self):
        for pack in PACKS:
            seqs = [f for f in _pack_files(pack)
                    if os.path.basename(f) != "presets.json"]
            self.assertGreaterEqual(len(seqs), 3, pack)
            self.assertLessEqual(len(seqs), 5, pack)

    def test_every_sequence_validates(self):
        for pack in PACKS:
            for path in _pack_files(pack):
                if os.path.basename(path) == "presets.json":
                    continue
                with open(path) as f:
                    data = json.load(f)
                cleaned, err = validate_sequence(data)
                self.assertIsNone(err, "%s: %s" % (path, err))
                self.assertEqual(cleaned["name"], data["name"])

    def test_every_sequence_uses_only_existing_patterns(self):
        for pack in PACKS:
            for path in _pack_files(pack):
                if os.path.basename(path) == "presets.json":
                    continue
                with open(path) as f:
                    data = json.load(f)
                for track in data["tracks"]:
                    for step in track["steps"]:
                        self.assertIn(step["pattern"], ALL_PATTERNS,
                                      "%s: %s" % (path, step["pattern"]))

    def test_every_sequence_is_modest_in_length(self):
        for pack in PACKS:
            for path in _pack_files(pack):
                if os.path.basename(path) == "presets.json":
                    continue
                with open(path) as f:
                    data = json.load(f)
                cleaned, _ = validate_sequence(data)
                self.assertLessEqual(cleaned["bars"], MAX_PACK_BARS, path)
                self.assertGreaterEqual(cleaned["bars"], 1, path)

    def test_no_hard_coded_zone_or_room_targets(self):
        """Every track targets "all" lights — packs load anywhere."""
        for pack in PACKS:
            for path in _pack_files(pack):
                if os.path.basename(path) == "presets.json":
                    continue
                with open(path) as f:
                    data = json.load(f)
                for track in data["tracks"]:
                    self.assertEqual(track["target_type"], "all", path)
                    self.assertIsNone(track.get("target_id"), path)

    def test_strobing_patterns_only_where_readme_calls_them_out(self):
        for pack in PACKS:
            readme = os.path.join(CONTENT_DIR, pack, "README.md")
            with open(readme) as f:
                readme_text = f.read()
            for path in _pack_files(pack):
                name = os.path.basename(path)
                if name == "presets.json":
                    continue
                with open(path) as f:
                    data = json.load(f)
                flashing = [s for t in data["tracks"]
                            for s in t["steps"]
                            if s["pattern"] in FLASHING_PATTERNS]
                if name in STROBE_SEQUENCES:
                    self.assertEqual(STROBE_SEQUENCES[name], pack, path)
                    self.assertTrue(flashing, "%s must flash" % path)
                    # The opt-in is explicit in the step params, and
                    # the pack README names it.
                    for step in flashing:
                        self.assertTrue(step.get("params", {}).get("strobe"),
                                        "%s: strobing step must opt in"
                                        % path)
                    self.assertIn("allow_strobe", readme_text, pack)
                    self.assertIn(data["name"], readme_text, pack)
                else:
                    self.assertEqual(flashing, [], "%s must not flash"
                                     % path)

    def test_christmas_pack_has_no_flashing_patterns(self):
        for path in _pack_files("christmas"):
            if os.path.basename(path) == "presets.json":
                continue
            with open(path) as f:
                data = json.load(f)
            for track in data["tracks"]:
                for step in track["steps"]:
                    self.assertNotIn(step["pattern"], FLASHING_PATTERNS,
                                     path)

    def test_sequence_ids_are_unique(self):
        seen = {}
        for pack in PACKS:
            for path in _pack_files(pack):
                if os.path.basename(path) == "presets.json":
                    continue
                with open(path) as f:
                    data = json.load(f)
                self.assertNotIn(data["id"], seen, path)
                seen[data["id"]] = path

    def test_every_preset_validates(self):
        for pack in PACKS:
            path = os.path.join(CONTENT_DIR, pack, "presets.json")
            self.assertTrue(os.path.isfile(path), path)
            with open(path) as f:
                data = json.load(f)
            self.assertIn("presets", data)
            self.assertGreaterEqual(len(data["presets"]), 1, pack)
            for preset in data["presets"]:
                _, err = validate_preset(preset)
                self.assertIsNone(err, "%s: %s: %s"
                                  % (path, preset.get("name"), err))
                self.assertIn(pack, preset.get("tags", []), path)

    def test_preset_patterns_are_music_sync_patterns(self):
        # Presets drive music sync, so their pattern must be one of
        # the five music-sync patterns (presets.validate_preset
        # enforces this); the pack test pins it explicitly.
        from music_sync import PATTERNS
        for pack in PACKS:
            path = os.path.join(CONTENT_DIR, pack, "presets.json")
            with open(path) as f:
                data = json.load(f)
            for preset in data["presets"]:
                self.assertIn(preset["pattern"], PATTERNS, path)


if __name__ == "__main__":
    unittest.main()
