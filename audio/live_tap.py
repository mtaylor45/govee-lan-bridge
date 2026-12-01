"""Live audio tap for streams (design §5, Option B) — Sprint 3.

A player runs on the analysis host (e.g. a Snapcast client or a DLNA
renderer in the stack) and the bridge taps that player's output. The
tap is a configurable PCM consumer — it reads 16-bit PCM from a named
pipe (FIFO) or a TCP socket, runs onset detection over it in real
time, and emits onset times plus a running energy estimate for the
:class:`~audio.beatclock.BeatClock` to lock to.

Host setup (what must run on the host — the bridge does NOT do this):

* **Snapcast (recommended).** Run ``snapclient`` on the analysis host
  and point Music Assistant at the Snapcast server as the player
  (or add the analysis player to an MA player group with the real
  speakers, so the same stream is duplicated to it). Give snapclient
  a PCM pipe backend, e.g.::

      snapclient --host <snapserver> --player pipe:/tmp/snapcast.pcm

  (exact flag spelling depends on the snapclient version — check
  ``snapclient --help``; the pipe backend writes raw 16-bit PCM).
  Then set ``data/live_tap.json`` to::

      {"type": "pipe", "path": "/tmp/snapcast.pcm",
       "sample_rate": 48000, "channels": 1}

* **Any player that can write raw PCM to a pipe or TCP socket** works
  the same way: a DLNA renderer with a pipe sink, ``ffmpeg`` re-encoding
  a stream to ``s16le`` PCM piped to a FIFO, or a small TCP server
  forwarding PCM. The tap only ever reads PCM; it never opens an
  audio device.

* **What the tap is NOT:** it never reads a room microphone. The
  design explicitly rejects that (voices, TV, Elaria) — there is no
  microphone code path anywhere in this module.

Onset detection: ``aubio`` is used when it is installed (it is in
``requirements.txt``); otherwise a small stdlib energy-based detector
runs instead (see :class:`OnsetDetector`). Which backend is active is
reported by ``OnsetDetector.backend`` and by ``LiveAudioTap.status``,
so a deployment can tell at a glance whether it is getting aubio
onsets or the stdlib fallback.

The tap is OPTIONAL and OFF by default: config lives in
``data/live_tap.json`` (``data/`` is gitignored). No config file, or
an invalid one, means no tap is created and the beat clock behaves
exactly as before (Option A analysis / Option C BPM fallback). When
the tap is configured and running but goes quiet (no audio for
``quiet_timeout`` seconds), the beat clock falls back to its previous
source without crashing.
"""

import collections
import json
import math
import os
import socket
import threading
import time

try:
    import aubio as _aubio
except ImportError:  # pragma: no cover - degraded mode (no aubio in venv)
    _aubio = None

# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

DEFAULT_SAMPLE_RATE = 48000
DEFAULT_CHANNELS = 1
# No audio for this long => the tap is "quiet" and the beat clock falls
# back to its previous source.
DEFAULT_QUIET_TIMEOUT_S = 2.0
TAP_CONFIG_FILENAME = "live_tap.json"

# Hop size for the stdlib onset detector, in samples per channel.
_HOP = 512
# Onset thresholds for the stdlib detector (see OnsetDetector).
_ONSET_FLOOR = 0.08          # absolute RMS floor — silence never onsets
_ONSET_SIGMA = 2.0           # energy must exceed mean + sigma * std
_ONSET_RATIO = 1.5           # ... and 1.5x the previous hop's energy
_ONSET_REFRACTORY_S = 0.06   # minimum gap between onsets
_HISTORY_HOPS = 43           # ~0.46 s of history at 48 kHz / 512 hop


