# Changelog

All notable changes to the Govee LAN Bridge, newest first. Dates are
when the work landed. The project is Docker-only; upgrade with
`git pull` + `docker compose up --build -d` (see README).

## 1.2.0 — 2026-12-06 (New interface; individual lights on multi-light fixtures)

- **Interface overhaul.** The single long scrolling page is now six
  tabs in workflow order — Lights, Scenes, Music, Shows, Map, Settings
  — with sub-tabs inside Music (Live sync / Presets) and Shows
  (Tonight / Shows / Sequences / Schedule). Each tab pairs a list with
  a sticky side panel, so picking something and controlling it happens
  on one screen. One-time setup moved to **Settings**: discovery and
  manual add, fixture light layouts, rooms and zones, Spotify / Plexamp
  / library scan, map photo, reduce motion. Emergency stop is in the
  header on every tab. Phones get a bottom tab bar and a bottom-sheet
  light panel. Every existing control and element id is kept, and any
  editor that opens (edit preset / show / schedule / sequence / room)
  switches to its tab first.
- **Lights tab.** Compact cards with power, brightness and a live strip
  of the fixture's colours; filter by room or zone, with that room's
  group controls above the lights; a side panel for the selected light
  (colour, white temperature, brightness, candle / fireplace).
- **Per-light control for multi-light fixtures** (`segments.py`, new).
  Ground lights, spotlight kits, permanent lights (up to 120) and
  strips show every light. Effects: chase, comet (with bounce),
  marquee, colour wipe, alternate, twinkle, rainbow, gradient,
  breathe, solid — colours, background, speed, length, gap, tail and
  direction; several fixtures can run together or chained into one
  string. Paint mode sets lights one by one. Opt-in per fixture in
  Settings → Devices with an Identify check. Uses Govee's undocumented
  `razer` (DreamView) LAN command — see README "Per-light control"
  for limits. Whole-fixture commands, all engines and emergency stop
  hand the fixture back.
- **New API:** `GET /api/segments`, `PUT|DELETE
  /api/devices/<id>/segments/config`, `POST /api/segments/play`,
  `POST /api/devices/<id>/segments/paint`, `POST
  /api/devices/<id>/segments/identify`, `POST /api/segments/stop`;
  `GET /api/devices` gains `segments` and `segment_hint`, and
  `GET /api/status` gains `segments`.
- **Tests:** `tests/test_segments.py` (framing against the spike's
  worked examples, renderer, store, engine hand-off and chaining,
  API) and `tests/test_segments_js_parity.py` (the UI renderer matches
  the bridge's frame for frame; skips without Node.js).

## 1.1.8 — 2026-12-06 (Scan Library actually analyses files)

- **Bug fix: `analyze_file` referenced `cache_path` without ever
  defining it.** The first file analysed in the container (where
  aubio IS installed) raised `NameError`, killed the scan thread,
  and left Scan Library reporting 0 analysed / 0 cached / 0 errors
  — the same failure also silently broke the background analysis
  that re-locks the clock mid-track, so no local file ever got a
  cached beat grid. The test suite never caught it because the test
  venv has no aubio, so `analyze_file` early-returned before the
  broken line. `cache_path` is now defined before use, the cache
  write is guarded (a write failure is a per-file error, not a
  crash), and `scan_library` survives a crashing file instead of
  dying mid-scan.
- **Regression tests** (`tests/test_analyze_file_cache.py`, 4 tests):
  aubio/numpy are stubbed so the analysis path runs for real —
  `analyze_file` returns an analysis and writes its cache file, a
  second call reuses the cache, `scan_library` analyses then skips
  a file, and a crashing file is recorded as an error without
  killing the scan.

## 1.1.7 — 2026-12-05 (Christmas at Hogwarts palettes)

- The twelve palettes from the ChatGPT handoff
  (`docs/christmas-at-hogwarts.md`) are now named palettes in the
  bridge: eight core scenes (Great Hall, Hedwig's Flight, Winter at
  Hogwarts, Gryffindor Christmas, Yule Ball, Forbidden Forest,
  Spellbound, Christmas Eve) plus the four house palettes, values
  verbatim from the handoff. They are selectable in Auto-DJ, Spotify
  Sync and the preset form (new Palette row), and in the scene
  builder's palette picker. `GET /api/palettes` serves the whole
  table (17 names) as the single source of truth; the UI populates
  its selects from it. A preset may carry its palette as a name
  (`"Great Hall"`) or a hex list — `validate_preset` resolves names
  — and `_preset_palette` accepts a name at play time too. The
  tables live in `music_sync.py` so presets.py can resolve names
  without a circular import. New `content/hogwarts/` pack: five
  sequences + twelve presets (one per palette), playlist URIs blank
  on purpose. **Bug fix found while wiring this up:** the Auto-DJ
  palette dropdown was decorative — the endpoint's inline parse
  iterated a name string character by character, so every named
  choice (Miami, Nebula, …) silently became Party. `resolve_palette`
  fixes it for names and hex lists alike; "auto" still falls back to
  Party, and the Auto-DJ default option now says so honestly (it
  never did album art — that behaviour belongs to Spotify Sync,
  where auto-rotate now covers all 17 palettes). **Not built:** the
  handoff's 20-track cue sheet (track names are proposed, not
  verified provider IDs — needs the recordings selected in MA
  first), the per-fixture brightness table (the bridge has
  rooms/zones/devices, not roofline/spotlight/ground/sconce roles),
  and Home Assistant scenes (the bridge is the controller; HA is
  roadmap Phase 3). 14 new tests; 561 tests passing.

