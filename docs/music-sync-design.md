# Govee LAN Bridge — Music Sync Design (Docker + Music Assistant + Presets)

Date: 2026-12-01. Status: built 1 Dec 2026 (Docker + Music Assistant, presets, PWA); deployment to the Proxmox VM still to do.
Supersedes the Spotify-only approach in `HUE-UX-DEV-PLAN.md` Phase 4
("Music sync: Sync tab, sync groups, Spotify") and the track-aware
ambient sync in `bridge.py`. The old Phase 4 stays valid as background;
this document is the build plan for the four asks:

1. Docker container with web UI + PWA.
2. Dynamic music sync: strobing, pulsing, chasing, buildup, flashes —
   driven by the beat and volume of the music.
3. Primary music source: Music Assistant (Spotify + local file library).
   Backup: Plex (Plexamp).
4. Playlists with their scenes, patterns and sequences saveable, taggable,
   bookmarkable as favourites.

## 0. Where things stand today (verified from code, 2026-12-01)

- `bridge.py` (Flask, ~1,400 lines): HTTP → Govee LAN UDP translator
  (discovery multicast `239.255.255.250:4001`, control UDP port 4003).
- `SceneEngine`: background thread, ~8 fps palette interpolation,
  patterns `fade / chase / flicker / sparkle / pulse`.
- `EffectEngine`: per-light loops (~10 fps), `candle` / `fireplace`.
- Spotify sync v1: **track-aware ambient only** — polls Spotify
  currently-playing every 2 s, palette follows the track. The code
  already records the honest limit: Spotify closed audio-features and
  audio-analysis to new developer apps (27 Nov 2024), so the bridge
  cannot get BPM or a beat grid from Spotify. No microphone, no beat.
- Docker exists but is a scaffold: `Dockerfile` (python:3.12-slim,
  Flask only), `docker-compose.yml` (`network_mode: host`,
  `./data:/app/data`). Image never build-tested.
- PWA exists: `static/manifest.webmanifest` + `static/sw.js`, PWA
  home-screen version in `pwa-draft/`. Installability needs HTTPS
  (today: `tailscale serve`).
- Runs in Docker on the Ubuntu Server VM (host networking, :8055).
  LAN Control per light + rescan status unknown; bridge previously
  found 0 devices until LAN Control is enabled per light.
- Rooms/zones live in `data/store.json`; no exclusions enforced
  (25 Oct decision). Spotify tokens also in `data/`.

## 1. Architecture

```
                        ┌───────────────────────┐
                        │  Ubuntu Server VM     │  (Linux, Docker, always-on)
                        │  on Proxmox (see §2)  │
                        │                       │
  Spotify ─┐            │  ┌─────────────────┐  │
  Local    ├─providers─▶│  │ Music Assistant │  │  ghcr.io/music-assistant/server
  files    │  (MA)      │  │ :8095 ws + UI   │  │  host network, /data + /music:ro
  Plex ────┘            │  └───────┬─────────┘  │
                        │          │ ws://:8095/ws (now-playing, queue,
                        │          │  transport, volume, playlists)
                        │  ┌───────▼─────────┐  │
                        │  │ Govee LAN Bridge│  │  host network, :8055
                        │  │ Flask +         │  │  /app/data volume
                        │  │ MusicSyncEngine │──┼──▶ Govee LAN UDP 4003 → lights
                        │  │ BeatClock +     │  │  (discovery mcast 4001)
                        │  │ AudioAnalysis   │  │
                        │  └───────┬─────────┘  │
                        │          │ audio tap (§5, option B)
                        │  ┌───────▼─────────┐  │
                        │  │ Player on host  │  │  Snapcast client or DLNA
                        │  │ (loopback tap)  │  │  renderer — sound goes
                        │  └─────────────────┘  │  through the analysis host
                        └───────────────────────┘
  Phones / browsers ──▶ Bridge web UI :8055 + PWA (HTTPS via Tailscale serve)
  Plexamp (backup) ──▶ Plex webhooks / sessions (§6) when played directly
```

The bridge stays the only thing that talks to the lights. Music
Assistant becomes the only thing that talks to the music sources.
The bridge asks MA *what* is playing and *where* in the track; the
bridge itself works out *the beat* (§5). Nothing in this design
needs a microphone in the room.

## 2. Docker — and the host question (DECIDED 2026-12-01)

Both services need host networking and the same Layer 2 network as
the lights and the players: the bridge for Govee UDP multicast
discovery, Music Assistant for player discovery (mDNS/uPnP) and
streaming. A bridged container network hides both.

**Docker Desktop on Windows and macOS does not support host
networking** (the VM hides the LAN). So a Windows or macOS desktop
cannot host this stack — it needs a Linux host (see the decision
below).

