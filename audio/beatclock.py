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
  that keeps lights moving rather than frozen.

**Option B — live audio tap — is deliberately NOT implemented here.**
See :class:`LiveAudioTap`: it needs a player on the analysis host
whose output can be tapped (loopback/pipe), which is a deployment
decision still open (design §5, option B; §12 decision 2).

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
    cache_path = os.path.join(analysis_dir,
                              analysis_cache_key(path) + ".json")
    if os.path.exists(cache_path):
        try:
            with open(cache_path) as f:
                return json.load(f), None
        except Exception:
            pass  # corrupt cache: re-analyse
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
    with open(tmp, "w") as f:
        json.dump(analysis, f)
    os.replace(tmp, cache_path)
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
            _analysis, err = analyze_file(path, analysis_dir)
            if err:
                errors.append(err)
            else:
                analysed += 1
            if progress_cb:
                progress_cb(path, analysed, skipped, len(errors))
    return analysed, skipped, errors


# ----------------------------------------------------------------------------
# Option B — live audio tap (NOT IMPLEMENTED — stub by design)
# ----------------------------------------------------------------------------

class LiveAudioTap:
    """Live audio tap for streams (design §5, Option B) — NOT implemented.

    This is the piece that would give true beat/onset detection for
    Spotify and Plexamp streams: a player runs on the analysis host
    (e.g. a Snapcast client or DLNA renderer in the stack), the
    bridge taps that player's output (loopback / pipe) and runs aubio
    onset detection in real time (~50–150 ms latency).

    It is a stub on purpose: which player, and where the audio flows,
    is a deployment decision still open (design §12, decision 2).
    Until it lands, streams use Option C (BPM fallback) and local
    files use Option A. Do not fake a tap from a room microphone —
    the design explicitly rejects that (voices, TV, Elaria).
    """

    def __init__(self, *args, **kwargs):
        raise NotImplementedError(
            "LiveAudioTap (design §5 Option B) is not implemented yet: "
            "it needs a player on the analysis host whose output can be "
            "tapped. See docs/music-sync-design.md §5.")


# ----------------------------------------------------------------------------
# Beat clock
# ----------------------------------------------------------------------------

class BeatClock:
    """Phase-locked beat clock for one playing track.

    Sources, in priority order: Option A analysis (beat grid), Option C
    BPM (free-running, re-synced on elapsed-time reports). The clock
    is anchored to the track start wall-clock time and re-anchored
    whenever fresh elapsed time arrives, so drift stays bounded.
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
        self._frozen_pos = 0.0         # position while paused
        self._playing = False

    # -- track setup ---------------------------------------------------------

    def set_track(self, track, bpm_override=None):
        """Start (or re-start) the clock for a track dict from MA/Spotify.

        ``track`` needs ``track_id``, ``progress_ms`` and ``is_playing``;
        it may carry ``bpm`` in ``metadata`` and a ``local_path`` /
        ``uri`` for local files. Returns the source chosen.
        """
        if not track:
            self.clear()
            return None
        track_id = track.get("track_id") or track.get("uri")
        with self._lock:
            if track_id and track_id == self._track_id and self._playing \
                    == bool(track.get("is_playing")):
                return self._source  # same track, still going
            self._track_id = track_id
            self._playing = bool(track.get("is_playing"))
            progress = (track.get("progress_ms") or 0) / 1000.0
            self._track_start = time.time() - progress
            self._frozen_pos = progress
            self._duration = (track.get("duration_ms") or 0) / 1000.0 or None
            bpm = bpm_override
            if bpm is None:
                meta = track.get("metadata") or {}
                bpm = meta.get("bpm") or meta.get("tempo")
            analysis = None
            local_path = track.get("local_path")
            if local_path:
                analysis, _err = analyze_file(local_path, self.analysis_dir)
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
            self._frozen_pos = progress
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
            self._frozen_pos = 0.0
            self._playing = False

    # -- queries -------------------------------------------------------------

    def _position(self, now):
        """Track position in seconds at wall time ``now``."""
        if self._track_start is None:
            return self._frozen_pos
        if not self._playing:
            return self._frozen_pos
        return max(0.0, now - self._track_start)

    def is_locked(self):
        with self._lock:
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

    def phase_at(self, when=None):
        """(phase 0..1, beat_index) at wall time ``when`` (default now).

        Returns (None, None) when there is no beat lock.
        """
        now = when if when is not None else time.time()
        with self._lock:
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
            return {
                "locked": self.is_locked(),
                "playing": self._playing,
                "source": self._source,
                "bpm": self._bpm,
                "track_id": self._track_id,
                "beat_index": idx,
                "phase": phase,
            }
