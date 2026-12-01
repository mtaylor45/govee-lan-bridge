# Govee Hue — LAN Light Control

A Philips Hue app-style web interface for Govee lights, driven over the
**Govee LAN API** (local UDP — no cloud round-trip, no rate limits).
Dynamic holiday scenes run in a server-side animation engine, so they keep
playing even with the browser tab closed.

## What you get

- **Light cards** — per-light power, brightness slider, colour presets + custom picker
- **Scene gallery** — one-tap dynamic scenes, grouped by occasion:
  - 🎃 Halloween: Haunted Mansion, Jack-o'-Lantern, Witch's Brew, Blood Moon, Phantom Chase
  - 🎄 Christmas: Classic Christmas, Winter Wonderland, Candy Cane, Northern Lights, Golden Noël
  - ✨ Everyday: Sunset Glow, Ocean Breeze
- **Now-playing bar** — live speed control while a scene runs
- **Per-light effects** — 🕯️ Candle (soft warm flicker) and 🔥 Fireplace
  (ember reds with bright flares), Hue-style: apply to a single light from
  its card and it loops on the bridge until you change that light
- **Auto-discovery** — multicast scan finds LAN-enabled Govee lights; manual IP add for other subnets
- **Music sync** — beat-driven light shows (pulse, chase, strobe, flashes, buildup) from Music Assistant (Spotify + local files; Plex as backup). The bridge analyses the audio itself for the beat — Spotify and Music Assistant expose no tempo data
- **Presets** — tie a playlist to a scene and pattern, with tags and favourites; one tap starts the playlist and the light show together
- **Favicon** — a glowing rainbow "G" (`static/favicon.svg` + PNG/ICO
  fallbacks; regenerate the rasters with `python3 make_favicon.py`)

## Quickstart (Docker — recommended)

The stack is two containers on a Linux host on the same subnet/VLAN
as the lights (an Ubuntu Server VM, or a Raspberry Pi). Docker
Desktop on Windows/macOS can't do host networking, so this stack
can't run there — see the Windows executable below for that path.

```bash
docker compose up --build -d
```

That starts Music Assistant (`:8095`) and the bridge (`:8055`),
both host-networked (required — Govee discovery is UDP multicast
and Music Assistant discovers players over mDNS/uPnP).

1. **Enable LAN Control on each light** in the Govee Home app:
   device → settings gear → LAN Control → on.
   (Your Permanent Lights Pro, Outdoor Spotlight and Ground Lights all support it.)
2. **Set up Music Assistant** (once, at `http://<host>:8095`):
   add providers — Spotify (OAuth in MA), Filesystem (point it at
   your library, mounted read-only at `/music` in compose),
   Plex if you use it — then create a long-lived token in
   Settings → Security and put it in `docker-compose.yml` as
   `MA_TOKEN` (or in `data/ma.json` as `{"url": …, "token": …}`).
   Music Assistant handles Spotify auth itself, so no Spotify
   developer app is needed for music sync.
3. **Open the UI**: `http://<host>:8055/` on any browser, phone or
   desktop, on the same network.

Running without Docker is still supported:

```bash
pip install -r requirements.txt
python3 bridge.py
```

## How it works

- Browsers can't speak UDP, so `bridge.py` (Flask) translates HTTP REST
  calls into Govee LAN commands (UDP port 4003: `turn`, `brightness`,
  `colorwc`, `devStatus`).
- Discovery uses the LAN multicast scan (`239.255.255.250:4001`).
- The scene engine interpolates palettes in a background thread
  (~8 fps) with per-light phase offsets, so multi-light setups look
  organic rather than lockstep. Animation patterns: `fade`, `chase`,
  `flicker`, `sparkle`, `pulse`.
- Starting a scene turns the selected lights on first; setting a manual
  colour or power state stops the running scene.
- Effects run one loop per light (~10 fps random-walk flicker). Starting an
  effect stops any running scene, starting a scene stops all effects, and
  setting that light's power or colour stops its effect — the same
  hand-off rules as scenes.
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
  True live beat detection for streams needs a player on the analysis
  host to tap (design §5, Option B) — not built yet.
- **Plex** works two ways: as a provider inside Music Assistant
  (preferred — behaves like any other source), or Plexamp playing
  directly, which the bridge follows via Plex sessions.

## Presets

A preset ties a playlist to a light show: playlist + player + scene
+ pattern + parameters, with tags and a favourite star. One tap on a
preset card starts the playlist on its Music Assistant player and
starts the pattern on its lights. Presets live in `data/presets.json`
and are managed from the Presets section of the UI (create, edit,
duplicate, delete, favourite) or the `/api/presets` endpoints.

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
| POST | `/api/scenes/start` | `{"scene": id, "devices"?: [...], "speed"?: 0.2-2.0}` |
| POST | `/api/scenes/stop` | stop the running scene |
| GET | `/api/status` | bridge + engine status |
| GET/POST | `/api/rooms`, `/api/rooms/<id>` | list/create/update/delete rooms |
| GET/POST | `/api/zones`, `/api/zones/<id>` | list/create/update/delete zones |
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
| POST | `/api/music-sync/start` | `{"pattern", "target_type", "target_id", "params", "palette"}` start a beat-driven show |
| POST | `/api/music-sync/stop` | stop music sync |
| GET | `/api/music-sync/status` | music sync state + beat lock + flash rate |
| POST | `/api/music/analyze` | `{"path"}` analyse one local file (aubio) |
| POST/GET | `/api/music/scan` | start / check a library analysis scan `{"root"}` |
| GET/POST | `/api/presets`, `/api/presets/tags` | list (filter `?tag=&favorite=`), create, all tags |
| PUT/DELETE | `/api/presets/<id>` | update / delete a preset |
| POST | `/api/presets/<id>/favorite`, `/api/presets/<id>/play` | favourite toggle / start playlist + show |

