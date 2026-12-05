# Christmas at Hogwarts — Govee Lighting Collection
## Complete creative and technical handoff for Muse
**Version:** 1.0 | **Date:** December 5, 2026 | **Status:** Proposed design, not yet deployed

## 1. Creative direction

Transform the property into an immersive, enchanted castle at Christmas. Evoke candlelit halls, snow-covered grounds, magical spells, Hogwarts house colors, frosted windows and a welcoming golden glow. Favor cinematic jewel tones and coordinated architectural lighting over a conventional high-speed red/green display.

The signature scene is **Christmas in the Great Hall**; the atmospheric alternative is **Winter at Hogwarts**; the after-show default is **Christmas Eve by Candlelight**.

## 2. Existing installation and fixture roles

| Fixture | Known placement | Show role |
|---|---|---|
| Govee Permanent Outdoor Lights Pro | Upper roofline soffits surrounding the house | Primary animated castle outline, waves and magical effects |
| Govee outdoor spotlights | Front of house, right of porch toward side entrance when facing house | Architectural color washes |
| Govee ground lights | Driveway-to-porch pathway and around the garden bed in front of the pathway | Enchanted trails and visual anchors |
| Govee smart bulbs | Front and side door sconces | Castle lanterns and candlelight |
| Seasonal Christmas lights | Separate outdoor inventory | Supporting decorations; assign only after inventory reconciliation |

Property context: south-facing front of the house, street-facing east and west yards and fence lines, residential corner-lot setting. Do not infer exact fixture counts, segment geometry, model numbers, entity IDs or side-door compass orientation without the owner's inventory and photographs. The separate Outdoor_Lighting_Inventory_Handoff_2026.md is the appropriate source for additional inventory details.

## 3. Eight core palettes

HEX values are design targets in sRGB; perceived LED colors may require calibration. Order is intentional but does not imply actual hardware segment order.

| ID | Scene | Five-color palette (name and HEX) | Intended effect |
|---|---|---|---|
| 01 | Christmas in the Great Hall | Cranberry #821821; Evergreen #16543A; Antique gold #D4AF37; Candlelight #FFC879; Ivory #FFF0CF | Slow alternating red/green with golden shimmer; grand and festive |
| 02 | Hedwig's Flight | Midnight #121C50; Indigo #4245A8; Amethyst #8D64CF; Moonlight #A9D8F5; Starlight #F1F5FF | Traveling blue/violet waves and soft white sparkles; mysterious and celestial |
| 03 | Winter at Hogwarts | Winter blue #173F68; Glacier #498AB9; Ice crystal #9AD6ED; Silver frost #CCDCEB; Snow #F4FAFF | Slow icy gradients; peaceful and ethereal |
| 04 | Gryffindor Christmas | Burgundy #650F20; Scarlet #A32638; Old gold #C38A28; Ember #ECA44A; Firelight #FFD6A0 | Gentle firelight fluctuation and burgundy washes |
| 05 | The Yule Ball | Royal blue #25265C; Velvet violet #53478F; Lilac #9E88C8; Crystal #B9D4E8; Pearl #F6F0FF | Elegant three-beat pulses and sweeping fades |
| 06 | The Forbidden Forest | Pine shadow #10382C; Forest #1D684F; Jade #438772; Enchanted mist #497888; Lantern #CFB56A | Deep green washes with occasional teal and gold movement |
| 07 | Spellbound | Magic violet #5727A3; Orchid #9852D4; Spell blue #30B9C4; Golden sparks #F2C052; Flash white #F8F5FF | Short traveling bursts, magical chases and sparkles |
| 08 | Christmas Eve by Candlelight | Hearth #66251B; Copper #AC5425; Amber #E49A40; Honey #FFC777; Warm ivory #FFE8BF | Slow candle-like variations; quiet and comforting |

## 4. Hogwarts house palettes

| House | Color sequence |
|---|---|
| Gryffindor | #740E20, #AD2439, #D3A625, #FFD77D |
| Slytherin | #103D2B, #236B49, #A8B5BB, #E0E7E9 |
| Ravenclaw | #102650, #284D8B, #A47542, #D2AA71 |
| Hufflepuff | #211C16, #8D6521, #E6B422, #FFE39A |

Ravenclaw uses book-inspired sapphire and bronze rather than film-inspired blue and silver. Hufflepuff charcoal should be represented by dimmed or unlit areas, not black emitted light. Rotate houses during dedicated house mode or triumphant musical passages.