def validate_tap_config(cfg):
    """Validate a tap config dict; return the normalised config.

    Config shape: ``{"type": "pipe"|"tcp", "path"|"host"+"port",
    "sample_rate": int, "channels": 1|2}``. Raises ``ValueError`` with
    a clear message on bad input.
    """
    if not isinstance(cfg, dict):
        raise ValueError("live tap config must be a JSON object")
    ctype = cfg.get("type")
    if ctype not in ("pipe", "tcp"):
        raise ValueError(
            "live tap config 'type' must be 'pipe' or 'tcp', got %r"
            % (ctype,))
    out = {"type": ctype,
           "sample_rate": DEFAULT_SAMPLE_RATE,
           "channels": DEFAULT_CHANNELS}
    if "sample_rate" in cfg and cfg["sample_rate"] is not None:
        try:
            sr = int(cfg["sample_rate"])
        except (TypeError, ValueError):
            raise ValueError("live tap 'sample_rate' must be an integer")
        if not 8000 <= sr <= 192000:
            raise ValueError(
                "live tap 'sample_rate' must be 8000..192000, got %d" % sr)
        out["sample_rate"] = sr
    if "channels" in cfg and cfg["channels"] is not None:
        try:
            ch = int(cfg["channels"])
        except (TypeError, ValueError):
            raise ValueError("live tap 'channels' must be an integer")
        if ch not in (1, 2):
            raise ValueError(
                "live tap 'channels' must be 1 or 2, got %d" % ch)
        out["channels"] = ch
    if "quiet_timeout_s" in cfg and cfg["quiet_timeout_s"] is not None:
        try:
            qt = float(cfg["quiet_timeout_s"])
        except (TypeError, ValueError):
            raise ValueError("live tap 'quiet_timeout_s' must be a number")
        if not 0.5 <= qt <= 30.0:
            raise ValueError(
                "live tap 'quiet_timeout_s' must be 0.5..30, got %r" % qt)
        out["quiet_timeout_s"] = qt
    else:
        out["quiet_timeout_s"] = DEFAULT_QUIET_TIMEOUT_S
    if ctype == "pipe":
        path = cfg.get("path")
        if not isinstance(path, str) or not path:
            raise ValueError(
                "live tap 'pipe' needs a non-empty 'path' (the FIFO)")
        out["path"] = path
    else:
        host = cfg.get("host")
        if not isinstance(host, str) or not host:
            raise ValueError("live tap 'tcp' needs a non-empty 'host'")
        try:
            port = int(cfg.get("port"))
        except (TypeError, ValueError):
            raise ValueError("live tap 'tcp' needs an integer 'port'")
        if not 1 <= port <= 65535:
            raise ValueError(
                "live tap 'port' must be 1..65535, got %d" % port)
        out["host"] = host
        out["port"] = port
    return out


def load_tap_config(data_dir):
    """Load and validate ``data/live_tap.json``.

    Returns the normalised config dict, or ``None`` when the file
    does not exist (tap off — the normal default). Raises
    ``ValueError`` on malformed JSON or an invalid config, so the
    caller can log it and continue with the tap off.
    """
    path = os.path.join(data_dir, TAP_CONFIG_FILENAME)
    if not os.path.exists(path):
        return None
    try:
        with open(path) as f:
            raw = json.load(f)
    except (ValueError, OSError) as e:
        raise ValueError("live tap config %s is unreadable: %s"
                         % (path, e))
    return validate_tap_config(raw)


def save_tap_config(data_dir, cfg):
    """Validate and write ``data/live_tap.json``. Returns the
    normalised config."""
    cfg = validate_tap_config(cfg)
    os.makedirs(data_dir, exist_ok=True)
    tmp = os.path.join(data_dir, TAP_CONFIG_FILENAME + ".tmp")
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, os.path.join(data_dir, TAP_CONFIG_FILENAME))
    return cfg


# ---------------------------------------------------------------------------
# onset detection
# ---------------------------------------------------------------------------

