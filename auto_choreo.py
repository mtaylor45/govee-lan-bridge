"""Auto-choreography (Sprint 3, "auto-DJ").

When no sequence exists for a song, the engine picks patterns from
the track's analysed energy curve, so any playlist becomes a show:

* verse   -> ``pulse`` / ``breathing`` (calm, low energy)
* chorus  -> ``chase`` / ``rainbow`` (bright, moving)
* buildup -> ``buildup`` (intensity + speed ramp toward a drop)
* drop    -> ``flashes`` when strobe is opted in, else ``chase``

Section detection uses the analysis from
:func:`audio.beatclock.analyze_file` when available (per-bar energy
+ accent density); with no analysis it falls back to simple
verse/chorus alternation on fixed 8-bar blocks, first block verse.

Strobe safety (design §8): a flashing pattern (``strobe``,
``flashes``, ``lightning`` — see ``patterns.FLASHING_PATTERNS``) is
NEVER picked unless ``strobe_allowed=True`` is passed in. The plan
is validated before it is returned, so a caller cannot get a
flashing segment by accident.

Plans are deterministic: the same analysis + flags always produce
the same plan (no randomness, no wall clock, no global state).

:class:`AutoChoreographer` drives a :class:`music_sync.MusicSyncEngine`:
given the engine, device ids, a palette and the plan plus a beat
clock, it switches the engine's pattern at each segment boundary
(bar-aligned) and reports the current/next segment in
:meth:`AutoChoreographer.status`.
"""

import threading
import time

from music_sync import PATTERNS
from patterns import FLASHING_PATTERNS

# Section labels.
VERSE = "verse"
CHORUS = "chorus"
BUILDUP = "buildup"
DROP = "drop"
BRIDGE = "bridge"

# Patterns per section. Chorus alternates chase/rainbow so a long
# song does not repeat the same chorus look twice in a row.
_SECTION_PATTERNS = {
    VERSE: "pulse",
    BRIDGE: "breathing",
    CHORUS: ("chase", "rainbow"),
    BUILDUP: "buildup",
    DROP: "flashes",          # strobe opt-in only; else "chase"
}

# Fallback plan shape when there is no analysis.
FALLBACK_BLOCK_BARS = 8
FALLBACK_BPM = 120.0
FALLBACK_DURATION_S = 240.0

# A section shorter than this (in bars) is merged into its neighbour
# — sections flip-flopping every bar look like a fault, not a show.
_MIN_SECTION_BARS = 2


def _bar_duration_s(bpm):
    return 4.0 * 60.0 / bpm if bpm else 2.0


