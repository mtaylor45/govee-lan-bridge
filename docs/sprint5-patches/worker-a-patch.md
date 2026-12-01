# Sprint 5 bridge patch — Worker A (performance + latency + send-path robustness)

**Status:** spec only — NOT applied. Worker A was forbidden to edit
`bridge.py` or `static/index.html`; the coordinator applies this
file verbatim.

**Files it touches:** `bridge.py` (§1–§4) and `static/index.html`
(§5). It does not touch `music_sync.py` (already edited directly by
Worker A — adaptive FPS + `fps` / `fps_cap` / `frame_send_ms` in
`MusicSyncEngine.status()`), `emergency.py`, `preview.py`, `README.md`,
`tests/README.md`, `patterns.py`, Sprint 1 scope, or any other
worker's files.

**How to apply:** apply the blocks in order (§1 → §5). Every block
says exactly where it goes (function name + nearest existing code,
with line numbers from `bridge.py` / `static/index.html` as of
1 Dec 2026 — verify the anchor text, not just the number, before
pasting). Blocks marked `python-patch` / `html-patch` / `js-patch`
are the exact code to paste; nothing else in this file goes into
`bridge.py` or `static/index.html`.

**Verify after applying:**

```sh
python -m py_compile bridge.py
python3 -m unittest discover -s tests   # 400 pre-existing + 12 new
                                         # adaptive-fps tests in
                                         # tests/test_sprint5_adaptive_fps.py
                                         # + the 7 Sprint 5 bridge-patch
                                         # tests in
                                         # tests/test_sprint5_bridge_patch.py
                                         # (skipped until this patch lands)
```

**Why these blocks and no others:** the stop-path exposure is that
`udp_send` blocks on `recvfrom` up to its timeout waiting for a
reply, so the emergency stop's static frame waits out a 0.5 s
timeout per send (turn + colour per light) when a device never
replies — the stop blows its 1 s acceptance with devices present.
§1 adds a fire-and-forget option (default keeps today's behaviour
everywhere else); §2 uses it on the stop path only. The preview gap
is that `EffectEngine` exposes no `last_frame`, so the preview
falls through to idle while a candle/fireplace effect runs — §3
tracks it exactly the way `SceneEngine` does, §4 wires the one
line the Sprint 4 patch doc (§8) already anticipated. §5 surfaces
the new `fps` / `latency_ms` fields (already in
`MusicSyncEngine.status()`, see §6) in the music bar.

---

## §1 — `udp_send`: fire-and-forget option

**Where:** replace `udp_send()` in place (lines 87–99). Default
`wait_reply=True` — every existing call site behaves exactly as
today unless it opts in.

```python-patch
def udp_send(ip, payload, timeout=1.0, wait_reply=True):
    """Send a JSON command to a device over UDP and return any reply.

    ``wait_reply=False`` is fire-and-forget: the datagram is sent
    and the call returns immediately without waiting for a reply.
    Use it on the emergency-stop path, where waiting out a reply
    timeout per light would blow the stop's time budget when a
    device is unreachable. Every other caller keeps the default
    and waits for its reply exactly as before.
    """
    data = json.dumps(payload).encode("utf-8")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        sock.sendto(data, (ip, DEVICE_PORT))
        if not wait_reply:
            return None
        try:
            resp, _ = sock.recvfrom(4096)
            return json.loads(resp.decode("utf-8", errors="ignore"))
        except socket.timeout:
            return None
    finally:
        sock.close()
```

Contract notes:

- `wait_reply=True` (the default) is byte-for-byte the old
  behaviour: send, wait up to `timeout` for a reply, return the
  parsed reply or `None` on timeout.
- `wait_reply=False` returns `None` immediately after `sendto`;
  `recvfrom` is never called. The socket is still closed in the
  `finally`.
- No other call site changes: the probe in `api_devices_add`
  (`timeout=1.5`) and every control route still wait for their
  reply, so device reachability detection is untouched.

---

## §2 — `_emergency_static_frame`: fire-and-forget sends

**Where:** replace `_emergency_static_frame()` in place (lines
839–849). Only the two `udp_send` calls change (each gains
`wait_reply=False`); the turn-on-first order and the `try/except`
are unchanged.

```python-patch
def _emergency_static_frame(rgb):
    """Send one static colour to every known light (turn on first).
    Direct UDP — no engine threads involved. Fire-and-forget: the
    stop must land within 1 s even when a light never replies, so
    neither send waits for a reply."""
    with devices_lock:
        targets = list(devices.values())
    for d in targets:
        try:
            udp_send(d["ip"], cmd_turn(1), timeout=0.5, wait_reply=False)
            udp_send(d["ip"], cmd_color(*rgb), timeout=0.5, wait_reply=False)
        except Exception:
            pass
```

Contract notes:

- With no devices the function is a no-op, as before. With N
  silent devices it now returns in milliseconds instead of up to
  N seconds (two 0.5 s reply timeouts per light).
- The `timeout=0.5` argument is kept (it still bounds the
  `sendto` via `settimeout`, and keeps the call shape obvious);
  it no longer bounds anything in practice on this path.
