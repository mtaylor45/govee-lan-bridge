"""Tests for the Music Assistant client's auth handshake.

The live failure (5 Dec 2026, MA 2.10.12): the client sent its ``auth``
command immediately on connect, before MA's ``server_info`` frame, and
from the websocket read callback — so MA ignored the command and the
read loop was blocked while waiting for a reply that could never
arrive ("auth failed: no reply to auth"). Auth must wait for
``server_info`` (with a short fallback) and run on a worker thread.
"""
import json
import threading
import time
import unittest

import ma_client


class FakeWebSocketApp:
    """Stand-in for websocket.WebSocketApp; the test drives the server."""

    instances = []

    def __init__(self, url, on_open=None, on_message=None,
                 on_error=None, on_close=None):
        self.url = url
        self.on_open = on_open
        self.on_message = on_message
        self.on_error = on_error
        self.on_close = on_close
        self.sent = []
        self.closed = False
        FakeWebSocketApp.instances.append(self)

    def run_forever(self, ping_interval=None, ping_timeout=None):
        self.on_open(self)
        while not self.closed:
            time.sleep(0.01)
        self.on_close(self, 1000, "closed")

    def send(self, data):
        msg = json.loads(data)
        self.sent.append(msg)
        # Answer every command immediately, as MA does once the
        # handshake is done, so _refresh_state never blocks the test.
        self.on_message(self, json.dumps(
            {"message_id": msg["message_id"], "result": []}))

    def close(self):
        self.closed = True


class FakeWebsocketModule:
    WebSocketApp = FakeWebSocketApp


def _wait_until(predicate, timeout=2.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class MaClientAuthTestCase(unittest.TestCase):
    def setUp(self):
        self._orig_websocket = ma_client.websocket
        self._orig_wait = ma_client.SERVER_INFO_WAIT_S
        ma_client.websocket = FakeWebsocketModule
        ma_client.SERVER_INFO_WAIT_S = 5.0
        FakeWebSocketApp.instances.clear()
        self.client = None

    def tearDown(self):
        if self.client is not None:
            self.client.stop()
        ma_client.websocket = self._orig_websocket
        ma_client.SERVER_INFO_WAIT_S = self._orig_wait
        FakeWebSocketApp.instances.clear()

    def _start_client(self):
        self.client = ma_client.MusicAssistantClient(
            url="ws://127.0.0.1:8095/ws", token="test-token")
        self.client.start()
        self.assertTrue(_wait_until(
            lambda: len(FakeWebSocketApp.instances) > 0))
        return FakeWebSocketApp.instances[0]

    def _auth_commands(self, app):
        return [m for m in app.sent if m.get("command") == "auth"]

    def test_auth_waits_for_server_info(self):
        app = self._start_client()
        time.sleep(0.3)
        self.assertEqual(self._auth_commands(app), [],
                         "auth must not go out before server_info")
        app.on_message(app, json.dumps(
            {"message_id": "server_info",
             "result": {"server_version": "2.10.12"}}))
        self.assertTrue(_wait_until(
            lambda: len(self._auth_commands(app)) == 1))
        auth = self._auth_commands(app)[0]
        self.assertEqual(auth["args"], {"token": "test-token"})
        self.assertTrue(_wait_until(
            lambda: self.client.status()["authenticated"]))

    def test_auth_fallback_without_server_info(self):
        ma_client.SERVER_INFO_WAIT_S = 0.2
        app = self._start_client()
        # No server_info is ever delivered; the fallback must still
        # send auth so older servers keep working.
        self.assertTrue(_wait_until(
            lambda: len(self._auth_commands(app)) == 1, timeout=3.0))
        self.assertTrue(_wait_until(
            lambda: self.client.status()["authenticated"]))


if __name__ == "__main__":
    unittest.main()
