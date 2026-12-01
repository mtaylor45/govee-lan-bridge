"""Sequences — versioned choreography documents (Sprint 2, "Choreography").

A sequence is a versioned JSON document, one file per sequence in
``data/sequences/<id>.json``::

    {"version": 1, "id": "seq-xxxxxxxx", "name": "Christmas Opener",
     "bpm": 120, "bars": 32, "tags": ["christmas"], "favorite": false,
     "tracks": [{"id": "track-xxx", "target_type": "zone"|"room"|"all",
       "target_id": "<id or null>", "offset_beats": 0, "mirror_of": null,
       "mirror_mode": "reverse"|"invert", "alternate": false,
       "steps": [{"start_bar": 0, "bars": 8, "pattern": "chase",
         "palette": ["#ff0000"], "speed": 1.0, "intensity": 0.8,
         "params": {}}]}],
     "created": "...", "updated": "..."}

Validation lives in :func:`validate_sequence`; storage in
:class:`SequencesStore` (one atomic file per sequence, same
tmp + ``os.replace`` convention as :class:`presets.PresetsStore`).

Pattern names come from :mod:`patterns` (``ALL_PATTERNS``) — the
effect-library module built in parallel. Until that module lands,
the five patterns from :mod:`music_sync` are used so this module
still imports.
"""

import datetime
import json
import math
import os
import re
import threading
import uuid

try:
    from patterns import ALL_PATTERNS
except ImportError:  # pragma: no cover - patterns.py lands with worker B
    from music_sync import PATTERNS as ALL_PATTERNS

CURRENT_VERSION = 1

TARGET_TYPES = ("zone", "room", "all")
MIRROR_MODES = ("reverse", "invert")

_HEX6 = re.compile(r"^#[0-9a-fA-F]{6}$")
_HEX3 = re.compile(r"^#[0-9a-fA-F]{3}$")


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _clean_strs(values):
    out = []
    for v in values or []:
        if isinstance(v, str) and v.strip() and v.strip() not in out:
            out.append(v.strip())
    return out


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _as_int(v):
    """int(v) for ints and integral floats, else None."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return None


def _as_beat(v):
    """A bar position: int, or a float on the whole-beat grid.

    Steps snap to beats (0.25 bar) in the timeline editor, so a
    start_bar may be 2.5. Returns an int for whole bars, a float
    otherwise, or None when the value is not on the beat grid.
    """
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        quarters = v * 4.0
        if abs(quarters - round(quarters)) < 1e-9:
            return int(v) if v.is_integer() else v
    return None


def _fmt_bar(v):
    """Format a bar position without a trailing '.0'."""
    f = float(v)
    return str(int(f)) if f.is_integer() else ("%.2f" % f).rstrip("0") \
        .rstrip(".")


def _clean_hex(value):
    """Normalise a hex colour string to lowercase ``#rrggbb`` or None."""
    if not isinstance(value, str):
        return None
    v = value.strip()
    if _HEX6.match(v):
        return v.lower()
    if _HEX3.match(v):
        return ("#" + "".join(c * 2 for c in v[1:])).lower()
    return None