- `emergency.py` needs no change: its 0.5 s budget for the static
  frame (`_STOP_TIMEOUT * 5`) now has huge headroom instead of
  being the thing that times out.

---

## §3 — `EffectEngine.last_frame` (the Sprint 4 preview gap)

**Where:** three small edits inside `EffectEngine` (lines
519–573), mirroring `SceneEngine.last_frame` (which already
tracks `self._last_frame` per device and exposes it as a
`last_frame` property).

### §3a — `__init__`: track the frame

**Where:** replace the `__init__` body (lines 522–525).

```python-patch
    def __init__(self, send_fn):
        self._send = send_fn          # send_fn(device_id, r, g, b)
        self._lock = threading.Lock()
        self._running = {}            # device_id -> {"effect": name, "stop": Event}
        self._last_frame = {}         # device_id -> (r, g, b) last sent
```

### §3b — `stop()`: drop the stopped device's frame

**Where:** replace `stop()` (lines 536–540). A stopped device
must not keep showing its last colour in the preview — the
bridge only reads the frame while `effects.status()` is
non-empty, and this keeps a partially-stopped set honest.

```python-patch
    def stop(self, device_id):
        with self._lock:
            entry = self._running.pop(device_id, None)
            self._last_frame.pop(device_id, None)
        if entry:
            entry["stop"].set()
```

(`stop_all()` needs no change: it clears `_running`; the
`_last_frame` entries belong to threads that are exiting, and
the bridge guards the tier on `effects.status()` being
non-empty, so stale entries are never read. `status()` is
unchanged.)

### §3c — `last_frame` property + record in `_run()`

**Where:** insert the property immediately after `status()`
(lines 548–550), and add the one recording line in `_run()`
(lines 552–561).

```python-patch
    @property
    def last_frame(self):
        """Copy of the last frame sent ({device_id: (r, g, b)})."""
        with self._lock:
            return dict(self._last_frame)

    def _run(self, device_id, effect, stop_evt):
        st = {}
        while not stop_evt.is_set():
            color = _effect_frame(effect, st)
            with self._lock:
                self._last_frame[device_id] = color
            try:
                self._send(device_id, *color)
            except Exception:
                pass
            stop_evt.wait(0.1)        # ~10 fps
```

Contract notes:

- The frame is recorded **before** the send, exactly like
  `SceneEngine._run` records `self._last_frame = dict(frame)`
  before its send loop — the preview shows what the engine
  intends, and a failed send does not leave the preview behind
  the engine's state.