## Rooms and zones

Rooms and zones are persistent spaces stored in `data/store.json`
(atomic writes; survives restarts). A light can belong to any
combination of rooms and zones — overlap is allowed and nothing is
excluded. Deleting a room or zone never deletes lights. Group controls
(power, brightness, colour, colour-temp, scene) fan out to every member
light, and stop any running scene first, exactly like a manual change.

## Spotify sync (no microphone)

Sync follows your Spotify playback using the Web API only:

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
no BPM and no beat grid. Sync v1 is therefore track-aware, not
beat-matched: palettes change with the track (album-art colours when
the page can read them, preset rotation otherwise), colours move on an
intensity-driven pulse, and motion pauses when playback pauses. No
microphone is used, by design. True beat scripts would need Spotify
extended-quota access for the analysis endpoint.

## Docker

See the quickstart above — `docker compose up --build -d` starts the
bridge and Music Assistant together. Host networking is required:
Govee discovery uses UDP multicast and control uses UDP, which a
bridged container network cannot receive, and Music Assistant needs
the same Layer 2 network to find players. Rooms, zones, presets and
Spotify tokens live in `./data` (mounted volume), so rebuilds never
wipe them. Music Assistant's own data lives in `./ma-data`; the
local library is mounted read-only at `/music` — adjust the path in
`docker-compose.yml` to where yours lives. Credentials
(`MA_TOKEN`, `PLEX_TOKEN`, Spotify) go in the `environment:` block
of `docker-compose.yml` (commented placeholders included) — never
commit real values.

## Windows executable (.exe)

Yes — the bridge packages as a single portable Windows executable with
[PyInstaller](https://pyinstaller.org/). No installer needed:
double-click to run.

**Build it (once, on the Windows desktop):**

    build_exe.bat

That installs PyInstaller, builds `govee-bridge.spec`, and leaves
`dist\GoveeBridge.exe`. Copy that one file anywhere (e.g. Desktop) and
double-click it: a console window opens showing devices found, the
browser opens to the UI automatically, and the server runs on :8055
until you close the console window. A `data\` folder (rooms, zones,
Spotify token) is created next to the .exe on first run — keep it
beside the .exe when you move or update it.

**First-run notes:**

- Windows Firewall will ask whether to allow it on networks — allow on
  private networks so the phone can reach it.
- SmartScreen will warn that the publisher is unknown (the .exe is
  unsigned) — More info → Run anyway.
- For start-at-logon, point the existing scheduled-task setup at
  `GoveeBridge.exe` instead of the Python script.
- The .exe itself cannot be built here: PyInstaller does not
  cross-compile, so a Windows .exe must be built on Windows. The
  frozen-path handling in `bridge.py` (static files from the bundle,
  `data\` next to the .exe) was verified by simulating a frozen run.

## Full Windows installer

For a real installed program (Start Menu shortcut, Add/Remove
Programs entry, uninstaller), build the Inno Setup installer:

1. Install free [Inno Setup 6](https://jrsoftware.org/isdl.php)
   (defaults are fine).
2. Run `build_installer.bat` — it builds the .exe first if needed,
   then compiles `govee-bridge-installer.iss`.
3. Run `installer\GoveeBridgeSetup.exe`.

The installer is per-user by design (no admin rights needed) and
defaults to `%LOCALAPPDATA%\Programs\GoveeBridge`, so the `data\`
folder next to the .exe stays writable. Options during setup: desktop
shortcut (on by default), launch at Windows startup (off by default),
and launch right after install. A running bridge is closed
automatically before an upgrade so the .exe can be replaced.
Uninstall deliberately leaves `data\` behind, so reinstalling keeps
your rooms, zones and Spotify link — delete that folder by hand for a
clean slate. Bump `AppVersion` in the `.iss` for each release.

## Home-screen app (PWA)

The bridge ships as an installable home-screen app — no App Store, no
native build. On your iPhone, open the bridge URL in Safari → Share →
Add to Home Screen. It launches fullscreen with the Govee Hue icon and
name, and the desktop keeps running scenes regardless of the phone.

How it is wired: `static/manifest.webmanifest` (name, icons, standalone
display) plus `static/sw.js` (service worker: app shell cached, `/api/*`
always network-only so device state is never served stale), linked from
`static/index.html`.

One honest caveat: the service worker only registers over HTTPS (a secure
context). Over plain `http://<tailscale-ip>:8055` the home-screen icon
and fullscreen launch work fine, but offline caching does not — for that,
put Tailscale HTTPS (`tailscale serve`) in front of the bridge.

## Notes

- Scenes are defined in the `SCENES` list at the top of `bridge.py` —
  add your own by copying the pattern (palette + animation + speed).
- The Permanent Lights Pro is RGBIC (segmented); the LAN API addresses
  the whole fixture as one zone, so chase effects run across fixtures
  rather than within one strip.
- Keep the bridge on the same subnet/VLAN as the lights — multicast
  discovery won't cross VLAN boundaries (your IoT VLAN 10 note applies).
