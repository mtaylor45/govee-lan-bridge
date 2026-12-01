"""patterns.py — shared pattern registry + renderer (Sprint 2, worker B).

Single source of truth for every light pattern in the app. Existing
patterns keep their current behaviour in their current engines
(``SceneEngine`` in bridge.py, ``MusicSyncEngine`` in music_sync.py);
this module adds nine new patterns usable in scenes, sequences AND
music sync, plus beat-aware re-implementations of the existing five
music-sync patterns and time-based re-implementations of the three
scene-only patterns, so the sequence/show engines get identical
behaviour to music sync without touching those engines.

Strobe safety (design section 8): ``strobe``, ``flashes`` and
``lightning`` are flashing patterns. They flash ONLY when the preset/
step opts in (``params["strobe"]``) AND the beat is locked; otherwise
``render_frame`` degrades them to a safe non-flashing rendering of the
same family. The flash rate is subdivided by beat and never exceeds
``min(params["strobe_cap_hz"], 8.0)`` Hz (default cap 4 Hz).
``scene_frame`` has no beat clock, so ``lightning`` there is soft
flashes only (dim, ~0.2 Hz average, never full-brightness).

Determinism: no global ``random`` state is used anywhere. Per-light
variation comes from smooth functions of time with per-device phases
derived from a small deterministic hash, so the same ``ctx`` always
renders the same frame — safe for tests and for crossfades.
"""

# ---------------------------------------------------------------------------
# SceneEngine delegation patch (for worker D — apply verbatim to bridge.py,
# in SceneEngine._frame, just before the "# fallback: slow fade" line):
#
#     if pattern in NEW_SCENE_PATTERNS:
#         from patterns import scene_frame
#         return scene_frame(pattern, palette, n, t, speed)
#
# with NEW_SCENE_PATTERNS = NEW_PATTERNS imported at the top of bridge.py
# alongside the other patterns import (worker D handles the import line).
# Keep the patch to those lines only.
# ---------------------------------------------------------------------------

import colorsys
import math

# Design section 8 — strobe safety. Defaults, not suggestions.
STROBE_DEFAULT_CAP_HZ = 4.0
STROBE_HARD_CAP_HZ = 8.0

# SceneEngine's five patterns (bridge.py SceneEngine._frame).
SCENE_PATTERNS = ("fade", "chase", "flicker", "sparkle", "pulse")
# MusicSyncEngine's five patterns (music_sync.py PATTERNS).
MUSIC_PATTERNS = ("pulse", "chase", "strobe", "flashes", "buildup")
# New patterns added in Sprint 2.
NEW_PATTERNS = ("meteor", "comet", "twinkle", "rainbow", "snowfall",
                "fire", "lightning", "wipe", "breathing")
# Alias used by the SceneEngine delegation patch in bridge.py.
NEW_SCENE_PATTERNS = NEW_PATTERNS
# Patterns that flash. Everything else must never produce a flash.
FLASHING_PATTERNS = ("strobe", "flashes", "lightning")

# Every valid pattern name for sequences: scene + music + new,
# de-duplicated ("pulse" and "chase" exist in both engines).
ALL_PATTERNS = tuple(dict.fromkeys(
    SCENE_PATTERNS + MUSIC_PATTERNS + NEW_PATTERNS))