def _per_bar_energy(analysis, bpm, total_bars):
    """Mean analysed energy per bar, plus accent density per bar.

    Returns ``(energies, accent_density)`` — lists of length
    ``total_bars``. Accents are beats whose energy is in the top
    quartile (same rule the beat clock uses for accent beats).
    """
    beats = analysis.get("beats") or []
    energy = analysis.get("energy") or []
    bar_s = _bar_duration_s(bpm)
    # Energy per beat: sample the energy curve at each beat time.
    beat_energy = []
    times = [e["t"] for e in energy]
    import bisect
    for b in beats:
        i = bisect.bisect_right(times, b) - 1
        beat_energy.append(energy[max(0, i)]["e"] if i >= 0 else 0.0)
    if beat_energy:
        ordered = sorted(beat_energy, reverse=True)
        top = max(1, len(ordered) // 4)
        accent_cut = ordered[top - 1]
    else:
        accent_cut = 1.0
    energies = []
    densities = []
    for bar in range(total_bars):
        lo, hi = bar * bar_s, (bar + 1) * bar_s
        vals = [e["e"] for e in energy if lo <= e["t"] < hi]
        energies.append(sum(vals) / len(vals) if vals else 0.0)
        bar_beats = [i for i, b in enumerate(beats) if lo <= b < hi]
        accents = sum(1 for i in bar_beats
                      if beat_energy[i] >= accent_cut) if bar_beats else 0
        densities.append(accents / len(bar_beats) if bar_beats else 0.0)
    return energies, densities


def _classify_bars(energies, densities):
    """Classify each bar as verse / chorus / bridge by energy.

    High energy + high accent density is a chorus bar; low energy is
    a verse bar; anything in between is a bridge bar.
    """
    if not energies:
        return []
    ordered = sorted(energies)
    median = ordered[len(ordered) // 2] or 0.5
    out = []
    for e, d in zip(energies, densities):
        if e >= 1.25 * median and d >= 0.4:
            out.append(CHORUS)
        elif e <= 0.85 * median:
            out.append(VERSE)
        else:
            out.append(BRIDGE)
    return out


def _detect_buildups(classes, energies):
    """Mark buildup + drop around a chorus.

    When a chorus run is preceded by a rising energy ramp (>= 4 bars,
    each bar higher than the one 2 bars back), the ramp bars become
    BUILDUP and the first up-to-4 bars of the chorus run become a
    DROP. Runs are handled whole, so the detector cannot cascade
    from one chorus bar to the next.
    """
    classes = list(classes)
    n = len(classes)
    i = 0
    while i < n:
        if classes[i] != CHORUS:
            i += 1
            continue
        j = i
        while j < n and classes[j] == CHORUS:
            j += 1
        run = j - i
        if i >= 4:
            ramp = energies[i - 4:i]
            rising = all(ramp[k + 2] > ramp[k] + 0.02 for k in range(2))
            if rising:
                for k in range(i - 4, i):
                    if classes[k] != CHORUS:
                        classes[k] = BUILDUP
                for k in range(i, i + min(4, run)):
                    classes[k] = DROP
        i = j
    return classes


def _merge_short_sections(classes):
    """Merge runs shorter than _MIN_SECTION_BARS into a neighbour.

    A short run at the start/end joins its only neighbour; a short
    run in the middle joins the longer neighbour (ties: the previous
    one). Deterministic, single pass, repeated until stable.
    """
    classes = list(classes)
    while True:
        runs = []
        for c in classes:
            if runs and runs[-1][0] == c:
                runs[-1][1] += 1
            else:
                runs.append([c, 1])
        short = next((i for i, (_c, n) in enumerate(runs)
                      if n < _MIN_SECTION_BARS), None)
        if short is None or len(runs) == 1:
            break
        label = runs[short][0]
        if short == 0:
            neighbour = runs[1][0]
        elif short == len(runs) - 1:
            neighbour = runs[-2][0]
        else:
            neighbour = runs[short - 1][0] \
                if runs[short - 1][1] >= runs[short + 1][1] \
                else runs[short + 1][0]
        # Rewrite the short run in place.
        idx = sum(n for _c, n in runs[:short])
        for k in range(runs[short][1]):
            classes[idx + k] = neighbour
    return classes


def _classes_to_segments(classes, strobe_allowed, intensity=0.8):
    """Turn a per-bar class list into plan segments."""
    segments = []
    chorus_seen = 0
    i = 0
    while i < len(classes):
        label = classes[i]
        j = i
        while j < len(classes) and classes[j] == label:
            j += 1
        bars = j - i
        if label == CHORUS:
            pattern = _SECTION_PATTERNS[CHORUS][chorus_seen % 2]
            chorus_seen += 1
        elif label == DROP:
            pattern = "flashes" if strobe_allowed else "chase"
        else:
            pattern = _SECTION_PATTERNS[label]
        params = {}
        if pattern in FLASHING_PATTERNS:
            params = {"strobe": True, "strobe_cap_hz": 4.0}
        segments.append({
            "start_bar": i,
            "bars": bars,
            "pattern": pattern,
            "palette": None,
            "intensity": intensity,
            "params": params,
            "reason": label,
        })
        i = j
    return segments


def build_plan(analysis=None, bpm=None, duration=None,
               strobe_allowed=False, intensity=0.8):
    """Build a choreography plan for one track.

    ``analysis`` — the dict from ``audio.beatclock.analyze_file``
    (``bpm``, ``beats``, ``energy``, ``duration``) or None.
    ``bpm`` / ``duration`` — used when there is no analysis (or to
    override it). Returns a list of segments, each
    ``{"start_bar", "bars", "pattern", "palette", "intensity",
    "params", "reason"}``, ordered by ``start_bar``, covering the
    whole track with no gaps. Never contains a flashing pattern
    unless ``strobe_allowed`` is True. Deterministic for the same
    inputs.
    """
    if analysis:
        bpm = analysis.get("bpm") or bpm
        duration = analysis.get("duration") or duration
    bpm = FALLBACK_BPM if bpm is None else float(bpm)
    duration = FALLBACK_DURATION_S if duration is None else float(duration)
    if bpm <= 0:
        raise ValueError("bpm must be positive, got %r" % (bpm,))
    if duration <= 0:
        raise ValueError("duration must be positive, got %r" % (duration,))
    total_bars = max(1, int(duration / _bar_duration_s(bpm)))
    if analysis and (analysis.get("beats") or analysis.get("energy")):
        energies, densities = _per_bar_energy(analysis, bpm, total_bars)
        classes = _classify_bars(energies, densities)
        classes = _detect_buildups(classes, energies)
        classes = _merge_short_sections(classes)
        segments = _classes_to_segments(classes, strobe_allowed, intensity)
    else:
        # No analysis: verse/chorus alternation on fixed 8-bar blocks.
        segments = []
        bar = 0
        block = 0
        while bar < total_bars:
            bars = min(FALLBACK_BLOCK_BARS, total_bars - bar)
            label = VERSE if block % 2 == 0 else CHORUS
            if label == CHORUS:
                pattern = _SECTION_PATTERNS[CHORUS][(block // 2) % 2]
            else:
                pattern = _SECTION_PATTERNS[VERSE]
            segments.append({
                "start_bar": bar,
                "bars": bars,
                "pattern": pattern,
                "palette": None,
                "intensity": intensity,
                "params": {},
                "reason": label,
            })
            bar += bars
            block += 1
    # Belt and braces: a flashing pattern may never slip through
    # without the opt-in, whatever the section logic above did.
    for seg in segments:
        if seg["pattern"] in FLASHING_PATTERNS and not strobe_allowed:
            raise AssertionError(
                "auto-choreo plan contains flashing pattern %r without "
                "strobe opt-in" % seg["pattern"])
        if seg["pattern"] not in PATTERNS:
            raise AssertionError(
                "auto-choreo plan contains unknown pattern %r"
                % seg["pattern"])
    return segments


def plan_for_track(track, analysis=None, strobe_allowed=False,
                   intensity=0.8):
    """Convenience: build a plan from an MA/Spotify track dict.

    BPM comes from ``track["metadata"]["bpm"]`` (or
    ``track["bpm"]``); duration from ``track["duration_ms"]``. The
    analysis, when given, wins for both.
    """
    bpm = None
    duration = None
    if isinstance(track, dict):
        meta = track.get("metadata") or {}
        bpm = track.get("bpm") or meta.get("bpm") or meta.get("tempo")
        if track.get("duration_ms"):
            duration = track["duration_ms"] / 1000.0
    return build_plan(analysis=analysis, bpm=bpm, duration=duration,
                      strobe_allowed=strobe_allowed, intensity=intensity)


class AutoChoreographer:
    """Drives a MusicSyncEngine through a choreography plan.

    ``run(engine, device_ids, palette, clock, plan, track_id=None)``
    starts the engine on the first segment and switches its pattern
    at each segment boundary (bar-aligned, 4 beats per bar), polling
    the beat clock. ``status()`` reports the active/current/next
    segment and the track. ``stop()`` halts the monitor thread (it
    does not stop the engine itself — the caller owns that).
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._thread = None
        self._running = False
        self._plan = []
        self._engine = None
        self._clock = None
        self._devices = []
        self._palette = [(255, 255, 255)]
        self._track_id = None
        self._current_idx = None
        self._poll_interval = 0.1
        self._bpm = None  # effective BPM for the run (see run())

    # -- lifecycle ---------------------------------------------------------

    def run(self, engine, device_ids, palette, clock, plan,
            track_id=None, poll_interval=0.1, bpm=None):
        """Start following ``plan`` on ``engine``. Non-blocking: a
        daemon monitor thread does the switching. Raises ValueError
        on an empty plan or unknown pattern.

        ``bpm`` is the run's effective BPM (analysis, track, or
        caller-supplied, else the plan fallback). It is passed into
        every segment as ``bpm_override`` so the beat clock locks:
        without it the engine's track refresh finds no BPM anywhere
        (MA tracks carry no ``local_path`` and no BPM metadata) and
        the clock never locks — strobe never fires and the monitor
        never switches segments.
        """
        if not plan:
            raise ValueError("auto-choreo needs a non-empty plan")
        for seg in plan:
            if seg.get("pattern") not in PATTERNS:
                raise ValueError("unknown pattern in plan: %s"
                                 % seg.get("pattern"))
        self.stop()
        with self._lock:
            self._engine = engine
            self._clock = clock
            self._plan = [dict(s) for s in plan]
            self._devices = list(device_ids)
            self._palette = [tuple(c) for c in palette] \
                or [(255, 255, 255)]
            self._track_id = track_id
            self._current_idx = None
            self._poll_interval = poll_interval
            self._bpm = float(bpm) if bpm else None
            self._running = True
        self._switch_to(0)
        self._thread = threading.Thread(target=self._monitor, daemon=True)
        self._thread.start()

    def stop(self):
        with self._lock:
            self._running = False
            self._current_idx = None
            self._bpm = None
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2)
        self._thread = None

    # -- status ------------------------------------------------------------

    def status(self):
        with self._lock:
            cur = self._segment(self._current_idx) \
                if self._current_idx is not None else None
            nxt = self._segment(self._current_idx + 1) \
                if self._current_idx is not None else \
                (self._segment(0) if self._plan else None)
            return {
                "active": self._running,
                "current": cur,
                "next": nxt,
                "track": self._track_id,
                "plan": [dict(s) for s in self._plan],
            }

    @property
    def running(self):
        with self._lock:
            return self._running

    def _segment(self, idx):
        if idx is None or idx < 0 or idx >= len(self._plan):
            return None
        return dict(self._plan[idx])

    # -- internals ---------------------------------------------------------

    def _switch_to(self, idx):
        """Start the engine on segment ``idx`` (pattern + params)."""
        with self._lock:
            seg = self._plan[idx]
            engine = self._engine
            devices = list(self._devices)
            palette = list(self._palette)
            params = dict(seg.get("params") or {})
            params.setdefault("intensity", seg.get("intensity", 0.8))
            if self._bpm:
                params.setdefault("bpm_override", self._bpm)
            self._current_idx = idx
        engine.start(seg["pattern"], params, devices, palette)

    def _monitor(self):
        while True:
            with self._lock:
                if not self._running:
                    return
                clock = self._clock
                plan = self._plan
                current = self._current_idx
                interval = self._poll_interval
            if clock is None or not plan:
                time.sleep(interval)
                continue
            try:
                _phase, beat_idx = clock.phase_at()
            except Exception:
                beat_idx = None
            if beat_idx is None:
                time.sleep(interval)
                continue
            bar = max(0, int(beat_idx) // 4)
            # Segment containing this bar.
            idx = current
            for i, seg in enumerate(plan):
                if seg["start_bar"] <= bar < seg["start_bar"] + seg["bars"]:
                    idx = i
                    break
            else:
                idx = len(plan) - 1 if bar >= plan[-1]["start_bar"] else 0
            if idx != current:
                try:
                    self._switch_to(idx)
                except Exception:
                    pass  # engine errors must not kill the monitor
            time.sleep(interval)
