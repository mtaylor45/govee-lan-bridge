"""SequenceEngine — beat-quantised sequence playback (Sprint 2).

Plays a validated sequence document (see :mod:`sequences`) against
the beat clock, one frame per track, at ~15 fps. The bridge owns
turning the lights on and resolving a track's target (zone/room/all)
to device ids; this engine only sends colours via ``send_fn``.

Transport: when the BeatClock is locked the engine follows it
(bar = beat_idx // 4, beat = beat_idx % 4); otherwise it runs an
internal metronome at the sequence bpm (default 120). The handover
between the two is anchored so the sequence position does not jump.

Per track, in order: resolve devices (cached per start, missing
targets re-resolved about once a second), apply ``offset_beats``,
``mirror_of`` (``reverse`` plays the mirrored track's steps in
reverse bar order, ``invert`` replays them with the palette
reversed), ``alternate`` (the track only plays when
``(bar + track_index) % 2 == 0`` — off bars it sends nothing, so
the lights hold their last colour instead of going dark). A track
with no active step renders a slow ambient fade through its
palette — never dark. A track whose target is missing renders
nothing and is flagged in :meth:`status`; the rest of the sequence
keeps playing, and if all tracks are missing the engine keeps
running rather than crashing or freezing.

Frames are rendered through ``patterns.render_frame`` (or the
injected ``pattern_render``); a render failure for one step falls
back to the ambient fade for that track. Unchanged frames are
never re-sent.
"""

import math
import threading
import time

try:
    from patterns import render_frame as _patterns_render_frame
except ImportError:  # pragma: no cover - patterns.py lands with worker B
    _patterns_render_frame = None

_MAX_FPS = 15.0
_DEFAULT_BPM = 120.0
# Strobe safety (design §8, same caps as MusicSyncEngine): the
# engine passes the capped rate to the pattern in ctx["params"];
# patterns that flash must honour it.
STROBE_DEFAULT_CAP_HZ = 4.0
STROBE_HARD_CAP_HZ = 8.0


def _hex_to_rgb(h):
    """Hex colour string -> (r, g, b), same conversion as bridge.py."""
    s = str(h).strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    n = int(s, 16)
    return ((n >> 16) & 255, (n >> 8) & 255, n & 255)


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _ambient_frame(palette, devices, when, brightness=0.5):
    """Fallback: slow crossfade through the palette, never dark."""
    if not palette:
        palette = [(255, 255, 255)]
    n = len(palette)
    pos = (when * 0.08) % n
    i0 = int(pos) % n
    frac = pos - int(pos)
    frac = frac * frac * (3 - 2 * frac)
    col = _lerp(palette[i0], palette[(i0 + 1) % n], frac)
    out = {}
    for i, dev in enumerate(devices):
        level = brightness * (0.85 + 0.15 * math.sin(when * 0.5 + i))
        out[dev] = tuple(int(c * level) for c in col)
    return out