PATTERN_DEFS = {
    "fade": {
        "description": "Slow crossfade looping through the palette.",
        "flashing": False, "beat_driven": False,
        "params": ["speed"],
    },
    "chase": {
        "description": "One lit step travels around the device order; "
                       "colour steps through the palette per beat.",
        "flashing": False, "beat_driven": True,
        "params": ["intensity", "speed", "brightness"],
    },
    "flicker": {
        "description": "Candle-like brightness dips on the palette.",
        "flashing": False, "beat_driven": False,
        "params": ["speed"],
    },
    "sparkle": {
        "description": "Calm base colour with occasional bright sparkles.",
        "flashing": False, "beat_driven": False,
        "params": ["speed"],
    },
    "pulse": {
        "description": "Brightness breathes with the beat / volume envelope.",
        "flashing": False, "beat_driven": True,
        "params": ["intensity", "speed", "brightness"],
    },
    "strobe": {
        "description": "Beat-triggered full-brightness flash. Opt-in only, "
                       "rate-capped (design section 8).",
        "flashing": True, "beat_driven": True,
        "params": ["intensity", "speed", "brightness",
                   "strobe", "strobe_cap_hz"],
    },
    "flashes": {
        "description": "Strong onsets only: sparse accent bursts.",
        "flashing": True, "beat_driven": True,
        "params": ["intensity", "speed", "brightness",
                   "strobe", "strobe_cap_hz"],
    },
    "buildup": {
        "description": "Intensity/speed ramp over N bars toward a drop.",
        "flashing": False, "beat_driven": True,
        "params": ["intensity", "speed", "brightness", "buildup_bars"],
    },
    "meteor": {
        "description": "A bright head travels around the device order "
                       "leaving a fading tail.",
        "flashing": False, "beat_driven": True,
        "params": ["intensity", "speed", "brightness"],
    },
    "comet": {
        "description": "Same as meteor: a bright head with a fading tail.",
        "flashing": False, "beat_driven": True,
        "params": ["intensity", "speed", "brightness"],
    },
    "twinkle": {
        "description": "Calm base colour with individual lights twinkling "
                       "up toward white and back — soft, never a flash.",
        "flashing": False, "beat_driven": False,
        "params": ["intensity", "speed", "brightness"],
    },
    "rainbow": {
        "description": "Smooth hue rotation travelling across the devices.",
        "flashing": False, "beat_driven": False,
        "params": ["intensity", "speed", "brightness"],
    },
    "snowfall": {
        "description": "Gentle white/blue flakes drifting over a dim base.",
        "flashing": False, "beat_driven": False,
        "params": ["intensity", "speed", "brightness"],
    },
    "fire": {
        "description": "Warm flickering flame — ember reds/oranges with "
                       "random per-light flare, palette-driven.",
        "flashing": False, "beat_driven": False,
        "params": ["intensity", "speed", "brightness"],
    },
    "lightning": {
        "description": "Occasional bright white-blue flashes on a dark "
                       "storm base. Flashing pattern — opt-in only, "
                       "rate-capped (design section 8).",
        "flashing": True, "beat_driven": True,
        "params": ["intensity", "speed", "brightness",
                   "strobe", "strobe_cap_hz"],
    },
    "wipe": {
        "description": "A colour gradient sweeps across the device order "
                       "and back.",
        "flashing": False, "beat_driven": False,
        "params": ["intensity", "speed", "brightness"],
    },
    "breathing": {
        "description": "Slow, deep brightness breathing through the "
                       "palette — slower and deeper than pulse.",
        "flashing": False, "beat_driven": False,
        "params": ["intensity", "speed", "brightness"],
    },
}

__all__ = [
    "PATTERN_DEFS", "NEW_PATTERNS", "NEW_SCENE_PATTERNS",
    "FLASHING_PATTERNS", "SCENE_PATTERNS", "MUSIC_PATTERNS",
    "ALL_PATTERNS", "STROBE_DEFAULT_CAP_HZ", "STROBE_HARD_CAP_HZ",
    "is_flashing", "effective_flash_hz",
    "render_frame", "scene_frame",
]


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _clamp01(x):
    return 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)


def _clamp255(x):
    return 0 if x < 0 else (255 if x > 255 else x)


def _lerp(a, b, t):
    """Linear interpolation between two (r, g, b) colours -> ints."""
    t = _clamp01(t)
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _scale(col, f):
    return tuple(_clamp255(int(c * f)) for c in col)


def _smooth(t):
    """Smoothstep easing, 0..1 -> 0..1."""
    t = _clamp01(t)
    return t * t * (3 - 2 * t)


