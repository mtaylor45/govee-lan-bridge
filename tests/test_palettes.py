"""Tests for the named palette tables (v1.1.7, Christmas at Hogwarts).

The Hogwarts palettes live in ``music_sync.py`` so both bridge.py and
presets.py can resolve palette names without a circular import.
``resolve_palette`` is the single resolver: a name, a hex list, or
None — "auto" is not a palette name and resolves to None.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from music_sync import (ALL_PALETTES, HOGWARTS_PALETTES, SYNC_PALETTES,
                        palette_hex, resolve_palette)
from presets import validate_preset

# Values verbatim from docs/christmas-at-hogwarts.md §3-§4.
HOGWARTS_EXPECTED = {
    "Great Hall": ["#821821", "#16543A", "#D4AF37", "#FFC879", "#FFF0CF"],
    "Hedwig's Flight": ["#121C50", "#4245A8", "#8D64CF",
                        "#A9D8F5", "#F1F5FF"],
    "Winter at Hogwarts": ["#173F68", "#498AB9", "#9AD6ED",
                           "#CCDCEB", "#F4FAFF"],
    "Gryffindor Christmas": ["#650F20", "#A32638", "#C38A28",
                             "#ECA44A", "#FFD6A0"],
    "Yule Ball": ["#25265C", "#53478F", "#9E88C8", "#B9D4E8", "#F6F0FF"],
    "Forbidden Forest": ["#10382C", "#1D684F", "#438772",
                         "#497888", "#CFB56A"],
    "Spellbound": ["#5727A3", "#9852D4", "#30B9C4", "#F2C052", "#F8F5FF"],
    "Christmas Eve": ["#66251B", "#AC5425", "#E49A40", "#FFC777", "#FFE8BF"],
    "House Gryffindor": ["#740E20", "#AD2439", "#D3A625", "#FFD77D"],
    "House Slytherin": ["#103D2B", "#236B49", "#A8B5BB", "#E0E7E9"],
    "House Ravenclaw": ["#102650", "#284D8B", "#A47542", "#D2AA71"],
    "House Hufflepuff": ["#211C16", "#8D6521", "#E6B422", "#FFE39A"],
}


class TestHogwartsPalettes(unittest.TestCase):
    def test_all_twelve_present_verbatim(self):
        self.assertEqual(len(HOGWARTS_PALETTES), 12)
        for name, hexes in HOGWARTS_EXPECTED.items():
            self.assertEqual(HOGWARTS_PALETTES[name], hexes, name)

    def test_builtins_unchanged(self):
        self.assertEqual(
            SYNC_PALETTES,
            {"Miami": ["#ff5fa2", "#00e5c0", "#ffd166", "#7c5cff"],
             "Nebula": ["#7c5cff", "#00d4ff", "#ff5fa2", "#2a1a5e"],
             "Sunset": ["#ff7b00", "#ffb000", "#ff5f6d", "#7c3aed"],
             "Ocean": ["#00d4ff", "#0077ff", "#00ffcc", "#003366"],
             "Party": ["#ff0000", "#00ff00", "#0000ff", "#ff00ff",
                       "#ffff00"]})

    def test_all_palettes_is_union(self):
        self.assertEqual(len(ALL_PALETTES), 17)
        for name in HOGWARTS_EXPECTED:
            self.assertIn(name, ALL_PALETTES)

    def test_palette_hex_case_insensitive(self):
        self.assertEqual(palette_hex("great hall"),
                         HOGWARTS_EXPECTED["Great Hall"])
        self.assertEqual(palette_hex("HOUSE SLYTHERIN"),
                         HOGWARTS_EXPECTED["House Slytherin"])
        self.assertIsNone(palette_hex("No such palette"))
        self.assertIsNone(palette_hex(None))
        self.assertIsNone(palette_hex(42))

    def test_resolve_palette_by_name(self):
        self.assertEqual(
            resolve_palette("Great Hall"),
            [(130, 24, 33), (22, 84, 58), (212, 175, 55),
             (255, 200, 121), (255, 240, 207)])
        self.assertEqual(
            resolve_palette("house hufflepuff"),
            [(33, 28, 22), (141, 101, 33), (230, 180, 34),
             (255, 227, 154)])

    def test_resolve_palette_by_hex_list(self):
        self.assertEqual(resolve_palette(["#ff0000", "#00ff00"]),
                         [(255, 0, 0), (0, 255, 0)])
        # Invalid entries are skipped, not fatal.
        self.assertEqual(resolve_palette(["#ff0000", "bogus", "#00ff00"]),
                         [(255, 0, 0), (0, 255, 0)])
        self.assertIsNone(resolve_palette(["bogus"]))
        self.assertIsNone(resolve_palette([]))

    def test_resolve_palette_auto_and_unknown_are_none(self):
        # "auto" is not a palette name: callers fall back to Party.
        self.assertIsNone(resolve_palette("auto"))
        self.assertIsNone(resolve_palette("No such palette"))
        self.assertIsNone(resolve_palette(None))
        self.assertIsNone(resolve_palette(42))

    def test_validate_preset_accepts_palette_name(self):
        cleaned, err = validate_preset(
            {"name": "Hogwarts test",
             "params": {"palette": "Great Hall"}})
        self.assertIsNone(err)
        self.assertEqual(cleaned["params"]["palette"],
                         HOGWARTS_EXPECTED["Great Hall"])

    def test_validate_preset_unknown_palette_name_is_none(self):
        cleaned, err = validate_preset(
            {"name": "Hogwarts test",
             "params": {"palette": "No such palette"}})
        self.assertIsNone(err)
        self.assertIsNone(cleaned["params"]["palette"])

    def test_validate_preset_hex_list_passthrough(self):
        cleaned, err = validate_preset(
            {"name": "Hogwarts test",
             "params": {"palette": ["#ff0000", "#00ff00"]}})
        self.assertIsNone(err)
        self.assertEqual(cleaned["params"]["palette"],
                         ["#ff0000", "#00ff00"])


if __name__ == "__main__":
    unittest.main()
