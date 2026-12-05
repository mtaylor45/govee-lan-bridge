"""Music Assistant client — websocket to the MA server (design §4).

MA 2.x speaks a small JSON-RPC-style protocol over ``ws://<host>:8095/ws``:

* client -> server: ``{"message_id": "...", "command": "players/all",
  "args": {...}}``
* server -> client: ``{"message_id": "...", "result": <any>}``
* server -> client: ``{"event": "player_updated", "object_id": "...",
  "data": <any>}`` (push)

Authentication (MA 2.7+) uses a long-lived token (MA Settings ->
Security) sent with the ``auth`` command. The auth command goes out
only after MA's ``server_info`` frame arrives — commands sent before
it are ignored — and never from the websocket read callback, where
blocking on the reply would deadlock message reading. The client
keeps one persistent connection with auto-reconnect and re-fetches
player/queue state on any event, plus a periodic poll as a backstop — so
now-playing stays correct even if an event name differs between MA
versions.

What MA does NOT give: any beat, tempo, waveform or loudness data.
The beat is derived by the bridge itself (see ``audio.beatclock``),
never fetched from MA or Spotify.

Everything here degrades gracefully: if ``websocket-client`` is not
installed, or no URL/token is configured, or the server is
unreachable, the client reports that in :meth:`status` and every
method returns ``None``/``False`` instead of raising. The bridge
must never crash because the music server is down.
"""

import json
import os
import threading
import time
import uuid
from urllib.parse import unquote

try:
    import websocket  # websocket-client
except ImportError:  # pragma: no cover - degraded mode
    websocket = None


# How long to wait for MA's server_info frame before sending auth anyway.
# MA sends server_info immediately on connect and ignores commands sent
# before it arrives, so auth must wait for it. The fallback covers
# servers that never send server_info.
SERVER_INFO_WAIT_S = 5.0


def _local_path_for(item, music_root=None):
    """Local file path for an MA media item, or None.

    MA filesystem tracks carry the library-relative path as
    ``item_id``; the ``uri`` is ``filesystem://track/<relative path>``
    (verified against MA 2.10's own tests, which call a filename
    with slashes an item_id). Only provider ``filesystem`` maps to
    a file — Spotify etc. never do: there is no audio to analyse.
    ``music_root`` is the library root inside this container (env
    MUSIC_ROOT, default ``/music``); it must be the same directory
    MA mounts its filesystem base at, or the relative paths will
    not resolve. ``..`` segments are rejected outright.
    """
    if not isinstance(item, dict):
        return None
    provider = item.get("provider")
    uri = item.get("uri") or ""
    if provider != "filesystem" \
            and not uri.startswith("filesystem://track/"):
        return None
    rel = item.get("item_id")
    if not rel and uri.startswith("filesystem://track/"):
        rel = unquote(uri[len("filesystem://track/"):])
    if not rel or not isinstance(rel, str):
        return None
    root = os.path.abspath(
        music_root or os.environ.get("MUSIC_ROOT", "/music"))
    cand = os.path.abspath(os.path.join(root, rel))
    if cand != root and not cand.startswith(root + os.sep):
        return None
    return cand


def _norm_track(item, player, elapsed_s, music_root=None):
    """Normalise an MA media item + player into the bridge's track shape."""
    if not item:
        return None
    artists = []
    for a in item.get("artists") or []:
        if isinstance(a, dict):
            artists.append(a.get("name"))
        elif isinstance(a, str):
            artists.append(a)
    album = item.get("album") or {}
    images = item.get("image") or album.get("images") or []
    art = None
    if isinstance(images, str):
        art = images
    elif images:
        first = images[0]
        art = first.get("url") if isinstance(first, dict) else first
    return {
        "track_id": item.get("uri") or item.get("item_id") or item.get("id"),
        "name": item.get("name"),
        "artists": [a for a in artists if a],
        "album": album.get("name") if isinstance(album, dict) else None,
        "art_url": art,
        "duration_ms": (item.get("duration") or 0) * 1000
        if item.get("duration") else None,
        "progress_ms": int(elapsed_s * 1000) if elapsed_s is not None else None,
        "is_playing": ((player or {}).get("playback_state")
                       or (player or {}).get("state")) == "playing",
        "player_id": (player or {}).get("player_id"),
        "player_name": (player or {}).get("name"),
        "volume": (player or {}).get("volume_level"),
        "provider": item.get("provider"),
        "uri": item.get("uri"),
        # Local file for MA filesystem tracks (see _local_path_for);
        # None for Spotify etc. The beat clock analyses this file.
        "local_path": _local_path_for(item, music_root),
        # Raw MA metadata the beat clock may use (BPM tags etc.).
        "metadata": item.get("metadata") or {},
    }


