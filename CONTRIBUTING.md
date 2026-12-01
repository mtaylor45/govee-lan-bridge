# Contributing to Govee Hue — LAN Light Control

Thanks for helping. This is a small, hobbyist open-source project: a
Flask bridge that drives Govee lights over the local LAN API, with
Music Assistant-driven music sync.

## Running it locally

```bash
pip install -r requirements.txt
python3 bridge.py
# open http://127.0.0.1:8055/
```

No Govee lights are needed to work on the UI or the API — the bridge
starts with zero devices and everything degrades gracefully. For the
Docker stack (bridge + Music Assistant), see the README's
Docker-first quickstart.

## Ground rules

- **No secrets, ever.** Tokens, client secrets and API keys live in
  `data/` (gitignored) or environment variables — never in code, docs
  or commit messages. If you spot one, say so before pushing.
- **Local-first.** The bridge talks to lights over the LAN (UDP) and
  to Music Assistant over the LAN (websocket). Nothing phones home.
- **No exclusions.** Rooms and zones never exclude lights — a light
  can belong to any combination, and the user decides.
- **Honest limits.** Spotify closed its audio-analysis API to new
  apps, so the bridge derives the beat itself (see
  `docs/music-sync-design.md`). Don't claim a beat comes from
  Spotify or Music Assistant — neither exposes one.
- **Strobe safety.** Strobe patterns are opt-in, capped at 4 Hz by
  default and 8 Hz hard in the engine, and auto-disable when beat
  lock is lost. Don't weaken those caps.

## Style

- Python 3.12, standard library first; new dependencies need a
  reason (and a line in `requirements.txt`).
- Keep the Flask API backwards compatible — the PWA caches the app
  shell, so breaking an endpoint strands installed clients.
- Small, focused pull requests with a sentence on what you tested
  (e.g. `python3 -m py_compile bridge.py`, or a live run against
  real lights).
