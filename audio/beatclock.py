"""Beat clock — the bridge's own beat analysis (design §5).

Neither Spotify nor Music Assistant exposes beat, tempo, waveform or
loudness data (Spotify closed audio analysis to new apps in Nov 2024),
so the bridge derives the beat itself, in layers:

* **Option A — pre-analysed local library (primary for local files).**
  Each local file is analysed once with ``aubio`` (tempo + beat grid +
  energy curve) and cached under ``data/analysis/``. During playback
  MA reports the track and elapsed time; the clock phase-locks to the
  track start. Accurate, no live audio needed, works with any player.
* **Option C — metadata BPM fallback (always available).** BPM from
  file tags / MA track metadata; a free-running beat clock re-synced
  on track start and on elapsed-time reports. Drifts, carries no
  volume envelope — used when A is unavailable, and as the safety net
  that keeps lights moving rather than stuck.

**Option B — live audio tap — implemented in ``audio/live_tap.py``
(Sprint 3).** A player on the analysis host (e.g. a Snapcast client)
pipes 16-bit PCM to the bridge; the tap runs onset detection in real
time and this clock locks to the measured onsets (source
``"live_tap"``). The tap is optional and off by default (config in
``data/live_tap.json``); when it goes quiet the clock falls back to
its previous source. See :class:`LiveAudioTap` in ``live_tap.py`.

No microphone is used anywhere in this module, by design.
"""

import bisect
import hashlib
import json
import math
import os
import threading
import time

try:
    import numpy as _np
except ImportError:  # pragma: no cover - degraded mode
    _np = None

try:
    import aubio as _aubio
except ImportError:  # pragma: no cover - degraded mode
    _aubio = None

try:
    from .live_tap import LiveAudioTap
except ImportError:  # pragma: no cover - beatclock imported standalone
    try:
        from live_tap import LiveAudioTap
    except ImportError:
        LiveAudioTap = None

AUDIO_EXTS = {".mp3", ".flac", ".wav", ".ogg", ".m4a", ".aac", ".opus",
              ".wma", ".aif", ".aiff"}


# ----------------------------------------------------------------------------
# Option A — offline analysis
# ----------------------------------------------------------------------------

def analysis_cache_key(path):
    """Stable cache key: path + size + mtime (cheap; content hash is not
    worth re-reading whole files for)."""
    try:
        st = os.stat(path)
        raw = "%s|%d|%d" % (os.path.abspath(path), st.st_size,
                            int(st.st_mtime))
    except OSError:
        raw = os.path.abspath(path)
    return hashlib.sha1(raw.encode()).hexdigest()


def cached_analysis(path, analysis_dir):
    """Cached analysis for ``path`` without analysing: the dict, or
    None when nothing usable is cached. Never touches aubio, so it
    is safe to call from the frame loop. A cached entry must carry
    a beat grid to count — an entry without ``beats`` is treated as
    a miss (a failed analysis must not lock the clock to nothing).
    """
    if not path or not os.path.isfile(path):
        return None
    cache_path = os.path.join(
        analysis_dir, analysis_cache_key(path) + ".json")
    if not os.path.exists(cache_path):
        return None
    try:
        with open(cache_path) as f:
            data = json.load(f)
    except Exception:
        return None
    return data if isinstance(data, dict) and data.get("beats") else None


