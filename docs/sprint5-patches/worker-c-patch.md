# Sprint 5 bridge patch — sequence import from URL + README docs (worker C)

**Status:** spec only — NOT applied. Worker C was forbidden to edit
`bridge.py` or `README.md`; the coordinator applies this file verbatim.

**Files it touches:** `bridge.py` only (plus the new module it imports:
`sequence_sharing.py` — already written and tested) and `README.md`.
It does not touch `static/index.html`, `static/sw.js`,
`sequences.py`, `presets.py`, `patterns.py`, `tests/README.md`,
Sprint 1 scope, or any other worker's files.

**How to apply:** apply the blocks in order (§1 → §4). Every block says
exactly where it goes (function name + nearest existing code, with line
numbers from `bridge.py` / `README.md` as of 1 Dec 2026 — verify the
anchor text, not just the number, before pasting). Blocks marked
`python-patch` are the exact code to paste; blocks marked
`markdown-patch` are the exact text to paste; nothing else in this
file goes into `bridge.py` or `README.md`.

**Verify after applying:**

```sh
python -m py_compile bridge.py sequence_sharing.py
python3 -m unittest discover -s tests   # 400 pre-existing + 25 new
                                         # sequence_sharing unit tests
                                         # + 12 content-pack tests
                                         # + the import-url API tests in
                                         # tests/test_api_import_url.py
                                         # (skipped until this patch lands)
```

**Load order (why the blocks sit where they do):** §1 import runs at
module top (name only). §2 route reads the module globals
(`sequences_store`) at call time, never at import time — so tests can
rebind the store to a temporary directory exactly like the other
sequence routes (see `tests/test_api_sequences.py` `setUp`). The
route calls `import_sequence_from_url` imported in §1; the test file
`tests/test_api_import_url.py` stubs that same name on the `bridge`
module with `mock.patch.object`, so the route test never touches the
network.

---

## §1 — Import

**Where:** after line 68, `public as custom_scene_public)` (the last
line of the Sprint 4 import block, top of `bridge.py`, lines 63–68).
The anchor text, copied verbatim:

```python
# Sprint 4 (layout / preview / custom scenes): pure modules — a
# missing one must fail loudly at startup, never silently degrade.
from layout import LayoutStore, zones_with_regions
from preview import Previewer
from custom_scenes import (CustomScenesStore, as_scene,
                           public as custom_scene_public)
```

Paste this block immediately after it (before the two blank lines
that follow, lines 69–70):

```python-patch
# Sprint 5 (sequence sharing): import a sequence from a URL. Pure
# module — a missing one must fail loudly at startup, never
# silently degrade.
from sequence_sharing import import_sequence_from_url
```

---

## §2 — `POST /api/sequences/import-url` route

**Where:** immediately after `api_sequences_import()` (lines
2721–2726), before `@app.route("/api/patterns", ...)` (line 2729).
The anchor text, copied verbatim:

```python
@app.route("/api/sequences/import", methods=["POST"])
def api_sequences_import():
    seq, err = sequences_store.import_data(request.get_json(force=True))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(seq), 201
```

Paste this block immediately after it (keeping the two blank lines
between the functions):

```python-patch
@app.route("/api/sequences/import-url", methods=["POST"])
def api_sequences_import_url():
    body = request.get_json(force=True)
    if not isinstance(body, dict):
        return jsonify({"error": "body must be an object"}), 400
    url = body.get("url")
    if not isinstance(url, str) or not url.strip():
        return jsonify({"error": "url required"}), 400
    seq, err = import_sequence_from_url(
        url.strip(), sequences_store,
        allow_strobe=bool(body.get("allow_strobe", False)))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(seq), 201
```

Contract notes:

- Body is `{"url": "<https URL>", "allow_strobe": true?}`.
  `allow_strobe` defaults to false; only an explicit `true` opts
  in. A non-object body is a 400 (`"body must be an object"`), a
  missing/blank `url` is a 400 (`"url required"`).
- All fetch/validation/strobe decisions live in
  `sequence_sharing.import_sequence_from_url` — the route only maps
  its `(seq, error)` return to 201 / 400. Error strings from that
  function are passed through unchanged, so the client sees e.g.
  `url must be https (http is not allowed)`,
  `URL did not return JSON (content-type: text/html)`,
  `invalid sequence: <validation error>`, or
  `sequence uses a strobing pattern (strobe, flashes, lightning);
  re-send with "allow_strobe": true to opt in`.
- A successful import returns 201 with the stored sequence
  (fresh id, exactly like `POST /api/sequences/import`).
- The route deliberately does NOT fetch anything itself and takes
  no `allow_http` parameter: local-http fetching exists only in
  `sequence_sharing` for tests (`allow_http=True`, never passed by
  this route).
- No other route changes. `POST /api/sequences/import` is
  untouched.

---

## §3 — README: "Sequences & shows" section

**Where:** in the "Sequences & shows" section, immediately after the
endpoints paragraph (lines 272–281), before the `**Transitions.**`
paragraph (line 283). The anchor text, copied verbatim:

