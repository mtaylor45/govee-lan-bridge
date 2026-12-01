"""Plexamp direct following (Sprint 3 — design §6, layer 2).

Follows Plexamp playback directly through Plex ``/status/sessions``,
outside Music Assistant: when Plexamp starts playing, the bridge
follows it like any other music source; when it pauses or stops,
the lights settle. Plex as a provider *inside* Music Assistant is
still the preferred path (design §6, layer 1) — this module is the
fallback for Plexamp played directly.

Config: ``data/plexamp.json``::

    {"server_url": "http://<plex-host>:32400", "token": "<plex token>",
     "player_name": "Plexamp", "enabled": false}

``enabled`` defaults to false — the client does nothing until it is
explicitly enabled. Environment variables override the file:
``PLEX_URL`` and ``PLEX_TOKEN`` (same names as ``docker-compose.yml``
already documents for the bridge). The token is never logged,
printed, or returned by :meth:`PlexampClient.status` — status only
reports ``configured: true/false`` and the server host, never the
token itself.

Polling: one daemon thread, ``GET /status/sessions`` with the
``X-Plex-Token`` header every 5 s (stdlib ``urllib`` +
``xml.etree`` only, no new dependency). A failed poll degrades
silently: one warning is logged, then the thread stays quiet until
the server recovers — no retry spam, no crash, and the thread is
never killed by a failed poll.

Callbacks (injected by the bridge, which wires them to the beat
clock + music sync):

* ``on_track(track_info)`` — a track started playing (new track, or
  resumed after pause/stop). ``track_info`` is a beat-clock-shaped
  dict: ``track_id``, ``title``, ``artist``, ``album``,
  ``duration_ms``, ``progress_ms``, ``is_playing`` (True),
  ``player`` and ``source`` (``"plexamp"``).
* ``on_stop()`` — playback paused or stopped (or the session went
  away). The bridge wires this to settling the lights.

Only state *changes* fire a callback — a steady playing track does
not re-fire ``on_track`` every poll.
"""

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

logger = logging.getLogger(__name__)

DEFAULT_POLL_INTERVAL = 5.0
_SESSIONS_PATH = "/status/sessions"


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

def validate_config(data):
    """Validate (and normalise) Plexamp config input.

    Returns ``(cleaned_dict, error)`` — error is None on success.
    ``token`` is optional (absent keeps whatever is stored); an
    explicitly empty token clears it. ``enabled`` defaults to False.
    """
    if not isinstance(data, dict):
        return None, "config must be an object"
    cleaned = {}
    if "server_url" in data:
        url = data.get("server_url")
        if url is not None:
            if not isinstance(url, str) or not url.strip():
                return None, "server_url must be a non-empty string"
            url = url.strip().rstrip("/")
            parsed = urllib.parse.urlparse(url)
            if parsed.scheme not in ("http", "https") \
                    or not parsed.hostname:
                return None, ("server_url must be an http(s) URL with "
                              "a host")
            cleaned["server_url"] = url
    if "token" in data:
        token = data.get("token")
        if token is not None and not isinstance(token, str):
            return None, "token must be a string"
        cleaned["token"] = (token or "").strip()
    if "player_name" in data:
        name = data.get("player_name")
        if name is not None and not isinstance(name, str):
            return None, "player_name must be a string"
        cleaned["player_name"] = (name or "").strip() or None
    if "enabled" in data:
        cleaned["enabled"] = bool(data.get("enabled"))
    return cleaned, None


def load_config(path):
    """Load config from ``path``, then apply env overrides.

    A missing or corrupt file degrades to defaults (disabled, not
    configured) — never raises. Env wins over the file:
    ``PLEX_URL`` overrides ``server_url``, ``PLEX_TOKEN`` overrides
    ``token``.
    """
    cfg = {"server_url": "", "token": "", "player_name": None,
           "enabled": False}
    try:
        if path and os.path.exists(path):
            with open(path) as f:
                data = json.load(f)
            if isinstance(data, dict):
                cleaned, err = validate_config(data)
                if err is None:
                    cfg.update(cleaned)
    except Exception:
        pass  # corrupt file: defaults (disabled), never fatal
    env_url = os.environ.get("PLEX_URL", "").strip()
    if env_url:
        cleaned, err = validate_config({"server_url": env_url})
        if err is None:
            cfg["server_url"] = cleaned["server_url"]
    env_token = os.environ.get("PLEX_TOKEN", "").strip()
    if env_token:
        cfg["token"] = env_token
    return cfg


def save_config(path, cfg):
    """Atomic save of a config dict (tmp file + replace, like the
    other stores). The token is written to the file — ``data/`` is
    gitignored and holds the other tokens too — but is never logged.
    """
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# session parsing (pure function — unit-testable without a server)
# ---------------------------------------------------------------------------

