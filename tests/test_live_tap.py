"""Tests for audio/live_tap.py and its BeatClock wiring (Sprint 3).

Run from the project root:  python3 -m unittest discover -s tests -v

Synthetic PCM (sine bursts on silence) is fed through a real FIFO,
a loopback TCP server, and an injected stream; a BeatClock checks
source switching and quiet fallback. No aubio/numpy is assumed —
this venv has neither, so the stdlib detector path is exercised.
"""

import io
import json
import math
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from audio.beatclock import BeatClock  # noqa: E402
from audio.live_tap import (  # noqa: E402
    LiveAudioTap, OnsetDetector, load_tap_config, save_tap_config,
    validate_tap_config)

SR = 48000


def synth_pcm(seconds=2.0, burst_every=0.5, burst_len=0.06, freq=440.0,
              amp=0.9):
    """Mono 16-bit PCM: loud sine bursts on silence, one per
    ``burst_every`` seconds."""
    n = int(seconds * SR)
    out = bytearray()
    for i in range(n):
        t = i / SR
        pos = t % burst_every
        if pos < burst_len:
            v = amp * math.sin(2 * math.pi * freq * t)
        else:
            v = 0.0
        out += struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32767))
    return bytes(out)


def silence_pcm(seconds=1.0):
    return b"\x00\x00" * int(seconds * SR)


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

class TestTapConfig(unittest.TestCase):
    def test_pipe_config_validated_and_defaulted(self):
        cfg = validate_tap_config({"type": "pipe", "path": "/tmp/x.pcm"})
        self.assertEqual(cfg, {"type": "pipe", "path": "/tmp/x.pcm",
                               "sample_rate": 48000, "channels": 1,
                               "quiet_timeout_s": 2.0})

    def test_tcp_config_validated(self):
        cfg = validate_tap_config({"type": "tcp", "host": "127.0.0.1",
                                   "port": 1234, "sample_rate": 44100,
                                   "channels": 2})
        self.assertEqual(cfg["sample_rate"], 44100)
        self.assertEqual(cfg["channels"], 2)

    def test_bad_configs_rejected(self):
        bad = [
            {},
            {"type": "mic", "path": "/tmp/x"},       # no mic, ever
            {"type": "pipe"},                        # no path
            {"type": "pipe", "path": ""},
            {"type": "tcp", "host": "127.0.0.1"},    # no port
            {"type": "tcp", "host": "127.0.0.1", "port": 99999},
            {"type": "pipe", "path": "/tmp/x",
             "sample_rate": 100},                    # too low
            {"type": "pipe", "path": "/tmp/x", "channels": 3},
            {"type": "pipe", "path": "/tmp/x",
             "quiet_timeout_s": 0.1},                # too short
            "not a dict",
        ]
        for cfg in bad:
            with self.assertRaises(ValueError, msg=repr(cfg)):
                validate_tap_config(cfg)

    def test_load_save_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(load_tap_config(d))  # no file: tap off
            saved = save_tap_config(
                d, {"type": "pipe", "path": "/tmp/snap.pcm"})
            self.assertEqual(load_tap_config(d), saved)
            with open(os.path.join(d, "live_tap.json")) as f:
                self.assertEqual(json.load(f)["type"], "pipe")

    def test_load_malformed_raises(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "live_tap.json"), "w") as f:
                f.write("{not json")
            with self.assertRaises(ValueError):
                load_tap_config(d)
            with open(os.path.join(d, "live_tap.json"), "w") as f:
                json.dump({"type": "pipe"}, f)  # missing path
            with self.assertRaises(ValueError):
                load_tap_config(d)


# ---------------------------------------------------------------------------
# onset detector (stdlib path — no aubio in this venv)
# ---------------------------------------------------------------------------

