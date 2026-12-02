"""By value, on the simulated world: a run that ended before the step that gathers the anomalies.
A gate whose box was not seen empty, and whose ask raised, says so in the reason of the failed
gates step. A run whose step that moves the kept files failed does not make a list from the boxes
alone (it reads as a list that could not be gathered).
"""

import importlib
import io
import os
import sys
import unittest

from shuttle.core import boundary
from shuttle.shell import run

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
scenes = importlib.import_module("rehearsal.scene")
receipts = importlib.import_module("rehearsal.receipts")

GATE = {"name": "quota", "command": "gate", "arguments": [], "limit_seconds": 5}
RAISED = {
    "RuntimeError": lambda: RuntimeError("injected"),
    "KeyboardInterrupt": KeyboardInterrupt,
    "SystemExit": lambda: SystemExit(2),
}


def state_after(world, steps=run.STEPS):
    state = {
        "document_path": scenes.DOCUMENT,
        "out": io.StringIO(),
        "err": io.StringIO(),
        "world": world.operations,
        "scopes_for": world.scopes_for,
        "facts": {},
        "stand_ins": {},
        "problems": {},
        "signal": None,
    }
    run._the_run(steps, state)
    return state, scenes.outcome(world)["receipt"]


class AGateWhoseAskRaised(unittest.TestCase):
    def test_the_refusal_step_failure_says_the_box_was_not_seen_empty(self):
        for name, make in RAISED.items():
            with self.subTest(name):
                world = scenes.scene(scenes.document(gates=[GATE]))
                world.program("gate")
                world.will_raise("processes.wait", RuntimeError("injected"), nth=1)
                world.will_raise("boundary.stop", make(), nth=1)
                state, receipt = state_after(world)
                self.assertEqual(state["boxes_not_empty"], ["gate"])
                text = receipts.flat(receipt)["ending"]["reason_text"]
                self.assertIn(boundary.not_seen_empty_line("gate"), text)


class ARunWhoseKeptFilesStepFailed(unittest.TestCase):
    def test_does_not_make_a_list_from_the_boxes_alone(self):
        world = scenes.scene()
        world.on_call(
            "processes.start",
            lambda: world.will_raise("boundary.show", OSError("no bus"), nth=None),
            nth=1,
        )

        def failing(state):
            raise RuntimeError("injected")

        steps = [(n, failing if n == "move_kept_files" else f) for n, f in run.STEPS]
        state, receipt = state_after(world, steps)
        self.assertEqual(state["boxes_not_empty"], ["instruction"])
        self.assertNotEqual(receipt["execution"]["anomalies"]["state"], "value")


if __name__ == "__main__":
    unittest.main()
