# Govee LAN Bridge — Sprint Plan: Professional Holiday Light Display Controller

Date: 2026-12-01. Status: Sprints 2–5 done and pushed (head feb5c18f, v1.0.0); Sprint 1 is Michael's. Post-sprint follow-up (README review, fresh screenshots, novice setup guide, Dockerfile COPY fix) complete and pushed.
Goal: develop the bridge from a working home controller into a
professional-grade lighting display controller — a show that runs
itself, looks choreographed rather than random, and never leaves the
house dark because something crashed.

## Where the app stands today (verified from code, 2026-12-01)

- **Control:** 55 API routes — devices, 12 scenes (5 Halloween,
  5 Christmas, 2 everyday), per-light candle/fireplace effects,
  rooms/zones with group fan-out, presets with tags/favourites.
- **Engines:** SceneEngine (~8 fps, fade/chase/flicker/sparkle/pulse),
  EffectEngine (~10 fps), MusicSyncEngine (~15 fps:
  pulse/chase/strobe/flashes/buildup, beat-quantised, strobe capped
  4 Hz default / 8 Hz hard, opt-in only).
- **Music:** Music Assistant client (Spotify + local files, Plex as
  provider), beat clock (aubio pre-analysis + BPM fallback), direct
  Spotify sync as legacy fallback. Live audio tap (design §5 Option B)
  is a stub, not built.
- **Packaging:** Docker-only (bridge + Music Assistant, host
  networking), MIT-licensed public repo, PWA. The Docker image has
  never been build-tested; there are no automated tests and no CI.
- **Not built yet:** no sequencer/timeline, no show scheduler, no
  visual preview, no monitoring or watchdog, no backup/restore, no
  per-segment control, no live deployment (the Proxmox VM host is
  chosen, the VM itself is not).

## The calendar shapes the order

Christmas is 24 days away, and the family is travelling for both
holiday windows (Boston 12–16 Dec, New York 19–25 Dec) — the show
has to run **unattended**. So the sprints are ordered for that
reality: Sprint 1 makes the current app trustworthy enough to leave
running while the house is empty. Sprints 2–3 build the show itself.
Sprints 4–5 are the polish that turns a good show into a
professional one. Nothing in Sprints 2–5 is allowed to break
Sprint 1's reliability.

## What "professional-grade" means here (definition of done)

1. **The show never silently dies.** Crash, power cut, or network
   blip → the bridge restarts itself and resumes the show (or a safe
   state) without anyone touching it.
2. **The show is designed, not improvised.** Sequences are built on
   a timeline, previewed before they run, and repeat exactly.
3. **The show runs itself.** Scheduled start/stop, sunset triggers,
   unattended operation for days, one big stop button.
4. **It looks choreographed.** Zones move together on the beat, with
   transitions — not twelve lights doing their own thing.
5. **It is safe to watch.** Strobe rules stay enforced in the
   engine, and the UI never lets a guest or a mistake bypass them.
6. **It is operable by someone who did not build it.** Setup,
   logs, status, and recovery are all visible in the UI.

## Sprint 1 — "The show must go on" (reliability & operations)

Goal: the current app is trustworthy enough to run unattended for a
week. **This is the Christmas-readiness sprint.**

- **CI + automated tests.** GitHub Actions on every push: lint,
  unit tests for the engines (beat clock, pattern maths, preset
  validation), API smoke tests against a live server with no lights.
  Acceptance: a failing test blocks the merge; coverage on the
  engines, not the UI.
- **Docker image build-tested + published.** Build the image in CI,
  smoke-test the container (starts, `/api/status` 200), publish to
  GHCR (`ghcr.io/mtaylor45/govee-lan-bridge`) with version tags.
  Acceptance: `docker compose up` from a clean checkout works.
- **First live deployment.** Deploy the stack on the chosen
  Proxmox VM (hostname/IP, Docker status, network/VLAN still to
  confirm) and test against real lights: discovery finds them,
  scenes run, music sync locks to a beat. Acceptance: one full song
  plays with lights in sync, no errors in the log.
- **Watchdog + safe state.** Container restart policy, bridge
  healthcheck that actually exercises the engines, and a defined
  safe state on failure (lights to a calm static scene, never dark
  mid-show, never stuck strobing). Acceptance: kill the bridge
  mid-scene → it restarts and the lights settle within 30 s.
- **Device health.** Track per-light reachability; offline lights
  are shown as offline, retried quietly, and rejoin automatically.
  Acceptance: unplug a light mid-show → UI flags it, the rest of
  the show continues, it rejoins when plugged back in.
- **Backup / restore.** One-click export of `data/` (rooms, zones,
  presets, scenes, tokens) and import on a fresh host. Acceptance:
  export → wipe → import → identical setup.
- **Structured logging + status page.** Timestamped, levelled logs
  (engine, MA, discovery) and a status view in the UI (uptime,
  lights online, MA connected, current show). Acceptance: the cause
  of any failure is findable in under a minute.

