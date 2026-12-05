"""MusicSyncEngine — beat-driven light shows (design §7, §8).

Runs beside :class:`SceneEngine` and :class:`EffectEngine` with the
same hand-off rules: starting music sync stops any running scene and
per-light effects, and starting a scene/effect (or a manual
power/colour change) stops music sync. The bridge enforces both
directions in its routes; this engine only owns its own loop.

Patterns (all driven by the beat clock + volume envelope):

* ``pulse``   — brightness follows the volume envelope, per-light
  phase offsets so it breathes instead of blinking.
* ``chase``   — each beat advances one step around the room/zone
  order; colour steps through the palette per beat.
* ``strobe``  — beat-triggered full-brightness flash. Opt-in per
  preset, default cap 4 Hz, hard cap 8 Hz enforced in the engine,
  auto-disabled the moment beat lock is lost (design §8).
* ``flashes`` — strong onsets only: sparse accent bursts, distinct
  from strobe.
* ``buildup`` — intensity/speed ramp over N bars toward a drop
  (flash + palette shift).

Latency: Govee LAN commands cost ~10–30 ms per light, sent
sequentially, so a 6-light frame costs ~60–180 ms. The engine
measures its own send time (rolling average) and evaluates the beat
phase ``latency`` ahead of wall time, so the light lands on the
beat instead of after it. Frame rate is adaptive (Sprint 5): the
cap starts at the historical ~15 fps floor and steps up toward
30 fps only while frames consistently finish well inside budget,
stepping back down immediately on any overrun — so a single light
on a slow link behaves exactly as it always did, and a fast link
gets a smoother show. Unchanged frames are not re-sent.

When there is no beat lock (paused, buffering, unknown track) the
engine falls back to a slow ambient fade through the palette — the
lights never freeze or go dark, and strobe/flashes stay off.
"""

import math
import threading
import time

from patterns import NEW_PATTERNS, render_frame

# Design §8 — strobe safety. Defaults, not suggestions.
STROBE_DEFAULT_CAP_HZ = 4.0
STROBE_HARD_CAP_HZ = 8.0

PATTERNS = ("pulse", "chase", "strobe", "flashes", "buildup") \
    + tuple(NEW_PATTERNS)

# Named palettes (v1.1.7). SYNC_PALETTES is the original built-in set;
# HOGWARTS_PALETTES is the Christmas at Hogwarts collection
# (docs/christmas-at-hogwarts.md) — eight core scenes + four house
# palettes, values verbatim from that handoff (sRGB design targets;
# perceived LED colours may need calibration). Hufflepuff's near-black
# #211C16 is intentional: dimmed/unlit areas, not black emitted light.
SYNC_PALETTES = {
    "Miami": ["#ff5fa2", "#00e5c0", "#ffd166", "#7c5cff"],
    "Nebula": ["#7c5cff", "#00d4ff", "#ff5fa2", "#2a1a5e"],
    "Sunset": ["#ff7b00", "#ffb000", "#ff5f6d", "#7c3aed"],
    "Ocean": ["#00d4ff", "#0077ff", "#00ffcc", "#003366"],
    "Party": ["#ff0000", "#00ff00", "#0000ff", "#ff00ff", "#ffff00"],
}
HOGWARTS_PALETTES = {
    "Great Hall": ["#821821", "#16543A", "#D4AF37", "#FFC879", "#FFF0CF"],
    "Hedwig's Flight": ["#121C50", "#4245A8", "#8D64CF",
                        "#A9D8F5", "#F1F5FF"],
    "Winter at Hogwarts": ["#173F68", "#498AB9", "#9AD6ED",
                           "#CCDCEB", "#F4FAFF"],
    "Gryffindor Christmas": ["#650F20", "#A32638", "#C38A28",
                             "#ECA44A", "#FFD6A0"],
    "Yule Ball": ["#25265C", "#53478F", "#9E88C8", "#B9D4E8", "#F6F0FF"],
    "Forbidden Forest": ["#10382C", "#1D684F", "#438772",
                         "#497888", "#CFB56A"],
    "Spellbound": ["#5727A3", "#9852D4", "#30B9C4", "#F2C052", "#F8F5FF"],
    "Christmas Eve": ["#66251B", "#AC5425", "#E49A40", "#FFC777", "#FFE8BF"],
    "House Gryffindor": ["#740E20", "#AD2439", "#D3A625", "#FFD77D"],
    "House Slytherin": ["#103D2B", "#236B49", "#A8B5BB", "#E0E7E9"],
    "House Ravenclaw": ["#102650", "#284D8B", "#A47542", "#D2AA71"],
    "House Hufflepuff": ["#211C16", "#8D6521", "#E6B422", "#FFE39A"],
}
ALL_PALETTES = {**SYNC_PALETTES, **HOGWARTS_PALETTES}


