# Sprint 4 bridge patch — layout, preview, custom scenes, guest page

**Status:** spec only — NOT applied. Worker A (backend) was forbidden to
edit `bridge.py`; the coordinator applies this file verbatim.

**Files it touches:** `bridge.py` only (plus the new modules it imports:
`layout.py`, `preview.py`, `custom_scenes.py` — already written and
tested). It does not touch `static/index.html`, Sprint 1 scope,
`screenshots/`, or `static/favicon*`.

**How to apply:** apply the blocks in order (§1 → §7). Every block says
exactly where it goes (function name + nearest existing code, with line
numbers from `bridge.py` as of 1 Dec 2026 — verify the anchor text, not
just the number, before pasting). Blocks marked `python-patch` are the
exact code to paste; nothing else in this file goes into `bridge.py`.

**Verify after applying:**

```sh
python -m py_compile bridge.py
python3 -m unittest discover -s tests   # 288 pre-existing + 73 new unit
                                         # + the Sprint 4 API tests in
                                         # tests/test_api_layout_preview.py
                                         # (skipped until this patch lands)
```

**Load order (why the blocks sit where they do):** §1 imports run at
module top (names only). §2 creates the stores after `DATA_DIR`,
`store_lock`, `rooms`/`zones` and `load_store()` exist — the layout
store's `zone_sync` callback closes over those. Routes (§3–§7) read
the module globals (`layout_store`, `custom_scenes_store`, `previewer`,
`zones`, `devices`) at call time, never at import time — so tests can
rebind them to a temporary directory exactly like `sequences_store`
(see `tests/test_api_sequences.py` `setUp`). No `_sync_*` helper is
needed: unlike `show_runner`/`scheduler`, no background thread caches
these stores.

---

## §1 — Imports

**Where:** after line 61, `from show_state import ShowStateMachine`
(the last import of the Sprint 3 block, top of `bridge.py`).

```python-patch
# Sprint 4 (layout / preview / custom scenes): pure modules — a
# missing one must fail loudly at startup, never silently degrade.
from layout import LayoutStore, zones_with_regions
from preview import Previewer
from custom_scenes import (CustomScenesStore, as_scene,
                           public as custom_scene_public)
```

---

## §2 — Module globals (stores + previewer + zone sync)

**Where:** immediately after the `load_store()` call at line 846, in the
"Rooms and Zones" section (after `save_store()` / `load_store()` are
defined and `rooms` / `zones` exist).

```python-patch
# ----------------------------------------------------------------------------
# Sprint 4 (layout / preview / custom scenes) stores.
#
# Layout and custom-scene stores live in data/ like the other
# stores; the previewer is in-memory only (its frame_id resets on
# restart — the UI treats frame_id 0 as a fresh baseline).
# ----------------------------------------------------------------------------

def _layout_zone_sync(dev_id, zone_id, region_zone_ids):
    """Move a placed light between zones (called by LayoutStore).

    Removes the light from every region-zone, adds it to zone_id
    when given, and saves through the same save_store() the zone
    routes use. A region naming a zone that no longer exists is
    skipped — the layout still records the zone_id.
    """
    with store_lock:
        for zid in region_zone_ids:
            zone = zones.get(zid)
            if zone and dev_id in zone.get("device_ids", []):
                zone["device_ids"].remove(dev_id)
        if zone_id:
            zone = zones.get(zone_id)
            if zone and dev_id not in zone.get("device_ids", []):
                zone["device_ids"].append(dev_id)
        save_store()


layout_store = LayoutStore(os.path.join(DATA_DIR, "layout.json"),
                           zone_sync=_layout_zone_sync)
custom_scenes_store = CustomScenesStore(
    os.path.join(DATA_DIR, "custom_scenes.json"))
previewer = Previewer()
```

---

## §3 — `GET /guest`

**Where:** immediately after `index()` (lines 584–586), before
`@app.route("/api/devices", ...)`. Mirrors the `/` route exactly.

```python-patch
@app.route("/guest")
def guest():
    return send_from_directory(STATIC_DIR, "guest.html")
```

**Dependency:** `static/guest.html` is the UI workers' file. Until it
lands, this route 404s (same as `/` would with a missing
`index.html`); that is expected, not a bug in this patch.

---

## §4 — Layout routes

**Where:** immediately after `api_zones_delete()` (ends line 1398),
before `@app.route("/api/rooms/<gid>/power", ...)` (line 1400).

