# Sprint 5 bridge patch — docs route, version in /api/status, UI footer version, README upgrade path

**Status:** spec only — NOT applied. Worker D (docs site + release
polish) was forbidden to edit `bridge.py`, `static/index.html`,
`README.md`, or `Dockerfile`; the coordinator applies this file
verbatim.

**Files it touches:** `bridge.py` (§1–§5), `static/index.html` (§6),
`README.md` (§7), `Dockerfile` (§8). It does not touch Sprint 1
scope, `tests/`, `docs/site/`, `version.py`, `CHANGELOG.md`, or
`static/sw.js` (all already written by Worker D).

**How to apply:** apply the blocks in order (§1 → §8). Every block
says exactly where it goes (function name + nearest existing code,
with line numbers from `bridge.py` / `static/index.html` /
`README.md` / `Dockerfile` as of 1 Dec 2026 — verify the anchor
text, not just the number, before pasting). Blocks marked
`python-patch` / `html-patch` / `markdown-patch` /
`dockerfile-patch` are the exact code to paste; nothing else in this
file goes into those files.

**Verify after applying:**

```sh
python -m py_compile bridge.py version.py
python3 -m unittest discover -s tests   # 400 pre-existing + 7 new
                                         # unit + the 2 skipped-until-
                                         # patched tests below, now live
```

**What the patch activates:** `tests/test_version.py`
`StatusVersionTestCase.test_status_reports_version` and
`tests/test_docs_site.py` `DocsRouteTestCase` (3 tests) are written
to skip until this patch lands; after applying, they run for real.
The other new tests (`test_version.py` constant tests,
`test_docs_site.py` file/link tests) already pass without the patch.

**Load order (why the blocks sit where they do):** §1 imports run at
module top (name only). §2 defines `DOCS_DIR` next to `STATIC_DIR`
(§3's route reads it at call time). §4 edits the *first*
`api_status` — see the warning in §5, it matters. §6's footer span
is static text (`v1.0.0`) so the footer is correct even before the
JS runs; the JS only refreshes it from the live status.

---

## §1 — Imports

**Where:** after lines 60–63, the Sprint 4 import block at the top
of `bridge.py`. Anchor (verbatim):

```python
# Sprint 4 (layout / preview / custom scenes): pure modules — a
# missing one must fail loudly at startup, never silently degrade.
from layout import LayoutStore, zones_with_regions
from preview import Previewer
from custom_scenes import (CustomScenesStore, as_scene,
                           public as custom_scene_public)
```

Insert after that block:

```python-patch
from version import VERSION
```

---

## §2 — `DOCS_DIR`

**Where:** immediately after line 75. Anchor (verbatim):

```python
STATIC_DIR = os.path.join(APP_HOME, "static")
```

Insert after that line:

```python-patch
DOCS_DIR = os.path.join(APP_HOME, "docs", "site")
```

---

## §3 — `GET /docs` route

**Where:** immediately after `guest()` (lines 597–598), before
`@app.route("/api/devices", ...)`. Mirrors the `/` and `/guest`
routes exactly.

```python-patch
@app.route("/docs")
@app.route("/docs/<path:page>")
def docs(page="index.html"):
    """Serve the static docs site (docs/site/) — no build step, no
    dependency. Only .html files inside DOCS_DIR are served; anything
    else (including traversal) is a 404. A missing file 404s via
    send_from_directory, same as / and /guest."""
    if not page:
        page = "index.html"
    if not page.endswith(".html") or "/" in page or ".." in page:
        return jsonify({"error": "not found"}), 404
    return send_from_directory(DOCS_DIR, page)
```

Contract notes:

- `GET /docs` serves `docs/site/index.html`; `GET /docs/<page>`
  serves that page (`setup.html`, `first-show.html`,
  `troubleshooting.html`). Anything else — a non-`.html` path, a
  sub-path, `..` — is a 404.
- The docs pages use only relative links between themselves, so
  they work identically served here and opened as files.
- No auth, no query params, no API involvement: the route never
  touches the engines or the lights.

---

## §4 — `GET /api/status`: add `"version"` (FIRST function)

**Where:** replace `api_status()` in place (lines 870–893). Only the
first key is new; the rest is byte-identical to the current
function.

```python-patch
@app.route("/api/status", methods=["GET"])
def api_status():
    _sync_show_runner()
    _sync_scheduler()
    with devices_lock:
        count = len(devices)
    layout = layout_store.get()
    return jsonify({"version": VERSION, "devices": count, "scene": engine.status(),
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

---

## §5 — ⚠️ DELETE the dead duplicate `api_status` (lines 894–909)

**Read this before applying §4.** `bridge.py` currently contains
**two** definitions of `api_status`, back to back:

- Lines 870–893: the Sprint 4 version (has the `@app.route`
  decorator, includes `layout` / `custom_scenes` / `preview`).
  **This is the function Flask actually calls** — the decorator
  registered it, and the live route returns the Sprint 4 keys
  (proven by `test_status_includes_layout_and_custom_scenes`).
- Lines 894–909: an undecorated second `def api_status():` with the
  older Sprint 3 body (no `layout` / `custom_scenes` / `preview`).
  It only rebinds the module name `api_status`; the route keeps
  calling the first function object. It is dead code — but it is a
  trap: anyone editing "the" `api_status` who picks the second copy
  changes nothing at runtime.

**Delete lines 894–909 in full** (the exact text below — the second
definition only; the first definition from §4 stays):

```python-patch
def api_status():
    _sync_show_runner()
    _sync_scheduler()
    with devices_lock:
        count = len(devices)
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
                    "show_state": show_state.status()})