def analyze_file(path, analysis_dir):
    """Analyse one local audio file with aubio.

    Returns ``(analysis_dict, error)`` — analysis is
    ``{"bpm", "beats": [seconds...], "energy": [{"t", "e"}...],
    "duration", "path"}``. Results are cached under ``analysis_dir``.
    Returns ``(None, error)`` when aubio/numpy is missing or the file
    cannot be read; the caller must fall back to Option C.
    """
    if _aubio is None or _np is None:
        return None, "aubio/numpy not installed — install requirements.txt"
    if not os.path.isfile(path):
        return None, "file not found: %s" % path
    os.makedirs(analysis_dir, exist_ok=True)
    cache_path = os.path.join(
        analysis_dir, analysis_cache_key(path) + ".json")
    cached = cached_analysis(path, analysis_dir)
    if cached is not None:
        return cached, None
    try:
        samplerate = 44100
        hop = 512
        src = _aubio.source(path, samplerate, hop)
        samplerate = src.samplerate
        tempo = _aubio.tempo("default", 1024, hop, samplerate)
        beats = []
        energy = []
        total = 0
        frames = 0
        while True:
            samples, read = src()
            if read == 0:
                break
            total += read
            frames += 1
            if tempo(samples):
                beats.append(tempo.get_last())
            # ~8 Hz energy curve (RMS of each 4th hop).
            if frames % 4 == 0:
                rms = float(_np.sqrt(_np.mean(samples.astype(_np.float64) ** 2)))
                energy.append({"t": round(total / samplerate, 3),
                               "e": round(min(1.0, rms * 4.0), 3)})
        bpm = float(tempo.get_bpm()) if beats else 0.0
        beats_s = [round(b / samplerate, 3) for b in beats]
        analysis = {
            "path": os.path.abspath(path),
            "bpm": round(bpm, 2),
            "beats": beats_s,
            "energy": energy,
            "duration": round(total / samplerate, 3),
        }
    except Exception as e:  # noqa: BLE001 - unreadable/unsupported file
        return None, "analysis failed for %s: %s" % (path, e)
    tmp = cache_path + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(analysis, f)
        os.replace(tmp, cache_path)
    except OSError as e:
        return None, "cache write failed for %s: %s" % (path, e)
    return analysis, None


def scan_library(root, analysis_dir, progress_cb=None):
    """Analyse every audio file under ``root`` (skips cached ones).

    Runs in the caller's thread; the bridge calls it from a daemon
    thread. Returns ``(analysed, skipped, errors)``.
    """
    analysed = skipped = 0
    errors = []
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            if os.path.splitext(name)[1].lower() not in AUDIO_EXTS:
                continue
            path = os.path.join(dirpath, name)
            cache_path = os.path.join(
                analysis_dir, analysis_cache_key(path) + ".json")
            if os.path.exists(cache_path):
                skipped += 1
                continue
            try:
                _analysis, err = analyze_file(path, analysis_dir)
            except Exception as e:  # noqa: BLE001 - one bad file must not kill the scan
                err = "analysis crashed for %s: %s" % (path, e)
            if err:
                errors.append(err)
            else:
                analysed += 1
            if progress_cb:
                progress_cb(path, analysed, skipped, len(errors))
    return analysed, skipped, errors


# ----------------------------------------------------------------------------
# Option B — live audio tap (Sprint 3; see audio/live_tap.py)
# ----------------------------------------------------------------------------

# LiveAudioTap is implemented in audio/live_tap.py and imported above.
# It reads 16-bit PCM from a pipe or TCP socket fed by a player on the
# analysis host (e.g. a Snapcast client) and runs onset detection in
# real time. It is OPTIONAL and OFF by default: no config in
# data/live_tap.json means no tap, and the clock behaves exactly as
# before (Option A / Option C). A room microphone is deliberately NOT
# a tap source — the design explicitly rejects that (voices, TV,
# Elaria). See audio/live_tap.py for the host setup.


# ----------------------------------------------------------------------------
# Beat clock
# ----------------------------------------------------------------------------