```python-patch
@app.route("/api/layout", methods=["GET"])
def api_layout_get():
    return jsonify(layout_store.get())


@app.route("/api/layout", methods=["PUT"])
def api_layout_put():
    layout, err = layout_store.put(request.get_json(force=True))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(layout)


@app.route("/api/layout/lights/<dev_id>/place", methods=["POST"])
def api_layout_place(dev_id):
    with devices_lock:
        dev = devices.get(dev_id)
    if not dev:
        return jsonify({"error": "unknown device"}), 404
    body = request.get_json(force=True)
    if not isinstance(body, dict):
        return jsonify({"error": "body must be an object"}), 400
    x, y = body.get("x"), body.get("y")
    if isinstance(x, bool) or isinstance(y, bool) or \
            not isinstance(x, (int, float)) or \
            not isinstance(y, (int, float)) or \
            not 0 <= x <= 100 or not 0 <= y <= 100:
        return jsonify({"error": "x/y must be numbers in [0, 100]"}), 400
    try:
        result = layout_store.place_light(dev_id, x, y)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    zone_name = None
    if result["zone_id"]:
        with store_lock:
            zone = zones.get(result["zone_id"])
        zone_name = zone["name"] if zone else None
    return jsonify({"dev_id": result["dev_id"], "x": result["x"],
                    "y": result["y"], "zone_id": result["zone_id"],
                    "zone_name": zone_name})


@app.route("/api/layout/zones", methods=["GET"])
def api_layout_zones():
    with store_lock:
        zone_list = list(zones.values())
    return jsonify(zones_with_regions(layout_store.get(), zone_list))
```

Contract notes:

- `PUT /api/layout` replaces the whole document. The version must be
  exactly 1 (missing version is filled in as 1); anything else is a
  400 and the stored layout is untouched. Out-of-range light coords,
  duplicate region ids and shapes that do not fit in [0, 100] are all
  400s (validation lives in `layout.validate_layout`).
- `POST /api/layout/lights/<dev_id>/place` checks the device first:
  unknown `dev_id` is 404, bad/missing/out-of-range coords are 400.
  A light placed inside a region joins that region's zone (through
  `_layout_zone_sync` → `save_store()`, the same path the zone routes
  use); placed outside every region it is removed from all
  region-zones but stays in the layout with `zone_id: null` — it is
  never deleted. `zone_name` is null when the zone no longer exists
  in the zones store (the layout still records the `zone_id`).
- `GET /api/layout/zones` returns every zone with a `"region"` key
  (the region dict, or null when the zone has no region).

---

## §5 — Preview route

**Where:** immediately after `api_status()` (ends line 810), before
the "Rooms and Zones" section comment. The helper uses
`_engine_last_frame()` (defined later, line 1175) — that is fine, it
is only called at request time.

```python-patch
def _preview_frames():
    """Engine frames for the preview, highest priority first.

    Only a running engine counts — a stopped engine's last frame is
    stale (same rule as _current_frame). A show runs through the
    SequenceEngine, so the sequence frame is passed under both the
    "sequence" and the "show" keys. Effects expose no last_frame
    (EffectEngine has no frame to read), so the effects tier is {}
    until one lands; the preview then falls through to idle while
    an effect runs.
    """
    frames = {"music_sync": {}, "sequence": {}, "show": {},
              "scene": {}, "effects": {}}
    try:
        if music_sync.status().get("running"):
            frames["music_sync"] = _engine_last_frame(music_sync)
    except Exception:
        pass
    try:
        if sequence_engine.status().get("running"):
            frames["sequence"] = _engine_last_frame(sequence_engine)
            frames["show"] = frames["sequence"]
    except Exception:
        pass
    try:
        if engine.status().get("active"):
            frames["scene"] = _engine_last_frame(engine)
    except Exception:
        pass
    return frames


@app.route("/api/preview", methods=["GET"])
def api_preview():
    with devices_lock:
        known = [dict(d) for d in devices.values()]
    return jsonify(previewer.build(_preview_frames(), layout_store.get(),
                                   known))
```

Contract notes:

- Response is exactly `{"devices": {dev_id: [r, g, b] | null},
  "source": <name>, "frame_id": int}`. `frame_id` starts at 0 and
  increments only when a device colour changes (kept in the
  module-global `previewer`; it resets on restart). A device the
  active source has no colour for is `null` (UI: dim/off). With no
  devices the response is `{"devices": {}, "source": "idle",
  "frame_id": 0}`.
- Positions do NOT come from this route — the UI pairs it with
  `GET /api/layout` (which owns the coordinates).
- Read-only: nothing in this path sends to the lights (`preview.py`
  never imports the bridge or any engine).

