# Govee LAN Bridge — Development Plan from Philips Hue App Research

Date: 2026-10-25. Method: REA-style behavioural analysis (see §0).
Status: plan only — no bridge code changed. This file is docs-only and is
excluded from release zips.

## Decisions recorded 2026-10-25 (supersede §8)

- **Rooms/Zones shipped first** (this iteration): full add/edit/delete,
  and any light may join any combination of rooms or zones. Zones hold
  lights directly — not only rooms — per the user's instruction.
- **Spotify: pursued; microphone fallback: rejected.** Sync v1 is
  track-aware ambient sync (see revised §5.4 note): Spotify closed
  audio-analysis to new apps on 27 Nov 2024, so no BPM/beat grid is
  available to a new developer app. No mic path is built, by choice.
- **No exclusions enforced** for any device or room — the user decides
  membership at runtime.
- **Scheduler host: the Windows desktop, on 24/7.** Plus a Docker
  image + compose file for easy deployment to a Raspberry Pi (host
  networking required for UDP multicast discovery).

## 0. Method note — what "REA" meant here, honestly

[REA](https://github.com/morluto/rea) (morluto/rea, MIT) is an MCP server +
CLI (`rea-agents`) that inspects a target and returns findings with evidence:
native binaries via Hopper/Ghidra/IDA, JS/Electron apps, .NET, Android APKs
via JADX, websites via a browser, and Apple package anatomy for an already
extracted app. Its own disclaimer limits it to lawful research,
interoperability, and software you own or are authorised to examine.

What was actually done for this plan:

- **Not** a binary teardown. The Hue iOS app ships FairPlay-encrypted from
  the App Store; there is no decrypted IPA on hand, and no Hopper/Ghidra
  install in this environment. Pulling an IPA from a mirror site, or
  stripping DRM to decompile it, was deliberately not attempted.
- **Instead, REA's evidence discipline applied to observable behaviour:**
  the App Store listing, Philips' own support/marketing pages, Hue
  developer documentation, and independent guides. Every feature claim in §1
  traces to a public source (§7). Where sources disagree or a detail is
  version-dependent, it is flagged, not smoothed over.
- **No Hue code, assets, images, or scene data were copied.** This plan
  adopts Hue's *information architecture and interaction patterns* (rooms,
  zones, scene editing, sync controls) and re-implements them from scratch
  against the Govee LAN API. The bridge keeps its own dark visual identity;
  it does not imitate Hue's look.

If a true binary-level teardown is ever wanted, the prerequisites are:
a decrypted Hue IPA the user is authorised to examine, plus Hopper or
Ghidra, plus running REA's MCP (`npx rea-agents setup`). That is a
separate decision, not assumed here.

## 1. Philips Hue app — feature inventory (observed, public sources)

App Store listing: Philips Hue, seller Signify Netherlands B.V., v6.3.1,
4.7/5 from ~117K ratings, requires iOS 17+. Some features need a Hue Bridge.

### 1.1 Navigation and layout

Bottom-tab navigation, centred on five areas (exact labels/order vary by
version; v5.61 replaced the old "Routines" section with an "Automations"
tab):

- **Home** — the control surface. A list of rooms and zones, each card
  showing on/off state and brightness, tappable into a room detail view.
- **Automations** — all scheduled/triggered behaviour in one dashboard.
- **Sync** — the entertainment surface (TV, music, games).
- **Explore** — discovery: scene gallery highlights, products, tips.
- **Settings** — homes, rooms/zones management, entertainment areas,
  accessories, integrations, account.

Design language to steal (the pattern, not the pixels): one primary
surface per task, cards for spaces, a persistent now-playing/sync strip
while something is running, and creation flows that start from the object
being changed (room → new scene; entertainment area → start sync).

### 1.2 Spaces — Homes, Rooms, Zones, Entertainment areas

- **Home**: the household container (multiple homes supported).
- **Room**: mirrors a physical room (Living Room, Bedroom, Kitchen). A room
  has a master on/off switch, a brightness slider, a scene picker, a colour
  control, then the list of individual lights below.
- **Zone**: a group spanning multiple rooms — "Downstairs", "Ground floor",
  "Entire house". One tap controls every light in the zone. (Some guides
  also describe zones as light groups inside a room; the App Store's own
  definition is the cross-room one, and that is the one to implement.)
