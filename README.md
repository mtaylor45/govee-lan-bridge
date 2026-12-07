# Lightwright — v1.3.0

*Light shows for your Govee lights — scenes, per-light effects, music
sync and scheduled shows — run entirely on your own network.*

> Lightwright is an independent project. It is not affiliated with,
> endorsed by or sponsored by Govee. "Govee" is used only to say which
> lights it works with.

<sub>Formerly "Govee LAN Bridge" / "Govee Hue". The repository, Docker
image and compose service keep the `govee-lan-bridge` name so existing
installs and commands keep working.</sub>

A web controller for Govee lights, driven over the
**Govee LAN API** (local UDP — no cloud round-trip, no rate limits,
no account needed). Dynamic scenes and beat-driven light shows run in
a server-side engine, so they keep playing even with the browser tab
closed. Build a show on a beat-grid timeline, chain sequences into a
show that loops, schedule it to start at sunset, and hand visitors a
read-only link to watch it.

**Docker-only.** The bridge and Music Assistant run as two containers
on a Linux host (an Ubuntu Server VM, or a Raspberry Pi) on the same
network as your lights. There is no installer, no desktop app, no
other way to run it — Docker is the deployment.

**Docs:** the full guide is served by the bridge itself at
`http://<host>:8055/docs/` (also readable as plain files in
`docs/site/` — Home, Setup, First show, Troubleshooting). New to
Docker or the command line? Start with the step-by-step
[novice setup guide](docs/novice-setup-guide.md), then come back
here. [CHANGELOG.md](CHANGELOG.md) lists what landed in each
release.

## Screenshots

The web UI: dark theme, six tabs in workflow order, a list on the left
and the selected item's controls on the right. Scenes and shows keep
running on the bridge, so the tab can be closed while a show plays.

![Lights tab](screenshots/01-lights.png)

*Lights: room / zone filter and group controls on top, one card per
fixture with a live strip of its lights, and the selected fixture's
controls on the right. Here a chase runs chained across the
spotlights and the ground lights.*

![Per-light effects](screenshots/02-per-light-effects.png)

*Per-light effects on the 8 ground lights: pick an effect, colours,
speed and length, add other fixtures and chain them into one string;
the strip previews it before Play.*

![Painting individual lights](screenshots/03-paint-lights.png)

*Paint mode on a 120-light permanent run: tap or drag across the
lights, or fill all / every other / gradient / rainbow.*

![Scenes and the scene builder](screenshots/04-scenes-and-builder.png)

*Scenes filtered by occasion, with the scene builder and a live
preview beside them.*

![Show night](screenshots/05-show-control.png)

*Shows → Tonight: show state, big start / stop, guest link and the
show-night dashboard.*

![Sequences timeline editor](screenshots/06-sequences-timeline.png)

*Shows → Sequences: the timeline editor, one track per target on a
beat grid.*

![Settings](screenshots/07-settings-devices.png)

*Settings → Devices: discovery, manual add, and the light layout of
each fixture with Identify.*

<img src="screenshots/08-phone.png" alt="Phone layout" width="300">

*On a phone the tabs move to a bottom bar and a fixture's controls
open as a bottom sheet.*

## Features

- **Tabbed interface** — Lights · Scenes · Music · Shows · Map ·
  Settings, laid out top-to-bottom in workflow order. Each tab pairs a
  list with a side panel (lights + light controls, scenes + scene
  builder, shows / schedule + their editor) so the everyday controls
  fit on one screen. One-time setup (discovery, fixture layouts, rooms
  and zones, Spotify / Plexamp, map photo, display) lives in
  **Settings**. On a phone the tabs move to a bottom bar and the light
  controls open as a bottom sheet. Emergency stop is always in the
  header.
- **Light cards** — per-light power, brightness slider and a live
  strip of the fixture's colours; tap a card for colour presets,
  custom picker, colour temperature (2000–9000 K) and effects
