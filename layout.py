"""Layout — house outline, regions and light positions (Sprint 4,
"See it before you hang it").

A layout is a versioned JSON document in ``data/layout.json``::

    {"version": 1,
     "outline": {"type": "rectangle", "width": 100, "height": 60},
     "regions": [{"id": "region-xxx", "name": "Front Porch",
                  "zone_id": "<zone id>",
                  "shape": {"type": "rect", "x": 0, "y": 0,
                            "w": 40, "h": 60}}],
     "lights": {"<dev_id>": {"x": 12.5, "y": 30.0,
                             "zone_id": "<zone id>" | null}},
     "background": "layout-background.jpg" | null}

Coordinates are 0-100 normalised on both axes. The outline is the
house footprint (a rectangle, or a polygon for an L-shaped house);
each region is a patch of that footprint tied to one zone (a region's
``zone_id`` names a zone in the rooms/zones store in bridge.py).
A light placed inside a region joins that region's zone; placed
outside every region it is unzoned but NOT deleted — it stays in
``lights`` with ``zone_id`` null.

``background`` is an optional photo of the house, uploaded from the
Layout tab and stored next to this file as
``layout-background.<ext>`` (``.jpg`` / ``.png`` / ``.webp``). The UI
draws it stretched across the canvas behind the outline, regions
and lights, so regions can be drawn over the real house. It is a
plain filename only — never a path — and ``None`` when no photo
is set.

Validation lives in :func:`validate_layout`; storage in
:class:`LayoutStore` (one atomic file, same tmp + ``os.replace``
convention as :class:`presets.PresetsStore`). A missing or corrupt
file loads as a clean default, never a crash.

Zone membership is owned by bridge.py (the rooms/zones store and
its ``save_store``). This module never imports bridge: the store
takes an optional ``zone_sync`` callable, called by
:meth:`LayoutStore.place_light` after the layout itself is saved::

    zone_sync(dev_id, zone_id, region_zone_ids)

where ``zone_id`` is the new zone (or None when unzoned) and
``region_zone_ids`` is every zone id named by a region in the
layout. The bridge's implementation removes the light from every
region-zone, adds it to ``zone_id`` when given, and saves the
rooms/zones store through the same path the zone routes use.
"""

import copy
import json
import os
import threading

CURRENT_VERSION = 1

# Default outline: a 100 x 60 rectangle (normalised coordinates are
# 0-100 on both axes, so the outline is wider than it is tall).
DEFAULT_OUTLINE = {"type": "rectangle", "width": 100, "height": 60}


def default_layout():
    """A clean layout: default outline, no regions, no lights."""
    return {"version": CURRENT_VERSION,
            "outline": dict(DEFAULT_OUTLINE),
            "regions": [],
            "lights": {},
            "background": None}


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _in_range(v):
    return _is_number(v) and 0 <= v <= 100


def _validate_points(points):
    """Normalise a polygon point list, or return None when invalid."""
    if not isinstance(points, list) or len(points) < 3:
        return None
    clean = []
    for p in points:
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            return None
        if not _in_range(p[0]) or not _in_range(p[1]):
            return None
        clean.append([float(p[0]), float(p[1])])
    return clean


def _validate_shape(shape, field="shape"):
    """Normalise a rect or polygon shape, or return (None, error)."""
    if not isinstance(shape, dict):
        return None, "%s must be an object" % field
    stype = shape.get("type")
    if stype == "rect":
        for key in ("x", "y", "w", "h"):
            if not _is_number(shape.get(key)):
                return None, "%s.rect.%s must be a number" % (field, key)
        x, y = float(shape["x"]), float(shape["y"])
        w, h = float(shape["w"]), float(shape["h"])
        if not (0 <= x <= 100 and 0 <= y <= 100):
            return None, "%s.rect x/y must be in [0, 100]" % field
        if w <= 0 or h <= 0:
            return None, "%s.rect w/h must be > 0" % field
        if x + w > 100 or y + h > 100:
            return None, "%s.rect must fit inside [0, 100] x [0, 100]" \
                % field
        return {"type": "rect", "x": x, "y": y, "w": w, "h": h}, None
    if stype == "polygon":
        points = _validate_points(shape.get("points"))
        if points is None:
            return None, ("%s.polygon.points must be a list of at least "
                          "3 [x, y] pairs in [0, 100]" % field)
        return {"type": "polygon", "points": points}, None
    return None, "%s.type must be 'rect' or 'polygon'" % field