## 5. Fixture assignments by scene

These are proposed starting compositions. Use multicolor or per-segment assignments only where supported.

| Scene | Roofline | Spotlights | Ground lights | Sconces |
|---|---|---|---|---|
| Great Hall | Cranberry, evergreen, antique gold | Gold and evergreen | Ivory | Candlelight |
| Hedwig's Flight | Midnight, indigo, amethyst, moonlight | Indigo and amethyst | Moonlight | Starlight at restrained brightness |
| Winter at Hogwarts | Glacier and snow | Winter blue | Silver frost | Warm ivory #FFE8BF |
| Gryffindor Christmas | Burgundy and amber #E49A40 | Copper #AC5425 and firelight | Honey #FFC777 | Candlelight #FFC879 |
| Yule Ball | Violet, royal blue and pearl | Violet and royal blue | Crystal | Pearl |
| Forbidden Forest | Forest and enchanted mist | Forest green | Traveling jade and lantern gold | Amber #E49A40 |
| Spellbound | Violet, orchid, spell blue, golden sparks | Violet and spell blue | Gold accents | Warm ivory #FFE8BF |
| Christmas Eve | Hearth, copper, amber | Amber and copper | Honey | Warm ivory |

Warm accent colors borrowed from another palette are intentional. Keep path lighting and entrance illumination practical and steady even during effects.

## 6. Brightness and movement

All percentages are proposed relative settings, not measured light outputs or device-specific effect speeds.

| Scene | Roofline | Spotlights | Ground lights | Sconces | Relative motion |
|---|---:|---:|---:|---:|---:|
| Great Hall | 80% | 65% | 45% | 55% | 40% |
| Hedwig's Flight | 70% | 45% | 40% | 35% | 60% |
| Winter at Hogwarts | 65% | 55% | 50% | 45% | 20% |
| Gryffindor Christmas | 60% | 50% | 40% | 60% | 25% |
| Yule Ball | 85% | 60% | 55% | 50% | 70% |
| Forbidden Forest | 45% | 60% | 35% | 40% | 35% |
| Spellbound | 95% | 75% | 65% | 50% | 90% |
| Christmas Eve | 35% | 40% | 35% | 60% | 10% |

Use the roofline as the main kinetic element; spotlights provide theatrical washes; pathways and sconces anchor the scene. Avoid rapid full-property flashing, excessive brightness, or intrusive audio. Test from the street and adjacent viewpoints; provide a reduced-motion mode.

## 7. Music Assistant playlist and cue sheet

**Playlist name:** Christmas at Hogwarts — The Enchanted Castle

Twenty tracks in four acts, approximately one hour depending on recordings. Track names and composers below are the proposed selection, not verified provider IDs or exact editions. Select recordings in Music Assistant, then capture their stable identifiers and durations before implementing timed cues.