def _hash01(*seeds):
    """Deterministic pseudo-random float in [0, 1) from integer seeds.

    Integer-mix hash — no global random state, same seeds always give
    the same value, which keeps every pattern reproducible frame to
    frame and test to test.
    """
    x = 0x9E3779B97F4A7C15
    for s in seeds:
        x ^= (int(s) + 0x9E3779B97F4A7C15 + ((x << 6) & 0xFFFFFFFFFFFFFFFF)
              + (x >> 2)) & 0xFFFFFFFFFFFFFFFF
        x = (x * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
        x ^= x >> 27
    return ((x ^ (x >> 33)) % 1000003) / 1000003.0


def _no_white_flash(col):
    """Belt-and-braces: a non-flashing pattern must never emit a
    full-white frame. If all three channels are near full, scale the
    colour down so its brightest channel is 240."""
    if min(col) > 240:
        f = 240.0 / max(col)
        return tuple(int(c * f) for c in col)
    return tuple(int(c) for c in col)


def _clean_palette(palette):
    pal = [tuple(_clamp255(int(c)) for c in col) for col in (palette or [])]
    return pal or [(255, 255, 255)]


# ---------------------------------------------------------------------------
# strobe safety (design section 8)
# ---------------------------------------------------------------------------

def is_flashing(name):
    """True exactly for the flashing patterns (strobe/flashes/lightning)."""
    return name in FLASHING_PATTERNS


def _strobe_cap_hz(params):
    """Configured cap, clamped to the hard cap. Never above 8 Hz."""
    try:
        cap = float((params or {}).get("strobe_cap_hz",
                                       STROBE_DEFAULT_CAP_HZ))
    except (TypeError, ValueError):
        cap = STROBE_DEFAULT_CAP_HZ
    return max(0.5, min(STROBE_HARD_CAP_HZ, cap))


def _flash_allowed(pattern, params, beat_locked):
    """A flashing pattern fires only when opted in AND beat-locked.

    The beat-lock half is enforced at render time (``render_frame``
    degrades when unlocked); ``effective_flash_hz`` covers the opt-in
    half for pre-flight display.
    """
    return (pattern in FLASHING_PATTERNS
            and bool((params or {}).get("strobe"))
            and bool(beat_locked))


def _strobe_subdivision(bpm, params):
    """Flash on every Nth beat so the flash rate stays under the cap."""
    if not bpm:
        return 1
    bps = bpm / 60.0
    cap = _strobe_cap_hz(params)
    if bps <= cap:
        return 1
    return max(1, math.ceil(bps / cap))


def effective_flash_hz(pattern, bpm, params):
    """Flash rate in Hz after beat subdivision — never above the cap.

    Mirrors ``MusicSyncEngine._effective_flash_hz``: 0.0 when flashing
    is not allowed (pattern is not a flashing pattern, strobe is not
    opted in, or there is no BPM). Beat lock is enforced separately
    at render time — ``render_frame`` degrades to a safe rendering
    the moment lock is lost, so this is the rate *if* locked.
    """
    if pattern not in FLASHING_PATTERNS:
        return 0.0
    if not bool((params or {}).get("strobe")):
        return 0.0
    if not bpm:
        return 0.0
    bps = bpm / 60.0
    cap = _strobe_cap_hz(params)
    if bps <= cap:
        return round(bps, 2)
    n = math.ceil(bps / cap)
    return round(bps / n, 2)


# ---------------------------------------------------------------------------
# render_frame — per-device frames for sequences / music sync
# ---------------------------------------------------------------------------

def _ctx(ctx):
    """Normalise the render context dict, filling in defaults."""
    ctx = dict(ctx or {})
    try:
        t = float(ctx.get("t", 0.0))
    except (TypeError, ValueError):
        t = 0.0
    beat_idx = ctx.get("beat_idx")
    try:
        beat_idx = None if beat_idx is None else int(beat_idx)
    except (TypeError, ValueError):
        beat_idx = None
    try:
        phase = _clamp01(float(ctx.get("phase", 0.0)))
    except (TypeError, ValueError):
        phase = 0.0
    try:
        bpm = ctx.get("bpm")
        bpm = None if bpm is None else float(bpm)
    except (TypeError, ValueError):
        bpm = None
    try:
        intensity = _clamp01(float(ctx.get("intensity", 0.8)))
    except (TypeError, ValueError):
        intensity = 0.8
    try:
        speed = max(0.2, min(2.0, float(ctx.get("speed", 1.0))))
    except (TypeError, ValueError):
        speed = 1.0
    try:
        brightness = _clamp01(float(ctx.get("brightness", 1.0)))
    except (TypeError, ValueError):
        brightness = 1.0
    return {
        "t": t,
        "beat_idx": beat_idx,
        "phase": phase,
        "bpm": bpm,
        "intensity": intensity,
        "speed": speed,
        "brightness": brightness,
        "beat_locked": bool(ctx.get("beat_locked", False)),
        "params": dict(ctx.get("params") or {}),
    }


def render_frame(pattern, palette, device_ids, ctx):
    """Render one frame for every device.

    ``pattern`` — any name in :data:`ALL_PATTERNS` (ValueError otherwise).
    ``palette`` — non-empty list of (r, g, b) tuples.
    ``device_ids`` — list of device ids; the returned dict has exactly
    these keys.
    ``ctx`` — dict with keys ``t`` (float seconds, wall time),
    ``beat_idx`` (int or None), ``phase`` (0..1 within the current
    beat), ``bpm`` (float or None), ``intensity`` (0..1), ``speed``
    (0.2..2.0), ``brightness`` (0..1), ``beat_locked`` (bool) and
    ``params`` (dict, may contain ``"strobe"`` bool and
    ``"strobe_cap_hz"`` float).

    Never raises for a valid pattern. ``pulse`` and ``chase`` resolve
    to the beat-aware music-sync-style versions (time-based when there
    is no beat lock); ``fade``/``flicker``/``sparkle`` use the
    SceneEngine time-based semantics.
    """
    if pattern not in ALL_PATTERNS:
        raise ValueError("unknown pattern: %s" % pattern)
    pal = _clean_palette(palette)
    devices = list(device_ids or [])
    c = _ctx(ctx)
    if not devices:
        return {}

    if pattern == "pulse":
        return _pulse_frame(pal, devices, c)
    if pattern == "chase":
        return _chase_frame(pal, devices, c)
    if pattern == "strobe":
        return _strobe_frame(pal, devices, c)
    if pattern == "flashes":
        return _flashes_frame(pal, devices, c)
    if pattern == "buildup":
        return _buildup_frame(pal, devices, c)
    if pattern == "fade":
        return _fade_frame(pal, devices, c)
    if pattern == "flicker":
        return _flicker_frame(pal, devices, c)
    if pattern == "sparkle":
        return _sparkle_frame(pal, devices, c)
    if pattern in ("meteor", "comet"):
        return _meteor_frame(pal, devices, c)
    if pattern == "twinkle":
        return _twinkle_frame(pal, devices, c)
    if pattern == "rainbow":
        return _rainbow_frame(pal, devices, c)
    if pattern == "snowfall":
        return _snowfall_frame(pal, devices, c)
    if pattern == "fire":
        return _fire_frame(pal, devices, c)
    if pattern == "lightning":
        return _lightning_frame(pal, devices, c)
    if pattern == "wipe":
        return _wipe_frame(pal, devices, c)
    if pattern == "breathing":
        return _breathing_frame(pal, devices, c)
    raise ValueError("unknown pattern: %s" % pattern)  # pragma: no cover


# -- beat-aware versions of the music-sync patterns (same maths as
#    MusicSyncEngine; the volume envelope / accent rules fall back to
#    the BeatClock "Option C" stand-ins — env = 1 - phase, every 4th
#    beat is an accent — because render_frame gets no live clock). --

def _pulse_frame(pal, devices, c):
    n = len(pal)
    out = {}
    if c["beat_locked"] and c["beat_idx"] is not None:
        env = 1.0 - c["phase"]  # Option C envelope: attack on the beat
        for i, dev in enumerate(devices):
            col = pal[i % n]
            ph = (env + 0.25 * math.sin(c["t"] * 0.7 + i * 1.3)) / 1.25
            level = (0.45 + 0.55 * max(0.0, min(1.0, ph))) * c["intensity"]
            out[dev] = tuple(int(v * c["brightness"] * level) for v in col)
        return out
    # No beat lock: slow time-based breathing on the same shape.
    for i, dev in enumerate(devices):
        col = pal[i % n]
        ph = _smooth((math.sin(c["t"] * 1.4 * c["speed"] + i * 0.9) + 1) / 2)
        level = (0.45 + 0.55 * ph) * c["intensity"]
        out[dev] = tuple(int(v * c["brightness"] * level) for v in col)
    return out


def _chase_frame(pal, devices, c):
    n = len(pal)
    N = len(devices)
    out = {}
    if c["beat_locked"] and c["beat_idx"] is not None:
        active = c["beat_idx"] % N
        col = pal[c["beat_idx"] % n]
        for i, dev in enumerate(devices):
            if i == active:
                level = c["brightness"] * (0.65 + 0.35 * (1.0 - c["phase"])) \
                    * c["intensity"]
                out[dev] = tuple(int(v * max(0.15, level)) for v in col)
            else:
                out[dev] = tuple(int(v * c["brightness"] * 0.10)
                                 for v in col)
        return out
    step = int(c["t"] * 1.5 * c["speed"])
    active = step % N
    col = pal[step % n]
    phase = (c["t"] * 1.5 * c["speed"]) % 1.0
    for i, dev in enumerate(devices):
        if i == active:
            level = c["brightness"] * (0.65 + 0.35 * (1.0 - phase)) \
                * c["intensity"]
            out[dev] = tuple(int(v * max(0.15, level)) for v in col)
        else:
            out[dev] = tuple(int(v * c["brightness"] * 0.10) for v in col)
    return out


def _strobe_frame(pal, devices, c):
    if not _flash_allowed("strobe", c["params"], c["beat_locked"]):
        # Strobe not opted in, or beat lock lost: fall back to pulse.
        return _pulse_frame(pal, devices, c)
    n = len(pal)
    sub = _strobe_subdivision(c["bpm"], c["params"])
    flash = (c["beat_idx"] % sub == 0) and c["phase"] < 0.18
    col = pal[c["beat_idx"] % n]
    out = {}
    for dev in devices:
        if flash:
            out[dev] = tuple(
                int(min(255, v + (255 - v) * 0.7)
                    * c["brightness"] * c["intensity"])
                for v in col)
        else:
            out[dev] = tuple(int(v * c["brightness"] * 0.08) for v in col)
    return out


def _flashes_frame(pal, devices, c):
    if not _flash_allowed("flashes", c["params"], c["beat_locked"]):
        # Flashes not opted in, or beat lock lost: fall back to pulse.
        return _pulse_frame(pal, devices, c)
    accent = (c["beat_idx"] % 4 == 0)  # Option C accent rule
    base = _pulse_frame(pal, devices, dict(c, intensity=c["intensity"] * 0.7))
    if not accent or c["phase"] > 0.25:
        return base
    col = pal[(c["beat_idx"] + 1) % len(pal)]
    return {dev: tuple(
        int(min(255, v + (255 - v) * 0.8) * c["brightness"] * c["intensity"])
        for v in col) for dev in devices}


def _buildup_frame(pal, devices, c):
    n = len(pal)
    N = len(devices)
    params = c["params"]
    bars = max(1, int(params.get("buildup_bars", 4)))
    if c["beat_locked"] and c["beat_idx"] is not None:
        window = bars * 4  # beats per buildup (4/4)
        rel = c["beat_idx"] % window
        pal_idx = (c["beat_idx"] // window) % n
        if rel == 0 and c["beat_idx"] > 0:
            # Drop: flash + palette shift, then a new buildup starts.
            col = pal[pal_idx]
            return {dev: tuple(int(min(255, v * 1.2) * c["brightness"])
                               for v in col) for dev in devices}
        progress = rel / window
        ramp = 0.3 + 0.7 * progress
        col = pal[(pal_idx + rel // 4) % n]
        out = {}
        for i, dev in enumerate(devices):
            step = (c["beat_idx"] + i) % N
            level = c["brightness"] * ramp * c["intensity"] \
                * (0.7 + 0.3 * (1.0 - c["phase"]))
            if i == step % N:
                out[dev] = tuple(int(v * max(0.2, level)) for v in col)
            else:
                out[dev] = tuple(int(v * c["brightness"] * ramp * 0.25)
                                 for v in col)
        return out
    # No beat lock: slow ramp on a 120 BPM assumption (2 s per bar).
    window_sec = bars * 2.0
    cyc = c["t"] % window_sec
    progress = cyc / window_sec
    ramp = 0.3 + 0.7 * progress
    col = pal[int(cyc / 2.0) % n]
    active = int(c["t"] * 2 * c["speed"]) % N
    out = {}
    for i, dev in enumerate(devices):
        level = c["brightness"] * ramp * c["intensity"]
        if i == active:
            out[dev] = tuple(int(v * max(0.2, level)) for v in col)
        else:
            out[dev] = tuple(int(v * c["brightness"] * ramp * 0.25)
                             for v in col)
    return out


# -- time-based versions of the scene patterns (SceneEngine semantics;
#    per-device phase offset mirrors SceneEngine._run: t + i/N). --

def _fade_frame(pal, devices, c):
    n = len(pal)
    N = len(devices)
    level = c["brightness"] * (0.6 + 0.4 * c["intensity"])
    out = {}
    for i, dev in enumerate(devices):
        t = c["t"] + i / max(1, N)
        pos = (t * 0.5) % n
        i0 = int(pos) % n
        frac = _smooth(pos - int(pos))
        out[dev] = tuple(int(v * level)
                         for v in _lerp(pal[i0], pal[(i0 + 1) % n], frac))
    return out


def _flicker_frame(pal, devices, c):
    n = len(pal)
    N = len(devices)
    level = c["brightness"]
    out = {}
    for i, dev in enumerate(devices):
        t = c["t"] + i / max(1, N)
        base = pal[int(t * 0.7) % n]
        bucket = int(t * 5)
        dip = 0.55 + 0.45 * _hash01(i, bucket, 3)
        jitter = (_hash01(i, bucket, 7) - 0.5) * 28
        out[dev] = tuple(_clamp255(int(v * dip * level + jitter))
                         for v in base)
    return out


def _sparkle_frame(pal, devices, c):
    N = len(devices)
    level = c["brightness"] * (0.6 + 0.4 * c["intensity"])
    out = {}
    for i, dev in enumerate(devices):
        t = c["t"] + i / max(1, N)
        bucket = int(t * 8)
        if _hash01(i, bucket, 5) < 0.12:
            out[dev] = tuple(int(v * level) for v in pal[-1])
        else:
            shimmer = 0.85 + 0.15 * _hash01(i, bucket, 11)
            out[dev] = tuple(int(v * shimmer * level) for v in pal[0])
    return out


# -- the nine new patterns. All smooth unless noted; all accept
#    speed/intensity via ctx. --

def _meteor_frame(pal, devices, c):
    n = len(pal)
    N = len(devices)
    if c["beat_locked"] and c["beat_idx"] is not None:
        head = ((c["beat_idx"] + c["phase"]) * c["speed"]) % N
    else:
        head = (c["t"] * 1.2 * c["speed"]) % N
    col = pal[int(head) % n]
    out = {}
    for i, dev in enumerate(devices):
        d = (head - i) % N
        tail = math.exp(-d / 1.6)  # 1 at the head, ~0.15 three back
        dim = tuple(int(v * 0.08 * c["brightness"]) for v in pal[i % n])
        bright = tuple(int(v * c["brightness"] * c["intensity"])
                       for v in col)
        out[dev] = _no_white_flash(_lerp(dim, bright, tail))
    return out


def _twinkle_frame(pal, devices, c):
    n = len(pal)
    out = {}
    for i, dev in enumerate(devices):
        freq = 0.25 + 0.45 * _hash01(i, 11)
        ph = _hash01(i, 23) * 2 * math.pi
        amp = 0.20 + 0.30 * _hash01(i, 37)
        tw = (0.5 + 0.5 * math.sin(2 * math.pi * freq * c["t"] * c["speed"]
                                   + ph)) ** 2
        level = (0.45 + amp * tw) * c["intensity"]
        col = _lerp(pal[i % n], (255, 255, 255), 0.45 * tw)
        out[dev] = _no_white_flash(
            tuple(int(v * c["brightness"] * level) for v in col))
    return out


def _rainbow_frame(pal, devices, c):
    # Palette is not stepped: smooth HSV rotation travelling across
    # the devices (the palette only sets the mood via PATTERN_DEFS).
    del pal
    N = len(devices)
    level = (0.55 + 0.45 * c["intensity"]) * c["brightness"]
    out = {}
    for i, dev in enumerate(devices):
        hue = ((c["t"] * 0.06 * c["speed"]) + i / max(1, N)) % 1.0
        r, g, b = colorsys.hsv_to_rgb(hue, 0.95, 1.0)
        out[dev] = _no_white_flash(
            (int(r * 255 * level), int(g * 255 * level),
             int(b * 255 * level)))
    return out


def _snowfall_frame(pal, devices, c):
    n = len(pal)
    out = {}
    for i, dev in enumerate(devices):
        period = 5.0 + 4.0 * _hash01(i, 5)
        off = _hash01(i, 9) * period
        frac = ((c["t"] * c["speed"] + off) / period) % 1.0
        bump = 0.0
        if frac < 0.35:
            bump = math.sin(math.pi * frac / 0.35) ** 2
        level = (0.22 + 0.60 * bump) * c["intensity"]
        col = _lerp(pal[i % n], (205, 225, 255), 0.8 * bump)
        out[dev] = _no_white_flash(
            tuple(int(v * c["brightness"] * level) for v in col))
    return out


def _fire_frame(pal, devices, c):
    n = len(pal)
    out = {}
    hot = pal[-1] if n > 1 else (255, 190, 80)
    for i, dev in enumerate(devices):
        p1 = _hash01(i, 3) * 2 * math.pi
        p2 = _hash01(i, 17) * 2 * math.pi
        lvl = 0.55 + 0.22 * math.sin(2 * math.pi * 1.1 * c["t"] * c["speed"]
                                     + p1) \
            + 0.13 * math.sin(2 * math.pi * 3.3 * c["t"] * c["speed"] + p2)
        lvl = max(0.25, min(1.0, lvl))
        col = _lerp(pal[0], hot, lvl)
        out[dev] = _no_white_flash(tuple(
            int(v * c["brightness"] * lvl * (0.55 + 0.45 * c["intensity"]))
            for v in col))
    return out


def _lightning_frame(pal, devices, c):
    n = len(pal)
    if not _flash_allowed("lightning", c["params"], c["beat_locked"]):
        # Safe mode: dim storm base with a slow swell, no flashes at all.
        out = {}
        for i, dev in enumerate(devices):
            swell = 0.13 + 0.05 * math.sin(c["t"] * 0.5 * c["speed"] + i)
            out[dev] = tuple(int(v * c["brightness"] * swell)
                             for v in pal[i % n])
        return out
    sub = _strobe_subdivision(c["bpm"], c["params"])
    flash = (c["beat_idx"] is not None
             and (c["beat_idx"] % sub == 0) and c["phase"] < 0.18)
    col = pal[c["beat_idx"] % n]
    out = {}
    for dev in devices:
        if flash:
            out[dev] = tuple(
                int(min(255, v + (255 - v) * 0.7)
                    * c["brightness"] * c["intensity"])
                for v in col)
        else:
            out[dev] = tuple(int(v * c["brightness"] * 0.08) for v in col)
    return out


def _wipe_frame(pal, devices, c):
    n = len(pal)
    N = len(devices)
    cyc = (c["t"] * 0.25 * c["speed"]) % 2.0
    tri = cyc if cyc <= 1.0 else 2.0 - cyc  # 0 -> 1 -> 0, sweep and back
    level = (0.55 + 0.45 * c["intensity"]) * c["brightness"]
    out = {}
    for i, dev in enumerate(devices):
        x = i / max(1, N - 1) if N > 1 else 0.0
        u = (x - tri) % 1.0
        pos = u * n
        i0 = int(pos) % n
        frac = _smooth(pos - int(pos))
        col = _lerp(pal[i0], pal[(i0 + 1) % n], frac)
        out[dev] = _no_white_flash(tuple(int(v * level) for v in col))
    return out


def _breathing_frame(pal, devices, c):
    n = len(pal)
    out = {}
    for i, dev in enumerate(devices):
        s = _smooth((math.sin(c["t"] * 1.1 * c["speed"] + i * 0.6) + 1) / 2)
        col = _lerp(pal[0], pal[-1], s)
        dim = 0.22 + 0.78 * s
        out[dev] = _no_white_flash(tuple(
            int(v * c["brightness"] * dim * (0.5 + 0.5 * c["intensity"]))
            for v in col))
    return out


# ---------------------------------------------------------------------------
# scene_frame — single-colour version for the time-based SceneEngine.
# Same call shape as SceneEngine._frame: palette list, n = len(palette),
# t = time + per-device phase offset, speed. Only the nine new patterns
# are handled here (ValueError for anything else — the SceneEngine
# keeps handling its own five).
# ---------------------------------------------------------------------------

def scene_frame(pattern, palette, n, t, speed):
    """Single (r, g, b) colour for one device at time ``t``.

    ``t`` already includes the per-device phase offset (as in
    ``SceneEngine._run``), so a function of ``t`` alone produces the
    travelling / rolling effect across devices. ``lightning`` here
    renders occasional SOFT flashes only (dim, ~0.2 Hz average, never
    full-brightness) — there is no beat clock in the scene engine.
    """
    if pattern not in NEW_PATTERNS:
        raise ValueError("scene_frame only handles new patterns: %s"
                         % pattern)
    pal = _clean_palette(palette)
    n = max(1, int(n) if n else len(pal))
    n = min(n, len(pal))
    try:
        t = float(t)
    except (TypeError, ValueError):
        t = 0.0
    try:
        speed = max(0.2, min(2.0, float(speed)))
    except (TypeError, ValueError):
        speed = 1.0

    if pattern in ("meteor", "comet"):
        # Travelling head: a brightness pulse in time; the per-device
        # phase offsets turn it into a head moving across the devices.
        cyc = (t * speed) % 1.0
        level = 0.12 + 0.88 * max(0.0, math.cos(2 * math.pi * cyc)) ** 3
        col = pal[int(t * speed) % n]
        return _no_white_flash(tuple(int(v * level) for v in col))
    if pattern == "twinkle":
        tw = (0.5 + 0.5 * math.sin(2 * math.pi * t * 0.4 * speed)) ** 2
        level = 0.50 + 0.35 * tw
        col = _lerp(pal[0], (255, 255, 255), 0.40 * tw)
        return _no_white_flash(tuple(int(v * level) for v in col))
    if pattern == "rainbow":
        hue = (t * 0.05 * speed) % 1.0
        r, g, b = colorsys.hsv_to_rgb(hue, 0.95, 1.0)
        return (int(r * 255), int(g * 255), int(b * 255))
    if pattern == "snowfall":
        frac = (t * 0.15 * speed) % 1.0
        bump = 0.0
        if frac < 0.35:
            bump = math.sin(math.pi * frac / 0.35) ** 2
        level = 0.25 + 0.55 * bump
        col = _lerp(pal[0], (205, 225, 255), 0.8 * bump)
        return _no_white_flash(tuple(int(v * level) for v in col))
    if pattern == "fire":
        lvl = 0.55 + 0.22 * math.sin(2 * math.pi * 1.1 * t * speed) \
            + 0.13 * math.sin(2 * math.pi * 3.3 * t * speed + 1.3)
        lvl = max(0.25, min(1.0, lvl))
        hot = pal[-1] if n > 1 else (255, 190, 80)
        col = _lerp(pal[0], hot, lvl)
        return _no_white_flash(tuple(int(v * lvl) for v in col))
    if pattern == "lightning":
        # Soft flashes only: 0.5 s buckets, ~10% flash, peak 0.75 of a
        # capped (170, 190, 230) — ~0.2 flashes/s average, never white.
        bucket = int(t * 2)
        frac = t * 2 - bucket
        dim = tuple(int(v * 0.12) for v in pal[0])
        if _hash01(bucket, 7) < 0.10:
            flash = 0.75 * math.exp(-frac * 6.0)
            return _lerp(dim, (170, 190, 230), flash / 0.75)
        return dim
    if pattern == "wipe":
        cyc = (t * 0.25 * speed) % 2.0
        tri = cyc if cyc <= 1.0 else 2.0 - cyc
        pos = tri * n
        i0 = int(pos) % n
        frac = _smooth(pos - int(pos))
        return _no_white_flash(_lerp(pal[i0], pal[(i0 + 1) % n], frac))
    if pattern == "breathing":
        s = _smooth((math.sin(t * 1.1 * speed) + 1) / 2)
        col = _lerp(pal[0], pal[-1], s)
        dim = 0.22 + 0.78 * s
        return _no_white_flash(tuple(int(v * dim) for v in col))
    raise ValueError("unknown pattern: %s" % pattern)  # pragma: no cover
