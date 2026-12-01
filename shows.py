"""Shows — ordered playlists of sequences + songs (Sprint 2).

A show is a single document in ``data/shows.json``::

    {"id": "show-xxxxxxxx", "name": "Christmas Eve Show", "loop": true,
     "items": [{"sequence_id": "seq-...",
                "song": {"uri": "spotify://playlist/...", "name": "...",
                         "player": "Kitchen"}}],
     "tags": [], "favorite": false, "created": "...", "updated": "..."}

Validation lives in :func:`validate_show`; storage in
:class:`ShowsStore` (same atomic-save conventions as
:class:`presets.PresetsStore`); playback in :class:`ShowRunner`,
which drives a :class:`sequence_engine.SequenceEngine` item by
item and starts each item's song through the Music Assistant
client. A missing sequence is skipped, never fatal; a missing
Music Assistant connection degrades to lights-only, never fatal.
"""

import copy
import datetime
import json
import os
import threading
import time
import uuid

from transitions import Crossfade


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _clean_strs(values):
    out = []
    for v in values or []:
        if isinstance(v, str) and v.strip() and v.strip() not in out:
            out.append(v.strip())
    return out


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

def _validate_song(song, index):
    if song is None:
        return None, None
    if not isinstance(song, dict):
        return None, "item %d: song must be an object" % index
    cleaned = {}
    for field in ("uri", "name", "player"):
        if field in song:
            value = song.get(field)
            if value is not None and not isinstance(value, str):
                return None, "item %d: song.%s must be a string" \
                    % (index, field)
            cleaned[field] = (value or "").strip() or None
    return cleaned, None


def validate_show(data, partial=False):
    """Validate (and normalise) show input.

    Returns ``(cleaned_dict, error)`` — error is None on success.
    ``partial`` allows PATCH-style updates with only some fields.
    """
    if not isinstance(data, dict):
        return None, "show must be an object"
    cleaned = {}
    if not partial or "name" in data:
        name = (data.get("name") or "").strip() \
            if isinstance(data.get("name"), str) else ""
        if not name:
            return None, "name required"
        cleaned["name"] = name
    if "loop" in data:
        cleaned["loop"] = bool(data.get("loop"))
    if not partial or "items" in data:
        items_in = data.get("items")
        if not isinstance(items_in, list) or len(items_in) < 1:
            return None, "items must be a list with at least one entry"
        items = []
        for i, item in enumerate(items_in):
            if not isinstance(item, dict):
                return None, "item %d must be an object" % i
            seq_id = item.get("sequence_id")
            if not isinstance(seq_id, str) or not seq_id.strip():
                return None, ("item %d: sequence_id must be a non-empty "
                              "string" % i)
            song, err = _validate_song(item.get("song"), i)
            if err:
                return None, err
            entry = {"sequence_id": seq_id.strip()}
            if song is not None:
                entry["song"] = song
            items.append(entry)
        cleaned["items"] = items
    if "tags" in data:
        cleaned["tags"] = _clean_strs(data.get("tags"))
    if "favorite" in data:
        cleaned["favorite"] = bool(data.get("favorite"))
    return cleaned, None


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------