- **Entertainment area**: a *spatial* group, separate from rooms/zones.
  Setup shows a virtual room with a TV/speaker icon; the user drags each
  light onto the map to match its physical position. The app uses this map
  to direct effects spatially (left/right, front/back). Areas have a
  priority: "Listening to music" vs screen viewing.
- Room detail view (verified pattern): master switch + brightness slider
  at top; scene button (paint-palette icon) and colour control (multicolour
  icon) between the group controls and the light list; individual lights
  below; accessories (switches, sensors, motion zones) listed under scenes
  and lights in recent versions.

### 1.3 Scenes

- **Scene gallery**: designer-made scenes for occasions, presented as
  image cards. Applying one sets every light in the room/zone.
- **Custom scenes**: "New scene" → pick a room → name it (top colour bar)
  → colour disc in the centre: drag each light onto the disc to place its
  colour, top bar adjusts brightness. Save with the check mark; the scene
  joins the room's scene list. No published limit on scene count.
- **Photo scenes**: tap the camera button, pick a photo (or a bundled
  starter photo); the app derives a palette from the photo's colours, then
  lights are placed on the disc as above.
- **Edit/delete**: open a scene → edit button → change or delete with
  confirmation.
- **Natural light scene**: a circadian scene that follows the sun — cool
  blue tones in the morning, warmer relaxing hues toward sunset — changing
  automatically through the day. This is a *time-driven colour-temperature
  curve*, not a fixed palette.
- **SpatialAware** (announced CES 2026, watch item only): phone camera
  scans the room, builds a spatial map of light positions by
  triangulation, then generates nature-inspired scenes (e.g. a sunset that
  is warm on the sun side, darker opposite). Not a build target — it needs
  camera/AR work and per-light spatial data the Govee LAN API cannot
  supply today.

### 1.4 Automations (formerly Routines)

One dashboard with these building blocks:

- **Wake up**: fade brightness up over a duration (10/20/30 minutes in
  older versions, up to 60 in newer ones) to a set time, with a colour
  transition (warm amber → soft white → cool daylight) and repeat days.
- **Go to sleep**: fade out over 15/30/45/60 minutes, then off; warm
  red/amber wind-down hues; can start at a time or from a button.
- **Timers**: after a set duration, flash, turn on/off, or apply a scene.
- **Location**: coming-home / leaving-home triggers (geofence).
- **Sensor triggers**: motion sensors, cameras, contact sensors, buttons —
  set a scene on motion, and (v6.3.1) trigger a scene when motion *stops*.
- **Sun-relative scheduling**: fixed clock time, or relative to local
  sunrise/sunset (bridge computes solar events from home coordinates).
- **Local execution**: on Bridge Pro, routines run on the bridge itself,
  so they survive phone-offline and internet outages. This is the model to
  copy: the bridge (desktop) is the scheduler, not the phone.

### 1.5 Sync — TV, music, games (and Spotify in depth)

The Sync tab is the entertainment surface. Three sync sources: HDMI sync
box / TV app, desktop sync app, and Spotify.

**Spotify integration (the one that matters for this plan):**

- Requirements: Hue Bridge + colour-capable lights + any audio device.
  Bluetooth-only Hue setups cannot use it.
- Setup: Sync tab → link Philips Hue and Spotify accounts (OAuth) →
  create/select an Entertainment area (spatial drag-to-position map,
  "Listening to music" priority) → tap **Start sync** → play anything on
  any device logged into the same Spotify account (phone, tablet, PC).
- How it works: no microphone. Hue's cloud generates a *light script*
  per track, tuned to beat, genre, mood and metre, and streams it to the
  bridge. Because it is not listening to room audio, background noise
  cannot interfere and the phone stays free for other uses.
- Controls while syncing: start/stop, **intensity** (Subtle / Moderate /
  High / Intense, or Automatic), **style** (Classic / Pulse in older UI),
  **colour palette** (Automatic pulls prominent colours from the album
  art; presets such as "Miami" pinks/teals and "Nebula" purples/blues
  override it), **brightness** (default 100%).
- TV sync (for contrast): HDMI sync box or TV app, a paid tier on some
  TVs — out of scope for the bridge (no Govee HDMI equivalent).

### 1.6 Fast control surfaces

- **iOS interactive widgets** (Hue v5.14+, iOS 17): home-screen and
  lock-screen widgets that switch rooms/zones on/off and apply scenes
  without opening the app; configured by long-press → Edit → pick
  room/zone and scenes.
- **Siri Shortcuts**: shortcuts for on/off, brightness, colour
  temperature, scenes — placeable as home-screen widgets.
