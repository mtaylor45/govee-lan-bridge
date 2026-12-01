"""Tests for plexamp.py — Plexamp direct following (Sprint 3).

Run from the project root:  python3 -m unittest discover -s tests -v

No Plex server, network, or lights needed: the client takes an
injectable ``fetcher`` returning canned ``/status/sessions`` XML
(or raising, for the outage tests), and every test that touches
the filesystem uses ``tempfile.TemporaryDirectory`` — nothing
writes into the real ``data/`` directory. Tokens in this file are
obviously fake ("test-token", ...).
"""

import json
import logging
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import plexamp  # noqa: E402
from plexamp import PlexampClient, parse_sessions, validate_config  # noqa: E402


def _xml(track_xml):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<MediaContainer size="1">%s</MediaContainer>' % track_xml)


_PLAYING = _xml(
    '<Track ratingKey="42" key="/library/metadata/42" type="track" '
    'title="Test Song" grandparentTitle="Test Artist" '
    'parentTitle="Test Album" duration="200000" viewOffset="5000">'
    '<Player title="Plexamp" state="playing" />'
    '</Track>')

_PAUSED = _xml(
    '<Track ratingKey="42" key="/library/metadata/42" type="track" '
    'title="Test Song" grandparentTitle="Test Artist" '
    'parentTitle="Test Album" duration="200000" viewOffset="90000">'
    '<Player title="Plexamp" state="paused" />'
    '</Track>')

_EMPTY = ('<?xml version="1.0" encoding="UTF-8"?>\n'
          '<MediaContainer size="0"></MediaContainer>')

_VIDEO = _xml(
    '<Video ratingKey="7" title="A Movie" duration="6000000" '
    'viewOffset="1000">'
    '<Player title="Plexamp" state="playing" />'
    '</Video>')

_WRONG_PLAYER = _xml(
    '<Track ratingKey="9" title="Other Song" grandparentTitle="Someone" '
    'duration="180000" viewOffset="1000">'
    '<Player title="Living Room TV" state="playing" />'
    '</Track>')


class _ScriptedFetcher:
    """Returns canned responses in order, then repeats the last one.

    Records every (url, token) call. ``responses`` entries are XML
    strings/bytes or exceptions to raise.
    """

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.lock = threading.Lock()
        self.index = 0

    def __call__(self, url, token):
        with self.lock:
            self.calls.append((url, token))
            resp = self.responses[min(self.index, len(self.responses) - 1)]
            self.index += 1
        if isinstance(resp, Exception):
            raise resp
        return resp.encode("utf-8") if isinstance(resp, str) else resp


def _enabled_client(tmpdir, fetcher, **overrides):
    """A client with a written config: enabled, configured, fake."""
    cfg = {"server_url": "http://192.168.1.10:32400",
           "token": "test-token", "player_name": None, "enabled": True}
    cfg.update(overrides)
    path = os.path.join(tmpdir, "plexamp.json")
    with open(path, "w") as f:
        json.dump(cfg, f)
    return PlexampClient(path, fetcher=fetcher, poll_interval=0.05)


class TestValidateConfig(unittest.TestCase):
    def test_valid_config(self):
        cleaned, err = validate_config(
            {"server_url": "http://plex:32400/", "token": "test-token",
             "player_name": "Plexamp", "enabled": True})
        self.assertIsNone(err)
        self.assertEqual(cleaned["server_url"], "http://plex:32400")
        self.assertEqual(cleaned["token"], "test-token")
        self.assertTrue(cleaned["enabled"])

    def test_non_dict_rejected(self):
        _, err = validate_config("http://plex:32400")
        self.assertIsNotNone(err)

    def test_bad_url_rejected(self):
        for bad in ("not-a-url", "ftp://plex:21", "http://", ""):
            _, err = validate_config({"server_url": bad})
            self.assertIsNotNone(err, bad)

    def test_enabled_defaults_off(self):
        cleaned, err = validate_config({"server_url": "http://plex:32400"})
        self.assertIsNone(err)
        self.assertNotIn("enabled", cleaned)

    def test_empty_player_name_becomes_none(self):
        cleaned, err = validate_config({"player_name": "  "})
        self.assertIsNone(err)
        self.assertIsNone(cleaned["player_name"])