def _hex_to_rgb(h):
    n = int(str(h).lstrip("#"), 16)
    return ((n >> 16) & 255, (n >> 8) & 255, n & 255)


def palette_hex(name):
    """Hex list for a palette name (case-insensitive), or None."""
    if not isinstance(name, str):
        return None
    key = next((k for k in ALL_PALETTES
                if k.lower() == name.strip().lower()), None)
    return list(ALL_PALETTES[key]) if key else None


def resolve_palette(value):
    """A palette value -> list of (r, g, b) tuples, or None.

    Accepts a palette name ("Great Hall", case-insensitive), a list
    of hex colours, or None. "auto" is not a palette name and
    resolves to None — callers fall back to their default (Party for
    Auto-DJ). Invalid entries are skipped; an empty result is None.
    """
    if value is None:
        return None
    if isinstance(value, str):
        hexes = palette_hex(value)
        if hexes is None:
            return None
        value = hexes
    if not isinstance(value, (list, tuple)):
        return None
    out = []
    for h in value:
        try:
            out.append(_hex_to_rgb(h))
        except (ValueError, TypeError):
            continue
    return out or None

# Frame budget (Sprint 5 — adaptive). The floor is the historical
# ~15 fps behaviour: a single light on a slow link behaves exactly
# as it always did. Where the send path keeps up, the cap steps up
# toward 30 fps; any overrun steps it back down. Never unbounded,
# never below the floor.
_FPS_FLOOR = 15.0
_FPS_CEILING = 30.0
_FPS_STEP_UP = 2.5       # fps gained per step-up
_FPS_STEP_DOWN = 5.0     # fps lost per overrun (faster down than up)
_FPS_GOOD_FRAMES = 20    # consecutive in-budget frames before a step-up
_FPS_HEADROOM = 0.6      # "well inside budget": frame used < 60% of it
_MAX_FPS = _FPS_FLOOR    # backwards-compatible alias for the floor


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


