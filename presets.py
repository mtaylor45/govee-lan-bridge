"""Presets — playlists tied to light shows (design §9).

One preset ties a playlist to a scene + music-sync pattern, with
tags and a favourite flag. Stored in ``data/presets.json`` (atomic
writes, like rooms/zones in ``store.json``). A preset never excludes
lights: ``lights`` just names rooms, zones and/or devices, and any
combination is allowed.

Preset shape (see design §9)::

    {
      "id": "preset-…",
      "name": "Friday Night Kitchen",
      "source": "ma",                       # "ma" | "plex"
      "playlist": {"uri": "spotify://playlist/…",
                   "name": "…", "provider": "spotify"},
      "player": "Kitchen",                   # MA player id (or name)
      "scene_id": "phantom-chase",           # optional
      "pattern": "chase",                    # pulse|chase|strobe|flashes|buildup
      "params": {"intensity": 0.8, "speed": 1.0,
                 "strobe": false, "strobe_cap_hz": 4.0,
                 "palette": null, "bpm_override": null,
                 "sequence": [{"pattern": "pulse", "bars": 8}, …]},
      "lights": {"rooms": [], "zones": [], "devices": []},
      "tags": ["party", "kitchen"],
      "favorite": true,
      "created": "…", "updated": "…"
    }

Strobe is opt-in per preset (``params.strobe`` defaults to False);
the engine enforces the rate caps regardless (design §8).
"""

import json
import os
import threading
import uuid

from music_sync import PATTERNS, palette_hex

SOURCES = ("ma", "plex")


def _clean_strs(values):
    out = []
    for v in values or []:
        if isinstance(v, str) and v.strip() and v.strip() not in out:
            out.append(v.strip())
    return out


def _clean_ids(values):
    return _clean_strs(values)


def validate_preset(data, partial=False):
    """Validate (and normalise) preset input.

    Returns ``(cleaned_dict, error)`` — error is None on success.
    ``partial`` allows PATCH-style updates with only some fields.
    """
    if not isinstance(data, dict):
        return None, "preset must be an object"
    cleaned = {}
    if not partial or "name" in data:
        name = (data.get("name") or "").strip()
        if not name:
            return None, "name required"
        cleaned["name"] = name
    if "source" in data:
        if data["source"] not in SOURCES:
            return None, "source must be 'ma' or 'plex'"
        cleaned["source"] = data["source"]
    if "playlist" in data:
        pl = data.get("playlist") or {}
        if not isinstance(pl, dict):
            return None, "playlist must be an object"
        uri = (pl.get("uri") or pl.get("ma_playlist_id") or "").strip()
        cleaned["playlist"] = {
            "uri": uri,
            "name": (pl.get("name") or "").strip(),
            "provider": (pl.get("provider") or "").strip(),
        }
    if "player" in data:
        cleaned["player"] = (data.get("player") or "").strip() or None
    if "scene_id" in data:
        cleaned["scene_id"] = (data.get("scene_id") or "").strip() or None
    if "pattern" in data:
        if data["pattern"] not in PATTERNS:
            return None, "pattern must be one of %s" % (", ".join(PATTERNS),)
        cleaned["pattern"] = data["pattern"]
    if "params" in data:
        p = data.get("params") or {}
        if not isinstance(p, dict):
            return None, "params must be an object"
        params = {}
        if "intensity" in p:
            params["intensity"] = max(0.1, min(1.0, float(p["intensity"])))
        if "speed" in p:
            params["speed"] = max(0.2, min(2.0, float(p["speed"])))
        if "brightness" in p:
            params["brightness"] = max(0.1, min(1.0, float(p["brightness"])))
        if "strobe" in p:
            params["strobe"] = bool(p["strobe"])
        if "strobe_cap_hz" in p:
            params["strobe_cap_hz"] = max(
                0.5, min(8.0, float(p["strobe_cap_hz"])))
        if "palette" in p:
            pal = p.get("palette")
            if isinstance(pal, str):
                # A palette name ("Great Hall") resolves to its hex list.
                pal = palette_hex(pal)
            params["palette"] = [c for c in pal if isinstance(c, str)][:8] \
                if isinstance(pal, list) else None
        if "bpm_override" in p:
            bpm = p.get("bpm_override")
            params["bpm_override"] = float(bpm) if bpm else None
        if "buildup_bars" in p:
            params["buildup_bars"] = max(1, int(p["buildup_bars"]))
        if "sequence" in p:
            seq = []
            for step in p.get("sequence") or []:
                if isinstance(step, dict) and \
                        step.get("pattern") in PATTERNS:
                    seq.append({"pattern": step["pattern"],
                                "bars": max(1, int(step.get("bars", 4)))})
            params["sequence"] = seq
        cleaned["params"] = params
    if "lights" in data:
        li = data.get("lights") or {}
        if not isinstance(li, dict):
            return None, "lights must be an object"
        cleaned["lights"] = {
            "rooms": _clean_ids(li.get("rooms")),
            "zones": _clean_ids(li.get("zones")),
            "devices": _clean_ids(li.get("devices")),
        }
    if "tags" in data:
        cleaned["tags"] = _clean_strs(data.get("tags"))
    if "favorite" in data:
        cleaned["favorite"] = bool(data.get("favorite"))
    return cleaned, None