class BeatClock:
    """Phase-locked beat clock for one playing track.

    Sources, in priority order: Option B live tap (when a tap is
    attached, running, and producing audio — source ``"live_tap"``),
    Option A analysis (beat grid), Option C BPM (free-running,
    re-synced on elapsed-time reports). The clock is anchored to the
    track start wall-clock time and re-anchored whenever fresh
    elapsed time arrives, so drift stays bounded. When the tap goes
    quiet the clock falls back to the previous source (analysis/BPM)
    without crashing.
    """

    def __init__(self, analysis_dir):
        self.analysis_dir = analysis_dir
        # RLock: phase_at/next_beat_time/energy_at call beat_interval()
        # and each other while holding the lock — a plain Lock deadlocks.
        self._lock = threading.RLock()
        self._track_id = None
        self._source = None            # "analysis" | "bpm" | None
        self._bpm = None
        self._beats = []               # seconds, Option A
        self._energy = []              # [{"t","e"}], Option A
        self._accent_beats = set()     # beat indices with high energy
        self._duration = None
        self._track_start = None       # wall time of position 0
        self._paused_pos = 0.0         # position while paused
        self._playing = False
        self._tap = None               # LiveAudioTap or None (off default)

    # -- live tap (Option B) ------------------------------------------------

    def set_live_tap(self, tap):
        """Attach (or detach, with None) a LiveAudioTap.

        While the tap is running and producing audio the clock's
        effective source becomes ``"live_tap"``; when it goes quiet
        the clock falls back to its previous source. Attaching a tap
        does not change any existing Option A/C state.
        """
        with self._lock:
            self._tap = tap

    # Alias — both names are used in the Sprint 3 spec.
    attach_tap = set_live_tap

    def detach_tap(self):
        with self._lock:
            self._tap = None

    @property
    def live_tap(self):
        with self._lock:
            return self._tap

    def _tap_live(self, now=None):
        """True when an attached tap is running and audio arrived
        recently (inside its quiet timeout)."""
        tap = self._tap
        if tap is None:
            return False
        try:
            return bool(tap.is_live(now))
        except Exception:
            return False

    def effective_source(self):
        """Source the clock is actually using right now: "live_tap"
        while the tap is live, else the Option A/C source."""
        with self._lock:
            if self._tap_live():
                return "live_tap"
            return self._source

    # -- track setup ---------------------------------------------------------

    def set_track(self, track, bpm_override=None, force=False):
        """Start (or re-start) the clock for a track dict from MA/Spotify.

        ``track`` needs ``track_id``, ``progress_ms`` and ``is_playing``;
        it may carry ``bpm`` in ``metadata`` and a ``local_path`` /
        ``uri`` for local files. Returns the source chosen.

        Analysis is read from the cache only, never run inline:
        aubio analysis of a whole file takes seconds and this runs on
        the frame loop. The engine warms the cache in the background
        on a miss (see music_sync.MusicSyncEngine) and re-sets the
        track once it lands — ``force`` lets that re-set take effect
        for the same track, which the same-track early return would
        otherwise swallow.
        """
        if not track:
            self.clear()
            return None
        track_id = track.get("track_id") or track.get("uri")
        with self._lock:
            if (not force and track_id
                    and track_id == self._track_id
                    and self._playing == bool(track.get("is_playing"))):
                return self._source  # same track, still going
            self._track_id = track_id
            self._playing = bool(track.get("is_playing"))
            progress = (track.get("progress_ms") or 0) / 1000.0
            self._track_start = time.time() - progress
            self._paused_pos = progress
            self._duration = (track.get("duration_ms") or 0) / 1000.0 or None
            bpm = bpm_override
            if bpm is None:
                meta = track.get("metadata") or {}
                bpm = meta.get("bpm") or meta.get("tempo")
            analysis = None
            local_path = track.get("local_path")
            if local_path:
                analysis = cached_analysis(local_path, self.analysis_dir)
            if analysis and analysis.get("beats"):
                self._source = "analysis"
                self._bpm = analysis.get("bpm") or bpm
                self._beats = analysis["beats"]
                self._energy = analysis.get("energy") or []
                self._duration = analysis.get("duration") or self._duration
                self._accent_beats = self._accent_beat_indices()
            elif bpm:
                self._source = "bpm"
                self._bpm = float(bpm)
                self._beats = []
                self._energy = []
                self._accent_beats = set()
            else:
                self._source = None
                self._bpm = None
                self._beats = []
                self._energy = []
                self._accent_beats = set()
            return self._source

    def update_progress(self, progress_ms, is_playing):
        """Re-anchor the clock from a fresh elapsed-time report."""
        with self._lock:
            if self._track_id is None:
                return
            progress = (progress_ms or 0) / 1000.0
            if is_playing:
                self._track_start = time.time() - progress
            self._paused_pos = progress
            self._playing = bool(is_playing)

    def clear(self):
        with self._lock:
            self._track_id = None
            self._source = None
            self._bpm = None
            self._beats = []
            self._energy = []
            self._accent_beats = set()
            self._track_start = None
            self._paused_pos = 0.0
            self._playing = False

    # -- queries -------------------------------------------------------------

    def _position(self, now):
        """Track position in seconds at wall time ``now``."""
        if self._track_start is None:
            return self._paused_pos
        if not self._playing:
            return self._paused_pos
        return max(0.0, now - self._track_start)

    def is_locked(self):
        with self._lock:
            if self._tap_live():
                return True
            return self._source is not None and self._playing

    @property
    def playing(self):
        with self._lock:
            return self._playing

    @property
    def bpm(self):
        with self._lock:
            return self._bpm

    @property
    def source(self):
        with self._lock:
            return self._source

    def beat_interval(self):
        with self._lock:
            if self._tap_live():
                interval = self._tap.beat_interval()
                if interval:
                    return interval
            if self._source == "analysis" and len(self._beats) >= 2:
                diffs = [b - a for a, b in
                         zip(self._beats, self._beats[1:])]
                diffs = [d for d in diffs if 0.2 < d < 2.0]
                if diffs:
                    diffs.sort()
                    return diffs[len(diffs) // 2]
            if self._bpm:
                return 60.0 / self._bpm
            return None

    def _tap_phase(self, now):
        """(phase 0..1, beat_index) from live-tap onsets.

        Phase runs from the most recent onset; the beat index counts
        onsets seen plus whole beats extrapolated since the last one.
        Falls back to the BPM interval when the tap has too few
        onsets to measure one itself.
        """
        tap = self._tap
        last = tap.last_onset_time()
        count = tap.onset_count()
        if last is None:
            return 0.0, max(0, count - 1)
        interval = tap.beat_interval()
        if interval is None and self._bpm:
            interval = 60.0 / self._bpm
        if interval is None:
            return 0.0, max(0, count - 1)
        beats = max(0.0, now - last) / interval
        return beats % 1.0, (count - 1) + int(beats)

    def phase_at(self, when=None):
        """(phase 0..1, beat_index) at wall time ``when`` (default now).

        Returns (None, None) when there is no beat lock.
        """
        now = when if when is not None else time.time()
        with self._lock:
            if self._tap_live(now):
                return self._tap_phase(now)
            if self._source is None or not self._playing:
                return None, None
            pos = self._position(now)
            if self._source == "analysis" and self._beats:
                i = bisect.bisect_right(self._beats, pos) - 1
                if i < 0:
                    return 0.0, 0
                if i + 1 < len(self._beats):
                    span = self._beats[i + 1] - self._beats[i]
                    if span <= 0:
                        return 0.0, i
                    return (pos - self._beats[i]) / span, i
                interval = self.beat_interval() or 0.5
                return (pos - self._beats[i]) / interval % 1.0, i
            interval = self.beat_interval()
            if not interval:
                return None, None
            beat = pos / interval
            return beat % 1.0, int(beat)

    def next_beat_time(self, when=None):
        """Wall-clock time of the next beat (for pre-triggering)."""
        now = when if when is not None else time.time()
        with self._lock:
            if self._tap_live(now):
                tap = self._tap
                last = tap.last_onset_time()
                interval = tap.beat_interval()
                if interval is None and self._bpm:
                    interval = 60.0 / self._bpm
                if last is None or interval is None:
                    return None
                elapsed = max(0.0, now - last)
                beats = elapsed / interval
                # Next beat boundary at or after now.
                n = int(beats) + (0 if beats == int(beats) else 1)
                return last + n * interval
            if self._source is None or not self._playing:
                return None
            pos = self._position(now)
            if self._source == "analysis" and self._beats:
                i = bisect.bisect_right(self._beats, pos)
                if i < len(self._beats):
                    return now + (self._beats[i] - pos)
                interval = self.beat_interval() or 0.5
                return now + interval - (pos - self._beats[-1]) % interval
            interval = self.beat_interval()
            if not interval:
                return None
            return now + (interval - pos % interval)

    def energy_at(self, when=None):
        """Volume envelope 0..1 at wall time ``when``.

        Option A: the analysed energy curve. Option C: a beat-phase
        decay (attack on the beat, falling off) — honest about being
        a stand-in, not a measurement.
        """
        now = when if when is not None else time.time()
        with self._lock:
            if self._tap_live(now):
                return max(0.0, min(1.0, float(self._tap.energy or 0.0)))
            if self._source is None or not self._playing:
                return 0.0
            pos = self._position(now)
            if self._source == "analysis" and self._energy:
                times = [e["t"] for e in self._energy]
                i = bisect.bisect_right(times, pos) - 1
                if i < 0:
                    return self._energy[0]["e"]
                if i + 1 < len(self._energy):
                    e0 = self._energy[i]
                    e1 = self._energy[i + 1]
                    span = e1["t"] - e0["t"]
                    if span > 0:
                        f = (pos - e0["t"]) / span
                        return e0["e"] + (e1["e"] - e0["e"]) * f
                return self._energy[i]["e"]
            phase, _idx = self.phase_at(now)
            if phase is None:
                return 0.0
            return max(0.0, 1.0 - phase)

    def is_accent_beat(self, when=None):
        """True when the current beat is a strong onset (flashes)."""
        now = when if when is not None else time.time()
        with self._lock:
            if self._tap_live(now):
                # Just after a measured onset counts as an accent.
                phase, _idx = self._tap_phase(now)
                return phase is not None and phase < 0.25
            if self._source is None or not self._playing:
                return False
            _phase, idx = self.phase_at(now)
            if idx is None:
                return False
            if self._source == "analysis":
                return idx in self._accent_beats
            # Option C has no onset data: treat every 4th beat as an accent.
            return idx % 4 == 0

    def _accent_beat_indices(self):
        """Beat indices whose energy is in the top quartile."""
        if not self._beats or not self._energy:
            return set()
        per_beat = []
        for i, b in enumerate(self._beats):
            e = self._energy_at_pos(b)
            per_beat.append((e, i))
        if not per_beat:
            return set()
        per_beat.sort(reverse=True)
        top = max(1, len(per_beat) // 4)
        return {i for _e, i in per_beat[:top]}

    def _energy_at_pos(self, pos):
        if not self._energy:
            return 0.0
        times = [e["t"] for e in self._energy]
        i = bisect.bisect_right(times, pos) - 1
        return self._energy[max(0, i)]["e"] if i >= 0 else 0.0

    def status(self):
        with self._lock:
            phase, idx = self.phase_at()
            tap = self._tap
            if tap is None:
                tap_status = {"configured": False, "running": False,
                              "latency_ms": None, "last_onset_s": None}
            else:
                try:
                    tap_status = tap.status()
                except Exception:
                    tap_status = {"configured": True, "running": False,
                                  "latency_ms": None, "last_onset_s": None}
            return {
                "locked": self.is_locked(),
                "playing": self._playing,
                "source": self.effective_source(),
                "bpm": self._bpm,
                "track_id": self._track_id,
                "beat_index": idx,
                "phase": phase,
                "tap": tap_status,
            }
