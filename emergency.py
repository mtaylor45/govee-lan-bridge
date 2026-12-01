"""Emergency stop + safe state (Sprint 3 — sprint plan §Sprint 3).

One big stop: halts every engine and lands the lights on a calm
static frame immediately, then disarms the scheduler so nothing
restarts the show until it is re-armed. Acceptance: the stop lands
within 1 s, including mid-strobe.

The calm frame reuses the codebase's own safe-state palette: warm
gold ``(255, 208, 118)`` — the top end of the candle effect's warm
range in ``bridge.py`` (``_effect_frame`` "candle") — a warm
white-ish static colour at a modest level, never a flash and never
dark.

Design rules (so a stuck engine can never block the stop):

* Stop flags first. Every stop callable is invoked; each runs in
  its own try/except (and its own short time budget) so one failing
  — or one whose thread is stuck in a join — cannot block the
  others or the static frame.
* The static frame is sent directly afterwards, without waiting on
  any engine thread. The engines' ``stop()`` methods set their stop
  flag before joining, so by the time the frame goes out no engine
  is still driving the lights (a thread that is genuinely stuck
  holds its flag set and its next frame never lands — the static
  frame is the last word).
* The scheduler is disarmed last, so nothing can restart the show
  behind the stop.

``emergency_stop_all(ctx)`` takes a dict of callables supplied by
``bridge.py`` (missing keys are skipped, not errors)::

    {"stop_scene": ..., "stop_effects": ..., "stop_music_sync": ...,
     "stop_sequence": ..., "stop_show": ...,
     "send_static_frame": ...,      # send_static_frame(rgb_tuple)
     "set_scheduler_disarmed": ...}

and returns a summary::

    {"stopped": [...], "static_sent": bool, "disarmed": bool,
     "errors": [...]}
"""

import threading
import time

# Warm gold — the candle effect's warm end (bridge.py _effect_frame).
# Calm, static, modest: well below full white, no flashing.
EMERGENCY_COLOR = (255, 208, 118)

# Per-callable time budget. Stops are flag-setting calls that return
# in milliseconds in the normal case; the budget only bites when an
# engine thread is stuck, and the static frame must still go out.
_STOP_TIMEOUT = 0.1

# The order the bridge itself uses when handing off between engines
# (scene/effects off, then music sync, then sequence, then show).
_STOP_KEYS = ("stop_scene", "stop_effects", "stop_music_sync",
              "stop_sequence", "stop_show")


def _call_with_timeout(fn, timeout):
    """Call ``fn()`` in a daemon thread, waiting at most ``timeout``.

    Returns ``(returned, error)`` — ``error`` is None on success, a
    short string on exception or timeout. The thread is daemonised,
    so a timed-out call can never block the caller.
    """
    result = {}

    def _run():
        try:
            result["value"] = fn()
        except Exception as e:  # noqa: BLE001 - reported, not raised
            result["error"] = "%s: %s" % (type(e).__name__, e)

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout=timeout)
    if t.is_alive():
        return False, "timed out after %.2fs" % timeout
    if "error" in result:
        return False, result["error"]
    return True, None


def emergency_stop_all(ctx):
    """Halt everything, land a calm static frame, disarm the scheduler.

    Never raises for a bad/missing callable — failures are recorded
    in the returned summary's ``errors`` list. Completes in well
    under 1 s in the normal case (stops are flag sets; the static
    frame is a direct send).
    """
    ctx = ctx or {}
    stopped = []
    errors = []

    for name in _STOP_KEYS:
        fn = ctx.get(name)
        if fn is None:
            continue
        if not callable(fn):
            errors.append("%s: not callable" % name)
            continue
        ok, err = _call_with_timeout(fn, _STOP_TIMEOUT)
        if ok:
            stopped.append(name)
        else:
            errors.append("%s: %s" % (name, err))

    static_sent = False
    send_frame = ctx.get("send_static_frame")
    if send_frame is None:
        errors.append("send_static_frame: missing")
    elif not callable(send_frame):
        errors.append("send_static_frame: not callable")
    else:
        ok, err = _call_with_timeout(
            lambda: send_frame(EMERGENCY_COLOR), _STOP_TIMEOUT * 5)
        static_sent = ok
        if not ok:
            errors.append("send_static_frame: %s" % err)

    disarmed = False
    disarm = ctx.get("set_scheduler_disarmed")
    if disarm is None:
        errors.append("set_scheduler_disarmed: missing")
    elif not callable(disarm):
        errors.append("set_scheduler_disarmed: not callable")
    else:
        ok, err = _call_with_timeout(disarm, _STOP_TIMEOUT)
        disarmed = ok
        if not ok:
            errors.append("set_scheduler_disarmed: %s" % err)

    return {
        "stopped": stopped,
        "static_sent": static_sent,
        "disarmed": disarmed,
        "errors": errors,
    }