def validate_layout(data):
    """Validate (and normalise) a whole layout document.

    Returns ``(cleaned_dict, error)`` — error is None on success.
    The version must be exactly 1 (higher versions are rejected,
    nothing is migrated — v1 is the first). A missing version is
    filled in as 1.
    """
    if not isinstance(data, dict):
        return None, "layout must be an object"
    version = data.get("version", CURRENT_VERSION)
    if version != CURRENT_VERSION:
        return None, "unsupported layout version: %r" % (version,)
    outline = data.get("outline", DEFAULT_OUTLINE)
    if not isinstance(outline, dict):
        return None, "outline must be an object"
    otype = outline.get("type")
    if otype == "rectangle":
        for key in ("width", "height"):
            if not _is_number(outline.get(key)):
                return None, "outline.%s must be a number" % key
        width, height = float(outline["width"]), float(outline["height"])
        if not (0 < width <= 100 and 0 < height <= 100):
            return None, "outline width/height must be in (0, 100]"
        clean_outline = {"type": "rectangle", "width": width,
                         "height": height}
    elif otype == "polygon":
        points = _validate_points(outline.get("points"))
        if points is None:
            return None, ("outline.polygon.points must be a list of at "
                          "least 3 [x, y] pairs in [0, 100]")
        clean_outline = {"type": "polygon", "points": points}
    else:
        return None, "outline.type must be 'rectangle' or 'polygon'"
    background = data.get("background")
    if background is not None:
        if not isinstance(background, str) or not background.strip():
            return None, "background must be a filename string or null"
        background = background.strip()
        if "/" in background or "\\" in background or \
                background in (".", "..") or background.startswith("."):
            return None, "background must be a plain filename"
        if os.path.splitext(background)[1].lower() not in \
                (".jpg", ".jpeg", ".png", ".webp"):
            return None, "background must be a .jpg, .png or .webp file"
    regions_in = data.get("regions", [])
    if regions_in is None:
        regions_in = []
    if not isinstance(regions_in, list):
        return None, "regions must be a list"
    regions = []
    seen_ids = set()
    for region in regions_in:
        if not isinstance(region, dict):
            return None, "each region must be an object"
        rid = region.get("id")
        if not isinstance(rid, str) or not rid.strip():
            return None, "each region needs a non-empty string id"
        rid = rid.strip()
        if rid in seen_ids:
            return None, "duplicate region id: %s" % rid
        seen_ids.add(rid)
        zone_id = region.get("zone_id")
        if not isinstance(zone_id, str) or not zone_id.strip():
            return None, ("region %s: zone_id must be a non-empty "
                          "string" % rid)
        shape, err = _validate_shape(region.get("shape"),
                                     "region %s.shape" % rid)
        if err:
            return None, err
        name = region.get("name")
        if name is None:
            name = rid
        if not isinstance(name, str):
            return None, "region %s: name must be a string" % rid
        regions.append({"id": rid, "name": name,
                        "zone_id": zone_id.strip(), "shape": shape})
    lights_in = data.get("lights", {})
    if lights_in is None:
        lights_in = {}
    if not isinstance(lights_in, dict):
        return None, "lights must be an object"
    lights = {}
    for dev_id, pos in lights_in.items():
        if not isinstance(dev_id, str) or not dev_id.strip():
            return None, "light ids must be non-empty strings"
        if not isinstance(pos, dict):
            return None, "light %s must be an object" % dev_id
        if not _in_range(pos.get("x")) or not _in_range(pos.get("y")):
            return None, ("light %s: x/y must be numbers in [0, 100]"
                          % dev_id)
        zone_id = pos.get("zone_id")
        if zone_id is not None and \
                (not isinstance(zone_id, str) or not zone_id.strip()):
            return None, ("light %s: zone_id must be a string or null"
                          % dev_id)
        lights[dev_id] = {
            "x": float(pos["x"]), "y": float(pos["y"]),
            "zone_id": zone_id.strip() if isinstance(zone_id, str)
            else None,
        }
    return {"version": CURRENT_VERSION, "outline": clean_outline,
            "regions": regions, "lights": lights,
            "background": background}, None


# ---------------------------------------------------------------------------
# point-in-region
# ---------------------------------------------------------------------------

def _point_on_segment(px, py, x1, y1, x2, y2):
    """True when (px, py) lies on the segment (x1, y1)-(x2, y2)."""
    cross = (px - x1) * (y2 - y1) - (py - y1) * (x2 - x1)
    if abs(cross) > 1e-9:
        return False
    if min(x1, x2) - 1e-9 <= px <= max(x1, x2) + 1e-9 and \
            min(y1, y2) - 1e-9 <= py <= max(y1, y2) + 1e-9:
        return True
    return False


def point_in_rect(x, y, shape):
    """True when (x, y) is inside (or on the edge of) a rect shape."""
    return (shape["x"] <= x <= shape["x"] + shape["w"]
            and shape["y"] <= y <= shape["y"] + shape["h"])


def point_in_polygon(x, y, points):
    """Ray-casting point-in-polygon; a point on an edge counts as in."""
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        if _point_on_segment(x, y, x1, y1, x2, y2):
            return True
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = points[i]
        xj, yj = points[j]
        if (yi > y) != (yj > y):
            xinters = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < xinters:
                inside = not inside
        j = i
    return inside


