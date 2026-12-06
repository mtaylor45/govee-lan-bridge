# Segment control spike — per-segment addressing over the Govee LAN API

> **Update (v1.2.0):** per-light control has since been built on the
> `razer` path (§3) as an **opt-in, per-fixture** feature —
> `segments.py`, configured in Settings → Devices with an Identify
> probe, as §8 recommends (owner-confirmed light count, no assumed
> capability for unknown models, last-writer-wins hand-off, a
> fire-and-forget send path). The caveats below still apply: it is
> unverified on most models, including the Permanent Lights Pro.

**Date:** 2026-12-01 (Sprint 5, Worker B)
**Status:** spike only — no code was written, no patch spec was produced.

## Verdict: NO-GO — do not build per-segment control in this sprint

There is **no segment command in the documented Govee LAN API**. Per-segment
colour over LAN exists only through **two undocumented, reverse-engineered
transports** (`razer` / DreamView and `ptReal` / BLE-over-LAN), both of which
are model-dependent, silently fail (no ACK, no error, ever), and interact
badly with the `colorwc` commands every existing engine in this bridge
uses. Neither transport has any published verification on the model that
matters most to this project — the Permanent Lights Pro (H706A/B/C) named
in the README — and there is no segment-capable hardware in this
environment to verify against. Building now would mean shipping an
untestable, per-model state machine into a show that has to run
unattended while the family travels. That is exactly the half-working
implementation the sprint plan says is worse than none.

What *would* flip this to a go: one named SKU in hand (a strip first —
H618A or H619D — then the H706x), a visual probe proving which transport
that SKU answers, and the per-model measurements in §7. Until then this
item is closed as documented, per the sprint plan's own fallback
("If not feasible: document the limit and close the item").

The rest of this document is the evidence, so a future attempt does not
have to redo the research — including exact packet layouts for both
undocumented transports, worked examples, and the build checklist.

## 1. What was checked

**In this repo (read, not modified):**

