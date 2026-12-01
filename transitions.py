"""Crossfade — beat-quantised blend between two light frames (Sprint 2).

Pure and unit-testable: no I/O, no threads. A :class:`Crossfade`
is built from the frame being left behind and then blends each new
frame toward it with smoothstep easing over ``beats`` beats at
``bpm``. Devices missing from the old frame fade in from their new
colour (no jump, no error).
"""

import time


def _smoothstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def _lerp_color(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


class Crossfade:
    """Blend from ``from_frame`` to whatever frame is passed in.

    ``from_frame`` is ``{device_id: (r, g, b)}``. ``beats`` is
    clamped to 1..4; ``bpm`` must be > 0. ``start`` is a
    ``time.monotonic()`` timestamp and exists only as a test hook —
    callers normally leave it unset so the fade starts now.
    """

    def __init__(self, from_frame, beats=2, bpm=120.0, start=None):
        self.from_frame = {dev: tuple(col)
                           for dev, col in (from_frame or {}).items()}
        self.beats = max(1.0, min(4.0, float(beats)))
        if bpm is None or float(bpm) <= 0:
            raise ValueError("bpm must be > 0")
        self.bpm = float(bpm)
        self.duration_seconds = self.beats * 60.0 / self.bpm
        self._start = start if start is not None else time.monotonic()

    @property
    def progress(self):
        """0..1 across the fade (wall-clock elapsed / duration)."""
        if self.duration_seconds <= 0:
            return 1.0
        return max(0.0, min(1.0, (time.monotonic() - self._start)
                             / self.duration_seconds))

    @property
    def done(self):
        return self.progress >= 1.0

    def blend(self, frame):
        """Return ``frame`` eased from ``from_frame`` at the current
        progress. Never raises on missing devices."""
        t = _smoothstep(self.progress)
        out = {}
        for dev, col in frame.items():
            start = self.from_frame.get(dev, col)
            out[dev] = _lerp_color(start, tuple(col), t)
        return out