class TestParseSessions(unittest.TestCase):
    def test_playing_track_fields(self):
        track = parse_sessions(_PLAYING)
        self.assertEqual(track["track_id"], "42")
        self.assertEqual(track["title"], "Test Song")
        self.assertEqual(track["artist"], "Test Artist")
        self.assertEqual(track["album"], "Test Album")
        self.assertEqual(track["duration_ms"], 200000)
        self.assertEqual(track["progress_ms"], 5000)
        self.assertTrue(track["is_playing"])
        self.assertEqual(track["player"], "Plexamp")

    def test_bytes_with_encoding_declaration(self):
        # Real Plex responses carry <?xml ... encoding="UTF-8"?>.
        track = parse_sessions(_PLAYING.encode("utf-8"))
        self.assertTrue(track["is_playing"])

    def test_no_session(self):
        self.assertIsNone(parse_sessions(_EMPTY))

    def test_paused_track_reported_not_playing(self):
        track = parse_sessions(_PAUSED)
        self.assertIsNotNone(track)
        self.assertFalse(track["is_playing"])
        self.assertEqual(track["progress_ms"], 90000)

    def test_video_session_ignored(self):
        self.assertIsNone(parse_sessions(_VIDEO))

    def test_wrong_player_filtered(self):
        self.assertIsNone(parse_sessions(_WRONG_PLAYER,
                                         player_name="Plexamp"))
        track = parse_sessions(_WRONG_PLAYER,
                               player_name="Living Room TV")
        self.assertIsNotNone(track)
        self.assertTrue(track["is_playing"])

    def test_playing_preferred_over_paused(self):
        both = _xml(
            '<Track ratingKey="1" title="Paused One" duration="1000" '
            'viewOffset="0"><Player title="Plexamp" state="paused" />'
            '</Track>'
            '<Track ratingKey="2" title="Playing Two" duration="1000" '
            'viewOffset="0"><Player title="Plexamp" state="playing" />'
            '</Track>')
        track = parse_sessions(both)
        self.assertEqual(track["track_id"], "2")

    def test_malformed_xml_raises(self):
        with self.assertRaises(ValueError):
            parse_sessions("<MediaContainer><Track>")