def parse_sessions(xml_text, player_name=None):
    """Parse a Plex ``/status/sessions`` XML document.

    Returns the current audio session as a track dict, or None when
    nothing matching is playing or paused. Video sessions are
    ignored — only ``<Track>`` (audio) counts. When ``player_name``
    is set, only that player's sessions match. A playing session is
    preferred; otherwise the first matching paused session is
    returned (so the caller can fire ``on_stop`` for it).

    ``xml_text`` may be ``str`` or ``bytes`` (bytes keep the XML
    encoding declaration Plex sends; a decoded ``str`` with one
    would fail to parse). Raises ValueError on malformed XML.
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        raise ValueError("malformed sessions XML: %s" % e)
    candidates = []
    for session in root:
        if session.tag != "Track":
            continue  # Video / photo sessions are not music
        player = session.find("Player")
        if player is None:
            continue
        title = player.get("title") or ""
        if player_name and title != player_name:
            continue
        state = (player.get("state") or "").lower()
        try:
            duration_ms = int(session.get("duration") or 0)
        except (TypeError, ValueError):
            duration_ms = 0
        try:
            progress_ms = int(session.get("viewOffset") or 0)
        except (TypeError, ValueError):
            progress_ms = 0
        track = {
            "track_id": session.get("ratingKey")
            or session.get("key")
            or "%s - %s" % (session.get("grandparentTitle") or "",
                            session.get("title") or ""),
            "title": session.get("title") or "",
            "artist": session.get("grandparentTitle") or "",
            "album": session.get("parentTitle") or "",
            "duration_ms": duration_ms,
            "progress_ms": progress_ms,
            "is_playing": state == "playing",
            "player": title,
            "source": "plexamp",
        }
        candidates.append(track)
    for track in candidates:
        if track["is_playing"]:
            return track
    return candidates[0] if candidates else None


# ---------------------------------------------------------------------------
# client
# ---------------------------------------------------------------------------

class PlexampClient:
    """Polls Plex sessions and reports playback changes via callbacks.

    ``config_path`` is ``data/plexamp.json`` (or None to run
    config-free, env-only). ``on_track`` / ``on_stop`` are injected
    callbacks; ``fetcher`` is an injectable ``fetcher(url, token) ->
    bytes`` for tests (default: real ``urllib`` fetch).
    ``poll_interval`` defaults to 5 s.
    """

    def __init__(self, config_path=None, on_track=None, on_stop=None,
                 fetcher=None, poll_interval=DEFAULT_POLL_INTERVAL):
        self.config_path = config_path
        self._on_track = on_track
        self._on_stop = on_stop
        self._fetcher = fetcher or self._default_fetch
        self._poll_interval = max(0.05, float(poll_interval))
        self._lock = threading.Lock()
        self._cfg = load_config(config_path)
        self._thread = None
        self._stop_evt = threading.Event()
        self._connected = False
        self._warned = False       # one warning per outage, then quiet
        self._last_seen = None     # epoch of last successful poll
        self._track = None         # current track dict (playing or paused)
        self._was_playing = False

    # ------------------------------------------------------------------
    # config
    # ------------------------------------------------------------------

    @property
    def configured(self):
        """True when both a server URL and a token are present."""
        with self._lock:
            return bool(self._cfg.get("server_url")
                        and self._cfg.get("token"))

    @property
    def enabled(self):
        with self._lock:
            return bool(self._cfg.get("enabled"))

    def apply_config(self, data):
        """Validate, save and apply a new config dict (from the API).

        A missing ``token`` keeps the stored one; an explicitly empty
        token clears it. Returns ``(cleaned, error)`` — on error
        nothing is saved or applied. Restarts the poll thread to
        match the new config.
        """
        cleaned, err = validate_config(data)
        if err:
            return None, err
        with self._lock:
            merged = dict(self._cfg)
            if "server_url" in cleaned:
                merged["server_url"] = cleaned["server_url"]
            if "token" in cleaned:
                merged["token"] = cleaned["token"]
            if "player_name" in cleaned:
                merged["player_name"] = cleaned["player_name"]
            if "enabled" in cleaned:
                merged["enabled"] = cleaned["enabled"]
            # Env overrides still win over the file on the next load;
            # apply them now too so the running client matches.
            env_url = os.environ.get("PLEX_URL", "").strip()
            if env_url:
                c, e = validate_config({"server_url": env_url})
                if e is None:
                    merged["server_url"] = c["server_url"]
            env_token = os.environ.get("PLEX_TOKEN", "").strip()
            if env_token:
                merged["token"] = env_token
            if self.config_path:
                save_config(self.config_path, merged)
            self._cfg = merged
        self.restart()
        return cleaned, None

    def reload(self):
        """Re-read config from file + env and restart the thread."""
        with self._lock:
            self._cfg = load_config(self.config_path)
        self.restart()

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    def start(self):
        """Start polling (no-op unless enabled and configured, or
        already running)."""
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            # Inline the configured check: the `configured` property
            # takes this same (non-reentrant) lock, so calling it
            # here would deadlock.
            if not self._cfg.get("enabled") \
                    or not (self._cfg.get("server_url")
                            and self._cfg.get("token")):
                return
            self._stop_evt.clear()
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def stop(self):
        """Stop polling. Idempotent; never blocks long."""
        self._stop_evt.set()
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2)
        with self._lock:
            self._thread = None

    def restart(self):
        """Stop, then start again under the current config."""
        self.stop()
        with self._lock:
            self._was_playing = False
            self._track = None
            self._connected = False
            self._warned = False
        self.start()

    @property
    def running(self):
        t = self._thread
        return bool(t and t.is_alive())

    # ------------------------------------------------------------------
    # state
    # ------------------------------------------------------------------

    def current_track(self):
        """Current track dict (playing or paused), or None."""
        with self._lock:
            return dict(self._track) if self._track else None

    def status(self):
        """Public status — the token never appears here (or in any
        log line): ``configured`` is a boolean and ``server`` is the
        host only."""
        with self._lock:
            cfg = dict(self._cfg)
            track = dict(self._track) if self._track else None
            host = ""
            if cfg.get("server_url"):
                parsed = urllib.parse.urlparse(cfg["server_url"])
                host = parsed.hostname or ""
                if parsed.port:
                    host += ":%d" % parsed.port
            return {
                "configured": bool(cfg.get("server_url")
                                   and cfg.get("token")),
                "enabled": bool(cfg.get("enabled")),
                "connected": self._connected,
                "server": host,
                "player": (track or {}).get("player")
                or cfg.get("player_name"),
                "track": track,
                "last_seen": (time.strftime("%Y-%m-%dT%H:%M:%S",
                                            time.localtime(self._last_seen))
                              if self._last_seen else None),
            }

    # ------------------------------------------------------------------
    # polling
    # ------------------------------------------------------------------

    def _default_fetch(self, url, token):
        """GET ``url`` with the X-Plex-Token header. Returns bytes."""
        req = urllib.request.Request(url,
                                     headers={"X-Plex-Token": token})
        with urllib.request.urlopen(req, timeout=3) as resp:
            return resp.read()

    def _sessions_url(self):
        return self._cfg.get("server_url", "").rstrip("/") + _SESSIONS_PATH

    def poll_once(self):
        """One poll cycle: fetch, parse, fire callbacks on change.

        Returns True when the server answered (even with no session),
        False on any failure. A failure never raises and never fires
        a callback — the client just stays quiet until recovery.
        """
        with self._lock:
            cfg = dict(self._cfg)
        if not cfg.get("server_url") or not cfg.get("token"):
            return False
        try:
            raw = self._fetcher(self._sessions_url(), cfg["token"])
        except Exception:
            with self._lock:
                self._connected = False
                if not self._warned:
                    self._warned = True
                    # Host only — the token is never logged.
                    host = urllib.parse.urlparse(
                        cfg["server_url"]).hostname or "plex"
                    logger.warning("Plex server %s unreachable; "
                                   "Plexamp following paused until it "
                                   "recovers", host)
            return False
        try:
            track = parse_sessions(raw, cfg.get("player_name"))
        except ValueError:
            with self._lock:
                self._connected = False
                if not self._warned:
                    self._warned = True
                    logger.warning("Plex server returned malformed "
                                   "sessions data; Plexamp following "
                                   "paused until it recovers")
            return False
        with self._lock:
            self._connected = True
            self._warned = False
            self._last_seen = time.time()
            was_playing = self._was_playing
            prev_id = (self._track or {}).get("track_id")
            self._track = track
            now_playing = bool(track and track["is_playing"])
            self._was_playing = now_playing
            new_track = now_playing and track["track_id"] != prev_id
            resumed = now_playing and not was_playing
            stopped = not now_playing and was_playing
        if new_track or resumed:
            self._fire_track(track)
        elif stopped:
            self._fire_stop()
        return True

    def _fire_track(self, track):
        if self._on_track:
            try:
                self._on_track(dict(track))
            except Exception:
                pass  # a callback must never kill the poll thread

    def _fire_stop(self):
        if self._on_stop:
            try:
                self._on_stop()
            except Exception:
                pass

    def _run(self):
        while not self._stop_evt.is_set():
            try:
                self.poll_once()
            except Exception:
                pass  # never crash the poll thread
            self._stop_evt.wait(self._poll_interval)