- **Individual lights on multi-light fixtures** — ground lights (8),
  spotlight kits (4), permanent lights (up to 120) and strips show
  every light separately. Run per-light effects (chase, comet,
  marquee, colour wipe, alternate, twinkle, rainbow, gradient,
  breathe) with your own colours, speed, length, gap, tail and
  direction, chain several fixtures into one long string so a chase
  flows from one into the next, or paint lights one by one. Opt-in
  per fixture in Settings → Devices; see
  [Per-light control](#per-light-control).
- **Scene gallery** — 12 one-tap dynamic scenes, grouped by occasion:
  - 🎃 Halloween: Haunted Mansion, Jack-o'-Lantern, Witch's Brew, Blood Moon, Phantom Chase
  - 🎄 Christmas: Classic Christmas, Winter Wonderland, Candy Cane, Northern Lights, Golden Noël
  - ✨ Everyday: Sunset Glow, Ocean Breeze
- **Visual scene builder** — build your own scenes from palettes
  and patterns with a live canvas preview; custom scenes are full
  CRUD, built-ins stay read-only
- **Now-playing bar** — live speed control (0.2–2.0×) while a scene
  runs, plus beat-lock status and, during music sync, the live
  frame rate and send latency
- **Per-light effects** — 🕯️ Candle (soft warm flicker) and 🔥 Fireplace
  (ember reds with bright flares): apply to a single light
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
  beat — neither Spotify nor Music Assistant exposes tempo data.
  Frame rate is adaptive, 15–30 fps, stepping up only while frames
  finish well inside budget, with the live fps and per-light send
  latency shown in the now-playing bar.
- **Presets** — tie a playlist to a scene and pattern, with tags and
  favourites; one tap starts the playlist and the light show together.
  Patterns can chain as ordered `{pattern, bars}` steps.
- **Sequences & shows** — a sequence is a timeline document: tracks
  (one per room, zone, or all lights) with steps naming a start bar,
  duration, pattern, palette, speed and intensity. A show is an
  ordered playlist of sequences (plus songs, when Music Assistant
  is connected) that loops. Both support tags, favourites,
  duplication and export/import — including importing a sequence
  from a URL. 17 patterns in total, listed by `GET /api/patterns`.
- **Transitions** — `crossfade` (1–4 beats) or `cut` between scenes,
  sequences, presets and shows, so nothing jumps mid-song
- **Per-zone choreography** — zone offsets (delay in beats),
  mirroring, and call-and-response between zones
- **Scheduler & show states** — calendar entries start and stop
  shows on fixed times or at sunset (computed locally from
  latitude/longitude, no external service), with recurring rules,
  per-day overrides and blackout dates. The house is always in one
  state — `off` / `attract` / `show`: attract is a gentle slow
  fade, off settles to a calm static scene, never dark. A manual
  stop holds the schedule until the next start.
- **Auto-choreography** — when no sequence exists for a song, the
  engine picks patterns from the track's analysed energy curve
  (verse → pulse, chorus → chase, drop → flashes, strobe only when
  opted in), switching at bar boundaries
- **Live audio tap** — true beat lock for streams: a player on the
  analysis host writes raw PCM to a pipe or TCP socket and the
  bridge locks its beat clock to the measured onsets
- **Plexamp direct following** — start Plexamp and the lights
  follow within seconds, stop and they settle (off by default)
- **Emergency stop** — one tap halts every engine and lands a calm
  static warm-gold frame within a second, and disarms the
  scheduler until re-armed
- **2D layout editor** — draw the house and yard outline and zone
  regions, drag lights onto it; a light's zone follows where it is
  placed, and a light outside every region is unzoned, never lost
- **Live preview** — a read-only, frame-for-frame snapshot of
  exactly what the bridge is sending to the lights (`GET
  /api/preview`); it never drives the lights, and since v1.0.0 it
  shows per-light candle/fireplace colours too
- **Show-night dashboard (Show Control)** — now-playing, up-next,
  lights online, show state and big start/stop on one dark-first
  phone screen
- **Guest view (`/guest`)** — a read-only page for visitors: what
  is playing, the schedule, the show state, and a row of light
  dots. No buttons, inputs or forms; public by link on the home
  network. Share it from the dashboard's "Share guest link" button.
- **Holiday content packs** — curated, tested sequence + preset
  packs ship in the repo under `content/` (and in the Docker
  image): `christmas/`, `halloween/` and `july4th/`, 4 sequences
  and 2 presets each (12 sequences total).
  Every pack sequence targets `"all"` lights, so it loads and plays
  on any setup with no edits.
- **Accessibility** — labels on every control, aria-labels, a
  reduced-motion toggle, a strobe confirmation before a strobe
  preset plays, keyboard navigation
- **PWA** — installable home-screen app, no App Store, no native build
- **Docs site** — the guides in `docs/site/` are served by the
  bridge at `/docs` (see [Docs](#docs) below)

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
- If you have never used Docker before, follow the
  [novice setup guide](docs/novice-setup-guide.md) — it walks
  through installing Docker, cloning the repo, and the first run
  step by step.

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

Rooms, zones, presets, sequences, shows, layout, Spotify tokens
and the audio-analysis cache live in `./data` (mounted volume), so
rebuilds never wipe them. Music Assistant's own data lives in
`./ma-data`.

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
the app shell and picks the new version up on the next load. The
running version is in the UI footer and in `GET /api/status`
(`"version"`, currently `1.1.7`).

## Docs

The docs site lives in `docs/site/` and is served by the bridge at
`/docs` (for example `http://<host>:8055/docs/setup.html`) — no
build step, no server needed; the same files open directly from
disk.

- [Setup](docs/site/setup.html) — prerequisites, Docker Compose,
  first run, adding lights, Music Assistant, Plexamp, the live
  audio tap, scheduler location, configuration reference
- [First show in an evening](docs/site/first-show.html) — from zero
  to a working scheduled show in about two hours
- [Troubleshooting](docs/site/troubleshooting.html) — lights not
  found, beat never locks, scheduler not firing, emergency stop,
  logs
- [Novice setup guide](docs/novice-setup-guide.md) — Docker and
  first run from scratch, for readers new to the command line
- [Music-sync design doc](docs/music-sync-design.md) —
  architecture, the beat clock, the live audio tap, presets
- [Sprint plan](docs/sprint-plan.md) — where the project has been
  and where it is heading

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
| `8055` | Lightwright (web UI + API + docs at `/docs`) |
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
  streams), and drives pulse/chase/strobe/flashes/buildup,
  pre-triggering beats by the measured send latency so the light
  lands on the beat. Frame rate is adaptive (15–30 fps): the cap
  starts at the historical 15 fps floor and steps up only while
  frames consistently finish well inside budget, stepping back down
  fast on any overrun — a single light on a slow link behaves
  exactly as before. The now-playing bar shows the live fps and
  send latency in milliseconds while sync runs. With no beat lock
  it falls back to a slow ambient fade — the lights never freeze or
  go dark.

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
  `POST /api/music/scan {"root": "/music"}`. The bridge finds the
  file from the MA track itself (filesystem tracks carry their
  library-relative path), so playback through MA locks to the real
  beat grid; a first play of an unscanned file analyses in the
  background and locks mid-track. The bridge mounts the library
  read-only at `/music` (compose: `MUSIC_ROOT=/music`) — without
  that mount there is no file to analyse.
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
- **Scheduler + show states**: calendar entries
  (`/api/schedule`) start/stop shows on fixed times or sunset
  (computed locally from latitude/longitude, no external service —
  defaults are Purcellville, VA, `39.13235, -77.70795,
  America/New_York`, stored under `"config"` in
  `data/schedule.json`; edit those three values if your house is
  elsewhere), with recurring rules, per-day overrides, and blackout
  dates; a manual stop holds the schedule until the next start. The
  house is always in one state — `off` / `attract` / `show`
  (`/api/show-state`) — attract is a gentle slow fade, off settles
  to a calm static scene, never dark. **Emergency stop** (`POST
  /api/emergency-stop`) halts every engine and lands the calm frame
  within a second, and disarms the scheduler until re-armed (`POST
  /api/schedule/enable`). See `scheduler.py`, `show_state.py`,
  `emergency.py`. If the container image lacks tzdata, the
  scheduler falls back to the container's local zone, then UTC —
  check `GET /api/schedule/next` and confirm the times look right
  for your timezone.
- **Plex** works two ways: as a provider inside Music Assistant
  (preferred — behaves like any other source), or Plexamp playing
  directly, which the bridge follows via Plex sessions
  (`GET /api/plexamp/status`, `POST /api/plexamp/config`; config in
  `data/plexamp.json` or `PLEX_URL`/`PLEX_TOKEN`, off by default).
  See `plexamp.py`.
- **Layout, preview & scene builder**: a 2D layout
  (`/api/layout`, `data/layout.json`) holds the house/yard outline,
  zone regions, and light positions — dragging a light into a region
  joins that zone; outside every region it is unzoned, never lost.
  A photo of the house can be uploaded from the Layout tab
  (`POST /api/layout/background`, stored as
  `data/layout-background.jpg`) and is drawn behind the canvas, so
  regions are drawn over the real house.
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
`/duplicate`, `/play`, `/stop`, `GET /api/sequences/<id>/export`,
`POST /api/sequences/import`, `POST /api/sequences/stop`, `GET
/api/sequences/status`, and the same shape under `/api/shows`
(`GET/PUT/DELETE /api/shows/<id>`, `/start`, `/stop` per show plus
`POST /api/shows/stop` and `GET /api/shows/status`,
`/api/shows/<id>/status`). `GET /api/patterns` lists every pattern
with its description and whether it flashes or is beat-driven.
`GET /api/status` reports the sequence engine and show runner under
`sequences` and `shows`. Playing a sequence defaults to looping
(`{"loop": true}`); pass `"loop": false` for one pass, and
`"bpm_override"` to force a tempo.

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
presets), `halloween/` (4 sequences, 2 presets), `july4th/` (4
sequences, 2 presets) and `hogwarts/` (5 sequences, 12 presets —
Christmas at Hogwarts, see `docs/christmas-at-hogwarts.md`). Every
pack sequence targets `"all"` lights, so it loads and plays on any
setup with no edits; each pack README describes the pack, what
lights/scenes it suits, how to import it (file import or
import-url), and how zone mapping works. The Halloween and July 4th
packs each contain one strobing sequence (Storm Night / Fireworks
Finale) whose README calls out the strobe opt-in explicitly; the
Christmas and Hogwarts packs have no flashing patterns.

**Transitions.** Starting a scene, music sync, preset, sequence or
show accepts an optional `"transition": {"type": "crossfade"|"cut",
"beats": 1-4}` in the JSON body. `"cut"` (the default) is the old
behaviour — an instant switch. `"crossfade"` blends from whatever
is currently on the lights over that many beats, using the beat
clock's BPM (120 when there is none); if nothing is running it
behaves like a cut. An invalid type or beat count is a 400. Only
one thing ever drives the lights: starting or changing anything
stops the scene, music sync, sequence and show engines first.

**Patterns (17).** Scene patterns: `fade`, `chase`, `flicker`,
`sparkle`, `pulse`. Music-sync patterns: `pulse`, `chase`, `strobe`,
`flashes`, `buildup`. Added in Sprint 2: `meteor`, `comet`,
`twinkle`, `rainbow`, `snowfall`, `fire`, `lightning`, `wipe`,
`breathing`. Flashing patterns (`strobe`, `flashes`, `lightning`)
are the only ones that can flash; see Strobe safety below.

## Strobe safety

Strobing carries a real photosensitivity risk, so the engine enforces
it rather than suggesting it: strobe is **opt-in per preset** (off by
default), the flash rate is capped at **4 Hz by default** and **8 Hz
hard** no matter how fast the track is (the engine flashes on every
Nth beat), and strobe auto-disables the moment beat lock is lost.
The UI labels strobe presets with a warning and shows the effective
flash rate before it starts. Imported sequences that strobe need the
same explicit opt-in (`"allow_strobe": true`).

## API quick reference

Every route below was checked against `bridge.py`. Paths use
`<id>` for a device, room, zone, scene, preset, sequence, show, or
schedule-entry id as noted.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/` | web UI |
| GET | `/guest` | read-only guest page (no auth, no controls — public by link) |
| GET | `/docs`, `/docs/<page>` | docs site (`.html` pages under `docs/site/`) |
| GET | `/api/devices` | list discovered lights |
| POST | `/api/devices/rescan` | re-run multicast discovery |
| POST | `/api/devices/add` | manually add by IP `{"ip","name"}` |
| POST | `/api/devices/<id>/power` | `{"on": true/false}` |
| POST | `/api/devices/<id>/brightness` | `{"value": 1-100}` |
| POST | `/api/devices/<id>/color` | `{"r","g","b"}` |
| POST | `/api/devices/<id>/color-temp` | `{"kelvin": 2000-9000}` |
| POST | `/api/devices/<id>/effect` | `{"effect": "candle"/"fireplace"/null}` |
| GET | `/api/segments` | per-light state: fixture kinds, effects, stored layouts, running per-light runs |
| PUT | `/api/devices/<id>/segments/config` | set a fixture's light layout `{"kind","count","reverse","gradient"}` |
| DELETE | `/api/devices/<id>/segments/config` | back to a single whole-fixture light |
| POST | `/api/segments/play` | `{"device_ids":[...],"effect","params":{...},"chain":bool}` |
| POST | `/api/devices/<id>/segments/paint` | `{"pixels":["#rrggbb", ...]}` one colour per light |
| POST | `/api/devices/<id>/segments/identify` | first light red, last light blue |
| POST | `/api/segments/stop` | `{"device_ids":[...]}`, or `{}` for every per-light run |
| GET | `/api/scenes` | list scenes with palettes |
| POST | `/api/scenes` | create a custom scene (201; 400 on bad pattern/palette/speed) |
| POST | `/api/scenes/start` | `{"scene": id, "devices"?: [...], "speed"?: 0.2-2.0, "transition"?: {"type": "crossfade"/"cut", "beats": 1-4}}` |
| POST | `/api/scenes/stop` | stop the running scene |
| PUT/DELETE | `/api/scenes/<id>` | update / delete a custom scene (404 for built-ins) |
| GET | `/api/status` | bridge + engine status, including `"version"` |
| GET | `/api/preview` | live preview frame `{devices, source, frame_id}` (read-only) |
| POST | `/api/emergency-stop` | halt every engine, land a calm static frame, disarm the scheduler |
| GET/POST | `/api/rooms`, `/api/zones` | list / create room or zone |
| PUT/DELETE | `/api/rooms/<id>`, `/api/zones/<id>` | update / delete room or zone |
| POST | `/api/rooms/<id>/power`, `/brightness`, `/color`, `/color-temp`, `/scene` | group fan-out |
| POST | `/api/zones/<id>/power`, `/brightness`, `/color`, `/color-temp`, `/scene` | group fan-out |
| GET/PUT | `/api/layout` | whole layout document (outline, regions, light positions) |
| POST | `/api/layout/lights/<id>/place` | place a light `{"x", "y"}` → zone it lands in (or `null`) |
| GET | `/api/layout/zones` | zones with their regions attached |
| POST | `/api/layout/background` | upload a house photo (multipart field `photo`, .jpg/.png/.webp, ≤ 5 MB) as the canvas background |
| GET | `/api/layout/background` | the uploaded background photo (404 when none) |
| DELETE | `/api/layout/background` | remove the background photo |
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
| POST | `/api/music/analyze` | `{"path"}` analyse one local file (aubio) |
| POST/GET | `/api/music/scan` | start / check a library analysis scan `{"root"}` |
| GET | `/api/plexamp/status` | Plexamp direct-follow status |
| POST | `/api/plexamp/config` | Plexamp config (`server_url`, `token`, `player_name`, `enabled`; token never echoed back) |
| POST | `/api/music-sync/start` | `{"pattern", "target_type", "target_id", "params", "palette", "transition"?}` start a beat-driven show |
| POST | `/api/music-sync/stop` | stop music sync |
| GET | `/api/music-sync/status` | music sync state + beat lock + flash rate + fps / latency |
| POST | `/api/music-sync/auto` | `{"target_type", "target_id", "palette", "strobe_allowed", "track"?}` (or a single `"target": "all" / "room:<id>" / "zone:<id>"`) start auto-choreography for the current MA track (503 when nothing is playing and no fallback is possible) |
| GET | `/api/music-sync/auto/status` | auto-choreographer state: active, current/next segment, track |
| GET/POST | `/api/presets`, `/api/presets/tags` | list (filter `?tag=&favorite=`), create, all tags |
| PUT/DELETE | `/api/presets/<id>` | update / delete a preset |
| POST | `/api/presets/<id>/favorite`, `/api/presets/<id>/play` | favourite toggle / start playlist + show |
| GET/POST | `/api/sequences`, `/api/sequences/tags` | list (filter `?tag=&favorite=`), create, all tags |
| GET/PUT/DELETE | `/api/sequences/<id>` | get / update / delete a sequence |
| POST | `/api/sequences/<id>/favorite`, `/duplicate`, `/play`, `/stop` | favourite / duplicate / play `{"transition", "loop", "bpm_override"}` / stop that sequence (404 if unknown) |
| GET | `/api/sequences/<id>/export` | export one sequence as JSON |
| POST | `/api/sequences/import` | import a sequence JSON |
| POST | `/api/sequences/import-url` | import a sequence from an HTTPS URL `{"url", "allow_strobe"?}` (201; 400 on fetch / validation / strobe-opt-in errors) |
| POST | `/api/sequences/stop` | stop the running sequence |
| GET | `/api/sequences/status`, `/api/patterns` | sequence engine state / all patterns with flags |
| GET | `/api/palettes` | all named palettes as hex — the 5 built-ins plus the 12 Christmas at Hogwarts palettes (see `docs/christmas-at-hogwarts.md`); the UI populates its palette selects from this |
| GET/POST | `/api/shows` | list (filter `?tag=&favorite=`), create |
| GET/PUT/DELETE | `/api/shows/<id>` | get / update / delete a show |
| POST | `/api/shows/<id>/start`, `/stop` | start `{"transition"}` / stop one show |
| POST | `/api/shows/stop` | stop the running show |
| GET | `/api/shows/status`, `/api/shows/<id>/status` | show runner state (whole / per show) |
| GET/POST | `/api/schedule` | list / create schedule entries (fixed time or sunset, recurring, overrides, blackouts) |
| GET | `/api/schedule/next` | next start/stop + entry name, disarmed flag, manual hold |
| GET/PUT/DELETE | `/api/schedule/<id>` | get / update / delete one entry |
| POST | `/api/schedule/enable`, `/api/schedule/disable` | re-arm (clears disarm + hold) / disarm the scheduler |
| GET/POST | `/api/show-state` | get / set the house state (`off` / `attract` / `show`; 400 on illegal transition) |

## Rooms and zones

Rooms and zones are persistent spaces stored in `data/store.json`
(atomic writes; survives restarts). A light can belong to any
combination of rooms and zones — overlap is allowed and nothing is
excluded. Deleting a room or zone never deletes lights. Group controls
(power, brightness, colour, colour-temp, scene) fan out to every member
light, and stop any running scene first, exactly like a manual change.
Placing a light on the 2D layout (`/api/layout`) joins the zone of
the region it lands in.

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
Add to Home Screen. It launches fullscreen with the Lightwright icon and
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
- **Scheduler not firing** — check `GET /api/schedule/next`: the
  emergency stop disarms the scheduler until re-armed (`POST
  /api/schedule/enable`); a manual stop holds it until the next
  scheduled start; sunset times come from the latitude/longitude/
  timezone in `data/schedule.json`; blackout dates and date ranges
  can also suppress an entry.
- **Containers won't start** — check `docker compose logs`. Host
  networking is required; if the host's Docker cannot do host
  networking, this stack cannot run there.
- **UI looks stale after an upgrade** — hard-refresh the page. The
  service worker caches the app shell; check the footer version
  against `GET /api/status`'s `"version"` field — if they disagree,
  you are looking at a cached page.

Full troubleshooting guide: [docs/site/troubleshooting.html](docs/site/troubleshooting.html)
(or `http://<host>:8055/docs/troubleshooting.html` once running).

## Project structure

```
.
├── bridge.py            # Flask app: HTTP <-> Govee LAN, scene/effect/
│                        # music-sync engines, rooms/zones, presets, Spotify
├── version.py           # VERSION = "1.3.0" (in GET /api/status + Settings → About)
├── patterns.py          # 17 patterns: scene + music-sync + Sprint 2 set
├── sequences.py         # SequencesStore (data/sequences/<id>.json)
├── sequence_engine.py   # SequenceEngine: timeline playback
├── sequence_sharing.py  # import-url fetch + validation + strobe opt-in
├── shows.py             # ShowsStore + ShowRunner (data/shows.json)
├── scheduler.py         # ScheduleStore + Scheduler (sunset math, data/schedule.json)
├── show_state.py        # off / attract / show house state machine
├── emergency.py         # emergency stop: halt all engines, calm frame, disarm
├── segments.py          # per-light control: razer frames, renderer, engine
├── layout.py            # LayoutStore (data/layout.json)
├── preview.py           # Previewer: frame-for-frame colour snapshot
├── custom_scenes.py     # CustomScenesStore (built-ins stay read-only)
├── presets.py           # Preset store (data/presets.json)
├── plexamp.py           # Plexamp direct-follow client (data/plexamp.json)
├── auto_choreo.py       # AutoChoreographer: energy-curve -> pattern plan
├── transitions.py       # crossfade / cut transitions
├── ma_client.py         # Music Assistant websocket client
├── music_sync.py        # MusicSyncEngine: pulse/chase/strobe/flashes/buildup,
│                        # adaptive 15-30 fps, latency readout
├── audio/
│   ├── beatclock.py     # aubio pre-analysis + BPM-fallback beat clock
│   └── live_tap.py      # Live audio tap: PCM pipe/TCP + onsets
├── static/              # Web UI + PWA (manifest, service worker, icons) + guest.html
├── content/             # Holiday packs: christmas/, halloween/, july4th/
│                        # (4 sequences + 2 presets each)
├── docs/
│   ├── site/            # Docs site (served at /docs): index, setup,
│   │                    # first-show, troubleshooting
│   ├── music-sync-design.md   # Design doc: Docker + Music Assistant + presets
│   ├── sprint-plan.md         # Sprint plan (Sprints 2-5 done)
│   └── novice-setup-guide.md  # First-run guide for Docker newcomers
├── tests/               # 480 tests (stdlib unittest)
├── CHANGELOG.md         # What landed in each release
├── Dockerfile           # Bridge image (python:3.12-slim + libsndfile for aubio)
├── docker-compose.yml   # Bridge + Music Assistant stack (host networking)
├── requirements.txt     # flask, websocket-client, numpy, aubio
├── make_favicon.py      # Draws the app icon (SVG + PNG/ICO rasters)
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

- Built-in scenes are defined in the `SCENES` list at the top of
  `bridge.py` — add your own by copying the pattern (palette +
  animation + speed), or build one in the UI's scene builder, which
  saves it as a custom scene.
- The documented Govee LAN API addresses a fixture as one zone.
  Per-light control (below) uses the undocumented DreamView command
  instead, so it is opt-in per fixture.
- Keep the bridge host on the same subnet/VLAN as the lights —
  multicast discovery won't cross VLAN boundaries.

## Per-light control

Multi-light fixtures — ground lights, spotlight kits, Permanent
Outdoor Lights, RGBIC strips — are one device on the network, and
Govee's documented LAN commands can only paint the whole fixture one
colour. The bridge drives the individual lights with Govee's
undocumented `razer` (DreamView) LAN command, the one the Govee
desktop app uses for its sync modes. Research, packet layout and
caveats: [docs/segment-control-spike.md](docs/segment-control-spike.md).

Setting a fixture up (once):

1. **Settings → Devices → Light layout per fixture.** Pick the kind
   (Ground lights, Spotlights, Permanent lights, LED strip, …) and the
   number of lights. Nothing per-light is sent to a fixture until you
   do this.
2. Press **Identify**: the first light turns red and the last blue. If
   red is at the wrong end, tick **Reverse** and save, so effects run
   the way you look at the house.
3. **Blend** asks the fixture to blend colours between neighbouring
   lights — softer, but a chase glows at both ends.

Then on the **Lights** tab the fixture shows every light. Its panel
has three modes: **Colour** (whole fixture, as before), **Effects**
(pick an effect, colours, speed / length / gap / tail, direction; the
panel previews it before you press Play; *Also run on* adds other
fixtures and *Chain* treats them as one long string), and **Paint**
(tap or drag across the lights, or fill all / every other / gradient /
rainbow).

Hand-off is last-writer-wins, like every other engine: a whole-fixture
colour, power change, candle/fireplace, scene, sequence or show takes
the fixture back from a per-light run, and emergency stop ends every
per-light run. The UI's strips are rendered by `static/segments.js`, a
port of the bridge's renderer that a test keeps in step with
`segments.py`.

Limits: the DreamView command is not part of Govee's documented API,
sends no acknowledgement, and does not work on every model or firmware
— if Identify shows nothing on a fixture, that model does not accept
it over LAN; set it back to *Single light*. Brightness stays
whole-fixture.

## Licence

MIT — see [LICENSE](LICENSE).