class ShowsStore:
    """Atomic JSON store for shows (``data/shows.json``).

    Mirrors :class:`presets.PresetsStore` conventions; ``load_errors``
    records a corrupt file instead of dropping the store silently.
    """

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._shows = {}
        self.load_errors = []
        self.load()

    def load(self):
        self._shows = {}
        self.load_errors = []
        try:
            if os.path.exists(self.path):
                with open(self.path) as f:
                    data = json.load(f)
                items = data.get("shows", []) if isinstance(data, dict) \
                    else data
                self._shows = {s["id"]: s for s in items
                               if isinstance(s, dict) and s.get("id")}
        except Exception as e:  # noqa: BLE001 - corrupt file: start empty
            self._shows = {}
            self.load_errors.append("cannot load %s: %s" % (self.path, e))

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"shows": list(self._shows.values())}, f, indent=2)
        os.replace(tmp, self.path)

    def list(self, tag=None, favorite=None):
        with self._lock:
            out = list(self._shows.values())
        if tag:
            out = [s for s in out if tag in (s.get("tags") or [])]
        if favorite is not None:
            want = favorite in (True, "1", "true", 1)
            out = [s for s in out if bool(s.get("favorite")) == want]
        out.sort(key=lambda s: (not s.get("favorite", False),
                                (s.get("name") or "").lower()))
        return out

    def get(self, show_id):
        with self._lock:
            return self._shows.get(show_id)

    def tags(self):
        with self._lock:
            tags = set()
            for s in self._shows.values():
                tags.update(s.get("tags") or [])
            return sorted(tags)

    def create(self, data):
        cleaned, err = validate_show(data)
        if err:
            return None, err
        now = _now()
        show = {
            "id": "show-" + uuid.uuid4().hex[:8],
            "name": cleaned["name"],
            "loop": cleaned.get("loop", True),
            "items": cleaned["items"],
            "tags": cleaned.get("tags", []),
            "favorite": cleaned.get("favorite", False),
            "created": now,
            "updated": now,
        }
        with self._lock:
            self._shows[show["id"]] = show
            self.save()
        return show, None

    def update(self, show_id, data):
        cleaned, err = validate_show(data, partial=True)
        if err:
            return None, err
        with self._lock:
            show = self._shows.get(show_id)
            if not show:
                return None, "unknown show"
            show.update(cleaned)
            show["updated"] = _now()
            self.save()
            return show, None

    def delete(self, show_id):
        with self._lock:
            if show_id not in self._shows:
                return False
            del self._shows[show_id]
            self.save()
            return True

    def set_favorite(self, show_id, favorite):
        with self._lock:
            show = self._shows.get(show_id)
            if not show:
                return None
            show["favorite"] = bool(favorite)
            show["updated"] = _now()
            self.save()
            return show

    def duplicate(self, show_id):
        with self._lock:
            show = self._shows.get(show_id)
            if not show:
                return None, "unknown show"
            now = _now()
            dup = copy.deepcopy(show)
            dup["id"] = "show-" + uuid.uuid4().hex[:8]
            dup["name"] = show.get("name", "") + " copy"
            dup["created"] = now
            dup["updated"] = now
            self._shows[dup["id"]] = dup
            self.save()
            return dup, None


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------

