# Govee Hue — LAN Light Control

A Philips Hue-style web interface for Govee lights, driven over the
**Govee LAN API** (local UDP — no cloud round-trip, no rate limits,
no account needed). Dynamic scenes and beat-driven light shows run in
a server-side engine, so they keep playing even with the browser tab
closed.

This is a **Docker-only** project: the bridge and Music Assistant run
as two containers on a Linux host (an Ubuntu Server VM, or a
Raspberry Pi) on the same network as your lights. There is no
installer, no desktop app, no other way to run it — Docker is the
deployment.

## Screenshots

The web UI, dark theme, Hue-style cards. Scenes keep running on the
bridge, so the tab can be closed while a show plays.

![Lights and the Halloween scene gallery](screenshots/01-lights-and-halloween.png)

*Lights section with rescan, all-on/all-off and manual IP add, above
the Halloween gallery — Haunted Mansion, Jack-o'-Lantern, Witch's
Brew, Blood Moon and Phantom Chase, each with its palette gradient
and animation pattern.*

![Christmas and Everyday scenes](screenshots/02-christmas-scenes.png)

*Christmas gallery — Classic Christmas, Winter Wonderland, Candy
Cane, Northern Lights, Golden Noël — and Everyday — Sunset Glow and
Ocean Breeze.*

![A scene playing, with the now-playing bar](screenshots/03-scene-playing.png)

*Haunted Mansion playing: the active card is highlighted with a Stop
button, and the now-playing bar at the bottom gives live speed
control and stop.*

## Features

- **Light cards** — per-light power, brightness slider, colour
  presets + custom picker, colour temperature (2000–9000 K)
- **Scene gallery** — 12 one-tap dynamic scenes, grouped by occasion:
  - 🎃 Halloween: Haunted Mansion, Jack-o'-Lantern, Witch's Brew, Blood Moon, Phantom Chase
  - 🎄 Christmas: Classic Christmas, Winter Wonderland, Candy Cane, Northern Lights, Golden Noël
  - ✨ Everyday: Sunset Glow, Ocean Breeze
- **Now-playing bar** — live speed control (0.2–2.0×) while a scene runs
- **Per-light effects** — 🕯️ Candle (soft warm flicker) and 🔥 Fireplace
  (ember reds with bright flares), Hue-style: apply to a single light
  from its card and it loops on the bridge until you change that light
- **Rooms and zones** — group lights any way you like; a light can
  belong to any combination of rooms and zones, nothing is excluded.
  Group power, brightness, colour, colour-temp and scene fan out to
  every member light. Deleting a room or zone never deletes lights.
- **Auto-discovery** — multicast scan finds LAN-enabled Govee lights;
  manual IP add for lights on another subnet
- **Music sync** — beat-driven light shows (pulse, chase, strobe,
  flashes, buildup) from Music Assistant (Spotify + local files;
  Plex as backup). The bridge analyses the audio itself for the
  beat — neither Spotify nor Music Assistant exposes tempo data
- **Presets** — tie a playlist to a scene and pattern, with tags and
  favourites; one tap starts the playlist and the light show together
- **PWA** — installable home-screen app, no App Store, no native build

## Quickstart

### Prerequisites

- A **Linux host with Docker** on the same subnet/VLAN as the lights
  (an Ubuntu Server VM, or a Raspberry Pi). Host networking is
  required: Govee discovery uses UDP multicast and Music Assistant
  discovers players over mDNS/uPnP, and a bridged container network
  hides both. Docker Desktop on macOS does not support host
  networking, so this stack cannot run there.
- **LAN Control enabled on each light** in the Govee Home app:
  device → settings gear → LAN Control → on.

### Run it

```bash
git clone https://github.com/mtaylor45/govee-lan-bridge.git
cd govee-lan-bridge
```

Edit `docker-compose.yml`:

1. **Music Assistant token** — start the stack once, open Music
   Assistant at `http://<host>:8095`, create a long-lived token in
   Settings → Security, and paste it in as `MA_TOKEN`
   (uncomment the line). Without it, music sync and presets are
   unavailable and the bridge reports Music Assistant as
   not configured.
2. **Music library** — point the `/music` volume at your library
   (the compose file uses `/mnt/user/music:/music:ro` as an
   example; change the left-hand path to where yours lives).
   Mounted read-only; the bridge never writes to your library.

Then:

```bash
docker compose up --build -d
```