**Decision (Michael, 1 Dec 2026): Ubuntu Server Linux host — either
a Raspberry Pi or an Ubuntu Server VM on the Proxmox server.**
Unraid is out as the host. Both chosen options are Linux, so host
networking works on either. The remaining choice between them:

- **Raspberry Pi** (he has 6× Pi, PoE, rack-mounted; K3s not
  deployed — the bridge would run standalone Docker, not K3s).
  Cheap, low power, always on. Downsides: slower library analysis
  (§5 option A), ARM64 — verify the `aubio` wheel at build time
  (piwheels / build from source as fallback); MA's official image
  is multi-arch including arm64.
- **Ubuntu Server VM on Proxmox — CHOSEN 1 Dec 2026.** He runs a
  3-VM Ubuntu "Compute swarm" on 3 Dell OptiPlex 7040 micros.
  x86_64, far more CPU for analysis, storage easily attached.
  Placement CHOSEN 1 Dec 2026: one of the existing swarm VMs.
  Which one is still open — needs its hostname/IP and Docker
  status (§12).

**Networking condition, whichever host:** the host needs an
interface on the same subnet / broadcast domain as the Govee lights,
or multicast discovery finds nothing. If the host ends up on a
different VLAN, the fallback is manual IP add (already supported in
the bridge) — discovery just will not work. Same condition applies
to MA and the players. Confirm the lights' subnet before deploy
(they are expected to be on the IoT VLAN with the other smart-home
gear; verify from the Govee app / router, do not assume).

**Networking condition, whichever host:** the host needs an
interface on the same subnet / broadcast domain as the Govee lights,
or multicast discovery finds nothing. If the host ends up on a
different VLAN, the fallback is manual IP add (already supported in
the bridge) — discovery just will not work. Same condition applies
to MA and the players. Confirm the lights' subnet before deploy
(they are expected to be on the IoT VLAN with the other smart-home
gear; verify from the Govee app / router, do not assume).

## 3. Compose stack

One `docker-compose.yml`, two services, both `network_mode: host`,
both `restart: unless-stopped`:

```yaml
services:
  music-assistant:
    image: ghcr.io/music-assistant/server:2.10.12
    container_name: music-assistant
    network_mode: host
    volumes:
      - ./ma-data:/data
      - /mnt/user/music:/music:ro        # local library, read-only
    environment:
      - TZ=America/New_York

  govee-lan-bridge:
    build: .
    network_mode: host
    volumes:
      - ./data:/app/data                 # rooms, zones, presets, tokens
    environment:
      - MA_URL=ws://127.0.0.1:8095/ws
      - MA_TOKEN=<long-lived token>      # MA Settings → Security
      - PLEX_URL=http://<plex-host>:32400
      - PLEX_TOKEN=<plex token>          # backup path only (§6)
    depends_on:
      - music-assistant
```

`Dockerfile` v2 (replaces the Flask-only scaffold): `python:3.12-slim`
plus `websocket-client`, `numpy`, `aubio` (beat/onset analysis) and a
healthcheck on `GET /api/status`. Keep the image lean — no `librosa`
(full DSP suite, heavy); `aubio` covers tempo + onset detection.
On the Pi (ARM64), verify the `aubio` wheel at build time; fallback
is piwheels or building from source. MA's image is multi-arch.

Music Assistant setup (his steps, once, in its UI on `:8095`):
add providers — Spotify (OAuth in MA, replaces the bridge's own
Spotify developer-app step; that open todo goes away under this
design), Filesystem (`/music`), Plex; create a long-lived token
(Settings → Security) and paste it into the bridge env. No Spotify
developer app, no redirect URI, no client secret needed on the
bridge any more.

## 4. Music Assistant integration (what MA gives, and what it does not)

MA 2.x speaks a small JSON-RPC-style protocol over
`ws://<host>:8095/ws`, token-authenticated (long-lived token).
Endpoints the bridge uses: `players`, `player_queues`, `playlists`,
`tracks`. Push events include `player_updated` (state, volume,
elapsed time, current track). The bridge keeps one persistent
websocket with auto-reconnect, subscribes to the chosen player, and
reads: current track + queue, play/pause, elapsed time, volume.

**What MA does not give: any beat, tempo, waveform or loudness
data.** That is the whole of §5 — the beat has to be derived by the
bridge, not fetched.

The bridge also drives playback through MA: `play_media` /
queue commands let a preset start its playlist on a chosen player
(§7). The existing direct-Spotify sync in `bridge.py` becomes a
legacy fallback and can be removed once MA sync is proven.

## 5. The beat clock — the hard part, honestly

Three mechanisms, layered. No single one covers everything; the
engine picks the best available per track and falls back cleanly.

### Option A — Pre-analysed local library (primary for local files)

