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