class PresetsStore:
    """Atomic JSON store for presets (``data/presets.json``)."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._presets = {}
        self.load()

    def load(self):
        try:
            if os.path.exists(self.path):
                with open(self.path) as f:
                    data = json.load(f)
                items = data.get("presets", []) if isinstance(data, dict) \
                    else data
                self._presets = {p["id"]: p for p in items
                                 if isinstance(p, dict) and p.get("id")}
        except Exception:
            self._presets = {}

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"presets": list(self._presets.values())}, f, indent=2)
        os.replace(tmp, self.path)

    def list(self, tag=None, favorite=None):
        with self._lock:
            out = list(self._presets.values())
        if tag:
            out = [p for p in out if tag in (p.get("tags") or [])]
        if favorite is not None:
            want = favorite in (True, "1", "true", 1)
            out = [p for p in out if bool(p.get("favorite")) == want]
        out.sort(key=lambda p: (not p.get("favorite", False),
                                (p.get("name") or "").lower()))
        return out

    def get(self, preset_id):
        with self._lock:
            return self._presets.get(preset_id)

    def tags(self):
        with self._lock:
            tags = set()
            for p in self._presets.values():
                tags.update(p.get("tags") or [])
            return sorted(tags)

    def create(self, data):
        cleaned, err = validate_preset(data)
        if err:
            return None, err
        import datetime
        now = datetime.datetime.now().isoformat(timespec="seconds")
        preset = {
            "id": "preset-" + uuid.uuid4().hex[:8],
            "name": cleaned["name"],
            "source": cleaned.get("source", "ma"),
            "playlist": cleaned.get("playlist", {"uri": "", "name": "",
                                                 "provider": ""}),
            "player": cleaned.get("player"),
            "scene_id": cleaned.get("scene_id"),
            "pattern": cleaned.get("pattern", "pulse"),
            "params": cleaned.get("params", {}),
            "lights": cleaned.get("lights", {"rooms": [], "zones": [],
                                             "devices": []}),
            "tags": cleaned.get("tags", []),
            "favorite": cleaned.get("favorite", False),
            "created": now,
            "updated": now,
        }
        with self._lock:
            self._presets[preset["id"]] = preset
            self.save()
        return preset, None

    def update(self, preset_id, data):
        cleaned, err = validate_preset(data, partial=True)
        if err:
            return None, err
        import datetime
        with self._lock:
            preset = self._presets.get(preset_id)
            if not preset:
                return None, "unknown preset"
            preset.update(cleaned)
            preset["updated"] = datetime.datetime.now().isoformat(
                timespec="seconds")
            self.save()
            return preset, None

    def delete(self, preset_id):
        with self._lock:
            if preset_id not in self._presets:
                return False
            del self._presets[preset_id]
            self.save()
            return True

    def set_favorite(self, preset_id, favorite):
        import datetime
        with self._lock:
            preset = self._presets.get(preset_id)
            if not preset:
                return None
            preset["favorite"] = bool(favorite)
            preset["updated"] = datetime.datetime.now().isoformat(
                timespec="seconds")
            self.save()
            return preset