class OnsetDetector:
    """Onset detector over 16-bit PCM.

    Two backends, chosen at construction:

    * ``"aubio"`` — ``aubio.onset`` when aubio is installed.
    * ``"stdlib"`` — a small energy-based detector (no dependencies):
      per-hop RMS energy; an onset fires when the energy exceeds both
      an absolute floor and ``mean + sigma * std`` of the recent
      history, rises sharply over the previous hop, and is outside
      the refractory window. Sustained loud audio fires once, at its
      attack — it does not re-trigger every hop.

    ``feed(pcm_bytes)`` returns the list of onset times (seconds,
    relative to the first sample fed). ``energy`` is a smoothed
    0..1 loudness estimate (RMS normalised by a decaying running
    maximum).
    """

    def __init__(self, sample_rate=DEFAULT_SAMPLE_RATE, channels=1,
                 use_aubio=True):
        self.sample_rate = int(sample_rate)
        self.channels = int(channels)
        self.backend = "stdlib"
        self._aubio_onset = None
        if use_aubio and _aubio is not None:
            try:
                self._aubio_onset = _aubio.onset(
                    "default", 1024, _HOP, self.sample_rate)
                self.backend = "aubio"
            except Exception:
                self._aubio_onset = None
        self._buf = bytearray()       # leftover partial hop
        self._pos_s = 0.0             # stream position in seconds
        self._history = collections.deque(maxlen=_HISTORY_HOPS)
        self._prev_energy = 0.0
        self._last_onset_s = None
        self._energy_max = 0.0        # decaying running max RMS
        self._energy = 0.0            # smoothed 0..1 estimate
        self._onsets = []             # relative onset times (seconds)

    # -- public ------------------------------------------------------------

    @property
    def energy(self):
        """Smoothed loudness estimate, 0..1."""
        return self._energy

    @property
    def onsets(self):
        return list(self._onsets)

    def feed(self, pcm_bytes):
        """Feed raw 16-bit little-endian PCM; return new onset times
        (seconds, relative to stream start)."""
        if not pcm_bytes:
            return []
        self._buf += pcm_bytes
        frame = 2 * self.channels
        hop_bytes = _HOP * frame
        found = []
        while len(self._buf) >= hop_bytes:
            chunk = bytes(self._buf[:hop_bytes])
            del self._buf[:hop_bytes]
            t = self._pos_s
            self._pos_s += _HOP / float(self.sample_rate)
            if self.backend == "aubio":
                onset = self._feed_aubio(chunk)
            else:
                onset = self._feed_stdlib(chunk)
            if onset:
                self._onsets.append(t)
                self._last_onset_s = t
                found.append(t)
        return found

    # -- backends ----------------------------------------------------------

    def _feed_aubio(self, chunk):
        import numpy as _np  # aubio needs numpy; both are in requirements
        samples = _np.frombuffer(chunk, dtype="<i2").astype(_np.float32)
        if self.channels == 2:
            samples = samples.reshape(-1, 2).mean(axis=1)
        samples = samples / 32768.0
        if self._aubio_onset(samples):
            return True
        # Keep the energy estimate in step even on the aubio path.
        rms = float(_np.sqrt(_np.mean(samples ** 2))) if len(samples) else 0.0
        self._update_energy(rms)
        return False

    def _feed_stdlib(self, chunk):
        import struct
        n = len(chunk) // 2
        vals = struct.unpack("<%dh" % n, chunk)
        if self.channels == 2:
            # Mix stereo to mono, per sample pair.
            mono = [(vals[i] + vals[i + 1]) / 2.0
                    for i in range(0, n - 1, 2)]
        else:
            mono = vals
        if not mono:
            return False
        mean_sq = sum(v * v for v in mono) / len(mono)
        rms = math.sqrt(mean_sq) / 32768.0
        self._update_energy(rms)
        hist = list(self._history)
        if hist:
            mean = sum(hist) / len(hist)
            var = sum((h - mean) ** 2 for h in hist) / len(hist)
            std = math.sqrt(var)
            thresh = max(_ONSET_FLOOR, mean + _ONSET_SIGMA * std)
        else:
            thresh = _ONSET_FLOOR
        self._history.append(rms)
        if rms <= thresh:
            self._prev_energy = rms
            return False
        if rms < _ONSET_RATIO * max(self._prev_energy, 1e-6):
            self._prev_energy = rms
            return False
        if self._last_onset_s is not None and \
                self._pos_s - _HOP / float(self.sample_rate) \
                - self._last_onset_s < _ONSET_REFRACTORY_S:
            self._prev_energy = rms
            return False
        self._prev_energy = rms
        return True

    def _update_energy(self, rms):
        # Decaying running max, so the estimate adapts if the track
        # gets quieter; smoothed so it does not jitter hop to hop.
        self._energy_max = max(rms, self._energy_max * 0.999)
        target = rms / self._energy_max if self._energy_max > 1e-6 else 0.0
        self._energy = 0.7 * self._energy + 0.3 * min(1.0, target)