| # | Track | Composer / version | Base scene | Track-specific color sequence | Choreography |
|---:|---|---|---|---|---|
| **Act I** | **Arrival at Hogwarts** | | | | |
| 1 | Hedwig's Theme | John Williams | Hedwig's Flight | #121C50, #4245A8, #8D64CF, #A9D8F5 | Traveling blue/violet roofline magic |
| 2 | The Arrival of Baby Harry | John Williams | Hedwig's Flight | #121C50, #8D64CF, #A9D8F5, #F1F5FF | Gentle celestial shimmer |
| 3 | Diagon Alley and the Gringotts Vault | John Williams | Spellbound | #5727A3, #30B9C4, #F2C052, #F8F5FF | Playful alternating magical colors |
| 4 | Entry into the Great Hall and the Banquet | John Williams | Great Hall | #821821, #16543A, #D4AF37, #FFC879 | Gradual whole-house festive reveal |
| 5 | Christmas at Hogwarts | John Williams | Great Hall | #821821, #16543A, #D4AF37, #FFF0CF | Gold sparkles over red/green |
| **Act II** | **Winter magic** | | | | |
| 6 | Harry in Winter | Patrick Doyle | Winter | #173F68, #498AB9, #9AD6ED, #F4FAFF | Sweeping icy-blue gradients |
| 7 | A Window to the Past | John Williams | Winter | #173F68, #9AD6ED, #CCDCEB, #FFC879 | Restrained blue and warm gold |
| 8 | Buckbeak's Flight | John Williams | Hedwig's Flight | #121C50, #4245A8, #A9D8F5, #F1F5FF | Broad waves building with orchestra |
| 9 | Lily's Theme | Alexandre Desplat | Winter | #173F68, #53478F, #CCDCEB, #F4FAFF | Nearly motionless blue and lavender |
| 10 | Dumbledore's Army | Nicholas Hooper | Spellbound | #5727A3, #30B9C4, #F2C052, #F8F5FF | Rhythmic magical bursts |
| **Act III** | **The Yule Ball** | | | | |
| 11 | Potter Waltz | Patrick Doyle | Yule Ball | #25265C, #53478F, #9E88C8, #F6F0FF | Elegant rhythmic sweeps |
| 12 | Neville's Waltz | Patrick Doyle | Yule Ball | #53478F, #9E88C8, #B9D4E8, #F6F0FF | Lilac and pearl transitions |
| 13 | The Christmas Waltz | Instrumental orchestral version TBD | Yule Ball | #53478F, #821821, #D4AF37, #F6F0FF | Ballroom and Christmas colors |
| 14 | Dance of the Sugar Plum Fairy | Pyotr Ilyich Tchaikovsky | Spellbound | #5727A3, #9852D4, #30B9C4, #F8F5FF | Delicate playful sparkles |
| 15 | Waltz of the Snowflakes | Pyotr Ilyich Tchaikovsky | Winter | #173F68, #498AB9, #9AD6ED, #F4FAFF | Swirling white and icy blue |
| **Act IV** | **Christmas Eve at the castle** | | | | |
| 16 | Fawkes the Phoenix | John Williams | Gryffindor Christmas | #650F20, #A32638, #C38A28, #FFD6A0 | Rising golden waves over burgundy |
| 17 | Somewhere in My Memory | John Williams | Great Hall | #821821, #16543A, #D4AF37, #FFF0CF | Nostalgic traditional Christmas |
| 18 | Carol of the Bells | Instrumental orchestral version TBD | Spellbound | #821821, #16543A, #F2C052, #F8F5FF | Traveling accents and white chimes |
| 19 | O Holy Night | Instrumental orchestral version TBD | Christmas Eve | #AC5425, #E49A40, #FFC777, #FFE8BF | Gradual candlelit brightening |
| 20 | Leaving Hogwarts | John Williams | Christmas Eve | #66251B, #E49A40, #FFC777, #FFE8BF | Golden crescendo settling into warm white |

The Forbidden Forest and four house palettes are additional reusable scenes, not assigned dedicated tracks in this initial playlist. Track-specific colors override the base palette only deliberately; retain the fixture roles and brightness hierarchy.

## 8. Control architecture

Owner's existing Home Assistant and homelab infrastructure is the intended control environment. Music Assistant supplies the playlist and playback state; Home Assistant orchestrates lighting.

```mermaid
flowchart TD
    A[Music Assistant playlist] --> B[Music Assistant player]
    B --> C[Outdoor audio playback]
    B --> D[Home Assistant show controller]
    D --> E[Track and cue mapping]
    E --> F[Roofline and spotlights]
    E --> G[Pathway and sconces]
    E --> H[Compatible seasonal lights]
```

| Synchronization level | Method | Result |
|---|---|---|
| Track-based | Observe current playback metadata and activate scene | Song-level visual identity |
| Audio-reactive | Compatible Govee music modes, where available | Reaction to musical energy |
| Time-coded | Cue effects at verified positions within a specific recording | Deliberate choreography |

Recommended hybrid: track-based baseline plus limited time-coded cues for Hedwig's Theme, Buckbeak's Flight, Christmas at Hogwarts and Leaving Hogwarts. Do not claim beat synchronization from track metadata alone. Measure player and lighting latency; avoid sending pixel-by-pixel commands at musical frame rate through an unverified API. Prefer native device effects for smooth motion where available.

### Proposed Home Assistant scenes

```yaml
# Proposed identifiers, not existing entities.
scene.hogwarts_great_hall
scene.hogwarts_hedwigs_flight
scene.hogwarts_winter
scene.hogwarts_gryffindor_christmas
scene.hogwarts_yule_ball
scene.hogwarts_forbidden_forest
scene.hogwarts_spellbound
scene.hogwarts_christmas_eve
scene.hogwarts_house_gryffindor
scene.hogwarts_house_slytherin
scene.hogwarts_house_ravenclaw
scene.hogwarts_house_hufflepuff
```

