"""Tests for the MA client's playlist listing and now-playing lookup.

Live failures (5 Dec 2026, MA 2.10.12):
- The preset Playlist dropdown stayed empty although MA lists hundreds
  of playlists: the client asked for ``playlists/all``, which is not a
  real MA 2.x command (the listing lives at
  ``music/playlists/library_items``). MA answered with an error frame,
  which the client swallowed silently, leaving an empty list.
- Auto-DJ failed with "no track playing" while music was playing
  through MA: now_playing() read ``player["state"]`` (2.10-era servers
  report ``playback_state``) and indexed ``queue["items"]`` as a list
  (on 2.10-era servers it is a count), so it never found the track.
"""
import json
import threading
import time
import unittest

import ma_client


TRACK_MEDIA = {
    "uri": "spotify://track/abc123",
    "name": "Test Track",
    "artists": [{"name": "Test Artist"}],
    "album": {"name": "Test Album"},
    "duration": 200,
    "provider": "spotify",
}

# 2.10-era wire shapes: player reports playback_state, the queue's
# current_item is a QueueItem wrapping the track in media_item, and
# queue["items"] is a count (int), not a list.
PLAYER_210 = {
    "player_id": "test_player",
    "name": "Test Speaker",
    "playback_state": "playing",
    "volume_level": 50,
    "elapsed_time": 12.5,
}

QUEUE_210 = {
    "queue_id": "test_player",
    "items": 3,
    "current_index": 0,
    "elapsed_time": 12.5,
    "state": "playing",
    "current_item": {
        "queue_item_id": "qi1",
        "name": "Test Track",
        "duration": 200,
        "media_item": dict(TRACK_MEDIA),
    },
}

# Older wire shapes: player reports state and carries current_item.
PLAYER_OLD = {
    "player_id": "test_player",
    "name": "Test Speaker",
    "state": "playing",
    "volume_level": 50,
    "elapsed_time": 12.5,
    "current_item": dict(TRACK_MEDIA),
}

QUEUE_OLD = {
    "queue_id": "test_player",
    "items": 0,
    "current_index": None,
    "elapsed_time": 0,
    "state": "idle",
}

PLAYLISTS = [
    {"uri": "library://playlist/1", "name": "Christmas",
     "provider": "spotify", "item_id": "1"},
    {"uri": "library://playlist/2", "name": "Chill",
     "provider": "spotify", "item_id": "2"},
]


class FakeMAApp:
    """Stand-in for websocket.WebSocketApp; answers per command."""

    instances = []
    players = [PLAYER_210]
    queues = [QUEUE_210]
    playlists = PLAYLISTS
    errors = {}  # command -> (error_code, details)
    partial_playlists = False

    def __init__(self, url, on_open=None, on_message=None,
                 on_error=None, on_close=None):
        self.url = url
        self.on_open = on_open
        self.on_message = on_message
        self.on_error = on_error
        self.on_close = on_close
        self.sent = []
        self.closed = False
        FakeMAApp.instances.append(self)

    def run_forever(self, ping_interval=None, ping_timeout=None):
        self.on_open(self)
        while not self.closed:
            time.sleep(0.01)
        self.on_close(self, 1000, "closed")

    def send(self, data):
        msg = json.loads(data)
        self.sent.append(msg)
        cmd = msg.get("command")
        if cmd in self.errors:
            code, details = self.errors[cmd]
            self.on_message(self, json.dumps(
                {"message_id": msg["message_id"],
                 "error_code": code, "details": details}))
            return
        if cmd == "music/playlists/library_items" \
                and self.partial_playlists:
            half = len(self.playlists) // 2
            self.on_message(self, json.dumps(
                {"message_id": msg["message_id"],
                 "result": self.playlists[:half], "partial": True}))
            self.on_message(self, json.dumps(
                {"message_id": msg["message_id"],
                 "result": self.playlists[half:], "partial": False}))
            return
        payloads = {
            "auth": {"username": "test"},
            "players/all": list(self.players),
            "player_queues/all": list(self.queues),
            "music/playlists/library_items": list(self.playlists),
        }
        self.on_message(self, json.dumps(
            {"message_id": msg["message_id"],
             "result": payloads.get(cmd, [])}))

    def close(self):
        self.closed = True


