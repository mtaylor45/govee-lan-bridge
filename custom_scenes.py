"""Custom scenes — user-built scenes stored beside the built-ins
(Sprint 4, "See it before you hang it").

A custom scene is a versioned-JSON entry in
``data/custom_scenes.json``::

    {"id": "custom-xxxxxxxx", "name": "Porch Party",
     "pattern": "chase", "palette": [[255, 30, 30], [255, 255, 255]],
     "speed": 1.0, "intensity": 0.8, "category": "custom",
     "description": "", "created": "...", "updated": "..."}

Validation lives in :func:`validate_custom_scene`; storage in
:class:`CustomScenesStore` (same atomic-save conventions as
:class:`presets.PresetsStore`). The pattern must be in the patterns
registry (17 patterns — :data:`patterns.ALL_PATTERNS`); the palette
holds 1-8 colours, each three ints in 0-255; speed and intensity are
numbers in [0, 1] (out of range is a validation error, not a clamp);
the name must be non-empty.

Built-in scenes live in ``bridge.SCENES`` and are never stored
here. The store only ever holds customs, so the bridge can tell
them apart by membership: a PUT/DELETE on an id that is not in this
store is a 404 (built-ins included — they are not editable).
"""

import datetime
import json
import os
import threading
import uuid

try:
    from patterns import ALL_PATTERNS
except ImportError:  # pragma: no cover - patterns.py is core in Sprint 2+
    from music_sync import PATTERNS as ALL_PATTERNS

DEFAULT_SPEED = 0.5
DEFAULT_INTENSITY = 0.8
DEFAULT_CATEGORY = "custom"


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _validate_palette(palette):
    """Normalise a palette to [[r, g, b], ...] or return (None, error)."""
    if not isinstance(palette, list) or not 1 <= len(palette) <= 8:
        return None, "palette must be a list of 1..8 colours"
    clean = []
    for colour in palette:
        if not isinstance(colour, (list, tuple)) or len(colour) != 3:
            return None, "palette colours must be [r, g, b] triples"
        channels = []
        for c in colour:
            if isinstance(c, bool) or not isinstance(c, int):
                return None, \
                    "palette channels must be integers in 0..255"
            if not 0 <= c <= 255:
                return None, \
                    "palette channels must be integers in 0..255"
            channels.append(c)
        clean.append(channels)
    return clean, None


def _validate_unit(value, field):
    """A number in [0, 1], or (None, error)."""
    if not _is_number(value):
        return None, "%s must be a number in [0, 1]" % field
    if not 0 <= float(value) <= 1:
        return None, "%s must be in [0, 1]" % field
    return float(value), None


def validate_custom_scene(data, partial=False):
    """Validate (and normalise) custom-scene input.

    Returns ``(cleaned_dict, error)`` — error is None on success.
    ``partial`` allows PATCH-style updates with only some fields.
    """
    if not isinstance(data, dict):
        return None, "custom scene must be an object"
    cleaned = {}
    if not partial or "name" in data:
        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            return None, "name required"
        cleaned["name"] = name.strip()
    if not partial or "pattern" in data:
        pattern = data.get("pattern")
        if pattern not in ALL_PATTERNS:
            return None, ("pattern must be one of %s"
                          % (", ".join(ALL_PATTERNS),))
        cleaned["pattern"] = pattern
    if not partial or "palette" in data:
        palette, err = _validate_palette(data.get("palette"))
        if err:
            return None, err
        cleaned["palette"] = palette
    if "speed" in data:
        speed, err = _validate_unit(data.get("speed"), "speed")
        if err:
            return None, err
        cleaned["speed"] = speed
    if "intensity" in data:
        intensity, err = _validate_unit(data.get("intensity"), "intensity")
        if err:
            return None, err
        cleaned["intensity"] = intensity
    if "category" in data:
        category = data.get("category")
        if category is None:
            cleaned["category"] = DEFAULT_CATEGORY
        elif not isinstance(category, str):
            return None, "category must be a string"
        else:
            cleaned["category"] = category.strip() or DEFAULT_CATEGORY
    if "description" in data:
        description = data.get("description")
        if description is None:
            cleaned["description"] = ""
        elif not isinstance(description, str):
            return None, "description must be a string"
        else:
            cleaned["description"] = description
    if not partial:
        # Full documents are canonical: optional fields get defaults.
        cleaned.setdefault("speed", DEFAULT_SPEED)
        cleaned.setdefault("intensity", DEFAULT_INTENSITY)
        cleaned.setdefault("category", DEFAULT_CATEGORY)
        cleaned.setdefault("description", "")
    return cleaned, None


