# Tests

Sprint 2 (Choreography) test suite. No pytest is installed — stdlib
`unittest` only. Run from the project root:

    python3 -m unittest discover -s tests -v

No lights, network, or Music Assistant needed: the API tests drive
`bridge.app` through Flask's test client against temporary data
directories, and the engine tests use stub send functions / clocks.

## Files

- `test_patterns.py` (worker B) — `patterns.py`: every pattern
  renders every device locked and unlocked, deterministic output,
  strobe/flashing safety caps, registry coverage, and the music-sync
  dispatch wiring (including `MusicSyncEngine.last_frame`).
- `test_api_sequences.py` (worker D) — bridge.py integration:
  sequence/show CRUD (201/400/404 conventions), tag + favourite
  filters, duplicate, export/import round-trip, play/stop/status,
  show start/stop (lights-only while Music Assistant is
  disconnected), unknown-sequence warning, crossfade/cut/invalid
  transitions, `GET /api/patterns`, and the pre-existing endpoints
  (`/api/scenes`, `/api/status`).
- `test_sequences.py` (worker A) — `sequences.py`: sequence
  validation (good sequence, overlapping steps, bad pattern, bad
  version, missing name, dangling `mirror_of`), v0 → v1 migration,
  version-2 files skipped with a load error, and `SequencesStore`
  CRUD, duplicate, tag/favourite filters, and the export → delete →
  import round-trip. Integration additions: fractional `start_bar`
  on the beat grid (multiples of 0.25) is accepted, off-grid
  values and fractional overlaps are rejected, and a derived
  `bars` rounds up past a mid-bar step end.
- `test_sequence_engine.py` (worker A) — `sequence_engine.py` and
  `transitions.py`: step scheduling against a controllable fake
  beat clock (a step starts at its `start_bar` and ends after its
  duration), `offset_beats` delay, alternating tracks interleaving
  bars, mirror reverse/invert, missing-target flagging, the ambient
  fallback when no step is active, unchanged frames not being
  re-sent, metronome fallback when the clock is unlocked,
  loop/stop behaviour, and `Crossfade` blending over its duration.
  Integration additions: a step starting at a fractional bar
  (2.5, i.e. beat 10) activates mid-bar, and mirror-reverse maps
  step intervals around the sequence.
- `test_shows.py` (worker A) — `shows.py`: show validation and
  `ShowsStore` CRUD, plus `ShowRunner` against stub engine /
  Music Assistant clients kept in the file: start plays item 0,
  advance moves to the next item with a 2-beat crossfade, loop
  wraps with a loop count, missing sequences are skipped,
  all-missing stops with a warning, stop pauses the player, and a
  disconnected Music Assistant degrades to lights-only.
- `test_transitions.py` (integration) — `music_sync.py`: the
  Sprint 2 patterns are first-class in `PATTERNS` (usable from
  `/api/music-sync/start` and presets), unknown patterns are still
  rejected, and an engine-level `Crossfade` is consumed by the
  music-sync loop (first frame blends toward the from-frame, the
  transition clears after its duration, the engine keeps running,
  `stop()` clears it).
- `test_plexamp.py` (Sprint 3, worker C) — `plexamp.py`: config
  validation + env overrides (`PLEX_URL` / `PLEX_TOKEN` win over
  `data/plexamp.json`) + token masking in status, session-XML
  parsing (no session / paused / playing / wrong player / video
  ignored / playing preferred over paused), poll failure → one
  warning then quiet with the thread alive, recovery resumes
  following, and `on_track` / `on_stop` firing only on state
  changes. No Plex server needed — canned XML via an injectable
  fetcher.
- `test_emergency.py` (Sprint 3, worker C) — `emergency.py`: every
  stop callable invoked (in hand-off order) before the static
  frame, disarm last, summary shape; one failing stop blocks
  nothing; a stuck stop callable (5 s hang) still lands the stop
  in under 1 s with the timeout recorded; calm frame is the
  codebase's candle warm gold, not white.
- `test_scheduler.py` (Sprint 3, worker A) — `scheduler.py`: NOAA
  sunset maths against the published Purcellville times for
  2026-12-01 (sunrise 7:10 AM EST, sunset 4:48 PM EST), entry
  validation, recurrence / date-range / override / blackout rules,
  `next_run`, the manual hold, the disarmed flag, and `tick`
  start/stop behaviour through stub show callbacks (including
  "a manual start does not cancel the next scheduled stop" and
  "a manual stop is not restarted until the next scheduled start").
- `test_show_state.py` (Sprint 3, worker A) — `show_state.py`:
  legal transitions from every state, unknown-state 400s,
  same-state no-op, attract/settle/clear callbacks through stub
  engines, callback failure recorded not fatal, `refresh()`.
- `test_api_schedule.py` (Sprint 3, worker A) — bridge.py
  integration: schedule CRUD (201/400/404 conventions), `next`,
  enable/disable (including hold clearing), show-state endpoints
  (legal moves, 400s), `schedule` + `show_state` in `/api/status`,
  and sequence/show stop routes recording a manual hold.
- `test_auto_choreo.py` (Sprint 3, worker B) — `auto_choreo.py`:
  plan generation from a synthetic analysis (verse/buildup/drop/
  chorus mapping), no-analysis fallback (8-bar verse/chorus
  alternation), strobe opt-in respected (no flashing pattern unless
  allowed), determinism, and `run()` switching patterns at bar
  boundaries with a stub engine/clock.
