# Govee LAN Bridge — Product Roadmap

Status: draft for review · 2026-12-05 · direction set by Michael Taylor
Current release: **v1.1.4** (Music Assistant playlists + now-playing + preset Play)

## Who this is for

Govee lights are a mass-market product — sold in every big-box home
improvement store, bought by people who have never heard of Home
Assistant or Music Assistant. That buyer is the primary audience.
The secondary audience is the Pro user: home lab, Home Assistant,
Music Assistant, Plex, Docker — the user this project was built by
and for so far.

Michael is a test user running it for his own purposes, not the
only intended user. The repository is public: anybody can download
it and run it in their own environment. Everything in this roadmap
— the docs, the setup, the UI — must work for a stranger who knows
nothing about his network, his VLANs, or his hardware. Nothing may
assume his setup.

The distribution goal is an **off-the-shelf Raspberry Pi image**:
all dependencies built in, flash it, plug the Pi in, open the web
UI, and the product is running. That image is the delivery vehicle
for Phases 0–2 below — it only makes sense once the product no
longer needs command-line setup, which is why the UI-config
requirement below comes first.

One product, two modes. The consumer gets a thing that works in five
minutes with just the lights. The Pro user gets everything that
exists today, plus more, behind a Pro switch. Nothing the Pro user
has is taken away; nothing the consumer sees requires knowing what a
websocket is.

## Where we are (honest version)

What works: local LAN control of Govee lights with scenes, zones,
rooms, a layout editor, presets, sequences and shows, a scheduler,
Spotify sync (direct and via Music Assistant), Plexamp following,
content packs (Christmas / Halloween / July 4th), sequence sharing by
URL, and a docs site. It runs as one Docker container and it is in
daily use on real hardware.

What is not good enough:

- **The UI is a power-user dashboard, not a consumer product.** One
  long page, fourteen sections (Rooms, Zones, Layout, Spotify Sync,
  Scene builder, Presets, Sequences, Shows, Show Control, Schedule,
  Auto-choreography, Plexamp, My scenes…), jargon labels, no
  onboarding, no guidance when something is not connected. An
  average buyer opens it and leaves.
- **Too many assumptions were never checked against the real APIs.**
  On the morning of 5 December, three Music Assistant bugs surfaced
  in one session, all the same shape: the bridge asked MA for a
  command that does not exist (`playlists/all`), read a field MA
  2.10 does not send (`player["state"]`), indexed a count as a list
  (`queue["items"]`), and sent a MediaItem dict MA rejects. Each one
  was fixed in hours — but each one should have been caught by a
  contract test before it shipped. The audit in Phase 0 is not
  optional; it is the thing that stops this happening again.
- **Setup assumes a home lab.** Discovery is UDP multicast, which
  does not cross VLANs; the fallback is typing IP addresses by hand.
  Music sync assumes Music Assistant or a Spotify developer app.
  The release process has a trap of its own: the compose file pins
  the image version, so `docker compose pull` silently re-fetches
  the old release unless the tag is bumped by hand (this bit the
  v1.1.3 redeploy). The novice guide, as written, teaches SSH,
  terminals and Docker Compose — that is the tinkering burden this
  roadmap removes.

## Hard requirement: all configuration in the web UI

For the average user, **no command line, ever**. Every
configuration and customization the product needs must be doable
inside the web UI. This is not a Phase 2 nice-to-have; it is a
requirement that shapes Phases 1 and 2, and the Pi image is
pointless without it.

What is command-line-only today, and therefore has to move:

- Music Assistant connection: `MA_URL` and `MA_TOKEN` are compose
  environment variables. They become a Settings form (URL + token,
  with a test-connection button), stored by the bridge in its data
  directory, applied by reconnecting the client in-process.
- Spotify: `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` and
  `SPOTIFY_REDIRECT_URI` are compose environment variables, and the
  UI today just tells the user to set them and restart. They become
  a guided connect flow in the browser — paste the client ID and
  secret, the bridge handles the OAuth redirect itself, no restart.