At library scan, analyse each local file once with `aubio`
(tempo + beat grid + energy curve) and cache the result
(`data/analysis/<track-hash>.json`). During playback, MA reports
the track and elapsed time; the bridge phase-locks a beat clock to
the track start. Accurate, no live audio needed, works with any
player. Cost: a one-time scan (fast on the Unraid box, slow on a
Pi). Covers the local library only — not Spotify streams.

The mapping that makes it work: an MA filesystem track carries its
library-relative path as `item_id` (`uri` is
`filesystem://track/<relative path>`, verified against MA 2.10's
own tests). The bridge joins that onto `MUSIC_ROOT` (default
`/music`, the read-only mount the bridge shares with MA) to get
the file. Only `filesystem` tracks map — Spotify streams have no
file. The clock reads analysis from the cache only, never
analysing on the frame loop: on a cache miss the engine analyses
in a background thread and re-locks the clock mid-track once it
lands; the UI scan (or `POST /api/music/scan`) pre-warms the
whole library so first plays lock instantly.

### Option B — Live audio tap (primary for Spotify / Plexamp streams)

The audio has to flow through a capturable output. The clean way:
run a player on the same host as the bridge (a Snapcast client, or
a DLNA renderer in the stack) and point MA at it; the bridge taps
that player's output (loopback / pipe) and runs `aubio` onset
detection in real time. Latency ~50–150 ms, works for any source.
Requirements: the listening room's speakers are driven from that
player, or the player is a second zone purely for analysis (audio
still goes to the real speakers — analysis does not need to be the
audible path if the same stream is duplicated to it, e.g. an MA
player group containing the analysis player). On Unraid, audio
device pass-through into Docker is fiddly; a tiny Pi/old phone as
the tap player is the pragmatic alternative.

A room microphone is deliberately *not* the design: it hears voices,
the TV, and Elaria, and its beat is mushy.

### Option C — Metadata BPM fallback (always available)

BPM from file tags / MA track metadata where present; free-run a
beat clock at that BPM, re-syncing phase on track start and on MA's
elapsed-time reports. No audio needed, but it drifts and carries no
volume envelope. Used when A and B are both unavailable — and as
the safety net that keeps lights moving rather than stuck.

**Latency budget.** Govee LAN commands run ~10–30 ms per light,
sent sequentially, so a 6-light frame costs ~60–180 ms. The engine
pre-triggers each beat by the measured round-trip (calibrated at
startup and re-measured continuously), batches lights into as few
frames as possible, and caps the frame rate at ~10–20 fps. Strobe
flashes are single-command bursts (all lights, one frame) so they
stay tight.

**When there is no beat lock at all** (paused, buffering, unknown
track), the engine falls back to the existing ambient scene
behaviour — palette follows the track, no strobing — so the lights
never freeze or go dark.

## 6. Plex backup

Two layers, in priority order:

1. **Plex as a provider inside Music Assistant** (preferred). The
   Plex library appears in MA like any other source, so presets,
   queues and the beat clock all work identically. No extra code in
   the bridge.
2. **Plexamp playing directly** (fallback). The bridge polls Plex
   `/status/sessions` (or receives Plex webhooks — webhooks need
   Plex Pass) for now-playing + progress, and treats it like an MA
   player with no queue control. Beat clock: option B (live tap) or
   C (BPM fallback) only — no pre-analysis unless the file is also
   in the local library.

Open question for him: does he have Plex Pass? It only matters for
layer 2 webhooks; polling `/status/sessions` works without it.

## 7. Effects — mapping beat + volume to light

New `MusicSyncEngine`, beside `SceneEngine` / `EffectEngine`,
same hand-off rules (starting music sync stops a running scene and
per-light effects, and vice versa).

| Pattern | Beat drives | Volume drives | Notes |
|---|---|---|---|
| **Pulse** | — | brightness follows the volume envelope (RMS/energy), smoothed | Per-light phase offsets so it breathes, not blinks |
| **Chase** | each beat advances one step around the room/zone order; colour steps through the palette per beat | brightness of the active step | The existing `chase` pattern, beat-quantised |
| **Strobe** | beat-triggered full-brightness flash (white or palette colour), short duty cycle | flash intensity scales with volume | §8 safety caps; opt-in per preset |
| **Flashes** | strong onsets only — sparse accent bursts, distinct from strobe | burst brightness | Onset detection (option B) or beat-grid accents (option A) |
| **Buildup** | intensity + speed ramp over N bars toward a drop | energy trend over the same window | Drop = flash + palette shift. Needs beat grid + energy curve (A) or live energy slope (B) |

Parameters per preset: intensity, speed multiplier, strobe on/off +
cap, palette override, which lights/rooms/zones. All five patterns
can be mixed in one preset (e.g. pulse base + flashes on accents).