That starts Music Assistant (`:8095`) and the bridge (`:8055`),
both host-networked. Open the UI at `http://<host>:8055/` from any
browser or phone on the same network.

Rooms, zones, presets, Spotify tokens and the audio-analysis cache
live in `./data` (mounted volume), so rebuilds never wipe them.
Music Assistant's own data lives in `./ma-data`.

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

## Configuration

All configuration is environment variables on the bridge service in
`docker-compose.yml`. Never commit real values.

| Variable | Required | What it is |
|---|---|---|
| `MA_URL` | For music sync | Music Assistant websocket, default `ws://127.0.0.1:8095/ws` |
| `MA_TOKEN` | For music sync | Long-lived token from Music Assistant → Settings → Security |
| `PLEX_URL` | Optional | Plex server, e.g. `http://<plex-host>:32400` (backup source) |
| `PLEX_TOKEN` | Optional | Plex token (backup source) |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` | Optional, legacy | Direct Spotify sync fallback (see below); Music Assistant handles Spotify auth itself, so these are not needed for music sync |
| `SPOTIFY_REDIRECT_URI` | Optional, legacy | Must match the redirect URI registered in the Spotify developer dashboard; default `http://localhost:8055/api/spotify/callback` |
| `TZ` | Optional | Timezone for Music Assistant, e.g. `America/New_York` |

| Port | Service |
|---|---|
| `8055` | Govee LAN Bridge (web UI + API) |
| `8095` | Music Assistant (web UI + websocket) |

## Music library setup (Music Assistant)

Music Assistant is the music brain: one library across Spotify,
local files and Plex, played to any networked speaker. In its UI
(`http://<host>:8095`, once):

1. Add providers — **Spotify** (OAuth in Music Assistant),
   **Filesystem** (point it at `/music`, the read-only mount from
   the compose file), **Plex** if you use it.
2. Create the long-lived token (Settings → Security) and put it in
   `docker-compose.yml` as `MA_TOKEN`.
3. Restart the bridge (`docker compose restart govee-lan-bridge`).

No Spotify developer app, redirect URI or client secret is needed
for music sync — Music Assistant handles Spotify auth itself.

## How it works

- Browsers can't speak UDP, so `bridge.py` (Flask) translates HTTP
  REST calls into Govee LAN commands (UDP port 4003: `turn`,
  `brightness`, `colorwc`, `devStatus`).
- Discovery uses the LAN multicast scan (`239.255.255.250:4001`).
- The scene engine interpolates palettes in a background thread
  (~8 fps) with per-light phase offsets, so multi-light setups look
  organic rather than lockstep. Animation patterns: `fade`, `chase`,
  `flicker`, `sparkle`, `pulse`.
- Starting a scene turns the selected lights on first; setting a
  manual colour or power state stops the running scene.
- Effects run one loop per light (~10 fps random-walk flicker).
  Starting an effect stops any running scene, starting a scene stops
  all effects, and setting that light's power or colour stops its
  effect — the same hand-off rules as scenes.
- **Music sync** runs in `MusicSyncEngine` beside the scene/effect
  engines, with the same hand-off rules. It reads now-playing from
  Music Assistant over a websocket, works the beat out with its own
  analysis (pre-analysed local files, or a BPM fallback for
  streams), and drives pulse/chase/strobe/flashes/buildup at up to
  ~15 fps, pre-triggering beats by the measured send latency so the
  light lands on the beat. With no beat lock it falls back to a slow
  ambient fade — the lights never freeze or go dark.

## Music sync (Music Assistant)

Music Assistant is the music brain: one library across Spotify, local
files and Plex, played to any networked speaker. The bridge only
asks it *what* is playing and *where* in the track — the beat comes
from the bridge's own analysis, because neither Spotify nor Music
Assistant exposes tempo or a beat grid (Spotify closed its
audio-analysis API to new apps in November 2024).

- **Local files** get the full treatment: each file is analysed once
  with `aubio` (tempo + beat grid + energy curve) and cached in
  `data/analysis/` — trigger it from the UI or
  `POST /api/music/scan {"root": "/music"}`.