def _hex_palette(palette):
    return ["#%02x%02x%02x" % (c[0], c[1], c[2]) for c in palette]


def public(entry):
    """API shape for a custom scene, matching GET /api/scenes.

    Same fields as a built-in (id, name, category, description,
    hex palette, pattern, speed) plus ``"custom": true`` and the
    ``intensity`` the editor round-trips.
    """
    return {
        "id": entry["id"],
        "name": entry["name"],
        "category": entry.get("category", DEFAULT_CATEGORY),
        "description": entry.get("description", ""),
        "palette": _hex_palette(entry.get("palette") or [[255, 255, 255]]),
        "pattern": entry["pattern"],
        "speed": entry.get("speed", DEFAULT_SPEED),
        "intensity": entry.get("intensity", DEFAULT_INTENSITY),
        "custom": True,
    }


def as_scene(entry):
    """Engine-ready scene dict for ``SceneEngine.start``.

    Same shape as a ``bridge.SCENES`` entry: palette as (r, g, b)
    tuples, plus the pattern, speed and id.
    """
    return {
        "id": entry["id"],
        "name": entry["name"],
        "category": entry.get("category", DEFAULT_CATEGORY),
        "description": entry.get("description", ""),
        "palette": [tuple(c) for c in entry.get("palette") or [(255, 255, 255)]],
        "pattern": entry["pattern"],
        "speed": entry.get("speed", DEFAULT_SPEED),
    }


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------

class CustomScenesStore:
    """Atomic JSON store for custom scenes (``data/custom_scenes.json``).

    Mirrors :class:`presets.PresetsStore` conventions: a missing or
    corrupt file loads as empty (the error is recorded in
    ``load_errors`` instead of crashing the store), and saves go
    through a temp file + ``os.replace``. Only customs live here —
    built-ins are never stored, so membership in this store is what
    makes a scene editable/deletable.
    """

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._scenes = {}
        self.load_errors = []
        self.load()

    def load(self):
        self._scenes = {}
        self.load_errors = []
        try:
            if os.path.exists(self.path):
                with open(self.path) as f:
                    data = json.load(f)
                items = data.get("custom_scenes", []) \
                    if isinstance(data, dict) else data
                for item in items or []:
                    if not isinstance(item, dict) or not item.get("id"):
                        continue
                    cleaned, err = validate_custom_scene(item)
                    if err:
                        self.load_errors.append(
                            "%s: %s" % (item.get("id"), err))
                        continue
                    stored = dict(cleaned)
                    stored["id"] = item["id"]
                    stored["created"] = item.get("created") or _now()
                    stored["updated"] = item.get("updated") or \
                        stored["created"]
                    self._scenes[item["id"]] = stored
        except Exception as e:  # noqa: BLE001 - corrupt file: start empty
            self._scenes = {}
            self.load_errors.append("cannot load %s: %s" % (self.path, e))

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"custom_scenes": list(self._scenes.values())},
                      f, indent=2)
        os.replace(tmp, self.path)

    def list(self):
        """All custom scenes, name-sorted."""
        with self._lock:
            out = list(self._scenes.values())
        out.sort(key=lambda s: (s.get("name") or "").lower())
        return out

    def get(self, scene_id):
        with self._lock:
            return self._scenes.get(scene_id)

    def create(self, data):
        cleaned, err = validate_custom_scene(data)
        if err:
            return None, err
        now = _now()
        scene = {
            "id": "custom-" + uuid.uuid4().hex[:8],
            "name": cleaned["name"],
            "pattern": cleaned["pattern"],
            "palette": cleaned["palette"],
            "speed": cleaned["speed"],
            "intensity": cleaned["intensity"],
            "category": cleaned["category"],
            "description": cleaned["description"],
            "created": now,
            "updated": now,
        }
        with self._lock:
            self._scenes[scene["id"]] = scene
            self.save()
        return scene, None

    def update(self, scene_id, data):
        cleaned, err = validate_custom_scene(data, partial=True)
        if err:
            return None, err
        with self._lock:
            scene = self._scenes.get(scene_id)
            if not scene:
                return None, "unknown custom scene"
            # Re-validate the merged document: a partial change must
            # still leave a playable scene.
            merged = dict(scene)
            merged.update(cleaned)
            _cleaned_full, err = validate_custom_scene(merged)
            if err:
                return None, err
            scene.update(cleaned)
            scene["updated"] = _now()
            self.save()
            return scene, None

    def delete(self, scene_id):
        with self._lock:
            if scene_id not in self._scenes:
                return False
            del self._scenes[scene_id]
            self.save()
            return True