- `test_live_tap.py` (Sprint 3, worker B) — `audio/live_tap.py`
  and `audio/beatclock.py`: tap config validation (including the
  microphone type being rejected), PCM pipe (real FIFO) + TCP
  consumers, onset detection on synthetic bursts, tap-off default
  leaving BeatClock behaviour unchanged, and tap-live source
  switching with quiet fallback to BPM.
- `test_layout.py` (Sprint 4, worker A) — `layout.py`: validation
  (bad version, out-of-range coords, duplicate region ids),
  point-in-rect/polygon (ray casting, on-edge counts as inside),
  first-region-wins on overlap, place inside a region joins the
  zone / outside leaves it unzoned, corrupt file loads as a clean
  default, zone sync through the same save path as the zone routes.
- `test_preview.py` (Sprint 4, worker A) — `preview.py`: source
  priority (music_sync > sequence/show > scene > effects > idle),
  frame_id increments only on a colour change, `null` for devices
  with no colour from the active source, zero-device case, and the
  preview frame tracking the engine's `last_frame` for the same tick.
- `test_custom_scenes.py` (Sprint 4, worker A) —
  `custom_scenes.py`: validation (bad pattern, bad palette, bad
  speed/intensity, empty name), CRUD round-trip, public shape
  (`"custom": true`, hex palette) vs engine shape (`as_scene`).
- `test_api_layout_preview.py` (Sprint 4, worker A) — bridge.py
  integration: layout GET/PUT/place/zones (201/400/404
  conventions), preview route (source priority, frame_id), custom
  scene CRUD + start via the SceneEngine path, `GET /guest`, and
  the `layout` / `custom_scenes` / `preview` keys in `/api/status`.
- `test_guest.py` (Sprint 4, worker C) — `static/guest.html`:
  read-only page (no mutating fetch, no forms, no buttons/inputs),
  only the five allowed GET endpoints referenced, no external
  script/style, no-show case handled, state shown as text (not
  colour-only), plus the `/guest` route returning HTML and the
  `reduce-motion-toggle` present in `index.html`.
- `test_sprint5_adaptive_fps.py` (Sprint 5, worker A) —
  `music_sync.py` adaptive frame rate: cap steps up 2.5 fps after
  20 consecutive in-budget frames toward a 30 fps ceiling, steps
  down 5 fps immediately on any overrun, bounded to [15, 30];
  `fps` / `fps_cap` / `frame_send_ms` in `status()`; slow-link
  behaviour unchanged (cap never leaves 15).
- `test_sprint5_bridge_patch.py` (Sprint 5, worker A) — bridge.py
  integration for the Sprint 5 patch: `udp_send` fire-and-forget
  (`wait_reply=False`), emergency static frame without reply
  waits, `EffectEngine.last_frame` + preview `effects` tier, UI
  latency/fps pill. Skipped until the patch lands (Sprint 4
  convention).
- `test_sequence_sharing.py` (Sprint 5, worker C) —
  `sequence_sharing.py`: URL checks (https-only, credentials,
  redirect-to-http), content-type gate (JSON / `*+json` /
  `text/plain` accepted, HTML rejected), oversize cap, fetcher
  failures as errors, strobe gate per flashing pattern, import
  round-trip with a fresh id, and a real-urllib fetch against a
  local HTTP server (no live network).
- `test_content_packs.py` (Sprint 5, worker C) — every pack file
  validates through `validate_sequence` / `validate_preset`, only
  the 17 existing patterns, modest length (<= 32 bars), all tracks
  target `"all"` (no hard-coded zone/room ids), strobing patterns
  only in the two README-called-out sequences with an explicit
  `strobe` opt-in, unique sequence ids, pack READMEs present.
- `test_api_import_url.py` (Sprint 5, worker C) — bridge.py
  integration: 201 / 400 conventions, `allow_strobe`
  passthrough, error passthrough, fetch stubbed at
  `bridge.import_sequence_from_url`.
- `test_version.py` (Sprint 5, worker D) — `version.py`:
  `VERSION` constant is a valid `X.Y.Z` string; `GET /api/status`
  reports it (skipped until the patch lands).
- `test_docs_site.py` (Sprint 5, worker D) — `docs/site/`:
  all pages exist, every internal link resolves, inline CSS
  only (no external scripts/stylesheets), titles + nav on every
  page, no Windows/.exe install path ("Windows" is allowed only
  in sentences saying it is NOT supported, e.g. the Docker
  Desktop host-networking caveat), and the `GET /docs` route
  serving the pages (skipped until the patch lands).

## Notes (worker A files)

- Every test that touches the filesystem uses
  `tempfile.TemporaryDirectory`; nothing writes into the real
  `data/` directory.
- The engine tests use a fake beat clock and a fake pattern
  renderer, so scheduling is deterministic and independent of the
  real `patterns` module.
- If `patterns.py` is not present yet, each worker-A test file
  installs a minimal stub module in `sys.modules` implementing
  the `patterns` contract (`ALL_PATTERNS`, `render_frame`) for
  local verification only. When the real module exists, the tests
  use it.
