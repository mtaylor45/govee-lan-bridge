"""Tests for sequence_sharing.py (Sprint 5, worker C).

Import a sequence from a URL: https-only fetch, ~1 MB cap, JSON-only
content, validation through the existing ``validate_sequence``, and
the strobe opt-in gate (a strobing sequence imports only with
``allow_strobe=True``).

No live network anywhere: the fetch is injectable (stub fetcher),
and the one end-to-end fetch test runs against a local
``http.server`` on 127.0.0.1 (``allow_http=True`` — test-only; the
route never passes it).

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import http.server
import json
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from patterns import FLASHING_PATTERNS
from sequences import SequencesStore
from sequence_sharing import (
    DEFAULT_TIMEOUT, MAX_RESPONSE_BYTES, SequenceFetchError,
    fetch_sequence_json, import_sequence_from_url, sequence_uses_strobe,
)


def _seq(name="Shared Sequence", pattern="pulse", strobe_param=None):
    params = {}
    if strobe_param is not None:
        params["strobe"] = strobe_param
    return {
        "version": 1,
        "name": name,
        "bpm": 120,
        "tracks": [{
            "id": "track-all", "target_type": "all", "target_id": None,
            "steps": [{"start_bar": 0, "bars": 4, "pattern": pattern,
                       "palette": ["#ff0000", "#00ff00"], "speed": 1.0,
                       "intensity": 0.8, "params": params}],
        }],
    }


def _stub_fetcher(body, content_type="application/json",
                  final_url="https://example.com/seq.json"):
    """A fetcher returning a fixed response (or raising, if told)."""
    if isinstance(body, Exception):
        def fetch(url):
            raise body
        return fetch

    def fetch(url):
        return content_type, body, final_url
    return fetch


def _json_fetcher(data, **kw):
    return _stub_fetcher(json.dumps(data).encode("utf-8"), **kw)


class TestUrlChecks(unittest.TestCase):
    def test_http_rejected(self):
        data, err = fetch_sequence_json(
            "http://example.com/seq.json",
            fetcher=_json_fetcher(_seq()))
        self.assertIsNone(data)
        self.assertIn("https", err)

    def test_ftp_rejected(self):
        data, err = fetch_sequence_json(
            "ftp://example.com/seq.json",
            fetcher=_json_fetcher(_seq()))
        self.assertIsNone(data)
        self.assertIn("https", err)

    def test_missing_host_rejected(self):
        data, err = fetch_sequence_json(
            "https:///seq.json", fetcher=_json_fetcher(_seq()))
        self.assertIsNone(data)
        self.assertIn("host", err)

    def test_credentials_in_url_rejected(self):
        data, err = fetch_sequence_json(
            "https://user:pass@example.com/seq.json",
            fetcher=_json_fetcher(_seq()))
        self.assertIsNone(data)
        self.assertIn("credentials", err)

    def test_empty_and_non_string_rejected(self):
        for bad in ("", "   ", None, 42):
            data, err = fetch_sequence_json(
                bad, fetcher=_json_fetcher(_seq()))
            self.assertIsNone(data)
            self.assertIsNotNone(err)

    def test_redirect_to_http_rejected(self):
        data, err = fetch_sequence_json(
            "https://example.com/seq.json",
            fetcher=_stub_fetcher(json.dumps(_seq()).encode("utf-8"),
                                  final_url="http://example.com/seq.json"))
        self.assertIsNone(data)
        self.assertIn("https", err)

    def test_allow_http_test_only(self):
        data, err = fetch_sequence_json(
            "http://127.0.0.1/seq.json", fetcher=_json_fetcher(_seq()),
            allow_http=True)
        self.assertIsNone(err)
        self.assertEqual(data["name"], "Shared Sequence")


class TestFetchContent(unittest.TestCase):
    def test_valid_json_object(self):
        data, err = fetch_sequence_json(
            "https://example.com/seq.json", fetcher=_json_fetcher(_seq()))
        self.assertIsNone(err)
        self.assertEqual(data["name"], "Shared Sequence")

    def test_text_plain_accepted_raw_gist_case(self):
        # Raw GitHub / gist URLs serve text/plain — still JSON.
        data, err = fetch_sequence_json(
            "https://raw.githubusercontent.com/x/y/seq.json",
            fetcher=_json_fetcher(_seq(), content_type="text/plain"))
        self.assertIsNone(err)
        self.assertEqual(data["name"], "Shared Sequence")

    def test_json_suffix_accepted(self):
        data, err = fetch_sequence_json(
            "https://example.com/seq.json",
            fetcher=_json_fetcher(
                _seq(), content_type="application/vnd.api+json"))
        self.assertIsNone(err)

    def test_html_content_type_rejected(self):
        data, err = fetch_sequence_json(
            "https://example.com/seq.json",
            fetcher=_stub_fetcher(b"<html>not found</html>",
                                  content_type="text/html"))
        self.assertIsNone(data)
        self.assertIn("JSON", err)

    def test_invalid_json_rejected(self):
        data, err = fetch_sequence_json(
            "https://example.com/seq.json",
            fetcher=_stub_fetcher(b"{not json"))
        self.assertIsNone(data)
        self.assertIn("valid JSON", err)

    def test_non_object_json_rejected(self):
        data, err = fetch_sequence_json(
            "https://example.com/seq.json",
            fetcher=_stub_fetcher(b"[1, 2, 3]"))
        self.assertIsNone(data)
        self.assertIn("object", err)

    def test_oversize_body_rejected(self):
        data, err = fetch_sequence_json(
            "https://example.com/seq.json",
            fetcher=_stub_fetcher(b"x" * (MAX_RESPONSE_BYTES + 1)))
        self.assertIsNone(data)
        self.assertIn("larger than", err)

    def test_fetcher_failure_is_error_not_exception(self):
        data, err = fetch_sequence_json(
            "https://example.com/seq.json",
            fetcher=_stub_fetcher(
                SequenceFetchError("HTTP 404 fetching https://example.com/seq.json")))
        self.assertIsNone(data)
        self.assertIn("404", err)

    def test_missing_content_type_still_parses(self):
        data, err = fetch_sequence_json(
            "https://example.com/seq.json",
            fetcher=_stub_fetcher(json.dumps(_seq()).encode("utf-8"),
                                  content_type=None))
        self.assertIsNone(err)
        self.assertEqual(data["name"], "Shared Sequence")


class TestStrobeGate(unittest.TestCase):
    def test_uses_strobe_for_each_flashing_pattern(self):
        for pattern in FLASHING_PATTERNS:
            self.assertTrue(sequence_uses_strobe(_seq(pattern=pattern)),
                            pattern)

    def test_non_flashing_patterns_do_not_use_strobe(self):
        for pattern in ("pulse", "chase", "meteor", "twinkle", "snowfall",
                        "fire", "rainbow", "breathing", "wipe", "fade",
                        "flicker", "sparkle", "buildup", "comet"):
            self.assertFalse(sequence_uses_strobe(_seq(pattern=pattern)),
                             pattern)

    def test_malformed_input_is_not_strobing(self):
        for bad in (None, [], "nope", {}, {"tracks": "nope"},
                    {"tracks": [{"steps": "nope"}]}):
            self.assertFalse(sequence_uses_strobe(bad))


class TestImportFromUrl(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = SequencesStore(
            os.path.join(self._tmp.name, "sequences"))

    def tearDown(self):
        self._tmp.cleanup()

    def test_import_assigns_fresh_id(self):
        seq, err = import_sequence_from_url(
            "https://example.com/seq.json", self.store,
            fetcher=_json_fetcher(_seq()))
        self.assertIsNone(err)
        self.assertTrue(seq["id"].startswith("seq-"))
        self.assertEqual(seq["name"], "Shared Sequence")
        self.assertIsNotNone(self.store.get(seq["id"]))

    def test_import_rejects_invalid_sequence(self):
        bad = _seq()
        bad["tracks"][0]["steps"][0]["pattern"] = "not-a-pattern"
        seq, err = import_sequence_from_url(
            "https://example.com/seq.json", self.store,
            fetcher=_json_fetcher(bad))
        self.assertIsNone(seq)
        self.assertIn("invalid sequence", err)
        self.assertEqual(self.store.list(), [])

    def test_strobing_sequence_rejected_without_opt_in(self):
        for pattern in FLASHING_PATTERNS:
            seq, err = import_sequence_from_url(
                "https://example.com/seq.json", self.store,
                fetcher=_json_fetcher(_seq(pattern=pattern)))
            self.assertIsNone(seq, pattern)
            self.assertIn("allow_strobe", err, pattern)
        self.assertEqual(self.store.list(), [])

    def test_strobing_sequence_imports_with_opt_in(self):
        for pattern in FLASHING_PATTERNS:
            seq, err = import_sequence_from_url(
                "https://example.com/seq.json", self.store,
                allow_strobe=True,
                fetcher=_json_fetcher(_seq(pattern=pattern)))
            self.assertIsNone(err, pattern)
            self.assertEqual(seq["name"], "Shared Sequence")

    def test_non_strobing_sequence_needs_no_opt_in(self):
        seq, err = import_sequence_from_url(
            "https://example.com/seq.json", self.store,
            fetcher=_json_fetcher(_seq(pattern="meteor")))
        self.assertIsNone(err)
        self.assertIsNotNone(seq)

    def test_fetch_failure_propagates_as_error(self):
        seq, err = import_sequence_from_url(
            "https://example.com/seq.json", self.store,
            fetcher=_stub_fetcher(SequenceFetchError("HTTP 404")))
        self.assertIsNone(seq)
        self.assertIn("404", err)


class _QuietHandler(http.server.BaseHTTPRequestHandler):
    """Serves one canned response per path; silent logging."""
    routes = {}

    def do_GET(self):
        body, content_type = self.routes.get(
            self.path, (b"not found", "text/plain"))
        status = 200 if self.path in self.routes else 404
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class TestLocalHttpServerFetch(unittest.TestCase):
    """End-to-end through the real urllib fetcher, local server only."""

    @classmethod
    def setUpClass(cls):
        _QuietHandler.routes = {
            "/seq.json": (json.dumps(_seq()).encode("utf-8"),
                          "application/json"),
            "/page.html": (b"<html>nope</html>", "text/html"),
        }
        cls._server = http.server.HTTPServer(
            ("127.0.0.1", 0), _QuietHandler)
        cls.port = cls._server.server_address[1]
        cls._thread = threading.Thread(target=cls._server.serve_forever,
                                       daemon=True)
        cls._thread.start()

    @classmethod
    def tearDownClass(cls):
        cls._server.shutdown()
        cls._server.server_close()

    def test_real_fetch_from_local_server(self):
        url = "http://127.0.0.1:%d/seq.json" % self.port
        data, err = fetch_sequence_json(url, allow_http=True,
                                        timeout=DEFAULT_TIMEOUT)
        self.assertIsNone(err)
        self.assertEqual(data["name"], "Shared Sequence")

    def test_real_fetch_rejects_html_from_local_server(self):
        url = "http://127.0.0.1:%d/page.html" % self.port
        data, err = fetch_sequence_json(url, allow_http=True)
        self.assertIsNone(data)
        self.assertIn("JSON", err)

    def test_real_fetch_404_is_error(self):
        url = "http://127.0.0.1:%d/missing.json" % self.port
        data, err = fetch_sequence_json(url, allow_http=True)
        self.assertIsNone(data)
        self.assertIn("404", err)


if __name__ == "__main__":
    unittest.main()
