"""By value, through the real steps on the simulated world: what a gate's scope is made to do.

A gate's scope is stopped by name and read whatever the gate's start reported and whatever
happened to the start, and (below) whatever happens between its start and its answer.
"""

import importlib
import os
import sys
import unittest

from shuttle.core import boundary, scope_names

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
receipts = importlib.import_module("rehearsal.receipts")

GATE = {"name": "quota", "command": "gate", "arguments": [], "limit_seconds": 5}


def the_run(gate=GATE, program=None, before=None):
    """A run of one gate on the simulated world: (the world, the gate scope's unit, the ending)."""
    world = scenes.scene(scenes.document(gates=[gate]))
    if program is not None:
        world.program("gate", **program)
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
        gate = {**GATE, "command": "no-such-gate"}
        world, unit, _ = the_run(gate=gate)
        self.assertEqual(world.calls("processes.start")[0][0][0][0], "systemd-run")
        self.assertIn(unit, units_of(world, "boundary.stop"))
        self.assertIn(unit, units_of(world, "boundary.show"))

    def test_unchanged_a_gate_that_said_yes_is_still_stopped_and_read_once(self):
        world, unit, _ = the_run(program={"exit_code": 0})
        self.assertEqual(units_of(world, "boundary.stop").count(unit), 1)
        self.assertEqual(units_of(world, "boundary.show").count(unit), 1)


if __name__ == "__main__":
    unittest.main()
