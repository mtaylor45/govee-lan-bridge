# Christmas at Hogwarts content pack

Five sequences and twelve presets built from the ChatGPT handoff
`docs/christmas-at-hogwarts.md` — eight core scenes plus the four
house palettes, values verbatim from that handoff. No strobing
patterns anywhere in this pack: it is safe to play with the family
watching, no opt-in needed. Spellbound gets its sparkle from
`chase` and `twinkle`, not from flashing patterns.

## What it contains

| File | Sequence | Bars | What it does |
|---|---|---|---:|
| `hogwarts-great-hall.json` | Christmas in the Great Hall | 16 | Slow red/green `fade`, then gold `twinkle` |
| `hogwarts-hedwigs-flight.json` | Hedwig's Flight | 16 | Blue/violet `chase`, then a moonlight `meteor` sweep |
| `hogwarts-winter.json` | Winter at Hogwarts | 16 | Gentle `snowfall`, then icy `breathing` |
| `hogwarts-yule-ball.json` | The Yule Ball | 16 | Elegant violet `fade`, then pearl `pulse` |
| `hogwarts-christmas-eve.json` | Christmas Eve by Candlelight | 12 | Warm `breathing`, then a honey `fade` |

`presets.json` holds twelve presets — one per palette (eight scenes
plus four houses) — that tie the "Christmas at Hogwarts — The
Enchanted Castle" playlist to the matching palette. The playlist
URIs are blank on purpose — pick your own playlist in the UI after
importing; the palette, pattern and parameters are the part that
ships. Preset speeds are approximations of the handoff's "relative
motion" column (§6), scaled 0.4–1.0; intensity stays 0.8. The
handoff's per-fixture brightness table is NOT encoded here: the
bridge has rooms/zones/devices, not roofline/spotlight/ground/
sconce roles, and the confirmed inventory is five lights added by
IP — fixture roles need reconciling against the actual inventory
first (handoff §11 item 1).

## What lights / scenes it suits

Any Govee lights the bridge can see — outdoor permanent lights,
strips and bars on the house, or indoor lights for a tree room.
Best on a whole-house target (see zone mapping below); the
snowfall, breathing and fade steps are the calmest, the chase and
meteor steps the most energetic. The 20-track cue sheet in the
handoff (§7) is NOT part of this pack — track names there are
proposed, not verified provider IDs; the cue sheet needs the
recordings selected in Music Assistant first, with stable IDs and
durations captured.

## How to import

**Sequences** — one at a time, with the file contents as the body:

```bash
curl -X POST http://<bridge-host>:8055/api/sequences/import \
  -H 'Content-Type: application/json' \
  --data @hogwarts-great-hall.json
```

Or paste a public URL of the file (a gist, a raw repo file) to
`POST /api/sequences/import-url` with `{"url": "<https URL>"}` —
no `allow_strobe` needed for this pack. The bridge validates the
document and stores it under a fresh id; the `id` in the file is
only a stable reference and is not kept.

**Presets** — one object at a time from `presets.json`:

```bash
# extract one preset, then POST it (the bridge assigns the id)
python3 -c "import json; print(json.dumps(json.load(open('presets.json'))['presets'][0]))" \
  | curl -X POST http://<bridge-host>:8055/api/presets \
      -H 'Content-Type: application/json' --data @-
```

The presets carry their palette as a name (e.g. `"Great Hall"`);
the bridge resolves the name to the hex list on import (v1.1.7).

## Zone mapping

Every track in this pack targets `"all"` lights
(`"target_type": "all"`, `"target_id": null`) — nothing about your
rooms or zones is assumed, so a pack sequence loads and plays on
any setup with no edits. To aim a sequence at one zone instead,
edit the track before importing (or duplicate it in the UI after
importing) and set `"target_type": "zone"` with that zone's id, or
`"target_type": "room"` with a room id. Tracks targeting a zone or
room that does not exist are flagged by the sequence engine at play
time, not at import — the sequence still imports.
