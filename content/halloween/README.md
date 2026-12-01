# Halloween content pack

Four sequences and two presets built from the bridge's own
Halloween scenes and palettes — Haunted Mansion (purple/green),
Jack-o'-Lantern (candle orange), Witch's Brew (toxic green/purple)
and Blood Moon (crimson).

## What it contains

| File | Sequence | Bars | What it does |
|---|---|---|---|
| `halloween-haunted-mansion.json` | Haunted Mansion Drift | 16 | Slow purple/green `fade`, then eerie `twinkle` |
| `halloween-jack-o-lantern.json` | Jack-o'-Lantern Glow | 16 | Ember `fire`, then candle `flicker` |
| `halloween-witchs-brew.json` | Witch's Brew Swirl | 16 | Toxic `wipe`, then a `comet` sweep |
| `halloween-storm-night.json` | Storm Night | 12 | Crimson `pulse`, storm `lightning`, calm `fade` |

`presets.json` holds two presets (Haunted Mansion / Jack-o'-Lantern)
that tie a playlist to the matching built-in scene. The playlist
URIs are blank on purpose — pick your own playlist in the UI after
importing; the scene, pattern and parameters are the part that
ships.

## Strobe opt-in — read this before playing Storm Night

`halloween-storm-night.json` is the one sequence in this pack that
flashes. Its middle step uses the `lightning` pattern with
`"params": {"strobe": true, "strobe_cap_hz": 4.0}` — an explicit
opt-in, rate-capped at 4 Hz, and the engine still degrades it to a
dim storm swell the moment beat lock is lost. The other three
sequences use no flashing pattern at all.

That opt-in matters at import time too: importing Storm Night from
a URL (`POST /api/sequences/import-url`) is **rejected** unless the
request body also carries `"allow_strobe": true`. Importing from a
file (`POST /api/sequences/import`) accepts it as written, because
you are holding the file. If you would rather not have the flashes,
delete the `lightning` step (bars 4–8) or set `"strobe": false` in
its params before importing — the step then renders as the safe
dim storm base.

## What lights / scenes it suits

Any Govee lights the bridge can see — outdoor lights on the house
and yard for trick-or-treat night, or indoor lights for a party
room. The palettes come straight from the built-in Halloween
scenes, so the pack looks of a piece with the scene gallery. The
fire and flicker steps suit a porch or window best; the wipe and
comet steps suit a long run of lights.

## How to import

**Sequences** — one at a time, with the file contents as the body:

```bash
curl -X POST http://<bridge-host>:8055/api/sequences/import \
  -H 'Content-Type: application/json' \
  --data @halloween-haunted-mansion.json
```

Or paste a public URL of the file (a gist, a raw repo file) to
`POST /api/sequences/import-url` with `{"url": "<https URL>"}`.
For Storm Night add `"allow_strobe": true` to that body, or the
import is rejected with an error naming the opt-in. The bridge
validates the document and stores it under a fresh id; the `id` in
the file is only a stable reference and is not kept.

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
