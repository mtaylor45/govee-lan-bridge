"""Tests for audio/beatclock.py — analyze_file writes its cache.

Regression test for v1.1.8: ``analyze_file`` referenced ``cache_path``
without ever defining it, so the first file analysed in the container
(where aubio IS installed) raised NameError, killed the scan thread,
and left Scan Library reporting 0 analysed / 0 cached / 0 errors.
The test suite never caught it because the test venv has no aubio, so
``analyze_file`` early-returned before reaching the broken line.
These tests stub aubio/numpy so the analysis path runs for real.
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import audio.beatclock as beatclock  # noqa: E402
from audio.beatclock import analyze_file, scan_library  # noqa: E402


class _FakeSource:
    samplerate = 44100

    def __call__(self):
        # No frames at all: the analysis loop breaks immediately, so
        # the numpy stub below is never touched.
        return [], 0


class _FakeTempo:
    def __call__(self, samples):
        return False

    def get_last(self):
        return 0

    def get_bpm(self):
        return 0.0


class _FakeAubio:
    def source(self, path, samplerate, hop):
        return _FakeSource()

    def tempo(self, *args):
        return _FakeTempo()


class AnalyzeFileCacheTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = os.path.join(self.tmp.name, "lib")
        self.cache = os.path.join(self.tmp.name, "analysis")
        os.makedirs(self.lib)
        self.track = os.path.join(self.lib, "track.mp3")
        with open(self.track, "wb") as f:
            f.write(b"\x00" * 64)
        self._orig_aubio = beatclock._aubio
        self._orig_np = beatclock._np
        beatclock._aubio = _FakeAubio()
        beatclock._np = object()

    def tearDown(self):
        beatclock._aubio = self._orig_aubio
        beatclock._np = self._orig_np
        self.tmp.cleanup()

    def test_analyze_file_writes_cache(self):
        analysis, err = analyze_file(self.track, self.cache)
        self.assertIsNone(err, err)
        self.assertIsNotNone(analysis)
        self.assertEqual(analysis["path"], os.path.abspath(self.track))
        cache_files = os.listdir(self.cache)
        self.assertEqual(len(cache_files), 1)
        self.assertTrue(cache_files[0].endswith(".json"))
        with open(os.path.join(self.cache, cache_files[0])) as f:
            self.assertEqual(json.load(f)["path"], os.path.abspath(self.track))

    def test_analyze_file_second_call_uses_cache(self):
        first, err1 = analyze_file(self.track, self.cache)
        self.assertIsNone(err1, err1)
        second, err2 = analyze_file(self.track, self.cache)
        self.assertIsNone(err2, err2)
        self.assertEqual(first, second)
        self.assertEqual(len(os.listdir(self.cache)), 1)

    def test_scan_library_analyses_one_file(self):
        analysed, skipped, errors = scan_library(self.lib, self.cache)
        self.assertEqual(errors, [])
        self.assertEqual((analysed, skipped), (1, 0))
        analysed, skipped, errors = scan_library(self.lib, self.cache)
        self.assertEqual(errors, [])
        self.assertEqual((analysed, skipped), (0, 1))

    def test_scan_library_survives_a_crashing_file(self):
        orig = beatclock.analyze_file

        def _boom(path, analysis_dir):
            raise RuntimeError("boom")

        try:
            beatclock.analyze_file = _boom
            analysed, skipped, errors = scan_library(self.lib, self.cache)
        finally:
            beatclock.analyze_file = orig
        self.assertEqual((analysed, skipped), (0, 0))
        self.assertEqual(len(errors), 1)
        self.assertIn("boom", errors[0])


if __name__ == "__main__":
    unittest.main()