- **Voice**: Apple Home, Alexa, Google Assistant.

### 1.7 Out of scope for the bridge

- **Security Center**: Secure cameras, contact sensors, motion alerts,
  alarms, calling authorities. The bridge has no cameras/sensors and no
  Govee security hardware in this household — do not build it.
- **TV/HDMI sync**: no equivalent hardware path on Govee LAN.
- **SpatialAware camera scanning**: watch item only (§1.3).

## 2. Current Govee bridge — verified inventory (from code, 2026-10-25)

- **Flat device list only** (`#lights`): per-light cards with power,
  brightness slider, colour presets + custom picker. No grouping of any
  kind — no rooms, zones, or sync groups.
- **Scene gallery** (`#scenes`): 12 scenes hardcoded in the `SCENES`
  list in `bridge.py` — Halloween 5 (Haunted Mansion, Jack-o'-Lantern,
  Witch's Brew, Blood Moon, Phantom Chase), Christmas 5 (Classic
  Christmas, Winter Wonderland, Candy Cane, Northern Lights, Golden Noël),
  Everyday 2 (Sunset Glow, Ocean Breeze). No creation, editing, deletion,
  or photo palettes. Animation patterns: fade, chase, flicker, sparkle,
  pulse; engine interpolates palettes server-side at ~8 fps.
- **Now-playing bar** (`#nowplaying`): name, live speed control
  (0.2–2.0×), stop. Server-side engine keeps scenes running with the
  browser closed.
- **Per-light effects**: Candle (soft warm flicker) and Fireplace (ember
  reds + flares), ~10 fps random-walk, one loop per light. Scenes and
  effects hand off exclusively (starting one stops the other).
- **Discovery**: LAN multicast scan (`239.255.255.250:4001`) + manual IP
  add for other subnets. UDP control to port 4003: turn, brightness,
  colour, colour-temp, status.
- **PWA** (added 2026-10-25): manifest + service worker + home-screen
  meta tags; launches fullscreen from the iPhone home screen. This is
  already ahead of Hue's widget story in one respect (an installable app
  with zero store involvement) and behind in another (a PWA cannot offer
  interactive iOS widgets or Siri Shortcuts — see §5.5).
- **Missing entirely**: rooms/zones, custom scenes, circadian scenes,
  automations/schedules, music sync, settings page, persistence (scenes
  live in code, not storage), multi-user/home concepts (not needed).

## 3. Gap map

| Hue capability | Bridge today | Gap |
|---|---|---|
| Rooms (physical groups) | none — flat list | Phase 1 |
| Zones (cross-room groups) | none | Phase 1 |
| Room detail (group switch/slider/scene/colour + light list) | light cards only | Phase 1 |
| Designer scene gallery | 12 hardcoded scenes, 3 categories | keep, restructure |
| Custom scene editor (disc, per-light colour) | none | Phase 2 |
| Photo-palette scenes | none | Phase 2 |
| Natural light / circadian scene | none | Phase 2 |
| Wake up / go to sleep fades | none | Phase 3 |
| Timers, sun-relative schedules | none | Phase 3 |
| Sensor/button triggers | none (no sensors on LAN API) | not buildable — note |
| Sync tab + entertainment areas | none | Phase 4 |
| Spotify sync (cloud light scripts) | none | Phase 4 (hardest) |
| Widgets / Shortcuts / voice | PWA icon only | §5.5 — limited by PWA |
| Security Center / TV sync | none | out of scope |

## 4. Design principles for the bridge (adopted, not copied)

1. **Server-side everything.** The desktop bridge owns scenes, effects,
   schedules and sync, exactly as Hue's bridge owns routines. The phone
   is a remote, never the engine — this is what makes the PWA viable.
2. **Spaces before lights.** Every control surface starts from a space
   (room, zone, sync group), with per-light control one tap deeper.
   This is the single biggest UX upgrade over the current flat list.
3. **Creation starts from the object.** New scene from a room; sync
   from a sync group; automation from a room/zone. No orphan creation
   screens.
4. **Never serve device state stale.** The existing rule (API always
   network-only in the service worker) extends to every new feature:
   schedules and sync read live state.
5. **Keep the bridge's own visual identity.** Dark theme, current
   layout language. Adopt Hue's information architecture, not its look.
6. **No Hue assets, names, or scene data.** Gallery scenes stay the
   bridge's own; new user scenes are user data.

## 5. Phased plan

### Phase 0 — Foundations (prerequisite for everything)