Effort: ~1 week. Dependencies: the Proxmox VM choice. Out of scope:
new effects, new UI pages.

## Sprint 2 — "Choreography" (sequencer & show design)

Goal: shows are built on a timeline and repeat exactly.

- **Sequence model.** A sequence is a versioned JSON document:
  tracks (one per zone/room), steps with start bar, duration,
  pattern, palette, speed, intensity. Stored in
  `data/sequences/`; validated on load; old versions migrate.
  Acceptance: a hand-written sequence loads, plays, and survives a
  restart unchanged.
- **Timeline editor (UI).** Beat-grid timeline, one track per zone,
  drag steps, snap to beat/bar, per-step pattern + palette pickers,
  playhead preview against the beat clock. Acceptance: build a
  32-bar sequence for one song in the UI without touching JSON.
- **Transitions.** Crossfade (and cut) between scenes, sequences,
  and presets — no hard jumps mid-song. Acceptance: back-to-back
  sequences blend over a configurable 1–4 beats.
- **Effect library expansion.** Meteor/comet, twinkle, rainbow
  chase, snowfall, fire, lightning, gradient wipes, colour
  breathing. Each as a first-class pattern with speed/intensity
  parameters, usable in scenes, sequences, and music sync.
  Acceptance: each new pattern runs on real lights without
  frame drops below the engine's cap.
- **Per-zone choreography.** Zone offsets (delay in beats),
  mirroring, and call-and-response between zones (front yard
  answers the porch). Acceptance: a two-zone sequence visibly
  alternates on the beat.
- **Sequence library.** Import/export (file + URL), duplicate,
  tag, favourite — the preset model extended to sequences.
  Acceptance: export a sequence, import it on a clean install,
  it plays identically.
- **Show mode.** A show is an ordered playlist of sequences +
  songs that loops. Acceptance: a 30-minute show plays end to end
  without intervention.

Effort: ~2 weeks. Dependencies: Sprint 1 (the engines must be
tested before the sequencer leans on them). Out of scope: the
visual preview (Sprint 4), scheduling (Sprint 3).

## Sprint 3 — "The show runs itself" (automation & scheduling)

Goal: the show starts, runs, and stops with nobody home.

- **Show scheduler.** Calendar-based schedule: dates, start/stop
  times, sunset-relative triggers (with a sun-times source),
  recurring rules (every evening in December), per-day overrides,
  holiday blackout dates. Acceptance: set a December schedule once;
  the show runs every evening without input.
- **Attract / show / off states.** Idle "attract" mode (a gentle
  loop when nobody is watching), full show on schedule, clean stop
  to a static scene. Acceptance: the house is never dark at show
  time and never lit at 3 a.m.
- **Auto-choreography (auto-DJ).** When no sequence exists for a
  song, the engine picks patterns from the track's analysed energy
  curve (verse → pulse, chorus → chase, drop → buildup + flashes),
  so any playlist becomes a show. Acceptance: a 10-song playlist
  with no sequences still looks varied and on-beat.
- **Live audio tap (design §5, Option B).** A player on the
  analysis host (Snapcast client) gives the bridge real audio for
  streams, so beat detection works for Spotify/Plex, not just local
  files. Acceptance: a Spotify stream drives the beat clock with
  measured lock, not the BPM fallback.
- **Plexamp direct following.** Finish the direct-Plexamp path
  (Plex sessions) so Plexamp playback is followed even outside
  Music Assistant. Acceptance: start Plexamp → lights follow within
  2 s, stop → lights settle.
- **Emergency stop + safe state.** One big stop in the UI (and an
  API call) that halts everything to a calm static scene
  immediately. Acceptance: stop lands within 1 s, including
  mid-strobe.

Effort: ~2 weeks. Dependencies: Sprint 2 (sequences to schedule),
Sprint 1 (safe state). Out of scope: visual preview, multi-bridge.

## Sprint 4 — "See it before you hang it" (visualizer & interface)

**DONE 1 Dec 2026:** 2D layout editor (house/yard outline, zone regions, drag-to-place lights, zone membership follows placement), live preview (`GET /api/preview`, read-only frame-for-frame colour snapshot), visual scene builder (palettes + patterns, custom scenes CRUD), show-night dashboard, read-only guest view (`/guest`), reduced-motion toggle, keyboard navigation, accessibility pass (labels, aria-labels, strobe confirm before preset play). 400 tests all passing, verified live on port 8055.

Goal: design the show on screen, then trust it outside.

- **2D layout editor.** Draw the house/yard outline, drag lights
  onto it, group into zones visually. The layout is the source of
  truth for zones, not a separate list. Acceptance: a new light is
  placed on the layout and joins the right zone in under a minute.