class ShowRunner:
    """Plays a show item by item.

    ``sequence_engine`` is a SequenceEngine, ``sequences_store`` a
    SequencesStore, ``shows_store`` a ShowsStore, ``ma_client`` a
    MusicAssistantClient (or None), ``beat_clock`` a BeatClock (or
    None — only used as a bpm fallback for transitions).
    """

    _WATCH_INTERVAL = 0.25

    def __init__(self, sequence_engine, sequences_store, shows_store,
                 ma_client, beat_clock):
        self._engine = sequence_engine
        self._sequences = sequences_store
        self._shows = shows_store
        self._ma = ma_client
        self._clock = beat_clock
        self._lock = threading.Lock()
        self._running = False
        self._show_id = None
        self._show_name = None
        self._show = None
        self._item_index = 0
        self._loop = True
        self._loop_count = 0
        self._current_player = None
        self._current_song = None
        self._warning = None
        self._watching = False
        self._watch_thread = None

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    def start(self, show_id, transition=None):
        """Start a show. Raises ValueError for an unknown show id.

        Returns True when an item is playing, False when every item's
        sequence is missing (the warning in :meth:`status` says so).
        """
        show = self._shows.get(show_id)
        if not show:
            raise ValueError("unknown show: %s" % show_id)
        self.stop()
        items = show.get("items") or []
        with self._lock:
            self._show = show
            self._show_id = show.get("id")
            self._show_name = show.get("name")
            self._loop = bool(show.get("loop", True))
            self._loop_count = 0
            self._item_index = 0
            self._warning = None
            self._current_player = None
            self._current_song = None
            self._running = True
            self._watching = True
        started = False
        for idx in range(len(items)):
            if self._start_item(idx,
                                transition=transition if idx == 0 else None):
                started = True
                break
        if not started:
            with self._lock:
                self._running = False
                self._watching = False
                if not self._warning:
                    self._warning = "all sequences in the show are missing"
            return False
        self._watch_thread = threading.Thread(target=self._watch, daemon=True)
        self._watch_thread.start()
        return True

    def stop(self):
        """Stop the show: engine off, current player paused (best
        effort, never raises). Idempotent."""
        with self._lock:
            self._running = False
            self._watching = False
        self._halt_playback()
        t = self._watch_thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2)
        self._watch_thread = None

    def status(self):
        with self._lock:
            running = self._running
            show_id = self._show_id
            name = self._show_name
            idx = self._item_index
            loop = self._loop
            loop_count = self._loop_count
            warning = self._warning
            current_song = self._current_song
            show = self._show
        items = (show or {}).get("items") or []
        current_seq = items[idx].get("sequence_id") \
            if 0 <= idx < len(items) else None
        bar = 0
        beat = 0
        try:
            st = self._engine.status()
            bar = st.get("bar", 0)
            beat = st.get("beat", 0)
        except Exception:
            pass
        return {
            "running": running,
            "show_id": show_id,
            "name": name,
            "item_index": idx,
            "items_total": len(items),
            "current_sequence_id": current_seq,
            "current_song": current_song,
            "loop_count": loop_count,
            "loop": loop,
            "bar": bar,
            "beat": beat,
            "warning": warning,
        }

    # ------------------------------------------------------------------
    # items
    # ------------------------------------------------------------------

    def _start_item(self, idx, transition=None):
        """Start item ``idx``: its sequence (loop=False) and its song.

        Returns False when the item's sequence does not exist (the
        caller tries the next item); never raises for MA problems.
        """
        with self._lock:
            show = self._show
        if not show:
            return False
        items = show.get("items") or []
        if idx < 0 or idx >= len(items):
            return False
        item = items[idx]
        seq_id = item.get("sequence_id")
        seq = self._sequences.get(seq_id) if seq_id else None
        if not seq:
            with self._lock:
                self._warning = "sequence %s is missing; skipped" % seq_id
            return False
        try:
            self._engine.start(seq, transition=transition, loop=False)
        except Exception as e:  # noqa: BLE001 - keep the show going
            with self._lock:
                self._warning = "could not start sequence %s: %s" \
                    % (seq_id, e)
            return False
        song = item.get("song") or {}
        uri = song.get("uri")
        player = song.get("player")
        name = song.get("name")
        with self._lock:
            self._item_index = idx
            self._current_song = name or None
            self._current_player = player if (uri and player) else None
        if uri and player:
            self._play_song(player, uri, name)
        return True

    def _advance(self):
        """Move to the next playable item; wrap or stop at the end."""
        with self._lock:
            if not self._running:
                return
            show = self._show
            idx = self._item_index
            loop = self._loop
        items = (show or {}).get("items") or []
        n = len(items)
        if n == 0:
            self._stop_clean("show has no items")
            return
        nxt = idx
        for _attempt in range(n):
            nxt += 1
            if nxt >= n:
                if not loop:
                    self._stop_clean(None)
                    return
                nxt = 0
                with self._lock:
                    self._loop_count += 1
            if self._start_item(nxt, transition=self._end_transition()):
                return
            # Missing sequence: warning recorded, try the next item.
        self._stop_clean("all sequences in the show are missing")

    def _stop_clean(self, warning):
        """End-of-show stop from the watcher thread."""
        with self._lock:
            if warning:
                self._warning = warning
            self._running = False
            self._watching = False
        self._halt_playback()

    def _halt_playback(self):
        try:
            self._engine.stop()
        except Exception:
            pass
        with self._lock:
            player = self._current_player
        if player and self._ma_connected():
            try:
                self._ma.pause(player)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # music
    # ------------------------------------------------------------------

    def _ma_connected(self):
        if self._ma is None:
            return False
        try:
            return bool(self._ma.status().get("connected"))
        except Exception:
            return False

    def _play_song(self, player, uri, name):
        """Start a song; lights-only with a warning when MA is down."""
        if not self._ma_connected():
            with self._lock:
                self._warning = ("Music Assistant is not connected; "
                                 "lights only")
            return False
        try:
            ok = self._ma.play_media(player, uri, name)
        except Exception:
            ok = False
        if not ok:
            with self._lock:
                self._warning = ("could not start song on %s; lights only"
                                 % player)
            return False
        return True

    def _end_transition(self):
        """A 2-beat crossfade from the frame the engine last sent."""
        try:
            from_frame = self._engine.last_frame
        except Exception:
            from_frame = {}
        if not from_frame:
            return None
        bpm = None
        try:
            bpm = self._engine.status().get("bpm")
        except Exception:
            bpm = None
        if not bpm and self._clock is not None:
            try:
                bpm = self._clock.bpm
            except Exception:
                bpm = None
        if not bpm:
            bpm = 120.0
        try:
            return Crossfade(from_frame, beats=2, bpm=float(bpm))
        except Exception:
            return None

    # ------------------------------------------------------------------
    # watcher
    # ------------------------------------------------------------------

    def _watch(self):
        while True:
            with self._lock:
                if not self._watching:
                    return
            try:
                self._poll_once()
            except Exception:
                pass  # never crash the watcher thread
            time.sleep(self._WATCH_INTERVAL)

    def _poll_once(self):
        with self._lock:
            if not self._running or not self._watching:
                return
            show = self._show
            idx = self._item_index
        if not show:
            return
        items = show.get("items") or []
        if idx < 0 or idx >= len(items):
            return
        try:
            st = self._engine.status()
        except Exception:
            return
        # Only advance for the item actually playing (guards the
        # window between one item ending and the next starting).
        if st.get("sequence_id") != items[idx].get("sequence_id"):
            return
        total = st.get("total_bars") or 0
        if total and st.get("bar", 0) >= total:
            self._advance()