- `last_frame` returns a copy (mutating the returned dict does
  not touch the engine's state), same as `SceneEngine`.
- No thread-lifecycle change: one flicker loop per device,
  ~10 fps, same as before.

---

## §4 — `_preview_frames`: the effects tier

**Where:** replace `_preview_frames()` in place (lines 912–941).
Only two things change: the docstring paragraph about effects,
and one new guarded tier. Everything else is byte-identical.
(This is the one line the Sprint 4 patch doc §8 anticipated:
"pass `_engine_last_frame(effects)` guarded by
`effects.status()` being non-empty".)

```python-patch
def _preview_frames():
    """Engine frames for the preview, highest priority first.

    Only a running engine counts — a stopped engine's last frame is
    stale (same rule as _current_frame). A show runs through the
    SequenceEngine, so the sequence frame is passed under both the
    "sequence" and the "show" keys. Effects report their frame via
    EffectEngine.last_frame (Sprint 5, §3), so the preview now
    shows candle/fireplace colours instead of falling through to
    idle while an effect runs.
    """
    frames = {"music_sync": {}, "sequence": {}, "show": {},
              "scene": {}, "effects": {}}
    try:
        if music_sync.status().get("running"):
            frames["music_sync"] = _engine_last_frame(music_sync)
    except Exception:
        pass
    try:
        if sequence_engine.status().get("running"):
            frames["sequence"] = _engine_last_frame(sequence_engine)
            frames["show"] = frames["sequence"]
    except Exception:
        pass
    try:
        if engine.status().get("active"):
            frames["scene"] = _engine_last_frame(engine)
    except Exception:
        pass
    try:
        if effects.status():
            frames["effects"] = _engine_last_frame(effects)
    except Exception:
        pass
    return frames
```

Contract notes:

- `preview.py` needs no change: it already handles the
  `"effects"` tier generically (source priority music_sync >
  sequence/show > scene > effects > idle) — it was only ever
  starved of a frame.
- While a per-light effect runs, `GET /api/preview` now reports
  `"source": "effects"` with the effect colours; with no effect
  running the tier is `{}` and the preview behaves exactly as
  before. The Sprint 4 doc's "render idle as unknown / effect
  running" guidance is now obsolete for this case.
- `_engine_last_frame()` needs no change: it already reads a
  `last_frame` property (falling back to `_last_frame`).

---

## §5 — UI latency / fps readout (music bar)

**Where:** two small edits in `static/index.html`. The fields
already exist in the API (`music_sync.status()` carries `fps`,
`fps_cap`, `latency_ms`, `frame_send_ms` — see §6); the UI just
has to show them. The music bar is the live surface: it is
polled every 5 s by `pollMusic()` and is already visible
whenever music sync is running.

### §5a — the element

**Where:** inside `<div id="musicbar">` (lines 844–848), after
the `#mb-beat` pill.

```html-patch
<div id="musicbar">
  <span id="mb-track">—</span>
  <span id="mb-beat" class="pill">○ No beat lock</span>
  <span id="mb-perf" class="pill" style="display:none"></span>
  <button id="mb-stop" onclick="musicSyncStop()">■ Stop</button>
</div>
```

### §5b — fill it in `pollMusic()`

**Where:** replace the `$("mb-beat").textContent = ...` block in
`pollMusic()` (lines 1473–1476). Only the perf lines are new;
the beat line is byte-identical.

```js-patch
      const beat = st.beat || {};
      $("mb-beat").textContent = beat.locked
        ? `● Beat locked · ${beat.bpm ? Math.round(beat.bpm)+" BPM" : ""} (${beat.source||"?"})`
        : "○ No beat lock";
      const perf = $("mb-perf");
      if(sync.running && sync.fps !== undefined){
        perf.style.display = "";
        perf.textContent = `${sync.fps} fps · ${sync.latency_ms} ms send`;
      } else perf.style.display = "none";
```

Contract notes:

- The readout shows only while music sync is running (it hides
  with the bar's other live state); when the engine is stopped
  the pill is hidden, not stale.
- `sync` here is `st.music_sync` from `GET /api/music/status`,
  already fetched by `pollMusic()` — no new request, no new
  polling interval.
- Format is deliberately terse for a phone held at the end of
  the driveway: `17.5 fps · 120 ms send`. `fps` is the measured
  achieved rate, `latency_ms` the rolling per-light send time.
- No change to the Spotify sync box (`#sync-status`): that box
  is about Spotify linkage, not the engine, and the music bar is
  where the live numbers belong.

---

## §6 — What needs NO bridge change (already wired)

- **`GET /api/status`, `GET /api/music/status`, and
  `GET /api/music-sync/status`:** all three return
  `music_sync.status()` verbatim, so the new `fps`, `fps_cap`,
  `latency_ms` (unchanged key) and `frame_send_ms` fields appear
  in all three responses with no route change. `latency_ms` was
  already there; `fps` / `fps_cap` / `frame_send_ms` are new
  keys from `music_sync.py` (Worker A, direct edit).
- **`emergency.py`:** unchanged. Its per-callable budgets and
  summary shape already do the right thing once the static frame
  stops waiting on replies (§2).
- **`preview.py`:** unchanged (see §4).

---

## §7 — What this patch intentionally does NOT change

- `music_sync.py`, `emergency.py`, `preview.py`, `patterns.py`,
  `README.md`, `tests/README.md`, Sprint 1 scope, and every
  other route, engine, store, and UI section. No new
  dependencies, no new env vars, no secrets.
- No UDP-layer redesign: no persistent socket, no batching, no
  async send queue. The fire-and-forget flag is the minimal fix
  for the stop path; the per-send reply wait stays everywhere
  else, including device probing (reachability detection is
  untouched).
- No change to the adaptive-FPS bounds: floor 15 fps, ceiling
  30 fps, step up 2.5 after 20 consecutive in-budget frames,
  step down 5 on any overrun — all in `music_sync.py`, not here.
- **Pre-existing duplication, noted not fixed:** `bridge.py`
  currently contains two `def api_scenes()` (the second,
  undecorated, shadows the name but the route still points at
  the first, decorated one), two `def api_scene_start()` (same
  pattern), and two `def api_status()` (lines 871 and 894 — the
  live route is the first, decorated one with the `layout` /
  `custom_scenes` / `preview` keys). This patch does not touch
  any of them; the coordinator may want a separate cleanup, but
  it is out of Sprint 5 Worker A scope and the live behaviour is
  the decorated first copy in each case.

---

## §8 — Contract decisions the other Sprint 5 workers must know

1. **Adaptive FPS is engine-local.** The cap lives in
   `MusicSyncEngine` (`fps_cap` in status, `effective_fps`
   property); there is no API to set it and no UI control for
   it. The UI only reads it.
2. **Measured fps vs cap:** `fps` is the achieved frame rate
   (EMA of inter-frame intervals); `fps_cap` is the ceiling the
   loop is currently allowed. On a slow link they diverge (cap
   15, achieved ~5–6); on a fast link the achieved rate chases
   the cap upward. A stopped engine reports `fps: 0.0`.
3. **`frame_send_ms` is an estimate** (per-light rolling send
   time × device count), not a per-frame stopwatch — use it to
   explain a low achieved fps, not as a precise measurement.
4. **The stop is fast even with dead lights**, but "fast" means
   the datagrams were *sent*, not acknowledged: a light that is
   genuinely unreachable still will not light. The emergency
   summary's `static_sent: true` means "sent", as before.
5. **Preview source priority is unchanged**
   (music_sync > sequence/show > scene > effects > idle) — the
   effects tier is now reachable instead of permanently empty.
