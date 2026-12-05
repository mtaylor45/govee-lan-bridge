"""API tests for GET /api/palettes and Auto-DJ palette resolution.

v1.1.7: the palette table (built-ins + Christmas at Hogwarts) is
served from one endpoint, and the Auto-DJ endpoint resolves palette
names through ``resolve_palette`` — the old inline parse iterated a
name string character by character, so every named choice silently
became Party. The choreographer is stubbed here: the test asserts
the palette the endpoint hands it, not the light show.

Uses Flask's test client against ``bridge.app`` — no lights, no
network, no Music Assistant (``_ma_now_playing`` is stubbed to None).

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


class _ChoreographerRecorder:
    """Stand-in for bridge.auto_choreographer: records run() calls."""

    def __init__(self):
        self.calls = []

    def stop(self):
        pass

    def run(self, engine, device_ids, palette, beat_clock, plan,
            track_id=None, bpm=None):
        self.calls.append({"palette": palette, "device_ids": device_ids,
                           "bpm": bpm})


class TestPalettesApi(unittest.TestCase):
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
        self._orig_choreo = bridge.auto_choreographer
        self._orig_now = bridge._ma_now_playing
        self.recorder = _ChoreographerRecorder()
        bridge.auto_choreographer = self.recorder
        bridge._ma_now_playing = lambda: None

    def tearDown(self):
        bridge.auto_choreographer = self._orig_choreo
        bridge._ma_now_playing = self._orig_now
        try:
            bridge.sequence_engine.stop()
            bridge.show_runner.stop()
            bridge.music_sync.stop()
            bridge.engine.stop()
            bridge.effects.stop_all()
        except Exception:
            pass
        self._tmp.cleanup()

    def test_get_palettes(self):
        r = self.client.get("/api/palettes")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        palettes = data["palettes"]
        self.assertEqual(len(palettes), 17)
        self.assertEqual(palettes["Great Hall"],
                         ["#821821", "#16543A", "#D4AF37", "#FFC879",
                          "#FFF0CF"])
        self.assertEqual(palettes["House Hufflepuff"],
                         ["#211C16", "#8D6521", "#E6B422", "#FFE39A"])
        self.assertEqual(palettes["Party"],
                         ["#ff0000", "#00ff00", "#0000ff", "#ff00ff",
                          "#ffff00"])

    def test_auto_dj_resolves_palette_name(self):
        r = self.client.post("/api/music-sync/auto",
                             json={"palette": "Great Hall", "bpm": 120})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(self.recorder.calls), 1)
        self.assertEqual(
            self.recorder.calls[0]["palette"],
            [(130, 24, 33), (22, 84, 58), (212, 175, 55),
             (255, 200, 121), (255, 240, 207)])

    def test_auto_dj_unknown_palette_falls_back_to_party(self):
        r = self.client.post("/api/music-sync/auto",
                             json={"palette": "No such palette", "bpm": 120})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(self.recorder.calls), 1)
        self.assertEqual(
            self.recorder.calls[0]["palette"],
            [(255, 0, 0), (0, 255, 0), (0, 0, 255),
             (255, 0, 255), (255, 255, 0)])

    def test_auto_dj_auto_value_falls_back_to_party(self):
        r = self.client.post("/api/music-sync/auto",
                             json={"palette": "auto", "bpm": 120})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(
            self.recorder.calls[0]["palette"],
            [(255, 0, 0), (0, 255, 0), (0, 0, 255),
             (255, 0, 255), (255, 255, 0)])


if __name__ == "__main__":
    unittest.main()