class TestConfigAndMasking(unittest.TestCase):
    def test_env_overrides_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "plexamp.json")
            with open(path, "w") as f:
                json.dump({"server_url": "http://file-host:32400",
                           "token": "file-token", "enabled": False}, f)
            old_env = dict(os.environ)
            try:
                os.environ["PLEX_URL"] = "http://env-host:32400"
                os.environ["PLEX_TOKEN"] = "env-token"
                client = PlexampClient(path)
                # The fetcher proves which token is used: env wins.
                seen = {}

                def _fetch(url, tok):
                    seen["token"] = tok
                    return _EMPTY.encode("utf-8")

                client._fetcher = _fetch
                client._cfg["enabled"] = True
                client.poll_once()
                self.assertEqual(seen["token"], "env-token")
                self.assertEqual(client.status()["server"],
                                 "env-host:32400")
            finally:
                os.environ.clear()
                os.environ.update(old_env)

    def test_token_never_in_status_or_repr(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            client = _enabled_client(tmpdir, _ScriptedFetcher([_PLAYING]))
            client.poll_once()
            status = client.status()
            self.assertNotIn("test-token", json.dumps(status))
            self.assertNotIn("token", status)
            self.assertTrue(status["configured"])
            self.assertEqual(status["server"], "192.168.1.10:32400")
            self.assertEqual(status["player"], "Plexamp")
            self.assertEqual(status["track"]["title"], "Test Song")

    def test_not_configured_without_token(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            client = _enabled_client(
                tmpdir, _ScriptedFetcher([_EMPTY]), token="")
            self.assertFalse(client.configured)
            self.assertFalse(client.poll_once())

    def test_off_by_default(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "plexamp.json")
            client = PlexampClient(path)
            self.assertFalse(client.enabled)
            self.assertFalse(client.configured)
            client.start()
            self.assertFalse(client.running)

    def test_corrupt_config_file_degrades_to_defaults(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "plexamp.json")
            with open(path, "w") as f:
                f.write("{not json")
            client = PlexampClient(path)
            self.assertFalse(client.configured)
            self.assertFalse(client.enabled)


class TestCallbacks(unittest.TestCase):
    def _client(self, tmpdir, responses):
        tracks = []
        stops = []
        fetcher = _ScriptedFetcher(responses)
        client = _enabled_client(tmpdir, fetcher)
        client._on_track = lambda t: tracks.append(t)
        client._on_stop = lambda: stops.append(True)
        return client, fetcher, tracks, stops

    def test_on_track_fires_once_per_track(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            client, _, tracks, stops = self._client(
                tmpdir, [_PLAYING, _PLAYING, _PLAYING])
            for _ in range(3):
                self.assertTrue(client.poll_once())
            self.assertEqual(len(tracks), 1)
            self.assertEqual(tracks[0]["title"], "Test Song")
            self.assertEqual(stops, [])

    def test_pause_fires_on_stop_once(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            client, _, tracks, stops = self._client(
                tmpdir, [_PLAYING, _PAUSED, _PAUSED, _EMPTY])
            for _ in range(4):
                client.poll_once()
            self.assertEqual(len(tracks), 1)
            self.assertEqual(len(stops), 1)

    def test_new_track_fires_on_track_again(self):
        other = _PLAYING.replace("Test Song", "Second Song").replace(
            'ratingKey="42"', 'ratingKey="43"')
        with tempfile.TemporaryDirectory() as tmpdir:
            client, _, tracks, stops = self._client(
                tmpdir, [_PLAYING, other])
            client.poll_once()
            client.poll_once()
            self.assertEqual([t["title"] for t in tracks],
                             ["Test Song", "Second Song"])
            self.assertEqual(stops, [])

    def test_resume_after_pause_fires_on_track(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            client, _, tracks, stops = self._client(
                tmpdir, [_PLAYING, _PAUSED, _PLAYING])
            for _ in range(3):
                client.poll_once()
            self.assertEqual(len(tracks), 2)
            self.assertEqual(len(stops), 1)

    def test_thread_fires_on_track(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            client, _, tracks, stops = self._client(tmpdir, [_PLAYING])
            client.start()
            try:
                deadline = time.time() + 3.0
                while time.time() < deadline and not tracks:
                    time.sleep(0.05)
                self.assertEqual(len(tracks), 1)
                self.assertTrue(client.running)
            finally:
                client.stop()
            self.assertFalse(client.running)


class TestPollFailure(unittest.TestCase):
    def test_failure_warns_once_and_thread_stays_alive(self):
        err = urllib.error.URLError("connection refused")
        with tempfile.TemporaryDirectory() as tmpdir:
            fetcher = _ScriptedFetcher([err])
            client = _enabled_client(tmpdir, fetcher)
            with self.assertLogs("plexamp", level="WARNING") as cm:
                client.start()
                try:
                    time.sleep(0.4)
                    self.assertTrue(client.running)
                    self.assertFalse(client.status()["connected"])
                    # The token must never appear in the warning.
                    self.assertNotIn("test-token",
                                     "\n".join(cm.output))
                finally:
                    client.stop()
            self.assertEqual(len(cm.output), 1)

    def test_recovery_resumes_following(self):
        err = urllib.error.URLError("connection refused")
        with tempfile.TemporaryDirectory() as tmpdir:
            tracks = []
            fetcher = _ScriptedFetcher([err, err, _PLAYING])
            client = _enabled_client(tmpdir, fetcher)
            client._on_track = lambda t: tracks.append(t)
            try:
                with self.assertLogs("plexamp", level="WARNING"):
                    client.start()
                    deadline = time.time() + 3.0
                    while time.time() < deadline and not tracks:
                        time.sleep(0.05)
                self.assertEqual(len(tracks), 1)
                self.assertTrue(client.status()["connected"])
                self.assertIsNotNone(client.status()["last_seen"])
            finally:
                client.stop()

    def test_malformed_response_is_a_quiet_failure(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            client = _enabled_client(tmpdir,
                                     _ScriptedFetcher(["<broken"]))
            self.assertFalse(client.poll_once())
            self.assertFalse(client.status()["connected"])


class TestApplyConfig(unittest.TestCase):
    def test_apply_saves_and_restarts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            client = _enabled_client(tmpdir, _ScriptedFetcher([_PLAYING]))
            client.stop()
            cleaned, err = client.apply_config(
                {"server_url": "http://new-host:32400",
                 "player_name": "Plexamp", "enabled": True})
            self.assertIsNone(err)
            self.assertEqual(cleaned["server_url"], "http://new-host:32400")
            with open(os.path.join(tmpdir, "plexamp.json")) as f:
                saved = json.load(f)
            self.assertEqual(saved["server_url"], "http://new-host:32400")
            # Token omitted: the stored one is kept.
            self.assertEqual(saved["token"], "test-token")
            self.assertTrue(client.running)
            client.stop()

    def test_apply_rejects_bad_config_without_saving(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            client = _enabled_client(tmpdir, _ScriptedFetcher([_EMPTY]))
            _, err = client.apply_config({"server_url": "not-a-url"})
            self.assertIsNotNone(err)
            with open(os.path.join(tmpdir, "plexamp.json")) as f:
                saved = json.load(f)
            self.assertEqual(saved["server_url"],
                             "http://192.168.1.10:32400")

    def test_disabling_stops_thread(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            client = _enabled_client(tmpdir, _ScriptedFetcher([_PLAYING]))
            client.start()
            self.assertTrue(client.running)
            client.apply_config({"enabled": False})
            self.assertFalse(client.running)


if __name__ == "__main__":
    unittest.main()