- **Persistence layer**: move `SCENES` out of code into a JSON store
  (e.g. `data/store.json`, atomic writes) holding rooms, zones, sync
  groups, custom scenes, automations. Ship the 12 built-in scenes as
  read-only seed data so existing behaviour is unchanged.
- **Data model**:
  - `Room { id, name, icon, device_ids[] }`
  - `Zone { id, name, device_ids[] }` (zones hold lights directly, per
    the user's 2026-10-25 instruction: any light in any combination of
    rooms or zones; Hue's cross-room zone is the common case, not a
    constraint)
  - `SyncGroup { id, name, positions: { device_id: {x, y} } }`
    (x/y in 0–1 virtual-room coordinates, from the layout editor)
  - `CustomScene { id, name, room_id, assignments: { device_id:
    {r,g,b} }, brightness, source: "manual"|"photo" }`
  - `Automation { id, kind, target_id, schedule, action, enabled }`
- **API versioning**: keep every current endpoint working; add new ones
  under the same `/api/` prefix (see §6). No breaking changes to the
  existing UI contract.

### Phase 1 — Spaces: Rooms and Zones (highest value, lowest risk)

- **Backend**: CRUD for rooms/zones; group commands that fan out to
  member lights (power, brightness, colour, colour-temp, scene apply);
  group state = aggregate of members (on if any on; brightness = mean
  of on-lights — document the rule, Hue does not publish theirs).
- **UI — Home view**: replaces the flat list as the default. Room cards
  (name, on/off toggle, brightness slider, scene chips for that room's
  scenes) and zone cards above or below rooms. "All lights" remains as
  a fallback card so ungrouped lights are never orphaned.
- **UI — Room detail**: tap a room card → master switch + brightness
  slider, scene row (palette icon → scene picker), colour control
  (multicolour icon → colour disc for the whole room), then the room's
  light cards, then its effects. This mirrors Hue's room detail order.
- **Management**: Settings → Rooms/Zones → create, rename, reorder,
  assign lights (multi-select from discovered devices), delete (lights
  return to ungrouped, never deleted).
- **Acceptance**: a room of 3 lights toggles/brightens/colours as one;
  a zone spanning two rooms does the same; ungrouped lights still work.

### Phase 2 — Scenes 2.0: editor, photo palettes, circadian

- **Scene editor**: New scene from a room → name → colour disc:
  drag each light's marker onto the disc (reuse the existing colour
  picker component, extended to per-light markers) → brightness bar →
  save. Edit and delete from the scene's card (delete asks confirmation,
  like Hue). Custom scenes live per room; the gallery keeps built-ins
  separate ("Gallery" vs "My scenes").
- **Photo palettes**: upload/take a photo → client-side canvas colour
  extraction (quantise to 5–8 dominant colours, no server round-trip,
  no photo leaves the phone) → palette becomes disc presets; lights
  placed on the disc as in the manual editor. This is the honest
  re-implementation of Hue's photo scenes — palette extraction, not
  Hue's algorithm.
- **Natural light scene**: a built-in dynamic scene driven by local
  sun times (compute sunrise/sunset from the home coordinates —
  Purcellville — with a small solar algorithm, no API key): cool
  blue-white in the morning, neutral midday, warm amber toward sunset,
  dim warm after sunset. Implemented as a slow timeline in the scene
  engine, re-evaluated on the hour, not a fixed palette. This is the
  bridge's equivalent of Hue's Natural light scene.
- **Gallery restructure**: categories stay (Halloween, Christmas,
  Everyday) but scenes become room-scoped on apply (today they apply to
  selected/all lights); add a "recent" row.

### Phase 3 — Automations: fades, timers, sun-relative schedules

- **Scheduler in the bridge** (desktop process, survives phone-off):
  a lightweight job loop (thread + persisted schedule table), checked
  every 30 s. No new dependencies.
- **Wake up**: pick room/zone, target time, repeat days, fade duration
  (10/20/30/60 min), colour path (amber → white → daylight), end
  brightness. Implemented as a timed brightness/colour-temperature ramp
  in the engine.
- **Go to sleep**: fade-out duration (15/30/45/60 min), warm wind-down
  hues, then off. Startable from a schedule or a button in the UI.
- **Timers**: after N minutes, apply a scene / turn off / flash.
- **Sun-relative**: "at sunset ± offset" using the Phase 2 solar
  calculation; fixed clock times otherwise.