- **Live preview / simulator.** A simulated render of the layout
  that mirrors exactly what the bridge is sending to the lights,
  frame for frame, with a playhead for sequences. Acceptance: what
  the preview shows is what the yard does — verified side by side
  on one song.
- **Visual scene builder.** Build scenes by picking palettes and
  patterns on a canvas, no JSON. Acceptance: a new Christmas scene
  is built and saved entirely in the UI.
- **Show control dashboard.** One screen for show night: what's
  playing, what's next, lights online, big start/stop, schedule
  status. Designed for a phone held at the end of the driveway.
  Acceptance: start/stop/schedule check doable in under 10 s.
- **Guest view.** A read-only link (QR-friendly) that shows what's
  playing and the schedule — no controls, no config. Acceptance: a
  visitor can open it and see the show; they cannot change anything.
- **UI polish + accessibility.** Mobile-first pass, reduced-motion
  respect, strobe warnings shown before any strobe preset starts,
  clear labels on every control. Acceptance: the whole show flow
  works from a phone, one-handed.

Effort: ~2 weeks. Dependencies: Sprint 2 (sequences to preview).
Out of scope: new engines, scheduling changes.

## Sprint 5 — "Scale & share" (performance & community)

Goal: the app holds up on a big display and other people can use it.

- **Frame rate + latency.** UDP batching and send-path tuning to
  lift the music engine from ~15 fps toward 20–30 fps where the
  hardware allows, with a latency readout in the UI. Acceptance:
  measured frame rate and latency visible; no dropped frames on the
  reference setup.
- **Per-segment control (research-gated).** Investigate segment
  addressing for Govee strips/bars over LAN (the LAN API's segment
  support is thin — verify against real hardware before building).
  If feasible: chase/wipes that run along a single strip.
  Acceptance: a chase runs along one strip, not just across lights.
  If not feasible: document the limit and close the item.
- **Holiday content packs.** Curated, tested sequence + preset
  packs per holiday (Christmas, Halloween, 4th of July), shipped in
  the repo under `content/`. Acceptance: each pack plays end to end
  on the reference setup with no edits.
- **Sequence sharing.** Import a sequence from a URL (gist, repo),
  with validation and a safe default (strobe off unless explicitly
  enabled). Acceptance: paste a link → sequence imports and plays.
- **Docs site.** The README + design doc + sprint plan as a small
  docs site (GitHub Pages), with setup, troubleshooting, and a
  "first show in an evening" guide. Acceptance: a stranger can get
  a show running from the docs alone.
- **Multi-bridge (research).** One UI driving two or more bridges
  (front yard + back yard, or a second house). Spike first; build
  only if the spike shows it is clean. Acceptance: spike report with
  a go/no-go, not a half-built feature.

Effort: ~2 weeks + the research spikes. Dependencies: Sprints 1–4.
Out of scope: DMX hardware, per-LED pixel protocols, commercial
licensing.

## Cross-cutting (every sprint)

- **Safety:** strobe rules are enforced in the engine, never only
  in the UI. Any new pattern that flashes goes through the same
  caps (4 Hz default, 8 Hz hard, opt-in, auto-off on beat loss).
- **Security:** tokens live in `data/` and env vars only; no
  secrets in the repo, no secrets in logs; the guest view exposes
  no config.
- **Testing:** every new engine feature ships with a unit test;
  every new endpoint with a smoke test; the Docker image is built
  in CI on every push.
- **Releases:** version tags, a changelog, and a one-line upgrade
  path (`git pull` + `docker compose up --build -d`) — the show
  must survive an upgrade mid-season.

## Risks & open questions

- **Segment control is unproven.** The Govee LAN API may not
  expose per-segment addressing at all; Sprint 5's spike decides
  this before any build.
- **Host VM is still unpicked.** Sprint 1 needs the Proxmox VM
  (hostname/IP, Docker status, network/VLAN) before live testing.
- **Live audio tap needs a player on the host.** Sprint 3's Option B
  depends on how the music is actually played at show time.
- **Outdoor reality.** The bridge controls lights; it does not
  know about weather, power, or physical placement. A rain check
  and a "show paused" state are worth considering once the
  scheduler exists — not before.
- **Scope discipline.** The sequencer is the big build. If it
  slips, cut Sprint 5, not Sprint 1: a reliable simple show beats
  an ambitious one that does not run.

## Suggested order of work

1. Sprint 1 — before Christmas, while the family travels. The show
   that exists today, made trustworthy.
2. Sprint 2 — the sequencer; the headline feature, built on tested
   engines.
3. Sprint 3 — automation; the show runs itself through both
   holiday trips.
4. Sprint 4 — visualizer + UI; design the next show on screen.
5. Sprint 5 — performance, content packs, sharing; the
   professional finish.

Total: roughly 9 weeks of build, plus the research spikes. Sprint 1
alone is the difference between "a fun project" and "a display the
neighbours can rely on" — do it first, whatever else slips.