- `bridge.py` — `udp_send` (line 87), `cmd_turn` / `cmd_brightness` /
  `cmd_color` (`colorwc`) / `cmd_color_temp` / `cmd_status` (`devStatus`),
  `discover()` (multicast scan), and the device record shape
  (`{id, ip, model, name}` — `model` is the scan reply's `sku`).
  Every engine in the bridge (SceneEngine, EffectEngine,
  MusicSyncEngine, SequenceEngine, emergency stop, attract/settle)
  sends colours exclusively via `cmd_color` — one `colorwc` per device,
  one colour for the whole fixture.
- `patterns.py` — 17 patterns, all device-level (one colour per light
  per frame). `meteor` / `comet` / `wipe` / `chase` already travel
  *across* lights; nothing addresses *within* a light.
- `music_sync.py`, `sequence_engine.py` — both take a
  `send_fn(device_id, r, g, b)`; neither has a per-segment send path.
- `README.md` (Notes) and `HUE-UX-DEV-PLAN.md` — both already state the
  LAN API addresses an RGBIC fixture as one zone and that per-segment
  "is not achievable over Govee LAN". That statement is now confirmed
  for the *documented* API, and qualified for the undocumented paths
  below.

**External sources (all read 2026-12-01):**

- Govee's official LAN guide (WLAN guide,
  <https://app-h5.govee.com/user-manual/wlan-guide>) — the documented
  command set.
- `damient/govee-toolkit`, `docs/protocol/lan.md` — the most careful
  write-up found: official part vs. undocumented `razer` (§2.3) and
  `ptReal` (§2.9), including failure modes and per-SKU caveats.
- `egold555/Govee-Reverse-Engineering`, `Products/H619D.md` — `ptReal`
  packet format and quirks, verified by that author on the H619D.
- `jlepp/akai-apc-mini-govee-controller` — independent H619D `ptReal`
  confirmation (same 20-byte format, same `colorwc` trap, 50 ms pacing).
- `DMXCore/DMXCore100.Plugin.Govee` (repo + <https://docs.dmxcore.com/dmx-core-100/integrations/govee/>) —
  `razer` realtime protocols, verified by that author **only on the
  H618A**; explicit that the documented LAN API "has no per-segment
  control" and "is not part of Govee's documented LAN API".
- `anirudhlath/dj-ledfx`, Govee LAN protocol design doc — `razer` as
  primary, `ptReal` removed by that project in Oct 2026 after
  light-output problems; H6076 named, H61A2 marked "TBD".
- `hyperb1iss/hypercolor`, spec 49 — same split (documented LAN +
  reverse-engineered Razer + cloud), OpenRGB as the byte-level Razer
  reference, segment counts meaning "`ptReal` support, not
  automatically Razer support".
- Home Assistant community: `govee-lan-bridge` per-segment project
  (JinjAdmin — H60B0/H6088/H61E0 via mapped app commands); H60A6
  ceiling light thread (2026-11-27 — H60A6 firmware **ignores `ptReal`
  over LAN**, segments need encrypted BLE); H619A thread (segment
  commands via govee2mqtt "frequently accepted but don't change the
  physical LEDs").
- Govee cloud API v2 references (developer docs via HA integrations'
  protocol notes) — segment control *does* exist in the cloud API
  (see §5), which is why this is a LAN-API verdict, not a
  "segments are impossible" verdict.

Confidence labels used below: **documented** (in Govee's WLAN guide),
**verified** (an author reports it working on named hardware),
**reported** (a design doc / secondary source claims it, no hardware
report attached), **unverified** (no evidence found either way).

## 2. The documented LAN API: no segment command

Govee's WLAN guide documents exactly four control/status commands on
UDP port 4003 (plus the `scan` discovery command on multicast
239.255.255.250:4001, replies on port 4002):

| Command | Payload | Effect |
|---|---|---|
| `turn` | `{"value": 0\|1}` | Whole device on/off |
| `brightness` | `{"value": 1–100}` | Whole device brightness |
| `colorwc` | `{"color": {"r","g","b"}, "colorTemInKelvin": 0 \| 2000–9000}` | Whole device, one colour (or one colour temperature; non-zero Kelvin wins and the colour is ignored) |
| `devStatus` | `{}` | Whole-device state reply (`onOff`, `brightness`, `color`, `colorTemInKelvin`) |

There is no `segment` command, no segment index field, and no segment
count anywhere in the guide or in a `scan` / `devStatus` reply. The
scan reply carries only `ip`, `device` (MAC), `sku`, `deviceName`,
`bleVersionHard/Soft`, `wifiVersionHard/Soft` — nothing from which a
bridge could learn whether a device is segmented, let alone how many
segments it has. The README's existing note is therefore correct for
the documented API: the LAN API addresses the whole fixture as one
zone.

Consequence for the planned design: a "device-capability flag in the
device record (segment-capable or not, segment count when known)"
**cannot be populated from discovery**. It would have to come from a
hand-maintained SKU table (fragile, incomplete — see §6) plus a manual
per-device override plus a visual probe by the owner. That alone is
not a no-go, but it means the flag would be a guess until proven on
each individual light.

## 3. Undocumented path A — `razer` / DreamView (the better one)

**Status: unverified community claim, with one verified model.**

`razer` is the transport Govee's own desktop app uses for music and
video sync (DreamView). It is **not** in the WLAN guide. The command
is a JSON envelope on UDP 4003 carrying a base64, variable-length,
`0xBB`-prefixed binary frame in `data.pt`:

```json
{"msg": {"cmd": "razer", "data": {"pt": "<base64>"}}}
```

Frame layout (`govee-toolkit` §2.3, corroborated by DMXCore/OpenRGB):

```
BB <len_hi> <len_lo> <opcode> <payload...> <XOR of every preceding byte>
```

`len` is the length of the **payload alone** (16-bit, header and
checksum excluded). An inconsistent length is dropped silently.

| Opcode | Role | Payload |
|---|---|---|
| `0xB1` | Arm/disarm the segment channel | `[0\|1]` |
| `0xB0` | Per-segment colours | `[gradient, nbSeg, R,G,B × nbSeg]` |
| `0xB4` | Zoned variant, used by some models | `[gradient, nbSeg, (R,G,B,zone) × nbSeg]` |
| `0xB2` | Armed state, in the `status` reply | `[0\|1]` |

Sequence: `turn(1)` → `0xB1` with `1` to arm → stream of `0xB0`
frames (one datagram carries a whole frame — one colour per segment).
Disarm (`0xB1` with `0`) ends the colours and the device falls back
to whatever its last non-`razer` command left.

Worked examples (computed with Python while writing this spike —
XOR checksums verified, not hand-calculated):

- Arm: `bb 00 01 b1 01 0a` → base64 `uwABsQEK`
- 3 segments, gradient off, red/green/blue:
  `bb 00 0b b0 00 03 ff 00 00 00 ff 00 00 00 ff fc` → base64
  `uwALsAAD/wAAAP8AAAD//A==` (`len` = 2 + 3×3 = 11 = `0x000B`)

Why this is the better path **if** it works on a given model: one
datagram per full frame (vs. one per segment for `ptReal`, §4), no
firmware fade (DMXCore: snaps, strobes and hard blackouts work,
unlike `colorwc`), and DMXCore reports streaming "up to 40 per
second" with an H618A "fluid at 60 Hz". The `gradient` byte selects
hard-edged zones (`0`) vs. firmware interpolation between zones with
wrap-around from last back to first (`1`) — a chase with gradient on
will glow at both ends, which a pattern author must know about.

Why it is still not a clean go:

- **Verified on one model only in the sources read: the H618A**
  (DMXCore). H6076 is named in the dj-ledfx design doc as "LAN API
  confirmed" with ~15 segments, but that is a design doc, not a
  hardware test report. H61A2 is marked "TBD" in the same doc.
  No source found verifies `razer` on any H706x / H705x permanent
  light, any H70xx string/curtain, or any light bar.
- **Arming is stateful and fragile.** The firmware needs settle time
  after the arm frame before the first `0xB0` renders (duration is
  per-model, unmeasured here); a `turn` sent while armed ends the
  channel on some models; a `colorwc` with non-zero Kelvin ends it
  and leaves white; disarming reverts to the last `colorwc` colour.
  The bridge's engines, emergency stop, attract/settle and every
  manual colour/power route all send `turn`/`colorwc` — every one of
  them would have to become segment-mode-aware, or a segment show
  would silently die the first time anything else touched the light.
- **No status while armed, on some models.** The `status` reply can
  go unanswered from arm to disarm, so the bridge cannot verify a
  frame landed, cannot read the device back, and cannot tell a dead
  channel from a live one. The armed state is only observable via
  the `0xB2` frame in a `status` reply — which is exactly the reply
  that may not come.
- **No ACK, ever.** A malformed frame, a wrong length, an unsupported
  opcode and an unimplemented feature are all indistinguishable:
  silence. A failed probe looks identical to a working probe on a
  dark strip.
- **Zone count is not reported and not fixed.** `nbSeg` is one byte
  (protocol allows up to 255); the app exposes 10, firmwares accept
  more. The real ceiling is the number of individually addressable
  LEDs, which the protocol never reports, and it depends on the
  **physical length** of the unit, not just the SKU — two devices
  sharing a SKU in different lengths do not share a value. The
  toolkit's method for finding it is a visual sweep (paint with
  increasing `n`, note where the pattern stops refining). A chain
  that folds into a grid runs back along the next row, so a chase
  needs per-model row-reversal knowledge. None of this is
  discoverable in software.
- **Per-segment brightness does not exist on this transport**
  (colour only; brightness stays global). A segment chase that wants
  a dim tail must fake it with darker colours, as the existing
  device-level patterns already do.
- **Firmware can change it without notice** (`govee-toolkit` §2.8:
  "a device that answered a probe last month may not today"). The
  H60A6 precedent (§6) shows Govee firmware does refuse these
  frames on current models.

## 4. Undocumented path B — `ptReal` / BLE-over-LAN (the older one)

**Status: verified on the H619D by two independent authors; known
broken on at least one current model.**

`ptReal` carries base64-encoded 20-byte BLE-style frames in a JSON
envelope on UDP 4003:

```json
{"msg": {"cmd": "ptReal", "data": {"command": ["<base64>", ...]}}}
```

Several frames may be batched in one `command` array. For the H619D
(`egold555`, corroborated by `jlepp`), the frame is:

```
byte  0:     0x33          BLE command header
bytes 1–2:   0x05 0x15     LED domain, color mode
byte  3:     0x01          color subcommand
bytes 4–6:   R  G  B       color (0–255 each)
bytes 7–11:  0x00 × 5      color temperature (all zero = use color)
bytes 12–18: bitmask       7-byte little-endian integer; bit N = segment N is on
byte  19:    checksum       XOR of bytes 0–18
```

Worked example (computed, not hand-calculated): segment 0 red on an
H619D is base64 `MwUVAf8AAAAAAAAAAQAAAAAAANw=`; segment 14 red is
`MwUVAf8AAAAAAAAAAEAAAAAAAJ0=`. Multiple segments can share one
packet by OR-ing bits in the bitmask — but they all get the **same
colour**. One colour per packet, one packet per colour: a full
15-segment frame with 15 different colours needs 15 packets.

Why it is worse than `razer` for this project:

- **Frame-rate cost is the killer.** `ptReal` faster than ~20/s is
  dropped silently; the H619D notes and the APC project both use a
  ~50 ms gap between commands. A full 15-segment repaint is therefore
  15 × 50 ms ≈ 750 ms ≈ **~1.3 fps** — unusable for the 8–15 fps
  engines, and a chase would visibly crawl. (A moving head could in
  principle be done with 2 packets per step — new head on, old head
  back to background — ≈ 10 steps/s, but only if segments retain
  their colour between packets, which is itself model-dependent
  behaviour, and the tail would need a packet per segment per step.)
- **`colorwc` silently breaks it.** Sending any `colorwc` puts the
  device into solid-colour mode and subsequent `ptReal` commands are
  dropped with no error. Recovery is a power cycle (`turn` off then
  on) followed by re-activation (one `ptReal` packet per segment).
  Since this bridge sends `colorwc` on essentially every user action
  and every engine tick, a `ptReal` implementation would need to own
  the device exclusively and re-arm after every `colorwc` — the
  exact opposite of the bridge's current hand-off rules.
- **Model variance is worse.** Other Govee devices accept raw hex LED
  data for `ptReal`; the H619D does not (base64 BLE packets only).
  The 20-byte layout itself differs between models in the wider
  literature (e.g. a `0x0B` sub-command / left-right mask variant in
  the dj-ledfx doc's older `ptReal` section). The H60A6 ignores
  `ptReal` over LAN entirely (HA community, Nov 2026) and needs
  encrypted BLE instead. The H619A accepts segment commands that
  change nothing on the LEDs.
- **H619D physical quirk:** segment N lights two mirrored spots at
  once (two LED strands from one controller); the two strands cannot
  be lit independently. A "chase along the strip" on that model is
  really a chase along two mirrored halves.

`ptReal` is also the channel the Govee app uses for scenes/effects
and for on-device music mode — which is why it exists at all — but
as a *build* target for this bridge it is strictly dominated by
`razer` wherever `razer` works, and broken where it does not.

## 5. The cloud API does have segment control — and why that does not save this spike

Govee's cloud Developer API v2 documents `segment_color_setting` /
`segmentedColorRgb` (segment indices + an RGB integer) and
`segmentedBrightness`, with the segment count advertised per device
(`fields[].elementRange.max + 1`, clamped per SKU where Govee
over-reports — e.g. H7075). Home Assistant's cloud integrations use
it, and it is the path the app itself uses for RGBIC scenes.

It is **out of scope for this bridge by design**, and the spike did
not treat it as a go-path:

- The bridge is LAN-only by architecture (README: "no cloud
  round-trip, no rate limits, no account needed"; CONTRIBUTING:
  local-first, "nothing phones home"). Cloud control needs a Govee
  account + API key (a secret to store and rotate), internet access,
  and Govee's rate limits (10,000 requests/day at account level on
  v1) — and a show that must run unattended for days while the
  family travels would then depend on Govee's cloud being up.
- The cloud API itself reports segment colours back as empty strings
  (HA integrations keep optimistic local state), so read-back /
  verification is no better than LAN.
- Segment commands over cloud are themselves reported unreliable on
  some models (H619A: accepted, no physical change; H7065 Hubitat
  thread: "one of the more problematic commands in the new API").

If a future decision ever accepts a cloud dependency, segment control
via the cloud API is a *separate* spike with its own auth, rate-limit
and reliability analysis. It does not make the LAN spike a go.

## 6. Model coverage — what is known, and the gap that matters

| Model | Form | Segment path | Evidence | Segment count |
|---|---|---|---|---|
| H618A | RGBIC strip 5 m | `razer` | **Verified** — DMXCore (discovery, `devStatus` readback, 10 Hz fades; realtime verified on this model only) | 15 |
| H619D | RGBIC Pro strip | `ptReal` | **Verified** — egold555 + jlepp (independent, same format) | 15 (mirrored strands) |
| H6076 | RGBICW corner floor lamp | `razer` (+ `ptReal` originally) | **Reported** — dj-ledfx design doc ("LAN API confirmed"); no hardware test report attached | ~15 |
| H61A0 / H61A2 | Neon rope | `razer` | **Reported / TBD** — dj-ledfx marks H61A2 "TBD"; DMXCore lists H61A0 as LAN-supported | ~15 |
| H61E0 | Strip M1 | mapped app commands | **Reported** — HA community govee-lan-bridge project | 15 |
| H60B0 / H6088 | Lamp / cube sconces | mapped app commands | **Reported** — same project (zones/segments) | per-model zones |
| H619A | RGBIC strip 5 m | cloud / govee2mqtt segments | **Known unreliable** — commands accepted, LEDs unchanged (HA community) | 15 claimed |
| H60A6 | Ceiling Light Pro | `ptReal` over LAN | **Known broken** — firmware ignores `ptReal` over LAN; segments need encrypted BLE (HA community, 2026-11-27) | 13 (12 ring + centre) |
| **H706A / H706B / H706C** | **Permanent Outdoor Lights Pro (30/45/60 m)** | **either LAN path** | **No evidence found** | Installed light count (60/100/120 pucks), not a fixed 15 |
| H705x / H805x | Permanent 2 / Elite | either LAN path | **No evidence found** | Installed light count |
| H70xx strings / curtains / icicles | assorted | either LAN path | **No evidence found** | per-model, unknown |

The gap that decides the verdict is the bold row: the README names
the Permanent Lights Pro as the project's RGBIC fixture, and it is
the fixture a holiday show would actually run on (roofline, 60–120
individually addressable pucks, RGBWWIC with separate warm/cool
white, cuttable/spliceable, driver module past 150 ft). Its segment
count is the *installed* count, its per-puck addressing is a
different shape from a 15-segment strip's, and **no source found
verifies `razer` or `ptReal` on it**. A build validated only on an
H618A strip would not transfer to it, and a build that silently does
nothing on the house's own lights is worse than no build.

## 7. Frame-rate / latency cost if it were built

- **Current bridge:** `udp_send` opens a fresh socket per send and
  waits up to `timeout` (0.5 s in `send_color`) for a reply that, per
  the protocol, arrives on port 4002 — not on the sending socket —
  so segment streaming would need a new fire-and-forget send path
  (persistent socket, no reply wait) before any frame-rate claim
  could be made. The documented LAN also drops a command that
  arrives directly behind two others with no wait, so pacing is
  required even for `colorwc`.
- **`razer` (if verified on the model):** 1 datagram per full frame;
  DMXCore claims up to 40/s on an H618A. The render ceiling drops as
  frames get larger (payload grows with zone count), so the ceiling
  must be measured per device/length, not assumed — the toolkit's
  method is a visual flip test at each zone count. Plausibly
  15–30 fps on a 15-segment strip; unknown on a 60–120-puck
  permanent run (payload 182–362 bytes/frame, still one datagram,
  but the firmware's render ceiling there is unmeasured).
- **`ptReal`:** ~20 packets/s cap, 50 ms gap → full 15-segment
  repaint ≈ 1.3 fps; a 60-puck permanent run would be ≈ 3 s per
  full repaint. Not viable as a frame transport for this bridge's
  engines (8–15 fps); viable only for slow static segment sets, if
  at all.
- **Strobe safety is unaffected in principle** (a segment chase is
  not a flashing pattern; the existing 4 Hz default / 8 Hz hard caps
  and opt-in rules would still apply to any flashing segment
  pattern), but a segment implementation would need its own
  enforcement point — the current caps live in engines that send
  one colour per device, and a per-segment frame bypasses them.

## 8. What would be needed to build it (for the future attempt)

In order; each is a gate, not a nice-to-have:

1. **Hardware in hand, named SKU first.** A strip (H618A or H619D)
   to prove the transport, then the actual show fixture (H706x) to
   prove it transfers. No hardware, no build — this is the gate that
   fails today.
2. **A visual probe harness, run against the real light.**
   Per SKU, record: which transport answers (`razer` vs `ptReal` vs
   neither); arm settle time; gradient behaviour; whether `turn` /
   white `colorwc` ends the channel; whether `devStatus` answers
   while armed; render ceiling vs. zone count (visual flip test);
   native segment resolution vs. installed length; chain fold-back
   (grid) behaviour; whether `ptReal` segments retain colour between
   packets. The `govee-toolkit` device-file approach
   (`devices/<SKU>.yaml`, per-SKU measurements, re-probe after
   firmware updates) is the right shape for this.
3. **A SKU capability table + manual override.** Discovery cannot
   supply segment data (§2), so capability must be table-driven with
   an explicit per-device override in the UI, defaulting to
   "unknown → whole-device only". Unknown SKUs must never be assumed
   segment-capable.
4. **A new send path.** Fire-and-forget UDP (persistent socket, no
   reply wait), per-device pacing, and a segment-mode state machine
   (armed/disarmed) that owns the device exclusively while a segment
   show runs — including hand-off rules with every existing engine
   and with emergency stop / attract / settle, which must disarm and
   land a calm `colorwc` frame. This is the largest design cost: the
   current engines all assume `colorwc` is always safe to send.
5. **A per-segment renderer.** `patterns.py` renders
   `{device_id: (r, g, b)}`; a segment pattern needs
   `{device_id: [(r, g, b) × n_segments]}` plus a chase/wipe defined
   over segment index, wired into the pattern dispatch and the
   sequence/music engines — with the strobe caps enforced at the new
   send point, not just the old one.
6. **API + tests with stub senders** (`GET /api/devices/<id>/segments`,
   `POST /api/devices/<id>/segments`, capability flag in the device
   record) — testable without hardware, as the spike brief required,
   but only meaningful once (1) has proven the bytes on a real light.
7. **Re-verification after firmware updates**, shipped as probes
   rather than a trusted table (`govee-toolkit` §2.8).

## 9. What was deliberately not built

Per the brief ("build ONLY if the spike is a clean go"): no
`segments.py`, no pattern changes, no device-capability flag, no API
routes, no tests, and **no patch spec** — there is nothing for the
coordinator to apply to `bridge.py`, so no
`docs/sprint5-patches/worker-b-patch.md` was created. `patterns.py`,
`bridge.py`, `music_sync.py` and every test file are untouched. The
spike document is the deliverable.

The existing cross-device chase/meteor/wipe patterns already deliver
the visible effect the sprint wanted ("a chase runs along a strip,
not just across lights" is the one thing they cannot do — a chase
along *one* strip is the gap, and it stays open until the hardware
gate in §8 is met).

## 10. Sources

- Govee WLAN guide (official LAN API):
  <https://app-h5.govee.com/user-manual/wlan-guide>
- `damient/govee-toolkit`, `docs/protocol/lan.md` (official vs.
  undocumented, `razer` §2.3, `ptReal` §2.9, throughput §2.7,
  re-verification §2.8):
  <https://github.com/damient/govee-toolkit/blob/HEAD/docs/protocol/lan.md>
- `egold555/Govee-Reverse-Engineering`, `Products/H619D.md` (`ptReal`,
  H619D verified):
  <https://github.com/egold555/govee-reverse-engineering/blob/HEAD/Products/H619D.md>
- `jlepp/akai-apc-mini-govee-controller` (H619D `ptReal`, independent):
  <https://github.com/jlepp/akai-apc-mini-govee-controller/blob/HEAD/README.md>
- DMXCore Govee plugin (repo + docs — `razer` realtime, H618A only):
  <https://github.com/dmxcore/dmxcore100.plugin.govee> and
  <https://docs.dmxcore.com/dmx-core-100/integrations/govee/>
- `anirudhlath/dj-ledfx`, Govee LAN protocol design doc (`razer`
  primary, `ptReal` removed Oct 2026; H6076 / H61A2):
  <https://github.com/anirudhlath/dj-ledfx/blob/HEAD/docs/superpowers/specs/2026-03-13-govee-lan-protocol-design.md>
- `hyperb1iss/hypercolor`, spec 49 (LAN + Razer + cloud split):
  <https://github.com/hyperb1iss/hypercolor/blob/HEAD/docs/specs/49-govee-driver.md>
- Home Assistant community: per-segment `govee-lan-bridge` project
  (H60B0/H6088/H61E0):
  <https://community.home-assistant.io/t/govee-lan-bridge-per-segment-and-per-zone-control-of-govee-lights-over-lan-no-cloud-no-api-key/1029783>
- Home Assistant community: H60A6 local integration (`ptReal`
  ignored over LAN, BLE needed):
  <https://community.home-assistant.io/t/govee-15-inch-ceiling-light-pro-100-local-wi-fi-encrypted-ble-control-dual-zone-12-ring-segments-75-native-scenes/1036885>
- Govee cloud API v2 segment capabilities (via HA integration
  protocol notes):
  <https://github.com/jincheng95/govee-homeassistant/blob/HEAD/CLAUDE.md>
- In-repo: `bridge.py` (`udp_send`, `cmd_*`, `discover()`),
  `patterns.py`, `music_sync.py`, `sequence_engine.py`,
  `docs/sprint-plan.md` (Sprint 5), `README.md` (Notes),
  `HUE-UX-DEV-PLAN.md` (hard limits).