- **Streams** (Spotify, Plexamp) use a BPM fallback: a free-running
  beat clock from track metadata, re-synced on elapsed-time reports.
  True live beat detection for streams is available via the **live
  audio tap** (design §5, Option B): run a player on the analysis
  host (e.g. `snapclient` with a PCM pipe backend, or any player
  that can write raw 16-bit PCM to a pipe or TCP socket) and point
  the bridge at it with `data/live_tap.json`, e.g.
  `{"type": "pipe", "path": "/tmp/snapcast.pcm", "sample_rate": 48000,
  "channels": 1}` (or `{"type": "tcp", "host": "127.0.0.1",
  "port": 5000, ...}`). The tap runs onset detection in real time
  (aubio when installed, otherwise a small stdlib energy detector)
  and the beat clock locks to the measured onsets (source
  `live_tap`, latency reported in `GET /api/music/status`); when
  the tap goes quiet it falls back to the BPM clock. No config file
  means no tap and unchanged behaviour. A room microphone is never
  a tap source. See `audio/live_tap.py` for the full host setup.
- **Auto-choreography** (`POST /api/music-sync/auto`): when no
  sequence exists for a song, the engine picks patterns from the
  track's analysed energy curve — verse → pulse, chorus → chase /
  rainbow, buildup → buildup, drop → flashes (strobe opt-in only,
  otherwise chase) — switching patterns at bar boundaries. With no
  analysis it falls back to verse/chorus alternation on 8-bar
  blocks. See `auto_choreo.py`.
- **Scheduler + show states** (Sprint 3): calendar entries
  (`/api/schedule`) start/stop shows on fixed times or sunset
  (computed locally from latitude/longitude, no external service),
  with recurring rules, per-day overrides, and blackout dates; a
  manual stop holds the schedule until the next start. The house is
  always in one state — `off` / `attract` / `show` (`/api/show-state`)
  — attract is a gentle slow fade, off settles to a calm static
  scene, never dark. **Emergency stop** (`POST /api/emergency-stop`)
  halts every engine and lands the calm frame within a second, and
  disarms the scheduler until re-armed (`POST /api/schedule/enable`).
  See `scheduler.py`, `show_state.py`, `emergency.py`.
- **Plex** works two ways: as a provider inside Music Assistant
  (preferred — behaves like any other source), or Plexamp playing
  directly, which the bridge follows via Plex sessions
  (`GET /api/plexamp/status`, `POST /api/plexamp/config`; config in
  `data/plexamp.json` or `PLEX_URL`/`PLEX_TOKEN`, off by default).
  See `plexamp.py`.
- **Layout, preview & scene builder** (Sprint 4): a 2D layout
  (`/api/layout`, `data/layout.json`) holds the house/yard outline,
  zone regions, and light positions — dragging a light into a region
  joins that zone; outside every region it is unzoned, never lost.
  The live preview (`GET /api/preview`) reports exactly what the
  bridge is sending to the lights, frame for frame
  (`{devices: {id: [r, g, b] | null}, source, frame_id}`), read-only
  — it never drives the lights. The visual scene builder (Scenes tab)
  builds scenes from palettes and patterns with a live canvas
  preview and saves them as custom scenes (`POST /api/scenes`;
  built-ins stay read-only). The show-night dashboard (top of Show
  Control) puts now-playing, up-next, lights, and big start/stop on
  one dark-first phone screen. See `layout.py`, `preview.py`,
  `custom_scenes.py`.
- **Guest view** (`/guest`): a read-only page for visitors — what is
  playing, the schedule, the show state, and a row of light dots.
  It polls only GET endpoints, has no buttons, inputs, or forms,
  and is public-by-link by design (anyone on the home network with
  the link can see the show, nobody can change anything). Share it
  from the dashboard's "Share guest link" button.

## Presets

A preset ties a playlist to a light show: playlist + player + scene
+ pattern + parameters, with tags and a favourite star. One tap on a
preset card starts the playlist on its Music Assistant player and
starts the pattern on its lights. Presets live in `data/presets.json`
and are managed from the Presets section of the UI (create, edit,
duplicate, delete, favourite) or the `/api/presets` endpoints.

A preset can also chain patterns (e.g. pulse for the verse, buildup
+ strobe for the chorus), stored as an ordered list of
`{pattern, bars}` steps.

## Sequences & shows

A **sequence** is a timeline document: tracks (one per room, zone,
or all lights) with steps that name a start bar, duration, pattern,
palette, speed and intensity. Sequences live one JSON file each in
`data/sequences/` and are validated on load and on save, so a
hand-written sequence plays exactly the same after a restart. A
**show** is an ordered playlist of sequences (plus songs, when
Music Assistant is connected) that loops; shows live in
`data/shows.json`. Both support tags, favourites, duplication and
export/import, like presets.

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