```

(The anchor is the whole second definition, lines 894–909. It
immediately follows the closing `})` of the first definition — there
is no decorator, no blank line, and no route line between them. If
this block is left in place, §4 must still go into the FIRST
function; putting `"version"` in the second copy would silently do
nothing.)

---

## §6 — UI footer version (`static/index.html`)

### §6a — Footer text: replace in place

**Where:** replace the footer at line 856. The version is static
text so the footer is correct even if the JS fetch fails; the span
id is what §6b updates.

```html-patch
<footer>Govee LAN Bridge · <span id="app-version">v1.0.0</span> · scenes run on the bridge — safe to close this tab</footer>
```

### §6b — Version fetch: insert after the `api()` helper

**Where:** immediately after the `api()` helper definition (lines
871–875), before `function setConn(...)`. The snippet is
self-invoking and runs at script load; the footer element sits
above the `<script>`, so `$("app-version")` already exists. A
failed fetch leaves the static `v1.0.0` text in place.

```html-patch
async function loadVersion(){
  try{ const st = await api("/api/status"); if(st.version) $("app-version").textContent = "v" + st.version; }catch(e){}
}
loadVersion();
```

Contract notes:

- The footer shows `v1.0.0` from the static text if the bridge is
  unreachable or the status call fails; it shows the live version
  otherwise. No error is ever surfaced to the user for this.
- No other UI change: no version anywhere else in the page, no
  new network call on any interval (one fetch at load).

---

## §7 — README: one-line upgrade path

**Where:** insert a `## Upgrading` section after the Quickstart
"Run it" block, before `## Configuration` (line 112). Anchor: the
exact paragraph ending "...Music Assistant's own data lives in
`./ma-data`." — the new section goes between that paragraph and
`## Configuration`.

```markdown-patch
## Upgrading

```bash
git pull
docker compose up --build -d
```

Your setup survives: rooms, zones, presets, sequences, shows,
layout and tokens live in `./data` (a mounted volume, not part of
the image), so a rebuild never wipes them. The Docker build itself
is covered by the deployment steps above. If the UI looks stale
after an upgrade, hard-refresh the page — the service worker caches
the app shell and picks the new version up on the next load.
```

---

## §8 — Dockerfile: copy `version.py` and `docs/`

**Where:** replace the `COPY` block at lines 25–27. Two changes in
one block: `version.py` joins the Python COPY (the bridge imports
it at startup — without this the container fails to start), and
`docs/` is copied so the §3 route has files to serve.

```dockerfile-patch
COPY bridge.py ma_client.py music_sync.py presets.py version.py .
COPY audio ./audio
COPY static ./static
COPY docs ./docs
```

**Pre-existing gap, NOT fixed by this patch (Sprint 1 owns it):**
the `COPY` list above still does not include the Sprint 2–4
modules (`sequences.py`, `sequence_engine.py`, `shows.py`,
`scheduler.py`, `show_state.py`, `emergency.py`, `patterns.py`,
`transitions.py`, `auto_choreo.py`, `layout.py`, `preview.py`,
`custom_scenes.py`, `plexamp.py`), so the image
as written cannot import `bridge.py` at all — the image has never
been build-tested (see `docs/sprint-plan.md`, Sprint 1). This patch
only adds Worker D's own files to the list; it does not repair the
COPY list and must not be read as doing so. Do not build-test the
image off this patch alone.

---

## §9 — What this patch intentionally does NOT change

- No existing API endpoint or behaviour; the only status change is
  one added key (`"version"`). No new dependency, no new env var,
  no secrets.
- `static/sw.js` is already bumped to v6 by Worker D (cache name
  `govee-hue-shell-v6`); this patch does not touch it.
- The docs pages are not added to the service worker's
  `SHELL_ASSETS`: they are served like any other non-API page and
  the fetch handler caches them on first load. If a later change
  wants them precached, that is one line in `static/sw.js`.
- `docs/site/` files stand alone and are the deliverable even if
  §3 is never applied; the `/docs` route is a convenience, not a
  requirement.
- No `GET /docs/<file>` for non-HTML files: the README, design doc
  and sprint plan are linked from the docs site to their GitHub
  pages, not served by the bridge.