---

## §6 — Custom scenes

### §6a — `GET /api/scenes`: replace the existing function

**Where:** replace `api_scenes()` in place (lines 714–726). The
built-in listing is unchanged; customs are appended, each flagged
`"custom": true`.

```python-patch
@app.route("/api/scenes", methods=["GET"])
def api_scenes():
    out = []
    for s in SCENES:
        out.append({
            "id": s["id"], "name": s["name"], "category": s["category"],
            "description": s["description"],
            "palette": ["#%02x%02x%02x" % c for c in s["palette"]],
            "pattern": s["pattern"], "speed": s["speed"],
        })
    for custom in custom_scenes_store.list():
        out.append(custom_scene_public(custom))
    return jsonify(out)
```

### §6b — `POST /api/scenes/start`: replace the existing function

**Where:** replace `api_scene_start()` in place (lines 727–753). The
only change is the lookup: a custom id resolves through the new
store and starts via the existing `SceneEngine` path, using its
pattern / palette / speed. Everything after the lookup (transition
parsing, stopping the other engines, turning lights on, `engine.start`)
is byte-identical to the current function.

```python-patch
@app.route("/api/scenes/start", methods=["POST"])
def api_scene_start():
    body = request.get_json(force=True)
    scene_id = body.get("scene")
    scene = next((s for s in SCENES if s["id"] == scene_id), None)
    if scene is None:
        custom = custom_scenes_store.get(scene_id)
        if custom is not None:
            scene = as_scene(custom)
    if not scene:
        return jsonify({"error": "unknown scene"}), 404
    transition, err = _parse_transition(body)
    if err:
        return jsonify({"error": err}), 400
    with devices_lock:
        dev_ids = body.get("devices") or list(devices.keys())
    effects.stop_all()                # scenes take over from any running effects
    music_sync.stop()
    auto_choreographer.stop()
    sequence_engine.stop()
    show_runner.stop()
    # turn everything on first so the scene is visible
    for d in dev_ids:
        with devices_lock:
            dev = devices.get(d)
        if dev:
            udp_send(dev["ip"], cmd_turn(1), timeout=0.5)
    engine.start(scene, dev_ids, body.get("speed"), transition=transition)
    return jsonify({"ok": True, "scene": scene_id})
```

### §6c — Custom-scene CRUD: new routes

**Where:** immediately after `api_scene_stop()` (ends line 758),
before `def _emergency_static_frame(rgb):` (line 761).

```python-patch
@app.route("/api/scenes", methods=["POST"])
def api_scenes_create():
    scene, err = custom_scenes_store.create(request.get_json(force=True))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(custom_scene_public(scene)), 201


@app.route("/api/scenes/<sid>", methods=["PUT"])
def api_scenes_update(sid):
    scene, err = custom_scenes_store.update(sid,
                                            request.get_json(force=True))
    if err:
        return jsonify({"error": err}), \
            404 if err == "unknown custom scene" else 400
    return jsonify(custom_scene_public(scene))


@app.route("/api/scenes/<sid>", methods=["DELETE"])
def api_scenes_delete(sid):
    if not custom_scenes_store.delete(sid):
        return jsonify({"error": "unknown custom scene"}), 404
    return jsonify({"ok": True})
```

Contract notes:

- Customs are told apart from built-ins by store membership, not by
  id prefix (ids happen to start with `"custom-"`). `PUT` /
  `DELETE` on any id not in the store — built-ins included — is 404
  (`"unknown custom scene"`). There is deliberately no
  `GET /api/scenes/<id>` route.
- `POST /api/scenes` returns 201 with the public shape (hex palette,
  `"custom": true`, plus `intensity`). Validation failures are 400:
  pattern not in the 17-pattern registry, palette not 1–8 `[r, g, b]`
  int triples in 0–255, speed/intensity outside [0, 1], empty name.
  Missing speed/intensity/category default to 0.5 / 0.8 / `"custom"`.
- The room/zone scene routes (`/api/rooms/<gid>/scene`,
  `/api/zones/<gid>/scene`) are intentionally UNCHANGED — they resolve
  built-ins only. Customs start via `POST /api/scenes/start`.

---

## §7 — `GET /api/status`: replace the existing function

**Where:** replace `api_status()` in place (lines 792–810). Only the
last three keys are new; the rest is byte-identical to the current
function.