**Transitions.** Starting a scene, music sync, preset, sequence or
show accepts an optional `"transition": {"type": "crossfade"|"cut",
"beats": 1-4}` in the JSON body. `"cut"` (the default) is the old
behaviour — an instant switch. `"crossfade"` blends from whatever
is currently on the lights over that many beats, using the beat
clock's BPM (120 when there is none); if nothing is running it
behaves like a cut. An invalid type or beat count is a 400. Only
one thing ever drives the lights: starting or changing anything
stops the scene, music sync, sequence and show engines first.

## Strobe safety

Strobing carries a real photosensitivity risk, so the engine enforces
it rather than suggesting it: strobe is **opt-in per preset** (off by
default), the flash rate is capped at **4 Hz by default** and **8 Hz
hard** no matter how fast the track is (the engine flashes on every
Nth beat), and strobe auto-disables the moment beat lock is lost.
The UI labels strobe presets with a warning and shows the effective
flash rate before it starts.

## API quick reference

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/devices` | list discovered lights |
| POST | `/api/devices/rescan` | re-run multicast discovery |
| POST | `/api/devices/add` | manually add by IP `{"ip","name"}` |
| POST | `/api/devices/<id>/power` | `{"on": true/false}` |
| POST | `/api/devices/<id>/brightness` | `{"value": 1-100}` |
| POST | `/api/devices/<id>/color` | `{"r","g","b"}` |
| POST | `/api/devices/<id>/color-temp` | `{"kelvin": 2000-9000}` |
| POST | `/api/devices/<id>/effect` | `{"effect": "candle"/"fireplace"/null}` |
| GET | `/api/scenes` | list scenes with palettes |
| POST | `/api/scenes/start` | `{"scene": id, "devices"?: [...], "speed"?: 0.2-2.0, "transition"?: {"type": "crossfade"/"cut", "beats": 1-4}}` |
| POST | `/api/scenes/stop` | stop the running scene |
| GET | `/api/status` | bridge + engine status |
| GET/POST | `/api/rooms`, `/api/zones` | list / create room or zone |
| PUT/DELETE | `/api/rooms/<id>`, `/api/zones/<id>` | update / delete room or zone |
| POST | `/api/rooms/<id>/power`, `/brightness`, `/color`, `/color-temp`, `/scene` | group fan-out |
| POST | `/api/zones/<id>/power`, `/brightness`, `/color`, `/color-temp`, `/scene` | group fan-out |
| GET | `/api/spotify/status` | configured/linked + redirect URI to register |
| GET | `/api/spotify/login`, `/api/spotify/callback` | Spotify OAuth (auth-code flow) |
| POST | `/api/spotify/disconnect` | unlink Spotify (also stops sync) |
| GET | `/api/sync/now` | currently-playing track (or null) |
| POST | `/api/sync/start` | `{"target_type": "room"/"zone"/"all", "target_id", "intensity", "palette_mode", "brightness"}` |
| POST | `/api/sync/stop`, `/api/sync/palette` | stop sync / set custom palette mid-sync |
| GET | `/api/sync/status` | sync state + current track |
| GET | `/api/music/status` | Music Assistant connection + now-playing + beat clock |
| GET | `/api/music/players`, `/api/music/playlists` | MA players / playlists |
| POST | `/api/music/play` | `{"player_id", "uri", "name"}` start playback on an MA player |
| POST | `/api/music-sync/start` | `{"pattern", "target_type", "target_id", "params", "palette", "transition"?}` start a beat-driven show |
| POST | `/api/music-sync/stop` | stop music sync |
| GET | `/api/music-sync/status` | music sync state + beat lock + flash rate |
| POST | `/api/music-sync/auto` | `{"target_type", "target_id", "palette", "strobe_allowed", "track"?}` (or a single `"target": "all" / "room:<id>" / "zone:<id>"`) start auto-choreography for the current MA track (503 when nothing is playing and no fallback is possible) |
| GET | `/api/music-sync/auto/status` | auto-choreographer state: active, current/next segment, track |
| GET/POST | `/api/schedule` | list / create schedule entries (fixed time or sunset, recurring, overrides, blackouts) |
| GET/PUT/DELETE | `/api/schedule/<id>` | get / update / delete one entry |
| GET | `/api/schedule/next` | next start/stop + entry name, disarmed flag, manual hold |
| POST | `/api/schedule/enable`, `/api/schedule/disable` | re-arm (clears disarm + hold) / disarm the scheduler |
| GET/POST | `/api/show-state` | get / set the house state (`off` / `attract` / `show`; 400 on illegal transition) |
| POST | `/api/emergency-stop` | halt every engine, land a calm static frame, disarm the scheduler |
| GET | `/guest` | read-only guest page (no auth, no controls — public by link) |
| GET/PUT | `/api/layout` | whole layout document (outline, regions, light positions) |
| POST | `/api/layout/lights/<id>/place` | place a light `{"x", "y"}` → zone it lands in (or `null`) |
| GET | `/api/layout/zones` | zones with their regions attached |
| GET | `/api/preview` | live preview frame `{devices, source, frame_id}` (read-only) |
| POST | `/api/scenes` | create a custom scene (201; 400 on bad pattern/palette/speed) |
| PUT/DELETE | `/api/scenes/<id>` | update / delete a custom scene (404 for built-ins) |
| GET/POST | `/api/plexamp/status`, `/api/plexamp/config` | Plexamp direct-follow status / config (`server_url`, `token`, `player_name`, `enabled`; token never echoed back) |
| POST | `/api/music/analyze` | `{"path"}` analyse one local file (aubio) |
| POST/GET | `/api/music/scan` | start / check a library analysis scan `{"root"}` |
| GET/POST | `/api/presets`, `/api/presets/tags` | list (filter `?tag=&favorite=`), create, all tags |
| PUT/DELETE | `/api/presets/<id>` | update / delete a preset |
| POST | `/api/presets/<id>/favorite`, `/api/presets/<id>/play` | favourite toggle / start playlist + show |
| GET/POST | `/api/sequences`, `/api/sequences/tags` | list (filter `?tag=&favorite=`), create, all tags |
| GET/PUT/DELETE | `/api/sequences/<id>` | get / update / delete a sequence |
| POST | `/api/sequences/<id>/favorite`, `/duplicate`, `/play`, `/export`, `/stop` | favourite / duplicate / play `{"transition", "loop", "bpm_override"}` / export JSON / stop that sequence (404 if unknown) |
| POST | `/api/sequences/import`, `/api/sequences/stop` | import a sequence JSON / stop the running sequence |
| POST | `/api/sequences/import-url` | import a sequence from an HTTPS URL `{"url", "allow_strobe"?}` (201; 400 on fetch / validation / strobe-opt-in errors) |
| GET | `/api/sequences/status`, `/api/patterns` | sequence engine state / all patterns with flags |
| GET/POST | `/api/shows` | list (filter `?tag=&favorite=`), create |
| GET/PUT/DELETE | `/api/shows/<id>` | get / update / delete a show |
| POST | `/api/shows/<id>/start`, `/stop` | start `{"transition"}` / stop one show |
| POST | `/api/shows/stop` | stop the running show |
| GET | `/api/shows/status`, `/api/shows/<id>/status` | show runner state (whole / per show) |

## Rooms and zones

Rooms and zones are persistent spaces stored in `data/store.json`
(atomic writes; survives restarts). A light can belong to any
combination of rooms and zones — overlap is allowed and nothing is
excluded. Deleting a room or zone never deletes lights. Group controls
(power, brightness, colour, colour-temp, scene) fan out to every member
light, and stop any running scene first, exactly like a manual change.

## Spotify sync, direct (legacy fallback)

Music Assistant is the primary music path now. The bridge's own
Spotify sync is kept as a legacy fallback for direct Spotify
playback without Music Assistant:

1. Create an app at the [Spotify developer dashboard](https://developer.spotify.com/dashboard)
   and note its Client ID and Client Secret.
2. In that app's settings, add this redirect URI — it must match the
   address you open the bridge at, because Spotify redirects your
   browser back to it:
   `http://<bridge-host>:8055/api/spotify/callback`
   (the bridge's own status page shows the exact URI it is configured
   with; the default is `http://localhost:8055/api/spotify/callback`).