class MusicAssistantClient:
    """Persistent websocket client to a Music Assistant server."""

    def __init__(self, url="", token="", music_root=None):
        self.url = (url or "").strip()
        self.token = (token or "").strip()
        self.music_root = music_root or os.environ.get(
            "MUSIC_ROOT", "/music")
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._ws = None
        self._thread = None
        self._running = False
        self._connected = False
        self._authenticated = False
        self._auth_tried = False
        self._error = None
        self._pending = {}          # message_id -> {"event": Event, "result": ...}
        self._players = {}          # player_id -> player dict
        self._queues = {}           # queue_id -> queue dict
        self._playlists = []
        self._last_seen = 0.0
        self._server_info = {}
        self._server_info_event = threading.Event()

    # ------------------------------------------------------------------
    # configuration / lifecycle
    # ------------------------------------------------------------------

    def configure(self, url, token):
        """Re-point the client (e.g. after the token is set). Restarts."""
        self.stop()
        self.url = (url or "").strip()
        self.token = (token or "").strip()
        self.start()

    @property
    def configured(self):
        return bool(self.url and self.token)

    def start(self):
        """Start the background connection thread. No-op if unconfigured."""
        if self._running:
            return
        if websocket is None:
            self._error = "websocket-client not installed"
            return
        if not self.configured:
            self._error = "not configured (set MA_URL and MA_TOKEN)"
            return
        self._running = True
        self._error = None
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=3)
        self._thread = None
        with self._lock:
            self._connected = False
            self._authenticated = False

    # ------------------------------------------------------------------
    # connection loop
    # ------------------------------------------------------------------

    def _run_loop(self):
        backoff = 1.0
        while self._running:
            try:
                self._connect_once()
                backoff = 1.0
            except Exception as e:  # noqa: BLE001 - reconnect loop
                with self._lock:
                    self._connected = False
                    self._authenticated = False
                    self._error = str(e)
            if not self._running:
                break
            time.sleep(backoff)
            backoff = min(backoff * 2, 30.0)

    def _connect_once(self):
        ws = websocket.WebSocketApp(
            self.url,
            on_open=self._on_open,
            on_message=self._on_message,
            on_error=self._on_error,
            on_close=self._on_close,
        )
        with self._lock:
            self._ws = ws
        ws.run_forever(ping_interval=30, ping_timeout=10)

    def _on_open(self, ws):
        with self._lock:
            self._connected = True
            self._error = None
            self._last_seen = time.time()
            self._server_info = {}
            self._auth_tried = False
        self._server_info_event.clear()
        if self.token:
            # Auth waits for MA's server_info frame (commands sent
            # before it are ignored) and runs on a worker thread:
            # websocket-client reads messages on this callback's
            # thread, so blocking here would deadlock the reply.
            threading.Thread(target=self._wait_for_server_info_and_auth,
                             args=(ws,), daemon=True).start()

    def _wait_for_server_info_and_auth(self, ws):
        """Send auth once MA has said hello (or the wait expires)."""
        self._server_info_event.wait(timeout=SERVER_INFO_WAIT_S)
        with self._lock:
            if (not self._running or self._ws is not ws
                    or not self._connected or self._authenticated):
                return
        self._authenticate()

    def _on_close(self, ws, code, reason):
        with self._lock:
            self._connected = False
            self._authenticated = False

    def _on_error(self, ws, error):
        with self._lock:
            self._error = str(error)

    def _authenticate(self):
        """Send the auth command; tolerate servers that don't need it."""
        try:
            res = self._send_command("auth", {"token": self.token},
                                     timeout=10)
        except Exception as e:  # noqa: BLE001
            if ("unknown command" in str(e).lower()
                    or "invalid command" in str(e).lower()):
                # Older MA without the auth command: proceed unauthenticated.
                with self._lock:
                    self._authenticated = True
                    self._error = ("auth command unsupported; "
                                   "continuing unauthenticated")
                self._auth_tried = True
                self._refresh_state()
                return
            with self._lock:
                self._error = "auth failed: %s" % e
            return
        with self._lock:
            if isinstance(res, dict) and res.get("error"):
                msg = str(res["error"]).lower()
                if "unknown command" in msg or "invalid command" in msg:
                    # Older MA without the auth command: proceed unauthenticated.
                    self._authenticated = True
                    self._error = "auth command unsupported; continuing unauthenticated"
                else:
                    self._authenticated = False
                    self._error = "auth failed: %s" % res["error"]
            else:
                self._authenticated = True
                self._error = None
        self._auth_tried = True
        if self._authenticated:
            self._refresh_state()

    # ------------------------------------------------------------------
    # message handling
    # ------------------------------------------------------------------

    def _on_message(self, ws, message):
        try:
            msg = json.loads(message)
        except ValueError:
            return
        with self._lock:
            self._last_seen = time.time()
        mid = msg.get("message_id")
        if mid is not None and mid in self._pending:
            with self._cond:
                slot = self._pending[mid]
                chunk = msg.get("result", msg)
                if msg.get("partial"):
                    # Large listings (e.g. hundreds of playlists) arrive
                    # in 500-item batches sharing this message_id; hold
                    # the event until the final batch lands.
                    prev = slot.get("result")
                    if isinstance(prev, list) and isinstance(chunk, list):
                        slot["result"] = prev + chunk
                    elif prev is None:
                        slot["result"] = chunk
                    return
                prev = slot.get("result")
                if isinstance(prev, list) and isinstance(chunk, list):
                    slot["result"] = prev + chunk
                else:
                    slot["result"] = chunk
                slot["event"].set()
            return
        if "event" in msg:
            # Push event (player_updated, queue_updated, ...): state may
            # have changed — re-fetch (debounced by the refresh itself).
            if msg.get("event") in ("player_updated", "queue_updated",
                                    "player_queue_updated", "player_added",
                                    "player_removed"):
                threading.Thread(target=self._refresh_state,
                                 daemon=True).start()
            return
        if msg.get("message_id") == "server_info" or "server_info" in msg:
            with self._lock:
                self._server_info = msg.get("result", msg)
            self._server_info_event.set()

    def _send_command(self, command, args=None, timeout=10):
        """Send a command and wait for its result. Raises on failure."""
        ws = self._ws
        if ws is None or not self._connected:
            raise RuntimeError("not connected to Music Assistant")
        mid = uuid.uuid4().hex[:12]
        event = threading.Event()
        with self._cond:
            self._pending[mid] = {"event": event, "result": None}
        try:
            ws.send(json.dumps({"message_id": mid, "command": command,
                                "args": args or {}}))
        except Exception:
            with self._cond:
                self._pending.pop(mid, None)
            raise
        if not event.wait(timeout):
            with self._cond:
                self._pending.pop(mid, None)
            raise TimeoutError("no reply to %s" % command)
        with self._cond:
            slot = self._pending.pop(mid, None)
        # The slot is {"event": ..., "result": <reply payload>}; the
        # payload is the reply's "result" value, or the whole message
        # for an error frame (which has no "result" key).
        result = slot.get("result") if isinstance(slot, dict) else slot
        if isinstance(result, dict):
            if "error_code" in result:
                # MA error frame, e.g. {"error_code": 22, "details":
                # "Unknown command ..."} — fail loudly. The old code
                # returned the error dict as a result, so a bad command
                # silently emptied the playlists/players/queues cache.
                raise RuntimeError(
                    "MA command %s failed (error %s): %s" % (
                        command, result.get("error_code"),
                        result.get("details") or result.get("error")))
            return result.get("result", result)
        return result

    def _refresh_state(self):
        """Pull players, queues and playlists; tolerant of partial data."""
        try:
            players = self._send_command("players/all", timeout=10)
        except Exception:
            return
        try:
            queues = self._send_command("player_queues/all", timeout=10)
        except Exception:
            queues = []
        try:
            # MA 2.x has no "playlists/all" — the listing lives at
            # music/playlists/library_items (verified against MA 2.10).
            # limit 1000 covers a large library; results over 500 items
            # arrive in partial batches (accumulated in _on_message).
            playlists = self._send_command(
                "music/playlists/library_items", {"limit": 1000},
                timeout=15)
        except Exception:
            playlists = []
        with self._lock:
            if isinstance(players, list):
                self._players = {p.get("player_id"): p for p in players
                                 if isinstance(p, dict) and p.get("player_id")}
            if isinstance(queues, list):
                self._queues = {q.get("queue_id"): q for q in queues
                                if isinstance(q, dict) and q.get("queue_id")}
            if isinstance(playlists, list):
                self._playlists = playlists
            self._last_seen = time.time()

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------

    def status(self):
        with self._lock:
            return {
                "configured": self.configured,
                "connected": self._connected,
                "authenticated": self._authenticated,
                "error": self._error,
                "players": len(self._players),
                "server": self._server_info.get("version")
                if isinstance(self._server_info, dict) else None,
                "last_seen": self._last_seen or None,
            }

    def players(self):
        """Cached player list (empty when not connected)."""
        if not self._connected:
            self._refresh_state()
        with self._lock:
            out = []
            for p in self._players.values():
                out.append({
                    "player_id": p.get("player_id"),
                    "name": p.get("name"),
                    "state": p.get("playback_state") or p.get("state"),
                    "volume_level": p.get("volume_level"),
                    "powered": p.get("powered"),
                    "available": p.get("available", True),
                })
            return out

    def playlists(self):
        if not self._connected:
            self._refresh_state()
        with self._lock:
            out = []
            for pl in self._playlists:
                if not isinstance(pl, dict):
                    continue
                out.append({
                    "uri": pl.get("uri"),
                    "name": pl.get("name"),
                    "provider": pl.get("provider"),
                    "item_id": pl.get("item_id"),
                })
            return out

    def _elapsed_for(self, player):
        """Elapsed seconds for a player: queue first, then the player."""
        pid = player.get("player_id")
        with self._lock:
            q = self._queues.get(pid) or {}
        elapsed = q.get("elapsed_time")
        if elapsed is None:
            elapsed = player.get("elapsed_time")
        return elapsed

    @staticmethod
    def _player_state(player):
        """Playback state, tolerating MA's field renames across releases.

        2.10-era servers report ``playback_state`` on the player (and
        ``state`` on the queue); older ones report ``state`` on both.
        """
        return ((player or {}).get("playback_state")
                or (player or {}).get("state"))

    def _current_item_for(self, player):
        """Current media item for a player, as a plain media-item dict.

        Prefers the queue's ``current_item`` (a QueueItem wrapping the
        track in ``media_item``). Falls back to the player's own
        ``current_item`` (older servers) or ``current_media``
        (2.10-era PlayerMedia). Never indexes ``queue["items"]``: on
        2.10-era servers that field is a count (int), not a list, so
        ``len(items)`` raised and now_playing() always returned None.
        """
        pid = player.get("player_id")
        with self._lock:
            q = self._queues.get(pid) or {}
        queue_item = q.get("current_item")
        if isinstance(queue_item, dict):
            media = queue_item.get("media_item")
            if isinstance(media, dict):
                item = dict(media)
                item.setdefault("name", queue_item.get("name"))
                item.setdefault("duration", queue_item.get("duration"))
                return item
            return queue_item
        item = player.get("current_item")
        if isinstance(item, dict):
            return item
        media = player.get("current_media")
        if isinstance(media, dict):
            item = dict(media)
            item.setdefault("name", media.get("title"))
            return item
        return None

    def now_playing(self, player_id=None):
        """Normalised now-playing track for one player (or the playing one).

        Returns None when nothing is playing or MA is unreachable.
        """
        with self._lock:
            players = list(self._players.values())
        if not players:
            self._refresh_state()
            with self._lock:
                players = list(self._players.values())
        if not players:
            return None
        target = None
        if player_id:
            target = next((p for p in players
                           if p.get("player_id") == player_id), None)
        if target is None:
            target = next((p for p in players
                           if self._player_state(p) == "playing"), None)
        if target is None:
            # The queue carries its own state; a player whose queue is
            # playing counts even if the player snapshot lags behind.
            with self._lock:
                queues = dict(self._queues)
            target = next(
                (p for p in players
                 if (queues.get(p.get("player_id")) or {}).get("state")
                 == "playing"),
                None)
        if target is None:
            target = next((p for p in players
                           if p.get("current_item")
                           or p.get("current_media")), None)
        if target is None:
            return None
        item = self._current_item_for(target)
        if not item:
            return None
        return _norm_track(item, target, self._elapsed_for(target),
                           self.music_root)

    def play_media(self, player_id, uri, name=None):
        """Start a playlist/track URI on a player. Returns True on success.

        ``media`` goes as a list of URI strings — the shape verified
        end-to-end against live MA 2.10.1. The old code sent a bare
        ``{"uri": ..., "name": ...}`` dict, which MA rejects: a dict is
        parsed as a MediaItem, and MediaItem requires item_id, provider
        and media_type, so the server answered with a validation error
        and preset Play always reported "could not start the playlist".
        """
        if not player_id or not uri:
            return False
        try:
            res = self._send_command(
                "player_queues/play_media",
                {"queue_id": player_id,
                 "media": [uri],
                 "option": "replace"}, timeout=15)
        except Exception:
            return False
        return not (isinstance(res, dict) and res.get("error"))

    def play(self, player_id):
        try:
            self._send_command("players/play", {"player_id": player_id},
                               timeout=10)
            return True
        except Exception:
            return False

    def pause(self, player_id):
        try:
            self._send_command("players/pause", {"player_id": player_id},
                               timeout=10)
            return True
        except Exception:
            return False

    def volume_set(self, player_id, level):
        try:
            self._send_command(
                "players/volume_set",
                {"player_id": player_id, "volume_level": int(level)},
                timeout=10)
            return True
        except Exception:
            return False
