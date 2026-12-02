"""By value, on the simulated world: the run's clean-up, and the guard around the instruction
call's stop step, list the instruction call's box among the boxes not seen empty whenever they
record the run's stop as not confirmed, and say it in the one sentence for it. The clean-up did
not list it at all, and the guard said only that the step failed. A test whose name starts with
`unchanged` pins what they did before.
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

STOP_STEP = "stop_everything_and_confirm_empty"
RAISED = {
    "RuntimeError": lambda: RuntimeError("injected"),
    "KeyboardInterrupt": KeyboardInterrupt,
    "SystemExit": lambda: SystemExit(2),
}


def state_after(world, steps):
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


def without_the_stop_step():
    return [step for step in run.STEPS if step[0] != STOP_STEP]


def unreadable(world):
    world.on_call(
        "processes.start",
        lambda: world.will_raise("boundary.show", OSError("no bus"), nth=None),
        nth=1,
    )
    return world


class TheCleanUp(unittest.TestCase):
    """The stop step never ran, so the clean-up stops the instruction call's scope."""

    def test_a_box_it_did_not_see_empty_is_listed_with_the_sentence(self):
        state = state_after(unreadable(scenes.scene()), without_the_stop_step())
        self.assertEqual(state["facts"]["stop"], "not_confirmed")
        self.assertEqual(state["boxes_not_empty"], ["instruction"])
        self.assertEqual(
            state["problems"]["stop_not_confirmed"], boundary.not_seen_empty_line("instruction")
        )

    def test_a_stop_that_raised_is_listed_with_the_sentence_and_the_error(self):
        for name, make in RAISED.items():
            with self.subTest(name):
                world = scenes.scene()
                world.will_raise("boundary.stop", make(), nth=1)
                state = state_after(world, without_the_stop_step())
                self.assertEqual(state["facts"]["stop"], "not_confirmed")
                self.assertEqual(state["boxes_not_empty"], ["instruction"])
                self.assertEqual(
                    state["problems"]["stop_not_confirmed"],
                    boundary.not_seen_empty_line("instruction", name),
                )

    def test_unchanged_a_late_interrupt_after_a_stop_that_found_the_box_empty_is_not_dropped(self):
        # the stop's read stands as a read, and the interrupt is never dropped: the stop is not
        # confirmed, with the clean-up's own line; the box was seen empty, so it is not listed
        for name in ("KeyboardInterrupt", "SystemExit"):
            with self.subTest(name):
                world = scenes.scene()

                def late_wait(world=world, name=name):
                    _, args, _ = world.log[-1]
                    if len(args) > 1 and args[1] == boundary.GRACE_SECONDS:
                        raise RAISED[name]()

                world.on_call("processes.wait", late_wait, nth=None)
                state = state_after(world, without_the_stop_step())
                self.assertEqual(state["facts"]["stop"], "not_confirmed")
                self.assertEqual(state.get("boxes_not_empty", []), [])
                self.assertEqual(
                    state["problems"]["stop_not_confirmed"],
                    f"the last check on the boundary failed ({name}); "
                    "it cannot be said to have emptied",
                )

    def test_unchanged_a_box_it_saw_empty_is_not_listed(self):
        state = state_after(scenes.scene(), without_the_stop_step())
        self.assertEqual(state["facts"]["stop"], "confirmed")
        self.assertEqual(state.get("boxes_not_empty", []), [])
        self.assertNotIn("stop_not_confirmed", state["problems"])


class TheGuardAroundTheStopStep(unittest.TestCase):
    def test_unchanged_a_stop_step_that_raised_lists_the_box(self):
        for name, make in RAISED.items():
            with self.subTest(name):
                world = scenes.scene()
                world.will_raise("boundary.stop", make(), nth=1)
                state = state_after(world, run.STEPS)
                self.assertEqual(state["facts"]["stop"], "not_confirmed")
                self.assertEqual(state["boxes_not_empty"], ["instruction"])

    def test_a_stop_step_that_raised_says_it_in_the_one_sentence_with_the_error(self):
        for name, make in RAISED.items():
            with self.subTest(name):
                world = scenes.scene()
                world.will_raise("boundary.stop", make(), nth=1)
                state = state_after(world, run.STEPS)
                self.assertEqual(
                    state["problems"]["stop_not_confirmed"],
                    boundary.not_seen_empty_line("instruction", name),
                )

    def test_unchanged_a_wait_that_failed_does_not_list_a_box_the_stop_step_then_saw_empty(self):
        world = scenes.scene()
        world.will_raise("processes.poll", RuntimeError("injected"), nth=1)
        state = state_after(world, run.STEPS)
        self.assertEqual(state["facts"]["stop"], "confirmed")
        self.assertEqual(state.get("boxes_not_empty", []), [])


if __name__ == "__main__":
    unittest.main()
