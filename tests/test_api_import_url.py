"""API tests for POST /api/sequences/import-url (Sprint 5, worker C).

Skipped until the bridge patch in
``docs/sprint5-patches/worker-c-patch.md`` lands (same convention as
the Sprint 4 API tests before their patch): the route does not exist
yet, and this file must not fail the suite in the meantime.

The route's fetch is stubbed at ``bridge.import_sequence_from_url``
(no network): these tests pin the route's contract only — body
shape, status codes, error passthrough, and the ``allow_strobe``
flag reaching the import function. The fetch/validation/strobe
logic itself is covered without the bridge in
``tests/test_sequence_sharing.py``.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridge
from presets import PresetsStore
from sequences import SequencesStore
from shows import ShowsStore


def _route_exists():
    return any(rule.rule == "/api/sequences/import-url"
               for rule in bridge.app.url_map.iter_rules())


@unittest.skipUnless(_route_exists(),
                     "POST /api/sequences/import-url not yet patched in")
class ImportUrlApiTestCase(unittest.TestCase):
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

    def tearDown(self):
        try:
            bridge.sequence_engine.stop()
            bridge.show_runner.stop()
            bridge.music_sync.stop()
            bridge.engine.stop()
            bridge.effects.stop_all()
        finally:
            self._tmp.cleanup()

    def _stub_import(self, seq=None, err=None):
        """Stub bridge.import_sequence_from_url, recording its args."""
        calls = []

        def fake(url, store, allow_strobe=False):
            calls.append({"url": url, "store": store,
                          "allow_strobe": allow_strobe})
            return seq, err

        patcher = mock.patch.object(bridge, "import_sequence_from_url",
                                    fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    def test_import_url_201(self):
        seq = {"id": "seq-abcdef01", "name": "Shared Sequence",
               "bpm": 120, "bars": 4, "tags": [], "favorite": False,
               "tracks": []}
        calls = self._stub_import(seq=seq)
        resp = self.client.post("/api/sequences/import-url",
                                json={"url": "https://example.com/s.json"})
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.get_json()["id"], "seq-abcdef01")
        self.assertEqual(calls[0]["url"], "https://example.com/s.json")
        self.assertFalse(calls[0]["allow_strobe"])
        self.assertIs(calls[0]["store"], bridge.sequences_store)

    def test_allow_strobe_passed_through(self):
        calls = self._stub_import(seq={"id": "seq-abcdef01",
                                       "name": "Storm"})
        resp = self.client.post(
            "/api/sequences/import-url",
            json={"url": "https://example.com/s.json",
                  "allow_strobe": True})
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(calls[0]["allow_strobe"])

    def test_import_error_is_400(self):
        self._stub_import(err="sequence uses a strobing pattern "
                          "(strobe, flashes, lightning); re-send with "
                          "\"allow_strobe\": true to opt in")
        resp = self.client.post("/api/sequences/import-url",
                                json={"url": "https://example.com/s.json"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("allow_strobe", resp.get_json()["error"])

    def test_missing_url_400(self):
        self._stub_import(seq={"id": "seq-abcdef01", "name": "x"})
        resp = self.client.post("/api/sequences/import-url", json={})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("error", resp.get_json())

    def test_non_object_body_400(self):
        self._stub_import(seq={"id": "seq-abcdef01", "name": "x"})
        resp = self.client.post("/api/sequences/import-url",
                                json=["https://example.com/s.json"])
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