class SequenceEngine:
    """Play sequences. ``send_fn(device_id, r, g, b)`` sends colours;
    ``beat_clock`` is a BeatClock; ``device_resolver(track_dict)``
    returns the device ids for a track ([] when the target is
    missing); ``pattern_render`` defaults to ``patterns.render_frame``.
    """

    def __init__(self, send_fn, beat_clock, device_resolver,
                 pattern_render=None):
        self._send = send_fn
        self._clock = beat_clock
        self._resolve = device_resolver
        self._render = pattern_render or _patterns_render_frame
        self._lock = threading.Lock()
        self._running = False
        self._thread = None
        self._sequence = None
        self._bpm_override = None
        self._transition = None
        self._loop = True
        self._loop_count = 0
        self._total_bars = 0
        self._last_frame = {}
        self._bar = 0
        self._beat = 0
        self._bpm = None
        self._bpm_source = "default"
        self._beat_locked = False
        self._track_state = []
        # Transport anchors (owned by the run thread after start).
        self._start_abs_beat = 0.0
        self._metro_start = None
        self._locked_mode = None
        self._last_seq_beat = 0.0

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    def start(self, sequence, bpm_override=None, transition=None, loop=True):
        """Start playing ``sequence`` (a validated sequence dict).

        ``transition`` is a Crossfade (or None) blended over the
        first frames. ``loop`` False stops at the end of the
        sequence, holding the final bar/beat in :meth:`status` so a
        show runner can see the sequence finished.
        """
        if self._render is None:
            raise RuntimeError(
                "patterns module is not available and no pattern_render "
                "was given")
        self.stop()
        sequence = sequence or {}
        tracks = sequence.get("tracks") or []
        bars = sequence.get("bars")
        if bars:
            total_bars = max(1, int(bars))
        else:
            total_bars = 0
            for tr in tracks:
                for st in tr.get("steps") or []:
                    total_bars = max(
                        total_bars,
                        math.ceil(float(st.get("start_bar", 0))
                                  + float(st.get("bars", 1))))
            total_bars = max(1, total_bars)
        with self._lock:
            self._sequence = sequence
            self._bpm_override = bpm_override
            self._transition = transition
            self._loop = bool(loop)
            self._loop_count = 0
            self._total_bars = total_bars
            self._last_frame = {}
            self._bar = 0
            self._beat = 0
            self._bpm = None
            self._bpm_source = "default"
            self._beat_locked = False
            self._last_seq_beat = 0.0
            self._locked_mode = None
            self._start_abs_beat = 0.0
            self._metro_start = time.time()
            self._track_state = []
            now = time.time()
            for tr in tracks:
                devices = self._safe_resolve(tr)
                self._track_state.append({
                    "track": tr,
                    "devices": list(devices),
                    "missing": not devices,
                    "active_step": None,
                    "last_resolve": now,
                })
            self._running = True
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def stop(self):
        """Stop playback. Idempotent."""
        with self._lock:
            self._running = False
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2)

    @property
    def last_frame(self):
        """A copy of the last frame sent, {device_id: (r, g, b)}."""
        with self._lock:
            return dict(self._last_frame)

    def status(self):
        with self._lock:
            seq = self._sequence or {}
            tracks = []
            devices = []
            for entry in self._track_state:
                tr = entry["track"]
                tracks.append({
                    "track_id": tr.get("id"),
                    "target_type": tr.get("target_type"),
                    "target_id": tr.get("target_id"),
                    "missing": bool(entry["missing"]),
                    "active_step": entry["active_step"],
                    "devices": list(entry["devices"]),
                })
                for d in entry["devices"]:
                    if d not in devices:
                        devices.append(d)
            return {
                "running": self._running,
                "sequence_id": seq.get("id"),
                "name": seq.get("name"),
                "bar": self._bar,
                "beat": self._beat,
                "bpm": self._bpm,
                "bpm_source": self._bpm_source,
                "loop": self._loop,
                "loop_count": self._loop_count,
                "total_bars": self._total_bars,
                "tracks": tracks,
                "devices": devices,
            }

    # ------------------------------------------------------------------
    # transport
    # ------------------------------------------------------------------

    def _metronome_bpm(self):
        """(bpm, source) for the internal metronome."""
        if self._bpm_override:
            try:
                bpm = float(self._bpm_override)
                if bpm > 0:
                    return bpm, "sequence"
            except (TypeError, ValueError):
                pass
        seq = self._sequence or {}
        bpm = seq.get("bpm")
        if bpm:
            try:
                bpm = float(bpm)
                if bpm > 0:
                    return bpm, "sequence"
            except (TypeError, ValueError):
                pass
        return _DEFAULT_BPM, "default"

    def _position(self, now):
        """Sequence position at wall time ``now``.

        Returns ``(seq_beat, bpm, beat_locked, bpm_source)`` where
        ``seq_beat`` is beats since the sequence started (float).
        Follows the BeatClock when locked, else the metronome,
        anchoring the handover so the position does not jump.
        """
        clock = self._clock
        locked = False
        abs_beat = None
        bpm = None
        if clock is not None:
            try:
                locked = bool(clock.is_locked())
            except Exception:
                locked = False
            if locked:
                try:
                    phase, beat_idx = clock.phase_at(now)
                except Exception:
                    phase, beat_idx = None, None
                if phase is not None and beat_idx is not None:
                    abs_beat = beat_idx + phase
                    try:
                        bpm = clock.bpm
                    except Exception:
                        bpm = None
                else:
                    locked = False
        if locked:
            if self._locked_mode is not True:
                self._start_abs_beat = abs_beat - self._last_seq_beat
                self._locked_mode = True
            return (abs_beat - self._start_abs_beat, bpm, True, "track")
        bpm, source = self._metronome_bpm()
        beat_dur = 60.0 / bpm
        if self._locked_mode is not False:
            self._metro_start = now - self._last_seq_beat * beat_dur
            self._locked_mode = False
        seq_beat = max(0.0, (now - self._metro_start) / beat_dur)
        return seq_beat, bpm, False, source

    # ------------------------------------------------------------------
    # main loop
    # ------------------------------------------------------------------

    def _run(self):
        min_dt = 1.0 / _MAX_FPS
        while True:
            with self._lock:
                if not self._running:
                    return
                sequence = self._sequence
                total_bars = self._total_bars
                loop = self._loop
                transition = self._transition
            if sequence is None:
                return
            t0 = time.time()
            seq_beat, bpm, locked, bpm_source = self._position(t0)
            total_beats = total_bars * 4
            if loop:
                loop_count = int(seq_beat // total_beats) \
                    if total_beats else 0
                eff_beat = seq_beat % total_beats if total_beats else 0.0
            else:
                if seq_beat >= total_beats:
                    # Finished: hold the final position for status.
                    with self._lock:
                        self._running = False
                        self._bar = total_bars
                        self._beat = 0
                        self._bpm = bpm
                        self._bpm_source = bpm_source
                        self._beat_locked = locked
                        self._loop_count = 0
                    return
                loop_count = 0
                eff_beat = seq_beat
            frame = self._frame(sequence, eff_beat, t0, bpm, locked)
            if transition is not None:
                try:
                    frame = transition.blend(frame)
                    if transition.done:
                        with self._lock:
                            if self._transition is transition:
                                self._transition = None
                except Exception:
                    pass
            updates = {}
            for dev, col in frame.items():
                if self._last_frame.get(dev) != col:
                    try:
                        self._send(dev, col[0], col[1], col[2])
                    except Exception:
                        pass
                    updates[dev] = col
            if updates:
                with self._lock:
                    self._last_frame.update(updates)
            with self._lock:
                self._bar = int(eff_beat // 4)
                self._beat = int(eff_beat % 4)
                self._bpm = bpm
                self._bpm_source = bpm_source
                self._beat_locked = locked
                self._loop_count = loop_count
                self._last_seq_beat = seq_beat
            dt = time.time() - t0
            if dt < min_dt:
                time.sleep(min_dt - dt)

    # ------------------------------------------------------------------
    # frame evaluation
    # ------------------------------------------------------------------

    def _safe_resolve(self, track):
        try:
            devices = self._resolve(track)
        except Exception:
            return []
        if not devices:
            return []
        return list(devices)

    @staticmethod
    def _step_at(track, beat):
        """(step, index) active at float ``beat`` in ``track``.

        Steps snap to whole beats in the timeline editor, so
        ``start_bar`` may be fractional (2.5 = beat 10); activation
        is therefore tested in beats, not whole bars.
        """
        for i, step in enumerate(track.get("steps") or []):
            if not isinstance(step, dict):
                continue
            start = float(step.get("start_bar", 0)) * 4.0
            span = float(step.get("bars", 1)) * 4.0
            if start <= beat < start + span:
                return step, i
        return None, None

    def _resolve_mirror(self, track, tracks):
        """Follow a mirror chain to the ultimate source track.

        Returns None for a missing target or a mirror cycle.
        """
        by_id = {t.get("id"): t for t in tracks
                 if isinstance(t, dict) and t.get("id")}
        seen = {track.get("id")}
        cur = track
        while True:
            mid = cur.get("mirror_of")
            if not mid:
                return cur if cur is not track else None
            if mid in seen:
                return None
            nxt = by_id.get(mid)
            if nxt is None:
                return None
            seen.add(mid)
            cur = nxt

    def _active_step(self, track, track_beat, tracks):
        """(step, step_index) the track renders at ``track_beat``.

        A mirror track renders its source's step: ``reverse`` plays
        the source's steps in reverse bar order (each step's interval
        is mirrored around the sequence: [s, s+b) maps to
        [total-s-b, total-s)), ``invert`` replays the same step with
        the palette reversed. The returned step is a copy when its
        palette was reversed.
        """
        mirror_of = track.get("mirror_of")
        if mirror_of:
            source = self._resolve_mirror(track, tracks)
            if source is None:
                return None, None
            mode = track.get("mirror_mode") or "reverse"
            if mode == "invert":
                step, idx = self._step_at(source, track_beat)
                if step is None:
                    return None, None
                step = dict(step)
                step["palette"] = list(
                    reversed(step.get("palette") or []))
                return step, idx
            total = self._total_bars
            for i, step in enumerate(source.get("steps") or []):
                if not isinstance(step, dict):
                    continue
                s = float(step.get("start_bar", 0))
                span = float(step.get("bars", 1))
                ms = (total - (s + span)) * 4.0
                me = (total - s) * 4.0
                if ms <= track_beat < me:
                    return step, i
            return None, None
        return self._step_at(track, track_beat)

    def _ambient_palette(self, track, track_beat):
        """Palette for the ambient fallback: the next step's palette
        if one is coming, else the last step's, else warm white."""
        steps = [s for s in (track.get("steps") or [])
                 if isinstance(s, dict)]
        chosen = None
        if track_beat is not None:
            for s in steps:
                if float(s.get("start_bar", 0)) * 4.0 > track_beat:
                    chosen = s
                    break
        if chosen is None and steps:
            chosen = steps[-1]
        palette_hex = (chosen or {}).get("palette") or ["#ffffff"]
        try:
            return [_hex_to_rgb(c) for c in palette_hex]
        except Exception:
            return [(255, 255, 255)]

    def _frame(self, sequence, eff_beat, now, bpm, locked):
        tracks = sequence.get("tracks") or []
        frame = {}
        with self._lock:
            snapshot = [dict(ts) for ts in self._track_state]
        statuses = []
        for idx, ts in enumerate(snapshot):
            track = ts["track"]
            devices = list(ts["devices"])
            # Re-resolve a missing target about once a second so a
            # zone that reappears rejoins the show.
            if not devices and now - ts["last_resolve"] >= 1.0:
                devices = self._safe_resolve(track)
                with self._lock:
                    for entry in self._track_state:
                        if entry["track"] is track:
                            entry["devices"] = list(devices)
                            entry["missing"] = not devices
                            entry["last_resolve"] = now
            if not devices:
                statuses.append((idx, True, None))
                continue
            offset = track.get("offset_beats") or 0
            try:
                offset = float(offset)
            except (TypeError, ValueError):
                offset = 0.0
            track_beat = eff_beat - offset
            if track_beat < 0:
                # Delayed by its offset: ambient until it starts.
                palette = self._ambient_palette(track, None)
                frame.update(_ambient_frame(palette, devices, now))
                statuses.append((idx, False, None))
                continue
            track_bar = int(track_beat // 4)
            # Alternate: silent on off bars (lights hold their colour).
            if track.get("alternate") and (track_bar + idx) % 2 != 0:
                statuses.append((idx, False, None))
                continue
            step, step_idx = self._active_step(track, track_beat, tracks)
            if step is None:
                palette = self._ambient_palette(track, track_beat)
                frame.update(_ambient_frame(palette, devices, now))
                statuses.append((idx, False, None))
                continue
            statuses.append((idx, False, step_idx))
            palette_hex = step.get("palette") or ["#ffffff"]
            try:
                palette = [_hex_to_rgb(c) for c in palette_hex]
            except Exception:
                palette = [(255, 255, 255)]
            params = dict(step.get("params") or {})
            if params.get("strobe"):
                try:
                    cap = float(params.get("strobe_cap_hz")
                                or STROBE_DEFAULT_CAP_HZ)
                except (TypeError, ValueError):
                    cap = STROBE_DEFAULT_CAP_HZ
                params["strobe_cap_hz"] = max(
                    0.5, min(STROBE_HARD_CAP_HZ, cap))
            try:
                intensity = float(step.get("intensity", 0.8))
            except (TypeError, ValueError):
                intensity = 0.8
            try:
                speed = float(step.get("speed", 1.0))
            except (TypeError, ValueError):
                speed = 1.0
            try:
                brightness = float(params.get("brightness", 1.0))
            except (TypeError, ValueError):
                brightness = 1.0
            ctx = {
                "t": now,
                "beat_idx": int(track_beat),
                "phase": track_beat % 1.0,
                "bpm": bpm,
                "intensity": intensity,
                "speed": speed,
                "brightness": max(0.1, min(1.0, brightness)),
                "beat_locked": locked,
                "params": params,
            }
            try:
                rendered = self._render(step["pattern"], palette,
                                        list(devices), ctx)
            except Exception:
                frame.update(_ambient_frame(palette, devices, now))
                continue
            if rendered:
                for dev, col in rendered.items():
                    frame[dev] = (int(col[0]), int(col[1]), int(col[2]))
        with self._lock:
            for idx, missing, active_step in statuses:
                if idx < len(self._track_state):
                    self._track_state[idx]["missing"] = missing
                    self._track_state[idx]["active_step"] = active_step
        return frame