- **Explicitly not built**: sensor/button triggers (the Govee LAN API
  exposes no sensors or switches), location geofencing (the bridge has
  no phone-location feed; HomeKit/Shortcuts could trigger URLs later —
  see §5.5). Say so in the UI rather than shipping dead options.

### Phase 4 — Music sync: Sync tab, sync groups, Spotify (hardest phase)

> **Revised 2026-10-25 after verification and the user's decisions:**
> Spotify's audio-analysis endpoint is closed to new apps (27 Nov 2024),
> so the beat-timeline design below is NOT buildable for a new developer
> app. What shipped instead (this iteration): track-aware ambient sync
> from currently-playing only — palette follows the track (album-art
> colours when the page can read them, preset rotation otherwise),
> intensity-driven pulse, pause-aware. **No microphone fallback** (user
> rejected it). The beat-timeline design is retained here as the
> extended-quota future path only.

- **Sync tab**: new top-level view with three cards — Spotify (build),
  Microphone (fallback), and a disabled TV-sync card explaining there
  is no Govee HDMI path. Never ship a dead button without its reason.
- **Sync groups + layout editor**: create a sync group, drag lights
  onto a virtual-room map (same 0–1 coordinate model as §5.0) so beat
  energy can move spatially (left/right, front/back). Groups are
  independent of rooms/zones.
- **Sync engine**: a new engine mode beside scenes/effects. It consumes
  a beat timeline and maps it to colour/brightness: beat → brightness
  pulse + palette step; section changes → palette rotation; energy →
  intensity scaling. It reuses the existing UDP fan-out and the
  scene/effect exclusivity rule (starting sync stops scenes/effects
  and vice versa).
- **Spotify path (primary)**: Spotify Developer app + OAuth in the
  bridge settings (user links their own Spotify account; tokens stored
  server-side, never in the page). Poll currently-playing every 1–2 s,
  align to `progress_ms`, and drive the engine from the track's
  beat/bar/section timeline. **Build-time verification required**:
  Spotify has restricted its audio-analysis endpoints in recent years —
  confirm the track-timeline API is still available to a new developer
  app before promising this path; if it is not, the microphone path
  becomes primary and the Spotify card must say so.
- **Microphone path (fallback)**: browser mic captures room audio,
  onset/beat detection runs client-side (WebAudio), beat events are
  posted to the bridge engine. Honest limits, stated in the UI: it
  hears background noise and conversation (the exact weakness Hue's
  cloud approach avoids), and iOS Safari cannot capture system audio,
  only room audio.
