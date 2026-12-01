"""Show-state tests — Sprint 3, worker A (scheduler + show states).

``show_state.py``: legal/illegal transitions, the same-state
no-op, callback wiring (attract / settle / clear) through stub
engines, and the status shape. No lights or bridge needed.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from show_state import ShowStateMachine


class StubEngines:
    """Stand-ins for the bridge's attract/settle/clear callbacks."""

    def __init__(self):
        self.calls = []

    def start_attract(self):
        self.calls.append("attract")

    def settle(self):
        self.calls.append("settle")

    def clear(self):
        self.calls.append("clear")


class StateMachineTestCase(unittest.TestCase):
    def setUp(self):
        self.engines = StubEngines()
        self.machine = ShowStateMachine(
            on_attract=self.engines.start_attract,
            on_settle=self.engines.settle,
            on_clear=self.engines.clear)

    def test_initial_state_is_off(self):
        self.assertEqual(self.machine.state, "off")
        st = self.machine.status()
        self.assertEqual(st["state"], "off")
        self.assertEqual(st["can_go_to"], ["attract", "show"])
        self.assertIsNone(st["error"])

    def test_legal_transitions(self):
        self.assertEqual(self.machine.set_state("attract"), "attract")
        self.assertEqual(self.machine.set_state("show"), "show")
        self.assertEqual(self.machine.set_state("attract"), "attract")
        self.assertEqual(self.machine.set_state("off"), "off")
        self.assertEqual(self.machine.set_state("show"), "show")
        self.assertEqual(self.machine.set_state("off"), "off")

    def test_all_legal_moves_from_each_state(self):
        cases = {
            "off": ["attract", "show"],
            "attract": ["show", "off"],
            "show": ["attract", "off"],
        }
        for start, targets in cases.items():
            for target in targets:
                machine = ShowStateMachine()
                if start != "off":
                    machine.set_state(start)
                self.assertTrue(machine.can_go_to(target),
                                "%s -> %s should be legal" % (start, target))
                self.assertEqual(machine.set_state(target), target)

    def test_illegal_transitions_raise(self):
        # There is no self-transition and no way back into a state
        # except through the table: off has no incoming edge, so
        # the only illegal moves are the ones the table omits.
        # The machine only exposes illegal moves via unknown states
        # and, for a fresh machine, every listed move is legal —
        # so exercise illegality through an unknown state and
        # through a direct bad value.
        with self.assertRaises(ValueError):
            self.machine.set_state("dancing")
        with self.assertRaises(ValueError):
            self.machine.set_state("")
        with self.assertRaises(ValueError):
            self.machine.set_state(None)
        # State is unchanged after a failed transition.
        self.assertEqual(self.machine.state, "off")

    def test_same_state_is_noop(self):
        self.assertEqual(self.machine.set_state("off"), "off")
        self.assertEqual(self.engines.calls, [])
        self.machine.set_state("attract")
        self.assertEqual(self.machine.set_state("attract"), "attract")
        self.assertEqual(self.engines.calls, ["attract"])

    def test_callbacks_fire_per_state(self):
        self.machine.set_state("attract")
        self.machine.set_state("show")
        self.machine.set_state("attract")
        self.machine.set_state("off")
        self.assertEqual(self.engines.calls,
                         ["attract", "clear", "attract", "settle"])

    def test_attract_calls_existing_engine_not_a_new_one(self):
        # The machine never builds an engine: with no callbacks it
        # still transitions fine, and the caller owns the engines.
        bare = ShowStateMachine()
        self.assertEqual(bare.set_state("attract"), "attract")
        self.assertEqual(bare.set_state("off"), "off")

    def test_callback_failure_is_recorded_not_fatal(self):
        def _boom():
            raise RuntimeError("light unreachable")

        machine = ShowStateMachine(on_attract=_boom)
        self.assertEqual(machine.set_state("attract"), "attract")
        self.assertEqual(machine.status()["error"], "light unreachable")
        # The state still moved; a later good transition clears it.
        self.assertEqual(machine.set_state("off"), "off")
        self.assertIsNone(machine.status()["error"])

    def test_refresh_reruns_current_state_callback(self):
        self.machine.set_state("attract")
        self.assertEqual(self.engines.calls, ["attract"])
        # Same state again is a no-op, but refresh restarts the loop.
        self.machine.set_state("attract")
        self.assertEqual(self.engines.calls, ["attract"])
        self.assertEqual(self.machine.refresh(), "attract")
        self.assertEqual(self.engines.calls, ["attract", "attract"])

    def test_detail_is_recorded(self):
        self.machine.set_state("show", detail={"show": "show-abc"})
        self.assertEqual(self.machine.status()["detail"],
                         {"show": "show-abc"})
        self.machine.set_state("attract")
        self.assertEqual(self.machine.status()["detail"], {})

    def test_status_can_go_to_follows_state(self):
        self.assertEqual(self.machine.status()["can_go_to"],
                         ["attract", "show"])
        self.machine.set_state("show")
        self.assertEqual(self.machine.status()["can_go_to"],
                         ["attract", "off"])


if __name__ == "__main__":
    unittest.main()
