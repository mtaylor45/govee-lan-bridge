# Fourth of July content pack

Four sequences and two presets in red, white and blue. There is no
built-in July 4th scene, so these sequences carry the whole look
themselves — the two presets drive the palette directly instead of
through a scene.

## What it contains

| File | Sequence | Bars | What it does |
|---|---|---|---|
| `july4th-stars-and-stripes.json` | Stars and Stripes | 16 | Red/white/blue `chase`, then a `wipe` |
| `july4th-fireworks.json` | Fireworks Finale | 16 | `meteor` rockets, accent `flashes`, `comet` finale |
| `july4th-liberty-rainbow.json` | Liberty Rainbow | 16 | Smooth `rainbow`, then slow `breathing` |
| `july4th-sparklers.json` | Sparklers | 12 | White/blue `sparkle`, then warm `twinkle` |

`presets.json` holds two presets (Stars and Stripes / Fireworks
Finale) with the red/white/blue palette set directly in their
params — no `scene_id`, because no July 4th scene exists. The
playlist URIs are blank on purpose — pick your own playlist in the
UI after importing; the pattern, palette and parameters are the
part that ships.

## Strobe opt-in — read this before playing Fireworks Finale

`july4th-fireworks.json` is the one sequence in this pack that
flashes. Its middle step uses the `flashes` pattern with
`"params": {"strobe": true, "strobe_cap_hz": 4.0}` — an explicit
opt-in for the fireworks bursts, rate-capped at 4 Hz, and the
engine still degrades it to a pulse the moment beat lock is lost.
The other three sequences use no flashing pattern at all.

That opt-in matters at import time too: importing Fireworks Finale
from a URL (`POST /api/sequences/import-url`) is **rejected**
unless the request body also carries `"allow_strobe": true`.
Importing from a file (`POST /api/sequences/import`) accepts it as
written, because you are holding the file. If you would rather not
have the bursts, delete the `flashes` step (bars 8–12) or set
`"strobe": false` in its params before importing — the step then
renders as a pulse.

## What lights / scenes it suits

Any Govee lights the bridge can see — outdoor permanent lights and
strips on the house for the evening display, or indoor lights for
a cookout room. The meteor/comet steps suit a long run of lights
best (the rocket travels down the line); the rainbow and breathing
steps suit any grouping.

## How to import

**Sequences** — one at a time, with the file contents as the body:

```bash
curl -X POST http://<bridge-host>:8055/api/sequences/import \
  -H 'Content-Type: application/json' \
  --data @july4th-stars-and-stripes.json
```

Or paste a public URL of the file (a gist, a raw repo file) to
`POST /api/sequences/import-url` with `{"url": "<https URL>"}`.
For Fireworks Finale add `"allow_strobe": true` to that body, or
the import is rejected with an error naming the opt-in. The bridge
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
