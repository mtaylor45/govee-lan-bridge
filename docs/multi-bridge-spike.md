# Multi-bridge spike — one UI driving two or more bridges

Date: 2026-12-01. Status: research only — NO-GO for building in
Sprint 5. This document is the spike deliverable (Sprint 5, item 6).

## Verdict: NO-GO (defer; do not build)

The bridge is single-bridge by design, and the realistic need is
small: one bridge already sees every light on its broadcast domain
(discovery is UDP multicast, so a second bridge on the same LAN
would find the *same* lights and the two would fight over them).
A second bridge only makes sense for a physically separate network
— a second property, or a separate VLAN/broadcast domain the first
bridge cannot reach. That is a real but narrow case, and serving it
needs a redesign of how the app holds state, not a feature bolted
on. Build nothing now; the §5 checklist is the gate for any future
attempt.

## How the app is built today (why federation is not a small step)

- **All state is module-level globals in one process.**
  `bridge.py` holds `devices`, `rooms`, `zones`, the engines
  (`engine`, `effects`, `music_sync`, `sequence_engine`,
  `show_runner`), the `scheduler`, and `ma_client` as globals.
  Stores are JSON files under `data/` (`presets.json`,
  `schedule.json`, `data/sequences/`, `data/shows.json`,
  `data/layout.json`, `data/custom_scenes.json`). There is no
  bridge identity, no instance id, and no way for one process to
  tell its state apart from another's.
- **Discovery is broadcast-domain-bound.** Lights are found by UDP
  multicast to 239.255.255.250:4001 and controlled by unicast UDP
  to port 4003; the compose file requires host networking for
  exactly this reason. Two bridges on the same subnet discover the
  same lights. Two bridges on different subnets/VLANs discover
  disjoint sets — which is the only case where federation helps,
  and also the case where the bridges cannot see each other on the
  LAN either.
- **Engines are per-process threads.** The scene/music/sequence
  engines, the scheduler's 30 s tick, and the show runner all run
  as daemon threads inside the one Flask process. There is no
  clock sync, no shared beat reference, and no "start at bar N"
  message between processes. A show that spans two bridges would
  start at two slightly different times and drift — visible on a
  beat-locked display.
- **IDs are per-bridge, not global.** Zone/room ids, sequence ids,
  show ids, and preset ids are local to one bridge's stores. A
  sequence that says "zone: porch" means nothing on a second
  bridge unless the zones happen to share ids — and nothing today
  keeps them in sync.
- **No auth anywhere.** The API has no authentication; the only
  tokens are Spotify/MA/Plex credentials stored in `data/`. A
  second bridge reached over the network is trusted implicitly.
  Federation across properties would need to cross the internet
  (or Tailscale) with no auth story at all.
- **The UI assumes one backend.** The single-page app polls one
  `/api/status`, one `/api/preview`, one schedule, one show state.
  Every control posts to the same origin. There is no
  per-bridge selector, no aggregated status, and no fan-out.

## What would break if two bridges were simply pointed at one UI

1. **Duplicate control.** Same LAN, same lights: both bridges send
   `colorwc` to the same devices on their own frame loops. The
   lights flicker between two shows. There is no lock, no
   ownership, and no way for a light to say which bridge owns it.
2. **Split-brain scheduling.** Each bridge runs its own scheduler
   from its own `schedule.json`. Two schedules for "December
   evenings" start two shows independently; a manual stop on one
   bridge does not stop the other; the emergency stop (which
   disarms the local scheduler) disarms only half the display.
3. **Uncoordinated shows.** A sequence's tracks name zones by
   local id. The same sequence file on two bridges addresses
   different lights — or fails validation on one of them. A show
   playlist that references songs via Music Assistant would need
   the same MA server reachable from both bridges, and each
   bridge would run its own beat clock against it with its own
   latency — the two halves of the yard would not stay on the
   same beat.
4. **Preview lies.** `/api/preview` reports one bridge's engine
   frames. A dashboard aggregating two bridges would need to
   merge two previews with two different frame ids and two
   different sources — and the layout editor (one layout per
   bridge) has no notion of a second house/yard.
5. **Failure modes multiply.** If bridge B is down, the UI must
   show a degraded display, not a broken one — and a coordinated
   show must degrade to "bridge A runs its half" rather than
   hanging on a start that never completes. None of that logic
   exists.

## What a clean design would need (§5 gate)

None of this is a single sprint's work. A future attempt would
need, in order:

1. **Bridge identity + config.** Each bridge gets a stable id and
   a name (e.g. `house`, `barn`), stored in config, surfaced in
   `/api/status`, and shown in the UI. Discovery of peer bridges
   is explicit configuration (a list of base URLs in config), not
   auto-discovery — auto-discovery across broadcast domains does
   not exist, and on one domain it would find the wrong thing.
2. **Namespaced ids.** Zone/room/sequence/show/preset ids become
   `bridge-id:local-id` wherever they cross a bridge boundary, so
   a sequence can address "house:porch" and "barn:roof" without
   collision. Local stores keep local ids; namespacing happens at
   the federation layer.
3. **One scheduler, or a leader.** Either a single designated
   primary bridge owns the schedule and tells the others when to
   start/stop (followers poll or receive a webhook), or the
   schedule is replicated with a leader election. Two independent
   schedulers is the split-brain case above and is not acceptable.
   Emergency stop and disarm must fan out to every bridge and
   report per-bridge results.
4. **Coordinated start.** A cross-bridge show needs a shared
   start: the primary sends "start show X at wall-clock T" (with
   NTP-synced clocks, which the Proxmox host already has) and
   each bridge aligns its first bar to T. Beat clocks stay local
   per bridge (latency differs), but bar boundaries align.
5. **Aggregated UI.** The dashboard polls each configured bridge,
   shows per-bridge health, merges preview frames by bridge, and
   keeps controls that fan out (emergency stop, start/stop)
   separate from controls that are per-bridge (layout, device
   management). The guest view would need the same aggregation.
6. **Auth for remote bridges.** Before any bridge is reachable
   outside the LAN, the API needs at least a shared token (the
   existing vault pattern), or federation stays LAN/Tailscale-only
   by explicit decision.
7. **A second broadcast domain to test against.** The whole
   design is unverifiable with one bridge and one subnet. The
   spike cannot be proven without a second host on a separate
   VLAN/subnet and a second set of lights.

## Alternatives that already work today (no federation needed)

- **One bridge, more lights.** A single bridge handles the whole
  house and yard on one broadcast domain; nothing in the engines
  is per-light-count limited in a way a second bridge would fix.
  If the display grows, add lights, not bridges.
- **Two independent displays.** Two bridges, two UIs, two
  schedules — each running its own show on its own network. No
  code changes, no coordination, and a failure on one side never
  touches the other. The only cost is two browser tabs. This is
  the recommended shape for a second property today.
- **One bridge, routed multicast.** If the second set of lights
  is on another VLAN in the same house, the network fix (multicast
  routing / an mDNS reflector for discovery, UDP forwarding for
  control) is smaller than the app fix — but it is network
  engineering, not app work, and it is out of scope here.

## Sources

- `bridge.py` (module globals, multicast discovery
  239.255.255.250:4001, UDP control port 4003, no auth),
  `docker-compose.yml` (host networking required),
  `scheduler.py` (30 s daemon tick), `sequence_engine.py` /
  `shows.py` (per-process engines), `docs/music-sync-design.md`.