- Plexamp: already has a settings form in the UI
  (`POST /api/plexamp/config`) — verify it covers server URL and
  token fully, and keep it there.
- Library and data paths (`MUSIC_DIR`, `MA_DATA_DIR`,
  `GOVEE_DATA_DIR`): compose variables today. They become path
  fields in Settings with sensible defaults, or disappear entirely
  on the Pi image (fixed paths inside the image).
- Everything else that currently needs SSH, nano, `docker compose`,
  fstab/NFS mounts, or a terminal: gone for the consumer path. The
  bridge reloads its own services in-process wherever possible;
  where a restart is genuinely required, the UI does it (or tells
  the user to power-cycle the Pi — one physical action, not a
  command).

Pro users keep the same Settings UI — the difference between Basic
and Pro is which settings are shown, not whether a terminal is
needed. Power users may still edit files by hand if they want to;
nothing in the product may *require* it.

## Principles

1. **Consumer default.** Every screen must make sense to someone
   whose only smart-home gear is the Govee lights in the box.
2. **Progressive disclosure.** Basic mode shows the five-minute
   path. Pro mode reveals Music Assistant, Spotify, Plexamp,
   sequences, the scheduler and the API. One toggle, no re-install.
3. **Plain language.** No `queue_id`, no "partial batches", no raw
   error frames. A failure says what happened and what to do next.
4. **Verify, then ship.** Every call to an outside service is
   checked against that service's current docs or source, and
   covered by a contract test with a recorded fixture. "It worked
   on my server once" is not verification.
5. **Local first, cloud optional.** The bridge stays LAN-first.
   Anything that needs a cloud account (Govee Cloud discovery, for
   example) is opt-in, clearly labelled, and never required for the
   core job: pretty lights on a schedule.

## Phase 0 — Trust: exhaustive API and assumption audit

Do this first. It unblocks everything else, and it is small enough
to finish: the bridge talks to a handful of outside systems, and
each one is enumerable.

| Integration | What the bridge uses today | Verify against |
| --- | --- | --- |
| Music Assistant (websocket `ws://…:8095/ws`) | `auth`, `players/all`, `player_queues/all`, `music/playlists/library_items`, `player_queues/play_media`, `players/play`, `players/pause`, `players/volume_set`, `server_info` handshake | MA 2.10 server source + api-docs on a live server; every command's args, response shape, error frame, and partial-batch behaviour |
| Spotify direct (Web API + OAuth) | Currently-playing poll, per-track palette, token refresh, redirect-URI flow | Current Spotify Web API docs; note audio-features/audio-analysis are closed to new apps (27 Nov 2024), so direct sync stays track-aware ambient, never beat-matched |
| Plex / Plexamp | Sessions XML polling (`/status/sessions`), player matching | Current Plex API behaviour on a live server |
| Govee LAN protocol | UDP discovery (239.255.255.250:4001), unicast control, scene/effect commands, per-model capabilities | Current Govee LAN API docs + the community protocol notes; re-check per-model support, including the models in big-box stores today |
| Govee Cloud API | Not used today | Current developer docs — for Phase 2 discovery, not for control |
| Deploy | Docker Compose, GHCR image, Portainer | Current Compose + Portainer behaviour |

Deliverables:

- `docs/api-contracts/` — one short file per integration: the exact
  commands/calls, verified arg and response shapes, the MA/server
  version and date verified against, and the known limits.
- A contract test per integration in `tests/`, driven by recorded
  fixtures (real responses captured from a live server, checked in),
  so a future API change fails loudly in CI instead of silently in
  a user's living room.
- A "verified against" stamp in the README per integration.
- Revisit the two NO-GO spikes (`docs/segment-control-spike.md`,
  `docs/multi-bridge-spike.md`) against current Govee protocol
  docs — the protocol and the hardware have both moved since those
  were written; confirm they are still no-go before building on
  them.