class FakeWebsocketModule:
    WebSocketApp = FakeMAApp


def _wait_until(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class MaClientPlaylistsTestCase(unittest.TestCase):
    def setUp(self):
        self._orig_websocket = ma_client.websocket
        self._orig_wait = ma_client.SERVER_INFO_WAIT_S
        ma_client.websocket = FakeWebsocketModule
        ma_client.SERVER_INFO_WAIT_S = 5.0
        FakeMAApp.instances.clear()
        FakeMAApp.players = [dict(PLAYER_210)]
        FakeMAApp.queues = [dict(QUEUE_210)]
        FakeMAApp.playlists = list(PLAYLISTS)
        FakeMAApp.errors = {}
        FakeMAApp.partial_playlists = False
        self.client = None

    def tearDown(self):
        if self.client is not None:
            self.client.stop()
        ma_client.websocket = self._orig_websocket
        ma_client.SERVER_INFO_WAIT_S = self._orig_wait
        FakeMAApp.instances.clear()

    def _start_client(self, music_root=None):
        kwargs = dict(url="ws://127.0.0.1:8095/ws", token="test-token")
        if music_root is not None:
            kwargs["music_root"] = music_root
        self.client = ma_client.MusicAssistantClient(**kwargs)
        self.client.start()
        self.assertTrue(_wait_until(
            lambda: len(FakeMAApp.instances) > 0))
        app = FakeMAApp.instances[0]
        app.on_message(app, json.dumps(
            {"message_id": "server_info",
             "result": {"server_version": "2.10.12"}}))
        self.assertTrue(_wait_until(
            lambda: self.client.status()["authenticated"]))
        return app

    def test_playlists_use_library_items_command(self):
        app = self._start_client()
        self.assertTrue(_wait_until(
            lambda: len(self.client.playlists()) == 2))
        cmds = [m.get("command") for m in app.sent]
        self.assertNotIn("playlists/all", cmds,
                         "playlists/all is not a real MA command")
        listing = [m for m in app.sent
                   if m.get("command") == "music/playlists/library_items"]
        self.assertEqual(len(listing), 1)
        self.assertEqual(listing[0]["args"], {"limit": 1000})
        names = [p["name"] for p in self.client.playlists()]
        self.assertEqual(names, ["Christmas", "Chill"])

    def test_now_playing_from_queue_current_item(self):
        self._start_client()
        self.assertTrue(_wait_until(
            lambda: self.client.now_playing() is not None))
        track = self.client.now_playing()
        self.assertEqual(track["name"], "Test Track")
        self.assertEqual(track["track_id"], "spotify://track/abc123")
        self.assertEqual(track["artists"], ["Test Artist"])
        self.assertEqual(track["duration_ms"], 200000)
        self.assertTrue(track["is_playing"])

    def test_now_playing_old_shape_player_current_item(self):
        FakeMAApp.players = [dict(PLAYER_OLD)]
        FakeMAApp.queues = [dict(QUEUE_OLD)]
        self._start_client()
        self.assertTrue(_wait_until(
            lambda: self.client.now_playing() is not None))
        track = self.client.now_playing()
        self.assertEqual(track["name"], "Test Track")
        self.assertTrue(track["is_playing"])

    def test_now_playing_none_when_idle(self):
        idle = dict(PLAYER_210, playback_state="idle")
        idle.pop("elapsed_time", None)
        FakeMAApp.players = [idle]
        FakeMAApp.queues = [dict(QUEUE_210, state="idle",
                                 current_item=None)]
        self._start_client()
        time.sleep(0.3)
        self.assertIsNone(self.client.now_playing())

    def test_send_command_raises_on_error_code(self):
        self._start_client()
        FakeMAApp.errors = {"bogus/command": (22, "Unknown command")}
        with self.assertRaises(RuntimeError) as ctx:
            self.client._send_command("bogus/command", timeout=5)
        self.assertIn("bogus/command", str(ctx.exception))
        self.assertIn("22", str(ctx.exception))

    def test_play_media_sends_uri_list(self):
        self._start_client()
        ok = self.client.play_media("test_player",
                                    "library://playlist/1", "Christmas")
        self.assertTrue(ok)
        app = FakeMAApp.instances[0]
        calls = [m for m in app.sent
                 if m.get("command") == "player_queues/play_media"]
        self.assertEqual(len(calls), 1)
        # MA 2.10 wants media as a list of URI strings (verified live
        # against 2.10.1); a bare {"uri": ..., "name": ...} dict is
        # parsed as a MediaItem and rejected for missing fields.
        self.assertEqual(calls[0]["args"], {
            "queue_id": "test_player",
            "media": ["library://playlist/1"],
            "option": "replace",
        })

    def test_play_media_false_on_ma_error(self):
        self._start_client()
        FakeMAApp.errors = {
            "player_queues/play_media": (400, "Invalid media item")}
        ok = self.client.play_media("test_player",
                                    "library://playlist/1", "Christmas")
        self.assertFalse(ok)

    def test_partial_playlist_batches_accumulate(self):
        FakeMAApp.partial_playlists = True
        self._start_client()
        self.assertTrue(_wait_until(
            lambda: len(self.client.playlists()) == 2))
        names = [p["name"] for p in self.client.playlists()]
        self.assertEqual(names, ["Christmas", "Chill"])

    # -- local-file mapping (v1.1.6): an MA filesystem track carries
    # its library-relative path as item_id; the bridge maps it to a
    # file under MUSIC_ROOT so the beat clock can analyse it. ---

    def _local_queue(self, media):
        return {
            "queue_id": "test_player",
            "items": 1,
            "current_index": 0,
            "elapsed_time": 12.5,
            "state": "playing",
            "current_item": {
                "queue_item_id": "qi1",
                "name": media.get("name"),
                "duration": media.get("duration"),
                "media_item": dict(media),
            },
        }

    def test_now_playing_local_file_has_local_path(self):
        media = {
            "uri": "filesystem://track/Pentatonix/Christmas/"
                   "01 - Hark.flac",
            "item_id": "Pentatonix/Christmas/01 - Hark.flac",
            "name": "Hark! The Herald Angels Sing",
            "artists": [{"name": "Pentatonix"}],
            "album": {"name": "Christmas"},
            "duration": 210,
            "provider": "filesystem",
        }
        FakeMAApp.queues = [self._local_queue(media)]
        self._start_client(music_root="/music")
        self.assertTrue(_wait_until(
            lambda: self.client.now_playing() is not None))
        track = self.client.now_playing()
        self.assertEqual(
            track["local_path"],
            "/music/Pentatonix/Christmas/01 - Hark.flac")
        self.assertEqual(track["provider"], "filesystem")

    def test_now_playing_local_path_from_uri_when_no_item_id(self):
        media = {
            "uri": "filesystem://track/Bach/Brandenburg%203.mp3",
            "name": "Brandenburg 3",
            "duration": 300,
            "provider": "filesystem",
        }
        FakeMAApp.queues = [self._local_queue(media)]
        self._start_client(music_root="/music")
        self.assertTrue(_wait_until(
            lambda: self.client.now_playing() is not None))
        track = self.client.now_playing()
        self.assertEqual(track["local_path"],
                         "/music/Bach/Brandenburg 3.mp3")

    def test_now_playing_spotify_has_no_local_path(self):
        self._start_client(music_root="/music")
        self.assertTrue(_wait_until(
            lambda: self.client.now_playing() is not None))
        track = self.client.now_playing()
        self.assertEqual(track["provider"], "spotify")
        self.assertIsNone(track["local_path"])

    def test_now_playing_local_path_rejects_traversal(self):
        media = {
            "uri": "filesystem://track/../secret.mp3",
            "item_id": "../secret.mp3",
            "name": "Sneaky",
            "duration": 60,
            "provider": "filesystem",
        }
        FakeMAApp.queues = [self._local_queue(media)]
        self._start_client(music_root="/music")
        self.assertTrue(_wait_until(
            lambda: self.client.now_playing() is not None))
        track = self.client.now_playing()
        self.assertIsNone(track["local_path"])


if __name__ == "__main__":
    unittest.main()