class TestOnsetDetector(unittest.TestCase):
    def test_backend_is_stdlib_without_aubio(self):
        self.assertEqual(OnsetDetector().backend, "stdlib")

    def test_finds_bursts_and_not_silence(self):
        det = OnsetDetector(sample_rate=SR, channels=1)
        pcm = synth_pcm(seconds=2.0, burst_every=0.5)
        found = []
        for i in range(0, len(pcm), 4096):
            found += det.feed(pcm[i:i + 4096])
        # Bursts at 0.0, 0.5, 1.0, 1.5 s — one onset each.
        self.assertEqual(len(found), 4)
        for got, want in zip(found, (0.0, 0.5, 1.0, 1.5)):
            self.assertAlmostEqual(got, want, delta=0.05)
        self.assertGreater(det.energy, 0.0)

    def test_silence_finds_nothing(self):
        det = OnsetDetector(sample_rate=SR, channels=1)
        found = det.feed(silence_pcm(2.0))
        self.assertEqual(found, [])
        self.assertEqual(det.energy, 0.0)

    def test_sustained_tone_fires_once(self):
        det = OnsetDetector(sample_rate=SR, channels=1)
        pcm = synth_pcm(seconds=1.0, burst_every=10.0, burst_len=1.0)
        found = []
        for i in range(0, len(pcm), 4096):
            found += det.feed(pcm[i:i + 4096])
        self.assertEqual(len(found), 1)


# ---------------------------------------------------------------------------
# the tap: pipe / tcp / injected stream
# ---------------------------------------------------------------------------

class TestLiveAudioTap(unittest.TestCase):
    def _wait_onsets(self, tap, n, timeout=3.0):
        deadline = time.time() + timeout
        while tap.onset_count() < n and time.time() < deadline:
            time.sleep(0.01)
        return tap.onset_count()

    def test_pipe_consumer_finds_onsets(self):
        with tempfile.TemporaryDirectory() as d:
            fifo = os.path.join(d, "tap.pcm")
            os.mkfifo(fifo)
            tap = LiveAudioTap({"type": "pipe", "path": fifo})
            tap.start()

            def writer():
                with open(fifo, "wb") as f:
                    f.write(synth_pcm(seconds=2.0, burst_every=0.5))
                    f.flush()
                    time.sleep(0.5)  # keep pipe open a beat

            t = threading.Thread(target=writer, daemon=True)
            t.start()
            self.assertEqual(self._wait_onsets(tap, 4), 4)
            self.assertTrue(tap.is_live())
            self.assertGreater(tap.latency_ms, 0)
            self.assertAlmostEqual(tap.beat_interval(), 0.5, delta=0.08)
            t.join(timeout=3)
            tap.stop()

    def test_tcp_consumer_finds_onsets(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]

        def serve():
            conn, _addr = server.accept()
            with conn:
                conn.sendall(synth_pcm(seconds=2.0, burst_every=0.5))
                time.sleep(0.5)

        t = threading.Thread(target=serve, daemon=True)
        t.start()
        tap = LiveAudioTap({"type": "tcp", "host": "127.0.0.1",
                            "port": port})
        tap.start()
        try:
            self.assertEqual(self._wait_onsets(tap, 4), 4)
            self.assertTrue(tap.is_live())
        finally:
            tap.stop()
            t.join(timeout=3)
            server.close()

    def test_injected_stream_and_eof_stops_cleanly(self):
        pcm = synth_pcm(seconds=1.0, burst_every=0.5)
        tap = LiveAudioTap({"type": "pipe", "path": "/tmp/never-opened"},
                           stream=io.BytesIO(pcm))
        tap.start()
        try:
            self.assertEqual(self._wait_onsets(tap, 2), 2)
            # EOF: the reader thread exits and running goes False.
            deadline = time.time() + 3.0
            while tap.running and time.time() < deadline:
                time.sleep(0.01)
            self.assertFalse(tap.running)
            self.assertIsNone(tap.error)
        finally:
            tap.stop()

    def test_bad_source_reports_error_without_crashing(self):
        tap = LiveAudioTap({"type": "pipe",
                            "path": "/tmp/does-not-exist-dir/x.pcm"})
        tap.start()
        deadline = time.time() + 3.0
        while tap.running and time.time() < deadline:
            time.sleep(0.01)
        self.assertFalse(tap.running)
        self.assertIsNotNone(tap.error)
        tap.stop()