## 1.1.6 — 2026-12-05 (local-file beat analysis: the MA mapping)

- This is the fix the MA connection was for. Until now the bridge
  could see what MA was playing but never the file, so no local
  track was ever analysed and every beat lock was the 120 fallback.
  The mapping, verified against MA 2.10's own source tests: an MA
  filesystem track carries its library-relative path as ``item_id``
  (``uri`` is ``filesystem://track/<relative path>``). The client
  now maps that onto ``MUSIC_ROOT`` (default ``/music``, the
  read-only mount the bridge shares with MA — added to the compose
  file) and puts the file on the track as ``local_path``; only
  ``filesystem`` tracks map, Spotify streams never do, and ``..``
  paths are rejected. Two more pieces: the beat clock now reads
  analysis from the cache only — aubio never runs on the frame
  loop — and the engine analyses a cache miss in a background
  thread and re-locks the clock mid-track once it lands (``force``
  re-set, since the same-track early return would swallow it). The
  Auto-DJ endpoint reads the cache only, so it never blocks the
  request; a Scan Library button in the Auto-choreography section
  pre-warms the whole library. 11 new tests; 547 tests passing.

## 1.1.5 — 2026-12-05 (beat lock: BPM reaches the clock)

- Auto-DJ and presets picked up the palette but the musicbar never
  showed a beat lock, and strobe / beat effects never fired. Root
  cause: the beat clock only locks when it has a BPM source, and for
  MA tracks there was none — ``_norm_track`` never sets
  ``local_path`` (so aubio analysis never runs), MA carries no BPM
  in track metadata, and the live tap is off by default. Worse, the
  BPM the plan already knew never reached the clock: Auto-DJ's
  segments carry empty params, and preset Play read
  ``bpm_override`` from the top level of the preset while the schema
  stores it under ``params`` — so even a preset BPM was dropped.
  Fixed on three sides: the Auto-DJ endpoint computes the effective
  BPM (analysis → track → body → 120 fallback) and the choreographer
  passes it into every segment as ``bpm_override``; preset Play
  reads ``params.bpm_override``; and both the Auto-DJ and preset
  forms now have a BPM field, so the real BPM can be typed in for a
  Spotify track (the clock then locks free-running, re-synced on
  elapsed time). Strobe is still gated on the lock, so it now fires.
  Known limit, unchanged: local-file auto-analysis still needs the
  MA-track → local-file mapping, which was never built — typing the
  BPM is the workaround until then.
- 7 new tests; 536 tests passing.

## 1.1.4 — 2026-12-05 (preset Play starts the playlist)

- Preset Play showed the playlist in the dropdown but always failed
  with "Music Assistant could not start the playlist": play_media()
  sent ``media`` as a bare ``{"uri": ..., "name": ...}`` dict, which MA
  parses as a MediaItem — and MediaItem requires item_id, provider
  and media_type, so the server answered with a validation error.
  ``media`` now goes as a list of URI strings
  (``["library://playlist/…"]``), the shape verified end-to-end
  against live MA 2.10.1. The player dropdown already sends the
  player_id as ``queue_id``, which is correct.
- 2 new tests; 529 tests passing.

## 1.1.3 — 2026-12-05 (Music Assistant playlists + now-playing)

- The preset Playlist dropdown stayed empty although MA lists hundreds
  of playlists: the client asked for ``playlists/all``, which is not a
  real MA 2.x command — the listing lives at
  ``music/playlists/library_items`` (verified against MA 2.10). MA
  answered with an error frame, which the client swallowed silently
  (it returned the error dict as a result), leaving an empty list.
  The client now uses ``music/playlists/library_items`` (limit 1000),
  accumulates MA's 500-item partial batches, and raises loudly on
  error frames instead of silently emptying a cache.
- Auto-DJ failed with "no track playing" while music was playing
  through MA: now_playing() read ``player["state"]`` (2.10-era servers
  report ``playback_state``) and indexed ``queue["items"]`` as a list
  (on 2.10-era servers it is a count, so ``len()`` raised and the
  lookup always returned None). It now reads the queue's
  ``current_item`` (unwrapping the track from ``media_item``), falls
  back to the player's ``current_item``/``current_media``, and accepts
  both ``playback_state`` and ``state``.
- 6 new tests; 527 tests passing.

## 1.1.2 — 2026-12-05 (Music Assistant auth handshake)

- The MA client sent its `auth` command immediately on connect, before
  MA's `server_info` frame — MA ignores commands sent before it — and
  from the websocket read callback, so the read loop was blocked while
  waiting for a reply that could never arrive. Net effect: auth always
  timed out ("auth failed: no reply to auth") even with a valid token.
  Auth is now sent only after `server_info` arrives (5 s fallback for
  servers that never send it), and from a worker thread.
- 2 new tests (auth waits for server_info; fallback without it);
  521 tests passing.

## 1.1.1 — 2026-12-05 (Manually-added devices survive restarts)

- Manually-added lights (`POST /api/devices/add`, the fallback when
  multicast discovery cannot reach a subnet) are now persisted to
  `data/manual_devices.json` and restored on startup — each saved IP
  is re-probed (unicast, so it works across VLANs) and merged back
  in. Previously a restart dropped every manual add, since only the
  multicast scan ran at startup.
- 3 new tests; 519 tests passing.

## 1.1.0 — 2026-12-05 (Layout background photo)

- Layout background photo: upload a picture of the house from the
  Layout tab and it is drawn behind the canvas, so zone regions are
  drawn over the real house (`POST / GET / DELETE
  /api/layout/background`, stored as `data/layout-background.jpg`,
  .jpg/.png/.webp, 5 MB cap; the layout document names it in a
  `background` field, validated as a plain filename).
- The photo is stretched to fill the canvas and dimmed so region
  fills and labels stay readable; positions on the photo line up
  with the 0–100 layout coordinates.
- 9 new tests (validation + API round-trip); 502 tests passing.

## 1.0.0 — 2026-12-01 (Sprint 5, "Scale & share" — release polish)

First versioned release.

- Added `version.py` (`VERSION = "1.0.0"`), surfaced in
  `GET /api/status` (`"version"`) and in the web UI footer.
- Added this changelog.
- Added a static docs site under `docs/site/` (landing, setup,
  first-show, and troubleshooting guides), readable by opening the
  files directly and served by the bridge at `/docs`.
- Adaptive frame rate in the music engine: the cap starts at the
  historical 15 fps floor and steps up toward 30 fps only while
  frames finish well inside budget, stepping back down fast on any
  overrun; live fps and send latency are reported in
  `GET /api/music-sync/status` and shown in the UI now-playing bar.
- Holiday content packs under `content/` (christmas, halloween,
  july4th — 4 sequences and 2 presets each, 12 sequences total).
- Sequence sharing: `POST /api/sequences/import-url` imports a
  sequence JSON from an HTTPS URL (validated, ~1 MB cap, ~10 s
  timeout, strobe opt-in required for flashing patterns).
- Preview now shows per-light candle/fireplace colours
  (`EffectEngine.last_frame`), closing the Sprint 4 known gap where
  the preview reported `idle` while an effect ran.
- Service-worker cache bumped to v6 (`govee-hue-shell-v6`).
- One-line upgrade path documented in the README:
  `git pull` + `docker compose up --build -d`.

## 2026-12-01 — Sprint 4, "See it before you hang it" (visualizer & interface)

- 2D layout editor: house/yard outline, zone regions, drag-to-place
  lights; a light's zone follows where it is placed
  (`GET/PUT /api/layout`, `POST /api/layout/lights/<id>/place`).
- Live preview (`GET /api/preview`): a read-only, frame-for-frame
  colour snapshot of exactly what the bridge is sending to the
  lights, with source and `frame_id`.
- Visual scene builder (Scenes tab): build scenes from palettes and
  patterns with a live canvas preview; custom scenes are full CRUD
  (`POST /api/scenes`, `PUT/DELETE /api/scenes/<id>`), built-ins
  stay read-only.
- Show-night dashboard (top of Show Control): now-playing, up-next,
  lights online, big start/stop on one phone-first screen.
- Read-only guest view (`/guest`): what is playing, the schedule,
  the show state, light dots — no controls, no config.
- Accessibility pass: labels on every control, aria-labels, a
  reduced-motion toggle, a strobe confirmation before a strobe
  preset plays, keyboard navigation.
- Known gap, unchanged: while a per-light candle/fireplace effect
  runs, the preview reports `idle` — `EffectEngine` exposes no
  `last_frame`.
- 400 tests passing, verified live on port 8055.

## 2026-12-01 — Sprint 3, "The show runs itself" (automation & scheduling)

- Show scheduler (`/api/schedule`): calendar entries with fixed
  times or sunset-relative triggers (sunset computed locally from
  latitude/longitude, no external service), recurring weekday rules,
  date ranges, per-day overrides, and blackout dates; next-run
  view at `GET /api/schedule/next`; disarm / re-arm via
  `POST /api/schedule/disable` and `POST /api/schedule/enable`.
- Attract / show / off house states (`/api/show-state`): attract
  is a gentle slow fade, off settles to a calm static scene — the
  house is never dark at show time and never lit at 3 a.m.
- Auto-choreography (`POST /api/music-sync/auto`): when no sequence
  exists for a song, the engine picks patterns from the track's
  analysed energy curve (verse → pulse, chorus → chase, drop →
  flashes, strobe only when opted in); no-analysis fallback is
  verse/chorus alternation on 8-bar blocks.
- Live audio tap (design §5, Option B): a player on the analysis
  host writes raw PCM to a pipe or TCP socket
  (`data/live_tap.json`); the bridge runs onset detection in real
  time (aubio when installed, otherwise a stdlib energy detector)
  and the beat clock locks to the measured onsets, falling back to
  the BPM clock when the tap goes quiet. Off by default.
- Plexamp direct following (`GET /api/plexamp/status`,
  `POST /api/plexamp/config`; config in `data/plexamp.json` or
  `PLEX_URL`/`PLEX_TOKEN`; off by default): start Plexamp and the
  lights follow within seconds, stop and they settle.
- Emergency stop (`POST /api/emergency-stop`): halts every engine
  and lands a calm static warm-gold frame within a second, and
  disarms the scheduler until re-armed.
- 288 tests passing, verified live on port 8055.

## 2026-12-01 — Sprint 2, "Choreography" (sequencer & show design)

- Sequence model: a versioned JSON document (tracks per room/zone,
  steps with start bar, duration, pattern, palette, speed,
  intensity), one file per sequence in `data/sequences/`,
  validated on load and on save, old versions migrated
  (`/api/sequences` CRUD, favourite, duplicate, export/import).
- Timeline editor in the UI: beat-grid timeline, one track per zone,
  steps with pattern + palette pickers, playhead preview.
- Transitions: `crossfade` (1–4 beats) or `cut` between scenes,
  sequences, presets, and shows — no hard jumps mid-song.
- Effect library expansion: meteor, comet, twinkle, rainbow,
  snowfall, fire, lightning, gradient wipes, colour breathing —
  first-class patterns usable in scenes, sequences, and music sync
  (17 patterns total, listed by `GET /api/patterns`).
- Per-zone choreography: zone offsets (delay in beats), mirroring,
  and call-and-response between zones.
- Sequence library: import/export (file + URL), duplicate, tag,
  favourite.
- Show mode: an ordered playlist of sequences + songs that loops
  (`/api/shows`, `data/shows.json`).
- 137 tests passing, verified live.

## 2026-12-01 — Music-sync redesign (Docker + Music Assistant + presets)

- Docker-only deployment: bridge + Music Assistant as two
  containers on a Linux host, both host-networked
  (`docker-compose.yml`); no installer, no desktop app.
- Music Assistant is the music brain (Spotify + local files, Plex
  as a provider); the bridge asks it what is playing and works the
  beat out itself — neither Spotify nor Music Assistant exposes
  tempo data. Direct Spotify sync kept as a legacy fallback.
- `MusicSyncEngine`: beat-driven pulse, chase, strobe, flashes,
  and buildup at up to ~15 fps, pre-triggering beats by measured
  send latency; no beat lock falls back to a slow ambient fade.
- Beat clock: aubio pre-analysis of local files cached in
  `data/analysis/`, BPM fallback for streams, live audio tap for
  streams (see Sprint 3).
- Presets: a playlist tied to a light show (scene + pattern +
  parameters), with tags and favourites (`data/presets.json`,
  `/api/presets`); one tap starts the playlist and the show
  together; patterns can chain as `{pattern, bars}` steps.
- PWA: installable home-screen app (`static/manifest.webmanifest`,
  `static/sw.js`); HTTPS needed for the service worker
  (Tailscale `serve` in front of the bridge).
- Strobe safety from day one: opt-in per preset, 4 Hz default cap,
  8 Hz hard cap enforced in the engine, auto-disable on beat-lock
  loss.
