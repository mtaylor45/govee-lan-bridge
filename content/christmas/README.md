# Christmas content pack

Four sequences and two presets built from the bridge's own Christmas
scenes and palettes — Classic Christmas (red/green), Winter
Wonderland (icy blue/white), Candy Cane (red/white) and Golden Noël
(warm gold/amber). No strobing patterns anywhere in this pack: it is
safe to play with the family watching, no opt-in needed.

## What it contains

| File | Sequence | Bars | What it does |
|---|---|---|---|
| `christmas-classic-carol.json` | Classic Christmas Carol | 16 | Slow red/green `fade`, then icy `twinkle` |
| `christmas-snowfall-night.json` | Snowfall Night | 12 | Gentle `snowfall`, then warm `breathing` gold |
| `christmas-candy-cane-chase.json` | Candy Cane Chase | 16 | Peppermint `chase`, then a `meteor` sweep |
| `christmas-golden-noel.json` | Golden Noël Glow | 16 | Two tracks: `breathing` gold, then `twinkle` gold |

`presets.json` holds two presets (Classic Christmas / Winter
Wonderland) that tie a playlist to the matching built-in scene.
The playlist URIs are blank on purpose — pick your own playlist in
the UI after importing; the scene, pattern and parameters are the
part that ships.

## What lights / scenes it suits

Any Govee lights the bridge can see — outdoor permanent lights,
strips and bars on the house, or indoor lights for a tree room.
The palettes come straight from the built-in Christmas scenes, so
the pack looks of a piece with the scene gallery. Best on a
whole-house target (see zone mapping below); the snowfall and
breathing steps are the calmest, the chase and meteor steps the
most energetic.

## How to import

**Sequences** — one at a time, with the file contents as the body:

```bash
curl -X POST http://<bridge-host>:8055/api/sequences/import \
  -H 'Content-Type: application/json' \
  --data @christmas-classic-carol.json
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