# ---------------------------------------------------------------------------
# BeatClock wiring: tap off by default, live switching, quiet fallback
# ---------------------------------------------------------------------------

class TestBeatClockTapWiring(unittest.TestCase):
    def test_tap_off_default_leaves_behaviour_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            clock = BeatClock(d)
            st = clock.status()
            self.assertEqual(st["tap"], {"configured": False,
                                         "running": False,
                                         "latency_ms": None,
                                         "last_onset_s": None})
            clock.set_track({"track_id": "t1", "progress_ms": 0,
                             "is_playing": True,
                             "metadata": {"bpm": 120}})
            self.assertEqual(clock.source, "bpm")
            self.assertEqual(clock.status()["source"], "bpm")
            self.assertTrue(clock.is_locked())

    def test_tap_live_switches_source_and_falls_back_when_quiet(self):
        with tempfile.TemporaryDirectory() as d:
            clock = BeatClock(d)
            clock.set_track({"track_id": "t1", "progress_ms": 0,
                             "is_playing": True,
                             "metadata": {"bpm": 120}})
            self.assertEqual(clock.status()["source"], "bpm")

            reader, writer = socket.socketpair()
            tap = LiveAudioTap(
                {"type": "pipe", "path": "/tmp/unused",
                 "quiet_timeout_s": 0.5},
                stream=reader.makefile("rb"))
            clock.set_live_tap(tap)
            tap.start()
            try:
                # Feed bursts: the clock should switch to live_tap.
                writer.sendall(synth_pcm(seconds=1.5, burst_every=0.5))
                deadline = time.time() + 4.0
                while clock.status()["source"] != "live_tap" \
                        and time.time() < deadline:
                    time.sleep(0.01)
                st = clock.status()
                self.assertEqual(st["source"], "live_tap")
                self.assertTrue(st["locked"])
                self.assertTrue(st["tap"]["configured"])
                self.assertTrue(st["tap"]["running"])
                self.assertIsNotNone(st["tap"]["latency_ms"])
                self.assertIsNotNone(st["tap"]["last_onset_s"])
                # Wait for enough onsets to measure a tempo.
                deadline = time.time() + 4.0
                while tap.onset_count() < 3 and time.time() < deadline:
                    time.sleep(0.01)
                self.assertAlmostEqual(tap.beat_interval(), 0.5,
                                       delta=0.1)
                phase, idx = clock.phase_at()
                self.assertIsNotNone(phase)
                self.assertGreaterEqual(idx, 0)
                # Stop feeding: once the tap drains and goes quiet
                # (past its quiet timeout) the clock falls back to
                # the BPM source, without crashing.
                deadline = time.time() + 5.0
                while tap.is_live() and time.time() < deadline:
                    time.sleep(0.05)
                self.assertFalse(tap.is_live())
                st = clock.status()
                self.assertEqual(st["source"], "bpm")
                self.assertTrue(st["locked"])
            finally:
                writer.close()
                reader.close()
                tap.stop()
                clock.detach_tap()

    def test_attach_tap_alias_and_detach(self):
        with tempfile.TemporaryDirectory() as d:
            clock = BeatClock(d)
            tap = LiveAudioTap({"type": "pipe", "path": "/tmp/unused"},
                               stream=io.BytesIO(b""))
            clock.attach_tap(tap)
            self.assertIs(clock.live_tap, tap)
            self.assertTrue(clock.status()["tap"]["configured"])
            clock.detach_tap()
            self.assertIsNone(clock.live_tap)
            self.assertFalse(clock.status()["tap"]["configured"])
            tap.stop()


if __name__ == "__main__":
    unittest.main()
