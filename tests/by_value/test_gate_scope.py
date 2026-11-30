"""By value, through the real steps on the simulated world: what a gate's scope is made to do.

A gate's scope is stopped by name and read whatever the gate's start reported and whatever
happened to the start, and (below) whatever happens between its start and its answer.
"""

import importlib
import os
import sys
import unittest

from shuttle.core import boundary, scope_names
from shuttle.shell import gates, scoped_run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
receipts = importlib.import_module("rehearsal.receipts")

GATE = {"name": "quota", "command": "gate", "arguments": [], "limit_seconds": 5}


def the_run(gate=GATE, program=(), before=None):
    """A run of one gate on the simulated world: (the world, the gate scope's unit, the receipt)."""
    world = scenes.scene(scenes.document(gates=[gate]))
    if program is not None:  # None: the gate's command is not there, and its start raises
        world.program(gate["command"], **dict(program))
    if before is not None:
        before(world)
    scenes.run_in(world)
    part = scenes.run_part(world)
    name = scope_names.scope_name("gate", scenes.REQUEST_ID, part, 0)
    return world, boundary.unit_of(name), scenes.outcome(world)["receipt"]


def units_of(world, operation):
    return [a[0] for a, _ in world.calls(operation)]


class AGatesScopeIsAlwaysStopped(unittest.TestCase):
    def test_a_gate_whose_start_was_not_reported_but_whose_scope_exists_is_stopped_and_read(self):
        world, unit, receipt = the_run(program={"fails_to_start": True, "exit_code": 1})
        self.assertIn(unit, units_of(world, "boundary.stop"))
        self.assertIn(unit, units_of(world, "boundary.show"))
        self.assertNotIn(unit, world.units)  # nothing of the gate is left running
        self.assertEqual(receipts.flat(receipt)["ending"]["failed_step"], "gates")  # still failed

    def test_a_gate_whose_start_raises_is_stopped_by_name(self):
        world, unit, _ = the_run(program=None)
        self.assertEqual(world.calls("processes.start")[0][0][0][0], "systemd-run")
        self.assertIn(unit, units_of(world, "boundary.stop"))
        self.assertIn(unit, units_of(world, "boundary.show"))

    def test_unchanged_a_gate_that_said_yes_is_still_stopped_and_read_once(self):
        world, unit, _ = the_run(program={"exit_code": 0})
        self.assertEqual(units_of(world, "boundary.stop").count(unit), 1)
        self.assertEqual(units_of(world, "boundary.show").count(unit), 1)


class AGatesScopeIsStoppedWhateverHappensBetweenItsStartAndItsAnswer(unittest.TestCase):
    ERRORS = {
        "an ordinary error": lambda: RuntimeError("injected"),
        "an OSError": lambda: OSError("injected"),
        "an interrupt": KeyboardInterrupt,
        "an exit": lambda: SystemExit(2),
    }

    def test_a_wait_that_raises_leaves_the_scope_stopped_by_name_and_the_gate_failed(self):
        for label, error in self.ERRORS.items():
            with self.subTest(label):
                world, unit, receipt = the_run(
                    before=lambda world, error=error: world.will_raise(
                        "processes.wait", error(), nth=1
                    )
                )
                self.assertIn(unit, units_of(world, "boundary.stop"))
                self.assertIn(unit, units_of(world, "boundary.show"))
                self.assertNotIn(unit, world.units)  # nothing of the gate is left running
                self.assertEqual(receipts.flat(receipt)["ending"]["failed_step"], "gates")

    def test_the_stop_comes_after_the_wait_that_raised_and_before_anything_else_is_asked(self):
        world, unit, _ = the_run(
            before=lambda world: world.will_raise("processes.wait", RuntimeError("injected"), nth=1)
        )
        operations = [
            name for name, _, _ in world.log if name.startswith(("processes.", "boundary."))
        ]
        wait = operations.index("processes.wait")
        self.assertEqual(operations[wait + 1], "boundary.stop")

    def test_the_error_that_goes_on_is_the_first_even_when_the_stop_fails_too(self):
        for label, error in self.ERRORS.items():
            with self.subTest(label):
                world = scenes.scene(scenes.document(gates=[GATE]))
                world.program("gate")
                world.will_raise("processes.wait", error(), nth=1)
                world.will_raise("boundary.show", RuntimeError("the manager failed"), nth=None)
                scopes = scoped_run.Scopes(world.operations, scenes.REQUEST_ID, "a" * 32)
                with self.assertRaises(type(error())):
                    gates.ask_gate(world.operations, scopes, GATE, {}, 0)


if __name__ == "__main__":
    unittest.main()