### Operating modes

- **Ambient:** Subtle Christmas lighting without music.
- **Show:** Ordered playlist with track-specific scenes and selective timed cues.
- **House:** Rotate Hogwarts house colors.
- **Quiet hours:** Low-brightness candlelight, no music or animated effects.

### Playback lifecycle and fallback

- Start show only when explicitly selected; establish the intended initial scene.
- Match tracks by stable provider ID where possible, not title alone.
- On track change, cancel previous cues and apply the new scene.
- Handle pause, resume, seek, skip, replay and playlist completion without leaving stale cue timers active.
- If track metadata or device control is unavailable, fall back to a restrained static scene.
- Manual override and quiet-hours mode should supersede show logic.
- After normal completion, settle into Christmas Eve by Candlelight.
- Validate all Govee capabilities, native scene IDs, local/cloud command limits and actual Music Assistant player attributes before deploying.

## 9. Master color library

Reusable RGB library for Govee DIY configuration and Home Assistant. All RGB values are derived from the HEX values. The following full library includes all eight palettes and four house palettes, including the original 20-color subset.

| Color | HEX | RGB |
|---|---|---|
| Cranberry | `#821821` | 130, 24, 33 |
| Evergreen | `#16543A` | 22, 84, 58 |
| Antique gold | `#D4AF37` | 212, 175, 55 |
| Candlelight | `#FFC879` | 255, 200, 121 |
| Ivory | `#FFF0CF` | 255, 240, 207 |
| Midnight | `#121C50` | 18, 28, 80 |
| Indigo | `#4245A8` | 66, 69, 168 |
| Amethyst | `#8D64CF` | 141, 100, 207 |
| Moonlight | `#A9D8F5` | 169, 216, 245 |
| Starlight | `#F1F5FF` | 241, 245, 255 |
| Winter blue | `#173F68` | 23, 63, 104 |
| Glacier | `#498AB9` | 73, 138, 185 |
| Ice crystal | `#9AD6ED` | 154, 214, 237 |
| Silver frost | `#CCDCEB` | 204, 220, 235 |
| Snow | `#F4FAFF` | 244, 250, 255 |
| Burgundy | `#650F20` | 101, 15, 32 |
| Scarlet | `#A32638` | 163, 38, 56 |
| Old gold | `#C38A28` | 195, 138, 40 |
| Ember | `#ECA44A` | 236, 164, 74 |
| Firelight | `#FFD6A0` | 255, 214, 160 |
| Royal blue | `#25265C` | 37, 38, 92 |
| Velvet violet | `#53478F` | 83, 71, 143 |
| Lilac | `#9E88C8` | 158, 136, 200 |
| Crystal | `#B9D4E8` | 185, 212, 232 |
| Pearl | `#F6F0FF` | 246, 240, 255 |
| Pine shadow | `#10382C` | 16, 56, 44 |
| Forest | `#1D684F` | 29, 104, 79 |
| Jade | `#438772` | 67, 135, 114 |
| Enchanted mist | `#497888` | 73, 120, 136 |
| Lantern | `#CFB56A` | 207, 181, 106 |
| Magic violet | `#5727A3` | 87, 39, 163 |
| Orchid | `#9852D4` | 152, 82, 212 |
| Spell blue | `#30B9C4` | 48, 185, 196 |
| Golden sparks | `#F2C052` | 242, 192, 82 |
| Flash white | `#F8F5FF` | 248, 245, 255 |
| Hearth | `#66251B` | 102, 37, 27 |
| Copper | `#AC5425` | 172, 84, 37 |
| Amber | `#E49A40` | 228, 154, 64 |
| Honey | `#FFC777` | 255, 199, 119 |
| Warm ivory | `#FFE8BF` | 255, 232, 191 |
| Gryffindor 1 | `#740E20` | 116, 14, 32 |
| Gryffindor 2 | `#AD2439` | 173, 36, 57 |
| Gryffindor 3 | `#D3A625` | 211, 166, 37 |
| Gryffindor 4 | `#FFD77D` | 255, 215, 125 |
| Slytherin 1 | `#103D2B` | 16, 61, 43 |
| Slytherin 2 | `#236B49` | 35, 107, 73 |
| Slytherin 3 | `#A8B5BB` | 168, 181, 187 |
| Slytherin 4 | `#E0E7E9` | 224, 231, 233 |
| Ravenclaw 1 | `#102650` | 16, 38, 80 |
| Ravenclaw 2 | `#284D8B` | 40, 77, 139 |
| Ravenclaw 3 | `#A47542` | 164, 117, 66 |
| Ravenclaw 4 | `#D2AA71` | 210, 170, 113 |
| Hufflepuff 1 | `#211C16` | 33, 28, 22 |
| Hufflepuff 2 | `#8D6521` | 141, 101, 33 |
| Hufflepuff 3 | `#E6B422` | 230, 180, 34 |
| Hufflepuff 4 | `#FFE39A` | 255, 227, 154 |
| Emerald | `#236B49` | 35, 107, 73 |
| Bronze | `#A47542` | 164, 117, 66 |