- **Sync controls** (mirroring Hue's): start/stop, intensity
  (Subtle/Moderate/High/Intense), palette (Automatic from album art
  colours, or presets), brightness. Album-art palette extraction is
  client-side canvas work, same technique as Phase 2 photo palettes.
- **Hard limits to state plainly**:
  - RGBIC fixtures (e.g. Permanent Lights Pro) are addressed by the
    LAN API as one zone — spatial effects move *between fixtures*,
    never within one strip. Hue's per-light spatial mapping is the
    ceiling; per-segment is not achievable over Govee LAN.
  - LAN command rate: the engine already runs ~8–10 fps; sync pulses
    must stay inside that budget or commands queue and lag. Intensity
    "Intense" on many lights is the stress case — test with the full
    6-device household set before calling it done.
  - Sync needs the bridge on the same subnet/VLAN as the lights
    (multicast/UDP limits already documented in the README).

### Phase 5 — Polish and fast control (PWA limits acknowledged)

- **Settings page**: rooms/zones/sync-group management, bridge status
  (devices, engine, scheduler), backup/export of the JSON store,
  diagnostics (last UDP error per light).
- **PWA fast control**: the home-screen app already covers launch;
  add URL deep-links (`/?room=<id>&scene=<id>`) so a home-screen
  bookmark can open straight into a room/scene.
- **What a PWA cannot do (say so, don't fake it)**: interactive iOS
  widgets and Siri Shortcuts need a native app or system integration
  a web app cannot register. The honest equivalents are: multiple
  home-screen bookmarks (one per room/scene via deep-links), and
  Shortcuts' "Open URLs" action pointed at those deep-links. If true
  widgets ever become a requirement, that reopens the native-app
  question from 2026-10-23 — it is not a Phase 5 item.
- **Multi-home**: not needed for one household; do not build it.

## 6. API sketch (new endpoints; existing ones unchanged)

| Method | Endpoint | Purpose |
|---|---|---|
| GET/POST | `/api/rooms`, `/api/rooms/<id>` | list/create/update/delete room |
| GET/POST | `/api/zones`, `/api/zones/<id>` | list/create/update/delete zone |
| POST | `/api/rooms/<id>/power`, `/brightness`, `/color`, `/color-temp` | group fan-out |
| POST | `/api/rooms/<id>/scene` | apply scene (built-in or custom) to room |
| GET/POST | `/api/scenes/custom`, `/api/scenes/custom/<id>` | custom scene CRUD |
| GET | `/api/scenes/gallery` | built-in gallery (today's `/api/scenes` stays) |
| GET/POST | `/api/sync/groups`, `/api/sync/groups/<id>` | sync-group CRUD + layout |
| POST | `/api/sync/start`, `/api/sync/stop` | start/stop sync (body: group, source, intensity, palette, brightness) |
| GET | `/api/sync/status` | sync state for the Sync tab |
| GET/POST | `/api/automations`, `/api/automations/<id>` | automation CRUD + enable toggle |
| GET | `/api/sun` | today's sunrise/sunset (feeds Natural light + sun-relative schedules) |
| GET | `/api/spotify/status`, `/api/spotify/login`, `/api/spotify/callback` | Spotify OAuth lifecycle (Phase 4 only) |

## 7. Sources (public, retrieved 2026-10-25)

- REA: https://github.com/morluto/rea (README: method, target table,
  disclaimer; Apple-application analysis covers extracted packages, not
  App Store decryption).
- Philips Hue App Store listing: https://apps.apple.com/us/app/philips-hue/id1055281310
  (rooms/zones, scene gallery, photo scenes, Natural light, automations,
  sync incl. Spotify, voice, Shortcuts; v6.3.1).
- Philips Hue + Spotify: https://www.philips-hue.com/en-gb/explore-hue/works-with/spotify
  (Sync tab, entertainment area, Start sync, intensity/brightness/
  palette personalisation, no microphone).
- Signify press release, Hue + Spotify deep integration:
  https://www.signify.com/en-gb/our-company/news/press-releases/2021/20210901-philips-hue-spotify-first-deep-integration-of-lighting-and-music
  (cloud light scripts, beat/genre/mood/metre; start/stop, brightness,
  intensity, palette).
- Spotify setup guide (entertainment-area creation, spatial positioning,
  intensity levels, album-art palettes):
  https://www.audfree.com/spotify-music/philips-hue-with-spotify.html
- Sync controls (What/Where/Style/Classic-Pulse/Intensity/Color/
  Brightness): https://www.makeuseof.com/how-to-sync-philips-hue-with-spotify/
- Room detail layout (master switch, brightness, scene + colour icons,
  light list) and widgets: https://en.androidayuda.com/Philips-Hue-installation-and-configuration-with-Android/
  and https://hueblog.com/2024/04/02/philips-hue-now-with-widgets-for-iphone-and-ipad/
- Custom scene creation (colour disc, photo palettes, edit/delete):
  https://www.aivanet.com/2018/06/how-to-create-a-light-scene-with-philips-hue-bulbs/
- Automations tab replacing Routines (v5.61):
  https://coreiten.com/en/article/philips-hue-app-update-561-new-automations-tab-enhanced-features
- Wake up / go to sleep routines (fade durations, colour paths):
  https://www.philips-hue.com/en-gb/explore-hue/blog/wake-up
- Local bridge routines, sensor/button triggers, sun-relative scheduling:
  https://www.dailytechmagazine.com/hue-bridge-pro-local-automations.html
- SpatialAware announcement (watch item):
  https://www.androidauthority.com/philips-hue-spatial-awareness-3630410/
- Room overview accessories (v5.53):
  https://hueblog.com/2025/10/15/philips-hue-5-53-app-update-provides-a-better-overview/
- Govee bridge code (verified locally): `bridge.py` (`SCENES`,
  `SceneEngine`, `EffectEngine`, discovery, UDP commands),
  `static/index.html` (flat `#lights`, `#scenes`, `#nowplaying`),
  `README.md` (LAN API limits incl. RGBIC whole-fixture addressing).

## 8. Open questions for Master Michael (decide before Phase 1)

All four answered 2026-10-25 — see the Decisions block at the top.
In short: rooms/zones are his call at runtime; Spotify pursued, no mic;
no exclusions enforced; desktop is always on, plus Docker for the Pi.
The standing rule about never driving lights without his order still
applies to the bridge's own actions — but membership of rooms/zones is
entirely his choice, with no enforced exclusions.