Success: every external call in the codebase has a named source
(doc or server version) and a test. No more "we guessed this field".

## Phase 1 — Consumer UI/UX overhaul

The interface, rebuilt around one question: "what does a person
with a box of Govee lights want to do in the first five minutes?"

- **Onboarding wizard (first run).** Find lights → name them /
  put them in rooms → pick a look → done. Discovery first tries
  multicast, then (Phase 2) Govee Cloud, then guided manual add
  with plain-language help. No screen the user cannot complete.
- **Home screen = tonight's look.** Big content-pack cards
  (Christmas, Halloween, everyday moods), one tap to apply. The
  fourteen-section dashboard becomes the Pro view.
- **Basic / Pro toggle.** Basic: lights, looks, on/off, schedule,
  music (Phase 2). Pro: everything that exists today, unchanged in
  power, reorganised under the same navigation.
- **One job per screen.** Navigation instead of one long scroll:
  Lights, Looks, Music, Schedule, Settings. Each screen does one
  thing and says what it did.
- **Plain-language status and diagnostics.** "We found 5 lights."
  "Music Assistant isn't connected — it powers the beat-matched
  sync. [How to set it up] [Skip for now]". Never a raw error, never
  a stack trace in the UI.
- **Mobile-first.** Most consumers will open this on their phone,
  standing in the room with the lights. Big touch targets, no
  desktop-only interactions (the layout canvas gets a simple
  list-based editor as its mobile path).
- **Accessibility and polish pass.** Readable contrast, keyboard
  navigation, no emoji-only labels, consistent naming (one word for
  a saved look everywhere — "Looks", not scenes/presets/shows in
  three places).

Success: a first-time user with no home-lab experience can go from
a fresh install to lights doing something delightful in under five
minutes, without reading any documentation.

## Phase 2 — Consumer features without Home Assistant or Music Assistant

The point of this phase: the product must be worth installing for
someone who owns nothing but Govee lights.

- **Govee Cloud onboarding (opt-in).** Sign in with a Govee
  account once; lights appear automatically, including across
  VLANs/subnets where multicast cannot reach. LAN control is still
  used for effects and sync wherever the light supports it — the
  cloud is for discovery and fallback control only.
- **Beat sync without a server (investigate).** The bridge already
  does its own beat analysis. Options to prototype, cheapest first:
  (a) browser-microphone sync — the web UI listens via the Web
  Audio API and streams beat data to the bridge, so music from any
  speaker in the room drives the lights, no Music Assistant, no
  Spotify app; (b) local-file playback through the bridge itself.
  Pick the one that survives a prototype; do not build both.
- **Looks as the home screen.** Expand the content packs (more
  seasons, everyday moods, "calm evening", "party") and make them
  the first thing a consumer sees. A look is one tap: lights,
  pattern, timing, done.
- **Schedules in plain language.** "On at sunset, off at 11 PM",
  "Christmas lights every evening in December". The scheduler
  exists — surface it as sentences, not cron fields.
- **Share a look.** Sequence sharing by URL exists; make it
  "send this look to a friend" from the look card.
- **Off-the-shelf Raspberry Pi image.** All dependencies built
  into the image: flash it, plug the Pi in, open the web UI. The
  image contains the bridge and everything it needs to run out of
  the box; Music Assistant stays optional (a Pro dependency, not a
  requirement). This replaces "easy install" as a goal — there is
  no install step left for the consumer, only first-run setup in
  the UI. Fix the pinned-tag trap as part of this (track `:latest`,
  or make the release checklist bump the tag — pick one and write
  it down).

Success: a buyer who found Govee lights at a home-improvement
store can install this, find their lights, and have music-reactive
holiday lights running the same evening — with no other software.

## Phase 3 — Pro tier