```python-patch
@app.route("/api/status", methods=["GET"])
def api_status():
    _sync_show_runner()
    _sync_scheduler()
    with devices_lock:
        count = len(devices)
    layout = layout_store.get()
    return jsonify({"devices": count, "scene": engine.status(),
                    "effects": effects.status(),
                    "rooms": len(rooms), "zones": len(zones),
                    "sync": sync_status_public(),
                    "music_sync": music_sync.status(),
                    "ma": ma_client.status(),
                    "presets": len(presets_store.list()),
                    "sequences": sequence_engine.status(),
                    "shows": show_runner.status(),
                    "schedule": scheduler.status(),
                    "show_state": show_state.status(),
                    "layout": {"regions": len(layout.get("regions", [])),
                               "lights": len(layout.get("lights", {})),
                               "outline": layout.get("outline")},
                    "custom_scenes": len(custom_scenes_store.list()),
                    "preview": previewer.last or
                    {"devices": {}, "source": "idle", "frame_id": 0}})
```

(The `layout` key is a summary only — counts plus the outline. The
full document comes from `GET /api/layout`. The `preview` key is the
last built frame, or the idle baseline before the first
`GET /api/preview`; it never builds a frame itself.)

---

## §8 — What this patch intentionally does NOT change

- `static/index.html`, `bridge.py`'s scene list `SCENES`, the
  `SceneEngine` / `SequenceEngine` / `MusicSyncEngine` / `EffectEngine`
  classes, the rooms/zones CRUD routes, the room/zone scene routes,
  the scheduler / show-state / emergency-stop code, and every other
  existing route. No new dependencies, no new env vars, no secrets.
- No `GET /api/scenes/<id>` route (see §6c).
- No `EffectEngine.last_frame`: the preview's effects tier stays
  unreachable until such a frame exists. If a later change adds
  `EffectEngine.last_frame`, the only bridge change is one line in
  `_preview_frames()` — pass `_engine_last_frame(effects)` guarded by
  `effects.status()` being non-empty. `preview.py` needs no change.
- `data/layout.json` and `data/custom_scenes.json` are runtime state
  under `data/` (gitignored, like `store.json` / `presets.json`).
  They are created on first save; a missing or corrupt file loads as
  a clean default / empty store.

---

## §9 — Contract decisions the UI workers must know

1. **Layout coordinates are 0–100 on both axes**, always. The
   default outline is a 100 × 60 rectangle; a polygon outline is
   allowed for L-shaped houses. `PUT /api/layout` is whole-document
   only — there is no per-region PATCH route; the UI edits its local
   copy and PUTs the whole thing.
2. **Overlapping regions: first region in the list wins.** The UI
   should order regions deliberately (small regions before the big
   one behind them). `place_light` returns the winning region's
   zone; the UI must not assume a point belongs to only one region.
3. **Placing a light is the only write that moves zone membership
   from the layout side.** Dragging a light into a region joins that
   zone; dragging it outside every region unzones it (it stays on
   the canvas, `zone_id: null`). Zone membership edited in the
   rooms/zones UI does NOT move the light's layout position.
4. **Preview is colours only; layout is positions only.** Pair
   `GET /api/preview` (which light is which colour right now, and
   from which source) with `GET /api/layout` (where each light sits).
   `frame_id` increments only on a colour change — poll on an
   interval and re-render only when `frame_id` moves. `frame_id`
   resets to 0 on bridge restart.
5. **Preview source priority:** `music_sync` > `sequence`/`show` >
   `scene` > `effects` > `idle`. A show reports as `sequence` in
   practice (a show runs through the SequenceEngine); the `show`
   tier exists for a future direct show frame. While a per-light
   effect (candle/fireplace) runs, the preview reports `idle` with
   all devices `null` — the bridge cannot read effect colours yet
   (see §8). Do not render that as "lights off"; render it as
   "unknown / effect running".
6. **A device with no colour from the active source is `null`, not
   black.** Render `null` as dim/off in the preview canvas.
7. **Custom scenes behave like built-ins once started** (same
   `SceneEngine` path, same `/api/scenes/stop`). They are editable
   and deletable; built-ins are not (PUT/DELETE → 404). A custom
   scene's `speed` is its stored speed unless the start request
   passes its own `speed`. Starting a custom scene does not change
   its stored document.
8. **`GET /api/scenes` order is stable:** built-ins first (in
   `SCENES` order), then customs name-sorted. Each custom carries
   `"custom": true` plus `intensity`; built-ins have no `intensity`
   key and no `custom` key.
9. **Guest page:** `GET /guest` serves `static/guest.html` exactly
   like `/` serves `index.html`. It is a plain page route, not an
   API route, and it needs no auth or query params.