## 10. Preview and visual planning brief

A conceptual visualization should depict a nighttime farmhouse with illuminated upper soffits, architectural spotlight washes on the front wall, a lit garden/pathway and warm entrance sconces. Controls should include scene selection, master brightness (10–100%, default 70%), solid/wave/twinkle roofline effects and motion on/off. This is a planning preview, not proof of hardware behavior or an exact property rendering. Use the owner's property photos for accurate visualization.

## 11. Muse handoff instructions

Use this collection as the creative baseline for further collaborative show design. Preserve the existing palette values and playlist order unless proposing an explicitly labeled alternative. Separate confirmed inventory facts from design recommendations and technical assumptions.

Next design outputs:
1. Reconcile the lighting inventory and property photographs with the proposed zones.
2. Produce a fixture-by-fixture and segment-by-segment scene specification, subject to actual hardware features.
3. Confirm exact playlist recordings, provider identifiers, durations and playback order.
4. Produce a detailed cue sheet for the four featured tracks after the recordings are established.
5. Design Home Assistant scripts, automations and scene mappings with placeholders until actual entities are known.
6. Test each scene individually, then track transitions, manual overrides, fallback behavior and quiet hours.
7. Maintain a consistent cinematic Christmas aesthetic, rather than indiscriminate audio-driven color changes.

### Acceptance criteria

- Every track resolves to an intended scene.
- Each of the eight main scenes and four house palettes has a defined visual identity.
- Lights, audio and transitions can be tested independently.
- Pause, seek, track change, manual override and playback completion behave predictably.
- Pathway visibility, neighbor considerations and restrained nighttime operation are preserved.
- No unverified model capabilities, device IDs, exact timestamps or existing deployments are invented.

## 12. Technical references

- Home Assistant Music Assistant integration: https://www.home-assistant.io/integrations/music_assistant/
- Music Assistant documentation: https://www.music-assistant.io/documentation/
- Music Assistant Home Assistant integration installation: https://www.music-assistant.io/integration/installation/

These references support player integration and automation planning, not a claim that Music Assistant directly provides beat-level Govee synchronization.

---
End of handoff.

## How the bridge implements this (v1.1.7)

The handoff was written for a Home Assistant orchestration (§8). The bridge
is its own show controller, so the palettes land in the bridge's own palette
system instead of as HA scenes:

- All twelve palettes (eight scenes + four houses) are named palettes in
  `music_sync.py` (`HOGWARTS_PALETTES`), selectable in Auto-DJ, Spotify
  Sync and the preset form, and in the scene builder's palette picker.
  `GET /api/palettes` is the single source of truth.
- `content/hogwarts/` is the content pack: five sequences (Great Hall,
  Hedwig's Flight, Winter, Yule Ball, Christmas Eve) plus twelve presets,
  one per palette, tied to the "Christmas at Hogwarts — The Enchanted
  Castle" playlist name (URIs blank on purpose — pick the playlist in
  the UI after importing, as with the Christmas pack).
- The preset speeds are approximations of the handoff's "relative motion"
  column (§6), scaled 0.4–1.0; intensity stays 0.8. The per-fixture
  brightness table (§6) is NOT encoded: the bridge has rooms/zones/
  devices, not roofline/spotlight/ground/sconce roles, and the owner's
  confirmed inventory is five lights added by IP — fixture roles need
  reconciling against the actual inventory first (handoff §11 item 1).
- NOT built: the 20-track cue sheet (§7) — track names are proposed,
  not verified provider IDs; the cue sheet needs the recordings
  selected in Music Assistant first, with stable IDs and durations
  captured. Home Assistant scenes (§8) are not built either — the
  bridge is the controller; HA integration is Phase 3 of the roadmap.
