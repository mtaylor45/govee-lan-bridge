"""Show states — Sprint 3, "The show runs itself".

A tiny state machine for what the house is doing::

    off -> attract -> show -> attract -> off ...

States:

* ``"off"`` — everything settled to a calm static scene (never
  dark mid-evening, never strobing). The lights sit on a warm
  static colour.
* ``"attract"`` — idle mode: a gentle slow loop through a calm
  palette, using an existing engine (the scene engine, slow
  fade). The house looks alive without running a show.
* ``"show"`` — a sequence, show or music sync is driving the
  lights.

Legal transitions::

    off -> attract, off -> show
    attract -> show, attract -> off
    show -> attract, show -> off

``set_state()`` raises ValueError on an illegal transition (and
on an unknown state). Setting the state the machine is already
in is a no-op, not an error — the bridge calls ``set_state`` from
several start/stop routes and a repeated start must not 500.

The machine holds its state in memory only (a restart starts in
``"off"``); the one persisted flag, ``disarmed``, lives in the
schedule store, not here. The light-driving work is injected as
three optional callbacks so this module never touches hardware
directly:

* ``on_attract`` — start the gentle attract loop.
* ``on_settle`` — stop everything and settle to a calm static
  scene (the ``"off"`` state).
* ``on_clear`` — stop the attract/settle loop when a show starts.

A callback that raises does not move the state back — the state
change is already recorded — but the error is kept in
:meth:`status` under ``"error"`` so the bridge can see it.
"""

import datetime
import threading

STATES = ("off", "attract", "show")

_TRANSITIONS = {
    "off": ("attract", "show"),
    "attract": ("show", "off"),
    "show": ("attract", "off"),
}


def _now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


class ShowStateMachine:
    """In-memory show state with guarded transitions."""

    def __init__(self, on_attract=None, on_settle=None, on_clear=None):
        self._lock = threading.Lock()
        self._state = "off"
        self._since = _now_iso()
        self._detail = {}
        self._last_error = None
        self._on_attract = on_attract
        self._on_settle = on_settle
        self._on_clear = on_clear

    @property
    def state(self):
        with self._lock:
            return self._state

    def can_go_to(self, new_state):
        """True when ``new_state`` is a legal move from here."""
        with self._lock:
            return new_state in _TRANSITIONS.get(self._state, ())

    def set_state(self, new_state, detail=None):
        """Move to ``new_state`` (raises ValueError if illegal).

        ``detail`` is an optional dict recorded in :meth:`status`
        (e.g. ``{"show": "show-xxxxxxxx"}``). Setting the current
        state again is a no-op that returns the state. The
        matching callback (attract / settle / clear) runs after
        the state is recorded.
        """
        if new_state not in STATES:
            raise ValueError(
                "unknown show state: %r (must be one of %s)"
                % (new_state, ", ".join(STATES)))
        with self._lock:
            current = self._state
            if new_state == current:
                if detail is not None:
                    self._detail = dict(detail)
                return current
            if new_state not in _TRANSITIONS[current]:
                raise ValueError(
                    "illegal show-state transition: %s -> %s"
                    % (current, new_state))
            self._state = new_state
            self._since = _now_iso()
            self._detail = dict(detail or {})
            self._last_error = None
        callback = {"attract": self._on_attract,
                    "off": self._on_settle,
                    "show": self._on_clear}.get(new_state)
        if callback is not None:
            try:
                callback()
            except Exception as e:  # noqa: BLE001 - record, don't move back
                with self._lock:
                    self._last_error = str(e)
        return new_state

    def refresh(self):
        """Re-run the current state's callback.

        Another route can replace the engine out from under the
        machine (a scene start replaces the attract loop while the
        state still says ``"attract"``); a later stop then needs
        the idle loop running again, not just the label. Returns
        the current state.
        """
        with self._lock:
            state = self._state
        callback = {"attract": self._on_attract,
                    "off": self._on_settle,
                    "show": self._on_clear}.get(state)
        if callback is not None:
            try:
                callback()
            except Exception as e:  # noqa: BLE001 - record, don't move back
                with self._lock:
                    self._last_error = str(e)
        return state

    def status(self):
        """``{"state", "since", "detail", "can_go_to", "error"}``."""
        with self._lock:
            return {
                "state": self._state,
                "since": self._since,
                "detail": dict(self._detail),
                "can_go_to": list(_TRANSITIONS[self._state]),
                "error": self._last_error,
            }