def point_in_shape(x, y, shape):
    """True when (x, y) is inside a rect or polygon shape."""
    if not isinstance(shape, dict):
        return False
    if shape.get("type") == "rect":
        return point_in_rect(x, y, shape)
    if shape.get("type") == "polygon":
        return point_in_polygon(x, y, shape.get("points") or [])
    return False


def region_containing(x, y, regions):
    """First region (in list order) containing (x, y), or None.

    Regions are checked in list order, so an earlier region wins
    where two overlap — the UI should order regions deliberately
    (e.g. small regions before the big one behind them).
    """
    for region in regions or []:
        if isinstance(region, dict) and \
                point_in_shape(x, y, region.get("shape") or {}):
            return region
    return None


def zones_with_regions(layout, zones):
    """Zones with their layout region attached (for GET /api/layout/zones).

    ``zones`` is a list of zone dicts (``{"id", "name",
    "device_ids", ...}``). Returns a new list of copies, each with a
    ``"region"`` key: the region dict whose ``zone_id`` matches the
    zone, or None when the zone has no region. Zones are never
    mutated, and regions a zone does not name are not included.
    """
    layout = layout or {}
    by_zone = {}
    for region in layout.get("regions") or []:
        if isinstance(region, dict) and region.get("zone_id"):
            by_zone.setdefault(region["zone_id"], region)
    out = []
    for zone in zones or []:
        if not isinstance(zone, dict):
            continue
        z = dict(zone)
        region = by_zone.get(zone.get("id"))
        z["region"] = copy.deepcopy(region) if region else None
        out.append(z)
    return out


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------

class LayoutStore:
    """Atomic JSON store for the layout (``data/layout.json``).

    Mirrors :class:`presets.PresetsStore` conventions: a missing or
    corrupt file loads as a clean default (the error is recorded in
    ``load_errors`` instead of crashing the store), and saves go
    through a temp file + ``os.replace``.
    """

    def __init__(self, path, zone_sync=None):
        self.path = path
        self.zone_sync = zone_sync
        self._lock = threading.Lock()
        self._layout = default_layout()
        self.load_errors = []
        self.load()

    def load(self):
        self._layout = default_layout()
        self.load_errors = []
        try:
            if os.path.exists(self.path):
                with open(self.path) as f:
                    data = json.load(f)
                cleaned, err = validate_layout(data)
                if err:
                    self.load_errors.append(
                        "cannot load %s: %s" % (self.path, err))
                    self._layout = default_layout()
                else:
                    self._layout = cleaned
        except Exception as e:  # noqa: BLE001 - corrupt file: clean default
            self._layout = default_layout()
            self.load_errors.append(
                "cannot load %s: %s" % (self.path, e))

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self._layout, f, indent=2)
        os.replace(tmp, self.path)

    def get(self):
        """A deep copy of the current layout document."""
        with self._lock:
            return copy.deepcopy(self._layout)

    def put(self, data):
        """Replace the whole layout with a validated document.

        Returns ``(layout, None)`` on success, ``(None, error)``
        on a validation failure — the stored layout is untouched
        when validation fails.
        """
        cleaned, err = validate_layout(data)
        if err:
            return None, err
        with self._lock:
            self._layout = cleaned
            self.save()
            return copy.deepcopy(self._layout), None

    @property
    def region_zone_ids(self):
        """Every zone id named by a region in the current layout."""
        with self._lock:
            return [r["zone_id"] for r in self._layout.get("regions", [])]

    def place_light(self, dev_id, x, y):
        """Place a light at normalised (x, y).

        Returns ``{"dev_id", "x", "y", "zone_id"}`` where ``zone_id``
        is the containing region's zone, or None when the point is
        outside every region. Raises ValueError for a bad device id
        or out-of-range coordinates. The layout is saved first;
        the ``zone_sync`` callback (when set) then moves the light
        between zones through the bridge's rooms/zones store — a
        light placed outside every region is removed from all
        region-zones but stays in the layout, unzoned.

        This method does NOT check that ``dev_id`` is a known
        device: the bridge route returns 404 for unknown devices
        before calling it.
        """
        if not isinstance(dev_id, str) or not dev_id.strip():
            raise ValueError("dev_id must be a non-empty string")
        if not _in_range(x) or not _in_range(y):
            raise ValueError("x/y must be numbers in [0, 100]")
        x, y = float(x), float(y)
        with self._lock:
            region = region_containing(
                x, y, self._layout.get("regions", []))
            zone_id = region["zone_id"] if region else None
            self._layout["lights"][dev_id] = {"x": x, "y": y,
                                              "zone_id": zone_id}
            self.save()
            region_zone_ids = [r["zone_id"]
                               for r in self._layout.get("regions", [])]
        zone_sync = self.zone_sync
        if zone_sync is not None:
            # Layout first, zones second: a zone-sync failure must
            # not roll back the saved placement, and the caller
            # sees the error rather than a silent divergence.
            zone_sync(dev_id, zone_id, region_zone_ids)
        return {"dev_id": dev_id, "x": x, "y": y, "zone_id": zone_id}