def _clamp_number(value, lo, hi, field):
    """float(value) clamped to [lo, hi]; (value, None) or (None, error)."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None, "%s must be a number" % field
    return max(lo, min(hi, num)), None


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

def _validate_step(step, track_id):
    if not isinstance(step, dict):
        return None, "step in track %s must be an object" % track_id
    start_bar = _as_beat(step.get("start_bar"))
    if start_bar is None or start_bar < 0:
        return None, ("step in track %s: start_bar must be a bar position "
                      ">= 0 on the beat grid (multiples of 0.25)"
                      % track_id)
    bars = _as_int(step.get("bars"))
    if bars is None or bars < 1:
        return None, ("step in track %s: bars must be an integer "
                      ">= 1" % track_id)
    pattern = step.get("pattern")
    if pattern not in ALL_PATTERNS:
        return None, ("step in track %s: pattern must be one of %s"
                      % (track_id, ", ".join(ALL_PATTERNS)))
    palette_in = step.get("palette")
    if not isinstance(palette_in, list) or not 1 <= len(palette_in) <= 8:
        return None, ("step in track %s: palette must be a list of 1..8 "
                      "hex colours" % track_id)
    palette = []
    for c in palette_in:
        clean = _clean_hex(c)
        if clean is None:
            return None, ("step in track %s: palette entry %r is not a "
                          "hex colour" % (track_id, c))
        palette.append(clean)
    speed, err = _clamp_number(step.get("speed", 1.0), 0.2, 2.0, "speed")
    if err:
        return None, "step in track %s: %s" % (track_id, err)
    intensity, err = _clamp_number(step.get("intensity", 0.8), 0.1, 1.0,
                                   "intensity")
    if err:
        return None, "step in track %s: %s" % (track_id, err)
    params = step.get("params", {})
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return None, "step in track %s: params must be an object" % track_id
    return {
        "start_bar": start_bar,
        "bars": bars,
        "pattern": pattern,
        "palette": palette,
        "speed": speed,
        "intensity": intensity,
        "params": dict(params),
    }, None


def _validate_track(track):
    if not isinstance(track, dict):
        return None, "each track must be an object"
    track_id = track.get("id")
    if track_id is None:
        track_id = "track-" + uuid.uuid4().hex[:8]
    elif not isinstance(track_id, str) or not track_id.strip():
        return None, "track id must be a non-empty string"
    else:
        track_id = track_id.strip()
    target_type = track.get("target_type")
    if target_type not in TARGET_TYPES:
        return None, ("track %s: target_type must be one of %s"
                      % (track_id, ", ".join(TARGET_TYPES)))
    target_id = track.get("target_id")
    if target_id is not None:
        if not isinstance(target_id, str):
            return None, "track %s: target_id must be a string or null" \
                % track_id
        target_id = target_id.strip() or None
    if target_type == "all":
        target_id = None
    offset = track.get("offset_beats", 0)
    if not _is_number(offset) or offset < 0:
        return None, "track %s: offset_beats must be a number >= 0" % track_id
    mirror_of = track.get("mirror_of")
    if mirror_of is not None:
        if not isinstance(mirror_of, str) or not mirror_of.strip():
            return None, ("track %s: mirror_of must be a track id or "
                          "null" % track_id)
        mirror_of = mirror_of.strip()
    mirror_mode = track.get("mirror_mode", "reverse")
    if mirror_mode not in MIRROR_MODES:
        return None, ("track %s: mirror_mode must be one of %s"
                      % (track_id, ", ".join(MIRROR_MODES)))
    steps_in = track.get("steps", [])
    if steps_in is None:
        steps_in = []
    if not isinstance(steps_in, list):
        return None, "track %s: steps must be a list" % track_id
    steps = []
    for step in steps_in:
        clean, err = _validate_step(step, track_id)
        if err:
            return None, err
        steps.append(clean)
    # Steps within one track must not overlap.
    ordered = sorted(steps, key=lambda s: s["start_bar"])
    for prev, cur in zip(ordered, ordered[1:]):
        prev_end = prev["start_bar"] + prev["bars"]
        if cur["start_bar"] < prev_end:
            return None, ("track %s: steps overlap (step starting at bar "
                          "%s runs to bar %s, next starts at bar %s)"
                          % (track_id, _fmt_bar(prev["start_bar"]),
                             _fmt_bar(prev_end), _fmt_bar(cur["start_bar"])))
    return {
        "id": track_id,
        "target_type": target_type,
        "target_id": target_id,
        "offset_beats": offset,
        "mirror_of": mirror_of,
        "mirror_mode": mirror_mode,
        "alternate": bool(track.get("alternate", False)),
        "steps": steps,
    }, None


def validate_sequence(data, partial=False):
    """Validate (and normalise) sequence input.

    Returns ``(cleaned_dict, error)`` — error is None on success.
    ``partial`` allows PATCH-style updates with only some fields.
    Files with a missing ``version`` or version 0 are treated as
    version 1 with defaults filled in; version > 1 is rejected.
    """
    if not isinstance(data, dict):
        return None, "sequence must be an object"
    cleaned = {}
    if not partial or "version" in data:
        version = data.get("version", 0)
        if version is None:
            version = 0
        if version not in (0, 1):
            return None, "unsupported sequence version: %r" % (version,)
        cleaned["version"] = 1
    if not partial or "name" in data:
        name = (data.get("name") or "").strip() \
            if isinstance(data.get("name"), str) else ""
        if not name:
            return None, "name required"
        cleaned["name"] = name
    if "bpm" in data:
        bpm = data.get("bpm")
        if bpm is not None:
            if not _is_number(bpm) or bpm <= 0:
                return None, "bpm must be a positive number or null"
            bpm = float(bpm)
        cleaned["bpm"] = bpm
    tracks = None
    if not partial or "tracks" in data:
        tracks_in = data.get("tracks")
        if not isinstance(tracks_in, list) or len(tracks_in) < 1:
            return None, "tracks must be a list with at least one entry"
        tracks = []
        seen_ids = set()
        for track in tracks_in:
            clean, err = _validate_track(track)
            if err:
                return None, err
            if clean["id"] in seen_ids:
                return None, "duplicate track id: %s" % clean["id"]
            seen_ids.add(clean["id"])
            tracks.append(clean)
        # mirror_of must reference another track in the same sequence.
        for track in tracks:
            mirror_of = track["mirror_of"]
            if mirror_of is not None:
                if mirror_of == track["id"]:
                    return None, ("track %s: mirror_of must reference "
                                  "another track" % track["id"])
                if mirror_of not in seen_ids:
                    return None, ("track %s: mirror_of references "
                                  "unknown track %s"
                                  % (track["id"], mirror_of))
        cleaned["tracks"] = tracks
    if "bars" in data or (not partial and tracks is not None):
        last_end = 0
        if tracks is not None:
            for track in tracks:
                for step in track["steps"]:
                    last_end = max(last_end,
                                   step["start_bar"] + step["bars"])
        if "bars" in data and data.get("bars") is not None:
            bars = _as_int(data.get("bars"))
            if bars is None or bars < 1:
                return None, "bars must be an integer >= 1"
            if bars < last_end:
                return None, (("bars (%d) is shorter than the last step "
                               "(ends at bar %s)")
                              % (bars, _fmt_bar(last_end)))
            cleaned["bars"] = bars
        elif tracks is not None:
            # Derive the length from the steps (min 1, rounded up so a
            # step ending mid-bar is still covered).
            cleaned["bars"] = max(1, math.ceil(last_end))
    if "tags" in data:
        cleaned["tags"] = _clean_strs(data.get("tags"))
    if "favorite" in data:
        cleaned["favorite"] = bool(data.get("favorite"))
    if not partial:
        # Full documents are canonical: optional fields get defaults.
        cleaned.setdefault("bpm", None)
        cleaned.setdefault("tags", [])
        cleaned.setdefault("favorite", False)
    return cleaned, None


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------

class SequencesStore:
    """One atomic JSON file per sequence in ``dir_path``.

    Mirrors :class:`presets.PresetsStore` conventions: favourites
    first, then name-sorted listings; ``load_errors`` records files
    that could not be loaded (bad JSON, unsupported version,
    validation failure) instead of crashing the store.
    """

    def __init__(self, dir_path):
        self.dir_path = dir_path
        self._lock = threading.Lock()
        self._sequences = {}
        self.load_errors = []
        self.load()

    def load(self):
        self._sequences = {}
        self.load_errors = []
        try:
            names = sorted(os.listdir(self.dir_path)) \
                if os.path.isdir(self.dir_path) else []
        except OSError as e:
            self.load_errors.append("cannot list %s: %s"
                                    % (self.dir_path, e))
            return
        for name in names:
            if not name.endswith(".json"):
                continue
            path = os.path.join(self.dir_path, name)
            try:
                with open(path) as f:
                    data = json.load(f)
            except Exception as e:  # noqa: BLE001 - corrupt file: skip it
                self.load_errors.append("%s: unreadable JSON: %s"
                                        % (name, e))
                continue
            if not isinstance(data, dict):
                self.load_errors.append("%s: not an object" % name)
                continue
            version = data.get("version", 0)
            if isinstance(version, int) and not isinstance(version, bool) \
                    and version > CURRENT_VERSION:
                self.load_errors.append(
                    "%s: unsupported sequence version %s" % (name, version))
                continue
            cleaned, err = validate_sequence(data)
            if err:
                self.load_errors.append("%s: %s" % (name, err))
                continue
            seq_id = data.get("id")
            if not seq_id or not isinstance(seq_id, str):
                self.load_errors.append("%s: missing id" % name)
                continue
            seq = dict(cleaned)
            seq["id"] = seq_id
            seq["created"] = data.get("created") or _now()
            seq["updated"] = data.get("updated") or seq["created"]
            self._sequences[seq_id] = seq

    def _save_file(self, seq):
        os.makedirs(self.dir_path, exist_ok=True)
        path = os.path.join(self.dir_path, seq["id"] + ".json")
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(seq, f, indent=2)
        os.replace(tmp, path)

    def list(self, tag=None, favorite=None):
        with self._lock:
            out = list(self._sequences.values())
        if tag:
            out = [s for s in out if tag in (s.get("tags") or [])]
        if favorite is not None:
            want = favorite in (True, "1", "true", 1)
            out = [s for s in out if bool(s.get("favorite")) == want]
        out.sort(key=lambda s: (not s.get("favorite", False),
                                (s.get("name") or "").lower()))
        return out

    def get(self, seq_id):
        with self._lock:
            return self._sequences.get(seq_id)

    def tags(self):
        with self._lock:
            tags = set()
            for s in self._sequences.values():
                tags.update(s.get("tags") or [])
            return sorted(tags)

    def create(self, data):
        cleaned, err = validate_sequence(data)
        if err:
            return None, err
        now = _now()
        seq = {
            "id": "seq-" + uuid.uuid4().hex[:8],
            "name": cleaned["name"],
            "bpm": cleaned.get("bpm"),
            "bars": cleaned["bars"],
            "tags": cleaned.get("tags", []),
            "favorite": cleaned.get("favorite", False),
            "tracks": cleaned["tracks"],
            "created": now,
            "updated": now,
        }
        # Keep the validated version marker on the stored document.
        seq["version"] = 1
        with self._lock:
            self._sequences[seq["id"]] = seq
            self._save_file(seq)
        return seq, None

    def update(self, seq_id, data):
        cleaned, err = validate_sequence(data, partial=True)
        if err:
            return None, err
        with self._lock:
            seq = self._sequences.get(seq_id)
            if not seq:
                return None, "unknown sequence"
            # Re-validate the merged document: a partial change (new
            # tracks, a new mirror_of, a shorter bars) must still
            # leave a playable sequence.
            merged = dict(seq)
            merged.update(cleaned)
            _cleaned_full, err = validate_sequence(merged)
            if err:
                return None, err
            seq.update(cleaned)
            seq["updated"] = _now()
            self._save_file(seq)
            return seq, None

    def delete(self, seq_id):
        with self._lock:
            if seq_id not in self._sequences:
                return False
            del self._sequences[seq_id]
            path = os.path.join(self.dir_path, seq_id + ".json")
            try:
                os.remove(path)
            except OSError:
                pass
            return True

    def set_favorite(self, seq_id, favorite):
        with self._lock:
            seq = self._sequences.get(seq_id)
            if not seq:
                return None
            seq["favorite"] = bool(favorite)
            seq["updated"] = _now()
            self._save_file(seq)
            return seq

    def duplicate(self, seq_id):
        with self._lock:
            seq = self._sequences.get(seq_id)
            if not seq:
                return None, "unknown sequence"
            now = _now()
            copy = dict(seq)
            copy["id"] = "seq-" + uuid.uuid4().hex[:8]
            copy["name"] = seq.get("name", "") + " copy"
            copy["created"] = now
            copy["updated"] = now
            self._sequences[copy["id"]] = copy
            self._save_file(copy)
            return copy, None

    def export(self, seq_id):
        """Return a deep copy of the stored sequence dict (or None)."""
        import copy
        with self._lock:
            seq = self._sequences.get(seq_id)
            return copy.deepcopy(seq) if seq else None

    def import_data(self, data):
        """Validate and store a sequence, always under a NEW id."""
        cleaned, err = validate_sequence(data)
        if err:
            return None, err
        now = _now()
        seq = {
            "id": "seq-" + uuid.uuid4().hex[:8],
            "version": 1,
            "name": cleaned["name"],
            "bpm": cleaned.get("bpm"),
            "bars": cleaned["bars"],
            "tags": cleaned.get("tags", []),
            "favorite": cleaned.get("favorite", False),
            "tracks": cleaned["tracks"],
            "created": now,
            "updated": now,
        }
        with self._lock:
            self._sequences[seq["id"]] = seq
            self._save_file(seq)
        return seq, None
