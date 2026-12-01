"""By value, on the simulated world: the sentence for a box not seen empty names an error only when
that error is why the box was not seen empty (its stop, or the look at it, raised). A clock that
fails afterwards, or a read after the stop that decided nothing about the box, is not named. A test
whose name starts with `unchanged` pins what the code did before.
"""

import importlib
import io
import os
import sys
import unittest

from shuttle.core import boundary
from shuttle.shell import run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
receipts = importlib.import_module("rehearsal.receipts")


def state_after(world):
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
    run._the_run(run.STEPS, state)
    return state, scenes.outcome(world)["receipt"]


def state_with_the_stop_step_failing_at_once(world):
    def failing(state):
        raise RuntimeError("injected")

    steps = [
        (name, failing if name == "stop_everything_and_confirm_empty" else step)
        for name, step in run.STEPS
    ]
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
    return state


def unreadable_instruction():
    world = scenes.scene()
    world.on_call(
        "processes.start",
        lambda: world.will_raise("boundary.show", OSError("no bus"), nth=None),
        nth=1,
    )
    return world


class AnInstructionBoxUnseenBecauseItsStateCouldNotBeRead(unittest.TestCase):
    def line(self, receipt):
        return receipts.flat(receipt)["ending"]["reason_text"]

    def test_a_clock_failing_afterwards_is_not_named(self):
        for error in (OSError("x"), RuntimeError("x"), KeyboardInterrupt(), SystemExit(2)):
            with self.subTest(type(error).__name__):
                world = unreadable_instruction()
                world.will_raise("clock.now", error, nth=8)
                state, receipt = state_after(world)
                self.assertEqual(self.line(receipt), boundary.not_seen_empty_line("instruction"))

    def test_a_late_read_after_the_stop_is_not_named(self):
        world = unreadable_instruction()
        world.will_raise("processes.read_report", RuntimeError("x"), nth=1)
        _, receipt = state_after(world)
        self.assertEqual(self.line(receipt), boundary.not_seen_empty_line("instruction"))

    def test_a_stop_step_that_failed_before_it_looked_names_nothing(self):
        # the step failed before it stopped or looked at the scope: its failure is not why the box
        # was not seen empty (it was not looked at), so the sentence names no error
        state = state_with_the_stop_step_failing_at_once(scenes.scene())
        self.assertEqual(state["boxes_not_empty"], ["instruction"])
        self.assertEqual(
            state["problems"]["stop_not_confirmed"], boundary.not_seen_empty_line("instruction")
        )

    def test_unchanged_a_stop_that_raised_is_named(self):
        for name, make in (
            ("RuntimeError", lambda: RuntimeError("x")),
            ("KeyboardInterrupt", KeyboardInterrupt),
        ):
            with self.subTest(name):
                world = scenes.scene()
                world.will_raise("boundary.stop", make(), nth=1)
                _, receipt = state_after(world)
                self.assertEqual(
                    self.line(receipt), boundary.not_seen_empty_line("instruction", name)
                )


if __name__ == "__main__":
    unittest.main()
