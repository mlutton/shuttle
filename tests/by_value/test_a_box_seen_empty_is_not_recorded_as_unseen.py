"""By value, on the simulated world: a box the scope module says was seen empty is never recorded
as one that was not, when a later step of the run fails. The instruction call's stop step stops
the scope and reads it settled; a clock or a read that fails after that leaves the receipt as it
always was (the step's own line, `everything_stopped` as the stop confirmation said). Where the
box was not seen empty the sentence stays. Also: a run refused by a gate lists its box, and a run
whose step that gathers the anomalies failed does not make a list from the boxes alone. A test
whose name starts with `unchanged` pins what the code did before.
"""

import importlib
import io
import os
import re
import sys
import unittest

from shuttle.core import boundary
from shuttle.shell import run

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
scenes = importlib.import_module("rehearsal.scene")
receipts = importlib.import_module("rehearsal.receipts")

STEP_FAILED = "the step stop everything and confirm empty failed ({}); nothing more can be said"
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


def seen_empty(state):
    return not state["scopes"].not_seen_empty(state["boundary_scope"])


class ABoxSeenEmptyThenAStepFailure(unittest.TestCase):
    def faults(self):
        yield "the third clock.timestamp", "clock.timestamp", 3
        yield "the first processes.wait", "processes.wait", 1

    def test_is_not_said_to_be_unseen_and_everything_stopped_is_not_changed(self):
        for label, op, nth in self.faults():
            for name, make in RAISED.items():
                with self.subTest(label, error=name):
                    world = scenes.scene()
                    world.will_raise(op, make(), nth=nth)
                    state, receipt = state_after(world)
                    self.assertTrue(seen_empty(state))
                    ending = receipts.flat(receipt)["ending"]
                    self.assertNotIn("was not seen empty", ending["reason_text"])
                    self.assertIsNot(receipt["ending"]["everything_stopped"]["value"], False)

    def test_the_stop_steps_clock_failing_after_the_stop_read_the_box_settled(self):
        world = scenes.scene()
        world.will_raise("clock.timestamp", KeyboardInterrupt(), nth=3)
        state, receipt = state_after(world)
        self.assertTrue(seen_empty(state))
        ending = receipts.flat(receipt)["ending"]
        self.assertEqual(ending["reason_text"], STEP_FAILED.format("KeyboardInterrupt"))
        self.assertIs(receipt["ending"]["everything_stopped"]["value"], True)
        self.assertEqual(ending["reason"], "stop_not_confirmed")

    def test_unchanged_a_box_not_seen_empty_keeps_the_sentence(self):
        world = scenes.scene()
        world.on_call(
            "processes.start",
            lambda: world.will_raise("boundary.show", OSError("no bus"), nth=None),
            nth=1,
        )
        world.will_raise("clock.timestamp", KeyboardInterrupt(), nth=3)
        state, receipt = state_after(world)
        self.assertFalse(seen_empty(state))
        self.assertEqual(
            receipts.flat(receipt)["ending"]["reason_text"],
            boundary.not_seen_empty_line("instruction"),
        )
        self.assertIs(receipt["ending"]["everything_stopped"]["value"], False)


class AWaitThatFailedBeforeABoxNotSeenEmpty(unittest.TestCase):
    def test_the_sentence_for_the_box_stands_over_the_wait_steps_line(self):
        # as at the base: the stop step's sentence, which says the place is not to be trusted,
        # replaces the line the failed wait step left
        world = scenes.scene()
        world.on_call(
            "processes.start",
            lambda: world.will_raise("boundary.show", OSError("no bus"), nth=None),
            nth=1,
        )
        world.will_raise("processes.poll", OSError("injected"), nth=1)
        state, receipt = state_after(world)
        self.assertFalse(seen_empty(state))
        self.assertEqual(
            receipts.flat(receipt)["ending"]["reason_text"],
            boundary.not_seen_empty_line("instruction"),
        )


class AScopeTheRunDidNotIssue(unittest.TestCase):
    def test_unchanged_a_scope_never_stopped_is_not_seen_empty_and_says_so(self):
        from shuttle.shell import scoped_run, stop_and_confirm_empty

        waiting = importlib.import_module("by_value.test_waiting")
        simulated = importlib.import_module("rehearsal.simulated_world")
        world = simulated.SimulatedWorld()
        state = waiting.a_state(world)
        elsewhere = scoped_run.Scopes(world.operations, world.means, "other", "f" * 32)
        state["boundary_scope"] = elsewhere.begin("executor")
        run.guarded("stop_everything_and_confirm_empty", stop_and_confirm_empty.step, state)
        self.assertEqual(
            state["problems"]["stop_not_confirmed"],
            boundary.not_seen_empty_line("instruction", "NotThisRunsScope"),
        )


class OnePlaceWritesTheList(unittest.TestCase):
    def test_no_other_module_writes_to_the_list_of_boxes_not_seen_empty(self):
        shell = os.path.join(os.path.dirname(os.path.dirname(HERE)), "shuttle", "shell")
        writers = []
        for name in sorted(os.listdir(shell)):
            if name.endswith(".py") and name != "box_not_empty.py":
                with open(os.path.join(shell, name), encoding="utf-8") as f:
                    text = f.read()
                if re.search(r"boxes_not_empty[\"'\]\)\s,\[]*\)?\.append", text) or (
                    '["boxes_not_empty"] =' in text
                ):
                    writers.append(name)
        self.assertEqual(writers, [])


if __name__ == "__main__":
    unittest.main()