Everything the Pro user has today stays, behind the Pro toggle,
and gets the depth this audience expects:

- The audited Music Assistant integration (Phase 0), Spotify direct
  and Plexamp following — all still first-class, all still working
  the way they do today, now with contract tests behind them.
- Sequences, shows, the scheduler, the layout editor with zones,
  the REST API and the docs site — reorganised, not removed.
- **Home Assistant integration (investigate).** MQTT discovery or
  a native integration, so the bridge's scenes and looks appear as
  HA entities. This is the bridge into the ecosystem most Pro
  users already run.
- **Multi-bridge and per-segment control (revisit).** Both were
  NO-GO in their spikes; Phase 0's re-check decides whether either
  is viable now. If viable, they land here, not in the consumer
  tier.
- **Pro diagnostics.** A status page that shows the real state in
  one place: bridge version, MA connection and auth, player list,
  Spotify link state, Plexamp state, device reachability — the
  information a Pro user currently gathers from three curl calls.

Success: the Pro user loses nothing, gains HA integration and
proper diagnostics, and can tell at a glance which integration is
healthy.

## Release and quality process

- **Tag discipline.** Decide once: compose tracks `:latest`, or
  the release checklist includes bumping the pinned tag. Until
  then, every redeploy instruction must include the tag bump —
  the v1.1.3 redeploy proved what happens when it does not.
- **Post-redeploy smoke test.** A short scripted check after every
  redeploy: version in `/api/status`, playlists list, preset Play,
  Auto-DJ with a playing track. Five minutes, catches the class of
  bug this project has hit three times in one morning.
- **Changelog discipline.** Every release gets a CHANGELOG entry
  written in plain language (what a user will notice), plus the
  test count.

## Non-goals and open questions

- The bridge does not become a cloud service. No accounts, no
  telemetry, no hosted control plane. Govee Cloud is an opt-in
  discovery aid, nothing more.
- No new hardware support is promised in this roadmap; new Govee
  models are added as the LAN protocol audit (Phase 0) confirms
  them.
- Open: does the consumer tier need any account at all, or can
  discovery stay LAN-only with better guidance? Phase 2's Govee
  Cloud work answers this; the answer may be "LAN-only is fine
  once the wizard explains the VLAN case".
- Open: keep the Spotify direct path long-term? It is track-aware
  ambient only (Spotify closed audio analysis to new apps), and
  its setup (developer app, redirect URIs) is the least consumer
  thing in the product. Phase 2's mic-sync prototype may replace
  it for consumers; Pro users keep it either way.
- Open: supported-models list — Phase 0 produces it from the
  protocol docs and from what is actually on store shelves.
- Open: threat model for UI-driven configuration. The bridge is
  LAN-local with no auth today, which is fine for a hobby project
  on a home network — but a Pi appliance whose web UI can write
  secrets and restart services needs a stated answer: LAN-only
  binding, a first-run setup token, or a simple password. Decide
  before the image ships; do not ship an appliance with an open
  admin page and no thought about who can reach it.
- Open: does the Pi image bundle Music Assistant (so Pro features
  work out of the box) or stay bridge-only with MA as an optional
  second container? Bundling is friendlier; bridge-only is
  lighter. Decide when the image is built, not before.

## Sequencing

Phase 0 first — it is the smallest phase and it de-risks every
other phase. Then Phase 1 (the overhaul needs the audit's answers
about what each integration can actually do, and the Settings area
built in Phase 1 is where the UI-config requirement starts being
real). Then Phase 2, then Phase 3. The Pi image lands at the end
of Phase 2: it is only shippable once configuration lives in the
UI, so an image that still needs a terminal would fail its own
premise. Roughly: Phase 0 is one focused pass; Phase 1 is the
biggest single piece of work in this roadmap; Phases 2 and 3 are
each a series of small, shippable features behind the Basic/Pro
toggle. No dates are set here — sequencing is by dependency, not
by calendar.