# ---------------------------------------------------------------------------
# the tap itself
# ---------------------------------------------------------------------------

class LiveAudioTap:
    """A running tap on a player's PCM output.

    ``config`` is a validated config dict (see
    :func:`validate_tap_config`). ``stream`` is an optional binary
    file-like object to read PCM from instead of opening the
    configured pipe/socket — used by tests (and by nothing else).

    A reader thread fills a small ring buffer; a consumer loop feeds
    the detector. :meth:`onset_times` returns wall-clock onset
    times; :meth:`beat_interval` is the median inter-onset interval
    (the beat clock's tempo estimate); :meth:`is_live` is True while
    audio has arrived recently. When the stream ends (EOF / socket
    closed) the tap stops cleanly and reports ``running == False``.
    """

    def __init__(self, config, stream=None):
        self.config = validate_tap_config(config)
        self._stream = stream
        self._detector = OnsetDetector(
            self.config["sample_rate"], self.config["channels"])
        self._lock = threading.Lock()
        self._running = False
        self._thread = None
        self._sock = None
        self._onsets = []             # wall-clock onset times
        self._last_audio_at = None    # wall time of the last PCM read
        self._last_onset_at = None    # wall time of the last onset
        self._buffered_bytes = 0
        self._latency_ms = 0.0
        self._error = None

    # -- lifecycle ---------------------------------------------------------

    def start(self):
        """Start the reader thread. No-op if already running."""
        if self._running:
            return
        self._running = True
        self._error = None
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                sock.close()
            except Exception:
                pass
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=3)
        self._thread = None

    @property
    def running(self):
        return self._running

    @property
    def backend(self):
        """Onset backend in use: "aubio" or "stdlib"."""
        return self._detector.backend

    @property
    def error(self):
        with self._lock:
            return self._error

    # -- queries -----------------------------------------------------------

    def onset_times(self):
        """Wall-clock onset times, oldest first."""
        with self._lock:
            return list(self._onsets)

    def onset_count(self):
        with self._lock:
            return len(self._onsets)

    def last_onset_time(self):
        """Wall-clock time of the most recent onset, or None."""
        with self._lock:
            return self._last_onset_at

    def last_onset_age_s(self, now=None):
        """Seconds since the most recent onset, or None if none yet."""
        now = now if now is not None else time.time()
        with self._lock:
            if self._last_onset_at is None:
                return None
            return max(0.0, now - self._last_onset_at)

    @property
    def energy(self):
        return self._detector.energy

    @property
    def latency_ms(self):
        """Measured tap latency in ms: PCM buffered in the ring plus
        per-chunk processing time. An estimate of how far behind the
        player the detector is — the beat clock reports it, it does
        not try to correct for it (the engine's own pre-trigger
        already absorbs ~100 ms)."""
        with self._lock:
            return round(self._latency_ms, 1)

    def beat_interval(self):
        """Median inter-onset interval in seconds (0.2..2.0 s window),
        or None when fewer than two usable onsets exist."""
        with self._lock:
            onsets = list(self._onsets)
        if len(onsets) < 2:
            return None
        diffs = [b - a for a, b in zip(onsets, onsets[1:])]
        diffs = [d for d in diffs if 0.2 < d < 2.0]
        if not diffs:
            return None
        diffs.sort()
        return diffs[len(diffs) // 2]

    def is_live(self, now=None):
        """True while the tap is running and audio arrived within
        ``quiet_timeout_s``. False the moment the player goes quiet
        — that is the beat clock's signal to fall back."""
        if not self._running:
            return False
        now = now if now is not None else time.time()
        with self._lock:
            last = self._last_audio_at
        if last is None:
            return False
        return (now - last) <= self.config["quiet_timeout_s"]

    def status(self):
        with self._lock:
            return {
                "configured": True,
                "running": self._running,
                "backend": self._detector.backend,
                "latency_ms": round(self._latency_ms, 1),
                "last_onset_s": (round(time.time() - self._last_onset_at, 2)
                                 if self._last_onset_at is not None
                                 else None),
                "onsets": len(self._onsets),
                "error": self._error,
            }

    # -- internals ---------------------------------------------------------

    def _open_source(self):
        """Open the configured PCM source; returns a binary file-like."""
        if self._stream is not None:
            return self._stream
        cfg = self.config
        if cfg["type"] == "pipe":
            # Opening a FIFO for read blocks until a writer opens it —
            # that is the correct behaviour (no writer, no audio).
            return open(cfg["path"], "rb")
        sock = socket.create_connection((cfg["host"], cfg["port"]),
                                        timeout=5)
        self._sock = sock
        return sock.makefile("rb")

    def _run(self):
        bytes_per_sec = self.config["sample_rate"] \
            * self.config["channels"] * 2
        # Stream clock: wall time of stream position 0. Onset wall
        # times are anchor + relative onset time. The anchor is set
        # on the first chunk and re-synced whenever the tap falls
        # behind (producer stalled); consumption is paced to realtime
        # so a buffered backlog cannot compress the onset spacing —
        # without pacing, a 2 s backlog drained in 50 ms would report
        # four onsets 12 ms apart and the beat clock would read a
        # nonsense tempo.
        anchor = None
        try:
            src = self._open_source()
        except Exception as e:  # noqa: BLE001 - tap must never crash bridge
            with self._lock:
                self._error = "could not open tap source: %s" % e
            self._running = False
            return
        try:
            while self._running:
                t0 = time.time()
                try:
                    chunk = src.read(4096)
                except Exception as e:  # noqa: BLE001
                    with self._lock:
                        self._error = "tap read failed: %s" % e
                    break
                if not chunk:
                    break  # EOF: player closed the pipe/socket
                now = time.time()
                with self._lock:
                    self._last_audio_at = now
                    self._buffered_bytes = len(chunk)
                if anchor is None:
                    anchor = now - self._detector._pos_s
                proc0 = time.time()
                rel_onsets = self._detector.feed(chunk)
                proc_ms = (time.time() - proc0) * 1000.0
                buffered_ms = (len(chunk) / float(bytes_per_sec)) * 1000.0
                pos = self._detector._pos_s
                # Behind: the audio just read is "now", not
                # anchor + pos — re-sync the anchor.
                if now - (anchor + pos) > 0.25:
                    anchor = now - pos
                if rel_onsets:
                    with self._lock:
                        for t in rel_onsets:
                            at = anchor + t
                            self._onsets.append(at)
                            self._last_onset_at = at
                        # Keep the list bounded (last ~5 minutes).
                        if len(self._onsets) > 600:
                            del self._onsets[:-600]
                with self._lock:
                    self._latency_ms = buffered_ms + proc_ms
                # Pace to realtime: if the audio just consumed runs
                # ahead of wall time (backlog draining), wait for
                # wall time to catch up. A realtime producer (a
                # Snapcast client writing as it plays) never triggers
                # this — the chunk arrives ~when it is due.
                ahead = (anchor + pos) - time.time()
                if ahead > 0.02:
                    time.sleep(min(ahead, 0.5))
                dt = time.time() - t0
                if dt < 0.005:
                    time.sleep(0.005)
        finally:
            try:
                if self._stream is None:
                    src.close()
            except Exception:
                pass
            self._running = False