```markdown
Endpoints: `GET/POST /api/sequences` (list with `?tag=&favorite=`,
create), `GET /api/sequences/tags`, `GET/PUT/DELETE
/api/sequences/<id>`, `POST /api/sequences/<id>/favorite`,
`/duplicate`, `/play`, `/export`, `POST /api/sequences/import`,
`POST /api/sequences/stop`, `GET /api/sequences/status`, and the
same shape under `/api/shows` (`/start`, `/stop`, `/status` per
show plus `POST /api/shows/stop` and `GET /api/shows/status`).
`GET /api/patterns` lists every pattern with its description and
whether it flashes or is beat-driven. `GET /api/status` reports the
sequence engine and show runner under `sequences` and `shows`.
```

Paste this block immediately after it (one blank line between):

```markdown-patch
**Importing a sequence from a URL.** `POST /api/sequences/import-url`
with `{"url": "<https URL>"}` fetches a sequence JSON document — a
gist, a raw file in a repo, any public JSON endpoint — validates it
through the same validator as a hand-written sequence, and imports
it under a fresh id (201). The fetch is HTTPS only (an `http` URL,
or a redirect to one, is a 400), the response must be JSON
(`text/html` error pages are rejected), responses over ~1 MB are
rejected, and the fetch times out after ~10 s. **Strobe safety:**
a sequence that uses a strobing pattern (`strobe`, `flashes`,
`lightning`) is rejected with a 400 naming the opt-in unless the
request also carries `"allow_strobe": true`. See
`sequence_sharing.py`.

**Holiday content packs.** Curated, tested sequence + preset packs
ship in the repo under `content/` — `christmas/` (4 sequences, 2
presets), `halloween/` (4 sequences, 2 presets) and `july4th/` (4
sequences, 2 presets). Every pack sequence targets `"all"` lights,
so it loads and plays on any setup with no edits; each pack README
describes the pack, what lights/scenes it suits, how to import it
(file import or import-url), and how zone mapping works. The
Halloween and July 4th packs each contain one strobing sequence
(Storm Night / Fireworks Finale) whose README calls out the strobe
opt-in explicitly; the Christmas pack has no flashing patterns.
```

---

## §4 — README: API quick reference table

**Where:** the API quick reference table, immediately after line 360.
The anchor text, copied verbatim:

```markdown
| POST | `/api/sequences/import`, `/api/sequences/stop` | import a sequence JSON / stop the running sequence |
```

Paste this row immediately after it:

```markdown-patch
| POST | `/api/sequences/import-url` | import a sequence from an HTTPS URL `{"url", "allow_strobe"?}` (201; 400 on fetch / validation / strobe-opt-in errors) |
```

---

## §5 — What this patch intentionally does NOT change

- Every other route, the `SCENES` list, the engines, the rooms/zones
  CRUD routes, the scheduler / show-state / emergency-stop code, and
  every other existing behaviour. No new dependencies, no new env
  vars, no secrets, no Windows/.exe references.
- `sequence_sharing.py` is stdlib-only (`urllib`, `json`); the fetch
  is injectable so tests never touch the network.
- `content/` (the three holiday packs) is data, not code — it ships
  as-is and is covered by `tests/test_content_packs.py`, which
  validates every pack file through `validate_sequence` /
  `validate_preset`.
- `tests/README.md` was not edited (worker C was forbidden to touch
  it). The coordinator should add these entries to it when this
  patch lands:
  - `test_sequence_sharing.py` (worker C) — `sequence_sharing.py`:
    URL checks (https-only, credentials, redirect-to-http),
    content-type gate (JSON / `*+json` / `text/plain` accepted,
    HTML rejected), oversize cap, fetcher failures as errors,
    strobe gate per flashing pattern, import round-trip with a
    fresh id, and a real-urllib fetch against a local HTTP server
    (no live network).
  - `test_content_packs.py` (worker C) — every pack file validates
    through `validate_sequence` / `validate_preset`, only the 17
    existing patterns, modest length (<= 32 bars), all tracks
    target `"all"` (no hard-coded zone/room ids), strobing patterns
    only in the two README-called-out sequences with an explicit
    `strobe` opt-in, unique sequence ids, pack READMEs present.
  - `test_api_import_url.py` (worker C) — bridge.py integration:
    201 / 400 conventions, `allow_strobe` passthrough, error
    passthrough, fetch stubbed at `bridge.import_sequence_from_url`.

---

## §6 — Contract decisions other workers must know

1. **The import-url route is a thin wrapper.** Everything
   fetch-shaped (scheme, size, content-type, timeout, redirects)
   and everything sequence-shaped (validation, strobe gate) lives
   in `sequence_sharing.py` and is unit-tested there. Do not
   re-implement any of it in `bridge.py`.
2. **`allow_strobe` is per-request, never stored.** It only decides
   whether this one import is accepted. The imported sequence keeps
   its `params.strobe` values as written; the engine still enforces
   its rate caps and beat-lock degradation at play time.
3. **Import assigns a fresh id, always** — same as
   `POST /api/sequences/import` (`SequencesStore.import_data`).
   The `id` in a fetched document is ignored.
4. **Content-type gate vs. raw file hosts.** Raw GitHub / gist URLs
   serve `text/plain`, so `text/plain` is accepted as JSON-carrying;
   the body still has to parse as JSON. `text/html` (error pages,
   login walls) is rejected outright.
5. **Pack sequences target `"all"`.** A pack sequence never names a
   zone or room id, so it loads on any setup. Zone targeting is a
   post-import edit (duplicate in the UI, or edit the JSON before
   importing) — not something the packs do.