3. Set `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET` (environment
   variables, or `data/spotify.json` with `client_id`, `client_secret`
   and optionally `redirect_uri`), restart the bridge, then tap
   Connect Spotify in the Sync section and approve the two scopes:
   `user-read-currently-playing` and `user-read-playback-state`.
4. Pick a target (a room, a zone, or all lights), intensity and
   palette, and Start sync. Tokens refresh automatically; disconnecting
   deletes the stored token.

Honest limit: Spotify closed its audio-features and audio-analysis
endpoints to new apps on 27 November 2024, so a new developer app gets
no BPM and no beat grid. Direct sync is therefore track-aware, not
beat-matched: palettes change with the track (album-art colours when
the page can read them, preset rotation otherwise), colours move on an
intensity-driven pulse, and motion pauses when playback pauses. No
microphone is used, by design. True beat scripts would need Spotify
extended-quota access for the analysis endpoint.

## Home-screen app (PWA)

The bridge ships as an installable home-screen app — no App Store, no
native build. On your iPhone, open the bridge URL in Safari → Share →
Add to Home Screen. It launches fullscreen with the Govee Hue icon and
name, and the bridge keeps running scenes regardless of the phone.

How it is wired: `static/manifest.webmanifest` (name, icons, standalone
display) plus `static/sw.js` (service worker: app shell cached, `/api/*`
always network-only so device state is never served stale), linked from
`static/index.html`.