## 8. Safety — strobe

Strobing is the one pattern with a real-world risk
(photosensitive epilepsy). Defaults, not suggestions:

- Strobe is **opt-in per preset**, off by default.
- Default flash-rate cap **4 Hz**, hard cap **8 Hz**, enforced in the
  engine regardless of BPM (a 140 BPM track does not mean 140 flashes
  a minute — the engine sub-divides: flash on every 2nd/4th beat).
- The UI labels strobe presets with a warning and shows the effective
  flash rate before it starts.
- Strobe auto-disables the moment beat lock is lost.

## 9. Presets — playlists, scenes, patterns, tags, favourites

One preset ties a playlist to a light show:

```json
{
  "id": "preset-…",
  "name": "Friday Night Kitchen",
  "source": "ma",
  "playlist": { "ma_playlist_id": "…", "name": "…", "provider": "spotify" },
  "player": "Kitchen",
  "scene_id": "phantom-chase",
  "pattern": "chase",
  "params": { "intensity": 0.8, "speed": 1.0, "strobe": false,
              "palette": null },
  "lights": { "rooms": ["kitchen"], "zones": [], "devices": [] },
  "tags": ["party", "kitchen"],
  "favorite": true,
  "bpm_override": null,
  "created": "2026-12-…", "updated": "2026-12-…"
}
```

- Storage: `data/presets.json` (new file; `store.json` keeps rooms/zones).
- API (new, existing endpoints unchanged):
  `GET /api/presets` (filter `?tag=…&favorite=1`),
  `POST /api/presets`, `PUT/DELETE /api/presets/<id>`,
  `POST /api/presets/<id>/play` (start playlist on its MA player +
  start the pattern), `POST /api/presets/<id>/favorite`,
  `GET /api/presets/tags`.
- UI: a Presets tab in the web UI — cards with cover art (from MA),
  tag chips, a favourite star, one-tap play, edit / duplicate /
  delete. Favourites filter at the top. The PWA gets the same views;
  presets work from the phone like scenes do today.
- Sequences: a preset may chain patterns (e.g. pulse for the verse,
  buildup + strobe for the chorus) — stored as an ordered list of
  `{pattern, bars}` steps; v1 can ship single-pattern presets and
  add chaining once the engine is proven.

## 10. PWA

Already in place (`static/manifest.webmanifest`, `static/sw.js`).
Changes: precache the new Presets / Now Playing routes, add a
Now Playing bar that shows the MA track + beat-lock state + a stop
button. Installability still needs HTTPS — unchanged: `tailscale
serve` or a reverse proxy in front of `:8055`. No new PWA work
beyond the new views.

## 11. Rollout (phases, in order — each shippable on its own)

1. **Docker-first restructure.** `Dockerfile` v2 + compose stack
   with Music Assistant; deploy on the Ubuntu host (Pi or Proxmox
   VM, §2). Prove discovery finds the lights from the container.
2. **Music Assistant as the music brain.** Persistent websocket,
   now-playing + transport + volume in the UI; presets can start a
   playlist on a player. Retire the direct-Spotify polling once
   this is proven (closes the open "create a Spotify developer
   app" todo — MA handles Spotify auth itself).
3. **Beat clock, local library first.** Option A pre-analysis at
   scan; option C BPM fallback. Pulse + chase beat-quantised.
4. **Live tap for streams.** Option B player-on-host; strobe,
   flashes, buildup on top. Safety caps from §8 from day one.
5. **Presets + favourites UI/API** (can land in parallel with 3–4;
   the data model in §9 does not depend on the beat clock).
6. **Plex backup path** (§6, layer 2) if direct Plexamp playback
   matters; layer 1 (Plex provider in MA) comes free with phase 2.

## 12. Open decisions for Master Michael

1. **Host:** — DECIDED 1 Dec 2026: Ubuntu Server VM on Proxmox,
   one of the existing Compute-swarm VMs (not the Pi, not Unraid,
   not a new VM). Still open: *which* swarm VM — need its
   hostname/IP, Docker status, and network/VLAN.
2. **Audio tap for Spotify/Plexamp beat sync:** run a player on
   the analysis host (Snapcast client / DLNA renderer in the
   stack, §5 option B), or accept beat sync from pre-analysis +
   BPM fallback only (local files get the full treatment,
   streams get a free-running beat clock)? A spare Pi as the tap
   player is the low-friction version of option B.
3. **Plex Pass:** do you have it? Only matters for Plex webhooks
   in the direct-Plexamp fallback (§6 layer 2).
4. **Strobe defaults:** 4 Hz default cap and opt-in per preset —
   happy with that, or a lower cap?
5. **Where does the local music library live** for MA's Filesystem
   provider — on the Unraid array already, or a share to mount?