class MusicSyncEngine:
    def __init__(self, send_fn, beat_clock, track_provider=None):
        """send_fn(device_id, r, g, b); beat_clock is a BeatClock.

        track_provider, when given, is a callable returning the
        current track dict (or None) — the engine refreshes the beat
        clock from it so track changes and elapsed time stay in sync
        without the bridge polling.
        """
        self._send = send_fn
        self._clock = beat_clock
        self._track_provider = track_provider
        self._lock = threading.Lock()
        self._running = False
        self._thread = None
        self._pattern = "pulse"
        self._params = {}
        self._palette = [(255, 255, 255)]
        self._devices = []
        self._preset_id = None
        self._scene_id = None
        self._latency = 0.12        # seconds per frame, rolling average
        self._last_frame = {}       # device_id -> (r, g, b)
        self._fps_cap = _FPS_FLOOR  # adaptive cap, moves in _adapt_cap
        self._fps = 0.0             # measured achieved fps (EMA)
        self._fps_ema_interval = None  # EMA of inter-frame interval (s)
        self._good_frames = 0       # consecutive frames well in budget
        self._last_track_id = None
        self._last_progress_sync = 0.0
        self._analysis_pending_for = None  # track_id being analysed
        self._buildup_start_beat = None
        self._buildup_palette_idx = 0
        self._transition = None     # Crossfade in progress, or None

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    def start(self, pattern, params, device_ids, palette,
              preset_id=None, scene_id=None, transition=None):
        if pattern not in PATTERNS:
            raise ValueError("unknown pattern: %s" % pattern)
        self.stop()
        with self._lock:
            self._pattern = pattern
            self._params = dict(params or {})
            self._palette = [tuple(c) for c in palette] or [(255, 255, 255)]
            self._devices = list(device_ids)
            self._preset_id = preset_id
            self._scene_id = scene_id
            self._transition = transition
            self._running = True
            self._last_frame = {}
            self._fps_cap = _FPS_FLOOR
            self._fps = 0.0
            self._fps_ema_interval = None
            self._good_frames = 0
            self._last_track_id = None
            self._last_progress_sync = 0.0
            self._analysis_pending_for = None
            self._buildup_start_beat = None
            self._buildup_palette_idx = 0
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def stop(self):
        with self._lock:
            self._running = False
            self._devices = []
            self._transition = None
            self._fps = 0.0
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2)

    def status(self):
        with self._lock:
            clock = self._clock.status()
            return {
                "running": self._running,
                "pattern": self._pattern if self._running else None,
                "preset_id": self._preset_id,
                "scene_id": self._scene_id,
                "devices": list(self._devices),
                "beat_locked": clock["locked"],
                "beat_source": clock["source"],
                "bpm": clock["bpm"],
                "strobe_enabled": self._strobe_allowed(),
                "effective_flash_hz": self._effective_flash_hz(),
                "latency_ms": round(self._latency * 1000),
                # Sprint 5: measured performance. latency_ms is the
                # rolling per-light send time; frame_send_ms is the
                # estimated cost of one whole frame (per-light cost
                # times the device count); fps is the achieved frame
                # rate and fps_cap the current adaptive cap.
                "frame_send_ms": round(
                    self._latency * max(1, len(self._devices)) * 1000),
                "fps": round(self._fps, 1),
                "fps_cap": round(self._fps_cap, 1),
            }

    @property
    def fps(self):
        """Measured achieved frame rate (frames/s); 0.0 when stopped."""
        return round(self._fps, 1) if self._running else 0.0

    @property
    def effective_fps(self):
        """Current adaptive frame-rate cap (fps). Bounded to
        [_FPS_FLOOR, _FPS_CEILING]; starts at the floor on start()."""
        return round(self._fps_cap, 1)

    @property
    def last_frame(self):
        """Copy of the most recently sent frame (for sequence/show
        crossfades)."""
        with self._lock:
            return dict(self._last_frame)

    # ------------------------------------------------------------------
    # strobe safety (design §8)
    # ------------------------------------------------------------------

    def _strobe_cap_hz(self):
        """Configured cap, clamped to the hard cap. Never above 8 Hz."""
        try:
            cap = float(self._params.get("strobe_cap_hz",
                                         STROBE_DEFAULT_CAP_HZ))
        except (TypeError, ValueError):
            cap = STROBE_DEFAULT_CAP_HZ
        return max(0.5, min(STROBE_HARD_CAP_HZ, cap))

    def _strobe_allowed(self):
        """Strobe fires only when opted in AND the beat is locked."""
        return bool(self._params.get("strobe")) and self._clock.is_locked()

    def _effective_flash_hz(self):
        """Flash rate after sub-division: flashes per second at most the
        cap, however fast the track is (a 140 BPM track does not mean
        140 flashes a minute — the engine flashes on every Nth beat)."""
        if not self._strobe_allowed():
            return 0.0
        bpm = self._clock.bpm
        if not bpm:
            return 0.0
        bps = bpm / 60.0
        cap = self._strobe_cap_hz()
        if bps <= cap:
            return round(bps, 2)
        n = math.ceil(bps / cap)
        return round(bps / n, 2)

    def _strobe_subdivision(self):
        """Flash on every Nth beat so the flash rate stays under the cap."""
        bpm = self._clock.bpm
        if not bpm:
            return 1
        bps = bpm / 60.0
        cap = self._strobe_cap_hz()
        if bps <= cap:
            return 1
        return max(1, math.ceil(bps / cap))

    # ------------------------------------------------------------------
    # main loop
    # ------------------------------------------------------------------

    def _send_timed(self, dev, r, g, b):
        """Send one colour, timing it for the latency estimate."""
        t0 = time.time()
        try:
            self._send(dev, r, g, b)
        except Exception:
            pass
        dt = time.time() - t0
        # Rolling average of per-light send time; the frame cost is
        # roughly this times the device count (updated by the caller).
        self._latency = 0.8 * self._latency + 0.2 * dt

    def _adapt_cap(self, dt, min_dt):
        """Move the frame cap toward what the send path can sustain.

        Step up only after ``_FPS_GOOD_FRAMES`` consecutive frames
        that finish well inside budget (``_FPS_HEADROOM``); step
        down immediately on any overrun — faster down than up, so a
        slow link sheds load at once instead of stuttering. Bounded
        to ``[_FPS_FLOOR, _FPS_CEILING]``: never below the
        historical 15 fps behaviour, never unbounded.
        """
        if dt > min_dt:
            self._good_frames = 0
            if self._fps_cap > _FPS_FLOOR:
                self._fps_cap = max(_FPS_FLOOR,
                                    self._fps_cap - _FPS_STEP_DOWN)
        elif dt < _FPS_HEADROOM * min_dt:
            self._good_frames += 1
            if self._good_frames >= _FPS_GOOD_FRAMES:
                self._good_frames = 0
                self._fps_cap = min(_FPS_CEILING,
                                    self._fps_cap + _FPS_STEP_UP)
        else:
            self._good_frames = 0

    def _run(self):
        prev_t0 = None
        while True:
            with self._lock:
                if not self._running:
                    return
                devices = list(self._devices)
                pattern = self._pattern
                params = dict(self._params)
                palette = list(self._palette)
                transition = self._transition
            if not devices:
                break
            t0 = time.time()
            # Measured achieved frame rate: EMA of the inter-frame
            # interval. Gaps over 5 s are stalls (pause/debugger),
            # not frames — they must not drag the average down.
            if prev_t0 is not None:
                interval = t0 - prev_t0
                if 0 < interval < 5.0:
                    if self._fps_ema_interval is None:
                        self._fps_ema_interval = interval
                    else:
                        self._fps_ema_interval = (
                            0.9 * self._fps_ema_interval + 0.1 * interval)
                    self._fps = 1.0 / self._fps_ema_interval
            prev_t0 = t0
            self._refresh_track()
            # Evaluate the beat slightly ahead so the light lands on it.
            ahead = min(0.35, self._latency * max(1, len(devices)))
            frame = self._frame(pattern, palette, params, devices,
                                t0 + ahead)
            if transition is not None:
                try:
                    frame = transition.blend(frame)
                    if transition.done:
                        with self._lock:
                            if self._transition is transition:
                                self._transition = None
                except Exception:
                    pass
            for dev, (r, g, b) in frame.items():
                if self._last_frame.get(dev) != (r, g, b):
                    self._send_timed(dev, r, g, b)
                    self._last_frame[dev] = (r, g, b)
            dt = time.time() - t0
            min_dt = 1.0 / self._fps_cap
            self._adapt_cap(dt, min_dt)
            if dt < min_dt:
                time.sleep(min_dt - dt)

    def _refresh_track(self):
        """Keep the beat clock fed from the track provider (≤ every 5 s,
        or immediately on a track change)."""
        if not self._track_provider:
            return
        try:
            track = self._track_provider()
        except Exception:
            return
        if not track:
            self._clock.clear()
            self._last_track_id = None
            return
        now = time.time()
        tid = track.get("track_id") or track.get("uri")
        if tid != self._last_track_id:
            self._last_track_id = tid
            self._maybe_analyze_in_background(track)
            self._clock.set_track(track,
                                  bpm_override=self._params.get("bpm_override"))
            self._last_progress_sync = now
            self._buildup_start_beat = None
        elif now - self._last_progress_sync >= 5.0:
            self._clock.update_progress(track.get("progress_ms"),
                                        track.get("is_playing"))
            self._last_progress_sync = now

    def _maybe_analyze_in_background(self, track):
        """Warm the analysis cache for a local track without blocking
        the frame loop.

        aubio analysis of a whole file takes seconds, so it never runs
        on the frame thread: on a cache miss this spawns a daemon
        thread, and when the analysis lands it re-sets the clock for
        the same track (now cached, so the lock engages mid-track).
        Until then the clock runs on the BPM fallback, exactly as
        before. Only one background analysis runs at a time.
        """
        from audio.beatclock import analyze_file, cached_analysis
        local_path = (track or {}).get("local_path")
        if not local_path:
            return
        if cached_analysis(local_path, self._clock.analysis_dir):
            return
        tid = track.get("track_id") or track.get("uri")
        if tid and tid == self._analysis_pending_for:
            return
        self._analysis_pending_for = tid
        bpm_override = self._params.get("bpm_override")
        analysis_dir = self._clock.analysis_dir

        def _run():
            try:
                analyze_file(local_path, analysis_dir)
            except Exception:
                pass
            finally:
                if self._analysis_pending_for == tid:
                    self._analysis_pending_for = None
            if not self._running or self._last_track_id != tid:
                return
            try:
                fresh = self._track_provider() \
                    if self._track_provider else None
            except Exception:
                fresh = None
            if fresh and (fresh.get("track_id") or fresh.get("uri")) == tid:
                try:
                    self._clock.set_track(
                        fresh, bpm_override=bpm_override, force=True)
                except Exception:
                    pass

        threading.Thread(target=_run, daemon=True).start()

    # ------------------------------------------------------------------
    # frames
    # ------------------------------------------------------------------

    def _resolve_pattern(self, pattern, params, beat_idx):
        """Sequences (design §9): a preset may chain patterns as an
        ordered list of {pattern, bars}; the engine steps through them
        by bar count (4 beats per bar)."""
        seq = params.get("sequence")
        if not seq or beat_idx is None:
            return pattern
        beats_per_step = []
        for step in seq:
            if step.get("pattern") in PATTERNS:
                beats_per_step.append(int(step.get("bars", 4)) * 4)
        if not beats_per_step:
            return pattern
        total = sum(beats_per_step)
        pos = beat_idx % total
        for step, span in zip(seq, beats_per_step):
            if pos < span:
                return step["pattern"]
            pos -= span
        return pattern

    def _frame(self, pattern, palette, params, devices, when):
        clock = self._clock
        locked = clock.is_locked()
        phase, beat_idx = clock.phase_at(when)
        if phase is None:
            phase, beat_idx = 0.0, 0
        pattern = self._resolve_pattern(pattern, params, beat_idx)
        intensity = float(params.get("intensity", 0.8))
        speed = float(params.get("speed", 1.0))
        brightness = max(0.1, min(1.0, float(params.get("brightness", 1.0))))

        if not locked:
            # No beat lock: slow ambient fade. Never dark, never strobe.
            return self._ambient_frame(palette, devices, when, brightness)

        if pattern == "pulse":
            return self._pulse_frame(palette, devices, when, intensity,
                                     brightness)
        if pattern == "chase":
            return self._chase_frame(palette, devices, beat_idx, phase,
                                     intensity, brightness)
        if pattern == "strobe":
            return self._strobe_frame(palette, devices, beat_idx, phase,
                                      intensity, brightness)
        if pattern == "flashes":
            return self._flashes_frame(palette, devices, beat_idx, phase,
                                       when, intensity, brightness)
        if pattern == "buildup":
            return self._buildup_frame(palette, devices, beat_idx, phase,
                                       params, intensity, brightness, speed)
        if pattern in NEW_PATTERNS:
            # Sprint 2: the new patterns render through the shared
            # registry (same frame sequences get). NOTE: PATTERNS (the
            # tuple validated by presets/routes) stays as-is — the new
            # patterns are reached via sequences and via params in
            # music sync, not by widening the validated tuple.
            ctx = {
                "t": when,
                "beat_idx": beat_idx,
                "phase": phase,
                "bpm": clock.bpm,
                "intensity": intensity,
                "speed": speed,
                "brightness": brightness,
                "beat_locked": locked,
                "params": params,
            }
            return render_frame(pattern, palette, devices, ctx)
        return self._ambient_frame(palette, devices, when, brightness)

    def _ambient_frame(self, palette, devices, when, brightness):
        """Fallback: slow crossfade, lights held at a visible level."""
        n = len(palette)
        pos = (when * 0.08) % n
        i0 = int(pos) % n
        frac = pos - int(pos)
        frac = frac * frac * (3 - 2 * frac)
        col = _lerp(palette[i0], palette[(i0 + 1) % n], frac)
        out = {}
        for i, dev in enumerate(devices):
            dim = 0.55 + 0.15 * math.sin(when * 0.5 + i)
            out[dev] = tuple(int(c * brightness * dim) for c in col)
        return out

    def _pulse_frame(self, palette, devices, when, intensity, brightness):
        env = self._clock.energy_at(when)  # 0..1 volume envelope
        out = {}
        for i, dev in enumerate(devices):
            col = palette[i % len(palette)]
            # Per-light phase offsets so it breathes, not blinks.
            ph = (env + 0.25 * math.sin(when * 0.7 + i * 1.3)) / 1.25
            level = (0.45 + 0.55 * max(0.0, min(1.0, ph))) * intensity
            out[dev] = tuple(int(c * brightness * level) for c in col)
        return out

    def _chase_frame(self, palette, devices, beat_idx, phase,
                     intensity, brightness):
        n = len(devices)
        active = beat_idx % n if n else 0
        col = palette[beat_idx % len(palette)]
        out = {}
        for i, dev in enumerate(devices):
            if i == active:
                level = brightness * (0.65 + 0.35 * (1.0 - phase)) * intensity
                out[dev] = tuple(int(c * max(0.15, level)) for c in col)
            else:
                out[dev] = tuple(int(c * brightness * 0.10) for c in col)
        return out

    def _strobe_frame(self, palette, devices, beat_idx, phase,
                      intensity, brightness):
        if not self._strobe_allowed():
            # Strobe not opted in, or beat lock lost: fall back to pulse.
            return self._pulse_frame(palette, devices, time.time(),
                                     intensity, brightness)
        n = self._strobe_subdivision()
        flash = (beat_idx % n == 0) and phase < 0.18
        col = palette[beat_idx % len(palette)]
        out = {}
        for dev in devices:
            if flash:
                # Full flash: white-hot version of the palette colour.
                out[dev] = tuple(
                    int(min(255, c + (255 - c) * 0.7) * brightness * intensity)
                    for c in col)
            else:
                out[dev] = tuple(int(c * brightness * 0.08) for c in col)
        return out

    def _flashes_frame(self, palette, devices, beat_idx, phase, when,
                       intensity, brightness):
        accent = self._clock.is_accent_beat(when)
        base = self._pulse_frame(palette, devices, when,
                                 intensity * 0.7, brightness)
        if not accent or phase > 0.25:
            return base
        col = palette[(beat_idx + 1) % len(palette)]
        out = {}
        for dev in devices:
            out[dev] = tuple(
                int(min(255, c + (255 - c) * 0.8) * brightness * intensity)
                for c in col)
        return out

    def _buildup_frame(self, palette, devices, beat_idx, phase, params,
                       intensity, brightness, speed):
        bars = max(1, int(params.get("buildup_bars", 4)))
        window = bars * 4  # beats per buildup (4/4)
        if self._buildup_start_beat is None:
            self._buildup_start_beat = beat_idx
        rel = beat_idx - self._buildup_start_beat
        if rel >= window:
            # Drop: flash + palette shift, then start a new buildup.
            self._buildup_start_beat = beat_idx
            self._buildup_palette_idx = (self._buildup_palette_idx + 1) % len(palette)
            rel = 0
            col = palette[self._buildup_palette_idx]
            return {dev: tuple(int(min(255, c * 1.2) * brightness)
                               for c in col) for dev in devices}
        progress = rel / window
        ramp = 0.3 + 0.7 * progress
        col = palette[(self._buildup_palette_idx + rel // 4) % len(palette)]
        out = {}
        for i, dev in enumerate(devices):
            # Speed rises with the ramp: chase steps quicken.
            step = (beat_idx + i) % len(devices)
            level = brightness * ramp * intensity * (0.7 + 0.3 * (1.0 - phase))
            if i == step % len(devices):
                out[dev] = tuple(int(c * max(0.2, level)) for c in col)
            else:
                out[dev] = tuple(int(c * brightness * ramp * 0.25) for c in col)
        return out