One honest caveat: the service worker only registers over HTTPS (a secure
context). Over plain `http://<host>:8055` the home-screen icon
and fullscreen launch work fine, but offline caching does not — for that,
put Tailscale HTTPS (`tailscale serve`) in front of the bridge.

## Troubleshooting

- **No lights found after rescan** — enable LAN Control on each light
  in the Govee Home app (device → settings gear → LAN Control → on),
  then hit Rescan. The bridge previously found zero devices until
  this was enabled per light.
- **Discovery finds nothing, but the lights are on** — the host must
  be on the same subnet/VLAN as the lights. Multicast discovery does
  not cross VLAN boundaries. If the host cannot share the lights'
  subnet, add lights manually by IP (Lights → Manual IP) — control
  still works, only discovery is lost.
- **Music sync says Music Assistant is not configured** — set
  `MA_URL` and `MA_TOKEN` in `docker-compose.yml` and restart the
  bridge container. `GET /api/music/status` shows the connection
  state and the reason.
- **Presets do nothing** — presets need Music Assistant (they start
  a playlist on an MA player). Check the MA connection first.
- **Strobe never fires** — strobe is opt-in per preset and
  auto-disables without beat lock. Check the preset's strobe setting
  and the beat-lock state in `/api/music-sync/status`.
- **Containers won't start** — check `docker compose logs`. Host
  networking is required; if the host's Docker cannot do host
  networking, this stack cannot run there.

## Project structure

```
.
├── bridge.py            # Flask app: HTTP <-> Govee LAN, scene/effect/
│                        # music-sync engines, rooms/zones, presets, Spotify
├── ma_client.py         # Music Assistant websocket client
├── music_sync.py        # MusicSyncEngine: pulse/chase/strobe/flashes/buildup
├── auto_choreo.py       # AutoChoreographer: energy-curve -> pattern plan
├── presets.py           # Preset store (data/presets.json)
├── audio/
│   ├── beatclock.py     # aubio pre-analysis + BPM-fallback beat clock
│   └── live_tap.py      # Live audio tap (Option B): PCM pipe/TCP + onsets
├── static/              # Web UI + PWA (manifest, service worker, icons)
├── docs/
│   └── music-sync-design.md   # Design doc: Docker + Music Assistant + presets
├── HUE-UX-DEV-PLAN.md   # Original UX research plan (Hue app analysis)
├── Dockerfile           # Bridge image (python:3.12-slim + libsndfile for aubio)
├── docker-compose.yml   # Bridge + Music Assistant stack (host networking)
├── requirements.txt     # flask, websocket-client, numpy, aubio
├── make_favicon.py      # Regenerates the favicon rasters from favicon.svg
└── screenshots/         # UI screenshots used in this README
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Ground rules: no secrets
ever (tokens live in `data/` or environment variables), local-first
(nothing phones home), no exclusions in rooms/zones, honest limits
(the beat is derived by the bridge — never claim it comes from
Spotify or Music Assistant), and strobe safety caps are not to be
weakened.

## Notes

- Scenes are defined in the `SCENES` list at the top of `bridge.py` —
  add your own by copying the pattern (palette + animation + speed).
- The Permanent Lights Pro is RGBIC (segmented); the LAN API addresses
  the whole fixture as one zone, so chase effects run across fixtures
  rather than within one strip.
- Keep the bridge host on the same subnet/VLAN as the lights —
  multicast discovery won't cross VLAN boundaries.

## Licence

MIT — see [LICENSE](LICENSE).
