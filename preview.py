"""Preview — what the lights are showing, without touching them
(Sprint 4, "See it before you hang it").

A pure function, :func:`build_preview_frame`, turns the frames the
engines already expose (``MusicSyncEngine.last_frame``,
``SequenceEngine.last_frame``, ``SceneEngine.last_frame`` — each a
``{device_id: (r, g, b)}`` dict) into one preview frame for the UI::

    {"devices": {dev_id: [r, g, b] | None, ...},
     "source": "music_sync" | "sequence" | "show" | "scene"
               | "effects" | "idle",
     "frame_id": int}

Source priority (highest first): music_sync > sequence/show >
scene > effects > idle. The active source is the first one with a
non-empty frame; a device the active source has no colour for is
``None`` (the UI shows it dim/off). With no devices and no layout
the frame is ``{"devices": {}, "source": "idle", "frame_id": 0}``.

Read-only by construction: this module never sends anything to the
lights, never imports the bridge or any engine — the bridge passes
in plain dicts. It is also fast by construction: one pass over the
device universe, no per-frame allocations beyond the dict build
(and the ``[r, g, b]`` lists the JSON response needs anyway).

``frame_id`` increments only when a device colour changes. The
function is pure, so the previous frame is passed in explicitly
(``prev`` — the previous return value, or None on the first call);
:class:`Previewer` is the small stateful wrapper the bridge keeps
as a module global so a route can call ``previewer.build(...)``
without threading ``prev`` through itself.

Device universe: the ``devices`` argument (the bridge's known
devices) plus any light placed in the layout. A colour in an engine
frame for a device outside that universe is ignored — the engines
only ever send to known devices, so anything else is stale.

``layout`` may be a layout dict (as stored by :mod:`layout`) or a
:class:`layout.LayoutStore` (its ``get()`` is used); ``devices``
may be a list of device ids, a list of device dicts with an
``"id"`` key, or a dict mapping id -> device info.
"""

# Highest priority first. "sequence" and "show" are one tier: a show
# runs through the SequenceEngine, so both keys normally carry the
# same frame; "sequence" is checked first.
SOURCE_PRIORITY = ("music_sync", "sequence", "show", "scene", "effects")

SOURCES = SOURCE_PRIORITY + ("idle",)


def _normalise_colour(value):
    """(r, g, b)-ish -> (r, g, b) ints clamped to 0-255, or None."""
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None
    out = []
    for c in value:
        if isinstance(c, bool) or not isinstance(c, (int, float)):
            return None
        out.append(max(0, min(255, int(c))))
    return (out[0], out[1], out[2])


def _normalise_frame(frame):
    """{dev_id: colour} -> {dev_id: (r, g, b)}, dropping bad entries."""
    if not isinstance(frame, dict):
        return {}
    out = {}
    for dev_id, colour in frame.items():
        if not isinstance(dev_id, str):
            continue
        clean = _normalise_colour(colour)
        if clean is not None:
            out[dev_id] = clean
    return out


def _layout_dict(layout):
    if layout is None:
        return {}
    if isinstance(layout, dict):
        return layout
    get = getattr(layout, "get", None)
    if callable(get):
        try:
            data = get()
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}
    return {}


def _device_ids(devices, layout):
    """Ordered device universe: ``devices`` first, then layout lights."""
    ids = []
    seen = set()
    if isinstance(devices, dict):
        raw = list(devices.keys())
    elif isinstance(devices, (list, tuple)):
        raw = list(devices)
    else:
        raw = []
    for item in raw:
        if isinstance(item, str):
            dev_id = item
        elif isinstance(item, dict) and isinstance(item.get("id"), str):
            dev_id = item["id"]
        else:
            continue
        if dev_id not in seen:
            seen.add(dev_id)
            ids.append(dev_id)
    for dev_id in (_layout_dict(layout).get("lights") or {}):
        if isinstance(dev_id, str) and dev_id not in seen:
            seen.add(dev_id)
            ids.append(dev_id)
    return ids


def build_preview_frame(engine_frames, layout, devices, prev=None):
    """Build one preview frame.

    ``engine_frames`` maps source name -> {dev_id: (r, g, b)}
    (missing sources count as empty). ``layout`` / ``devices`` are
    as described in the module docstring. ``prev`` is the previous
    return value (or None): ``frame_id`` starts at 0 and increments
    only when a device colour changes — a repeated identical frame
    keeps the same id, so the UI can skip re-rendering it.
    """
    frames = {}
    for source in SOURCE_PRIORITY:
        frames[source] = _normalise_frame(
            (engine_frames or {}).get(source))
    source = "idle"
    active = {}
    for name in SOURCE_PRIORITY:
        if frames[name]:
            source = name
            active = frames[name]
            break
    out_devices = {}
    for dev_id in _device_ids(devices, layout):
        colour = active.get(dev_id)
        out_devices[dev_id] = [colour[0], colour[1], colour[2]] \
            if colour is not None else None
    frame_id = 0
    if isinstance(prev, dict):
        try:
            prev_id = int(prev.get("frame_id", 0))
        except (TypeError, ValueError):
            prev_id = 0
        if prev.get("devices") == out_devices:
            frame_id = prev_id
        else:
            frame_id = prev_id + 1
    return {"devices": out_devices, "source": source,
            "frame_id": frame_id}


class Previewer:
    """Stateful wrapper around :func:`build_preview_frame` for the bridge.

    The bridge keeps one module-global ``Previewer``; each
    ``GET /api/preview`` calls :meth:`build` with the current engine
    frames, and ``frame_id`` increments only when a colour changes.
    """

    def __init__(self):
        self._last = None

    def build(self, engine_frames, layout, devices):
        """Build the current preview frame (see build_preview_frame)."""
        frame = build_preview_frame(engine_frames, layout, devices,
                                    prev=self._last)
        self._last = frame
        return frame

    @property
    def last(self):
        """The most recently built frame, or None before the first."""
        return self._last

    def reset(self):
        """Forget the previous frame (next build starts at frame_id 0)."""
        self._last = None
