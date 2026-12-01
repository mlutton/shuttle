"""By value, on the simulated world: a freeze whose box was not seen empty is listed among the boxes
not seen empty and ends the run as a call's box does, with the stop not confirmed. A freeze writes
into the place's git folders, so something may still be writing the place when later steps would
follow. The closing freeze ends the run after the instruction; the freeze after the setup call ends
it before the instruction. A freeze whose box was seen empty and that failed stays a failed freeze.
A test whose name starts with `unchanged` pins what a freeze did before.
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
tcc = importlib.import_module("by_value.test_closing_call")

RAISED = {
    "RuntimeError": lambda: RuntimeError("injected"),
    "KeyboardInterrupt": KeyboardInterrupt,
    "SystemExit": lambda: SystemExit(2),
}


def unreadable_from(world, freeze_number):
    """The scope of the `freeze_number`th freeze, and of the ones after it, cannot be read."""
    world.on_call(
        "git.freeze",
        lambda: world.will_raise("boundary.show", OSError("no bus"), nth=None),
        nth=freeze_number,
    )
    return world


def still_active(world, freeze_number):
    """The unit of the `freeze_number`th freeze is active when the freeze returns."""

    def hook():
        command = world.log[-1][1][0]
        unit = next(p.split("=", 1)[1] for p in command if p.startswith("--unit=")) + ".scope"
        world.units[unit] = {"LoadState": "loaded", "ActiveState": "active", "Result": "success"}

    world.on_call("git.freeze", hook, nth=freeze_number)
    return world


def the_stop_of(world, prefix, make):
    def maybe():
        _, args, _ = world.log[-1]
        if args[0].startswith(prefix):
            raise make()

    world.on_call("boundary.stop", maybe, nth=None)
    return world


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


def listed(site):
    return [{"kind": "box_not_seen_empty", "call": site}]


class TheClosingFreezeNotSeenEmpty(unittest.TestCase):
    WORLDS = {
        "its scope could not be read": lambda: unreadable_from(scenes.scene(), 1),
        "its unit is still active": lambda: still_active(scenes.scene(), 1),
    }

    def test_ends_the_run_as_stop_not_confirmed(self):
        for label, make in self.WORLDS.items():
            with self.subTest(label):
                _, receipt = state_after(make())
                ending = receipts.flat(receipt)["ending"]
                self.assertEqual(
                    (ending["ending"], ending["reason"], ending["failed_step"]),
                    ("execution_failed", "stop_not_confirmed", "stop_not_confirmed"),
                )
                self.assertIs(receipt["ending"]["everything_stopped"]["value"], False)

    def test_is_listed_and_says_it_in_the_one_sentence(self):
        for label, make in self.WORLDS.items():
            with self.subTest(label):
                state, receipt = state_after(make())
                self.assertEqual(state["boxes_not_empty"], ["freeze"])
                self.assertEqual(receipt["execution"]["anomalies"]["value"], listed("freeze"))
                self.assertEqual(
                    receipts.flat(receipt)["ending"]["reason_text"],
                    boundary.not_seen_empty_line("freeze"),
                )

    def test_unchanged_the_freeze_is_still_a_failed_freeze_and_nothing_is_delivered(self):
        state, _ = state_after(self.WORLDS["its scope could not be read"]())
        self.assertEqual(state["facts"]["closing_freeze"], "failed")
        self.assertNotIn("delivery", state["facts"])

    def test_a_stop_that_raised_lists_it_too(self):
        for name, make in RAISED.items():
            with self.subTest(name):
                world = the_stop_of(scenes.scene(), "shuttle-freeze-", make)
                state, receipt = state_after(world)
                self.assertEqual(state["boxes_not_empty"], ["freeze"])
                self.assertEqual(state["facts"]["stop"], "not_confirmed")
                self.assertEqual(receipts.flat(receipt)["ending"]["reason"], "stop_not_confirmed")

    def test_unchanged_a_freeze_that_failed_and_was_seen_empty_is_a_failed_freeze(self):
        world = scenes.scene()
        world.the_freeze = "fails"
        state, receipt = state_after(world)
        ending = receipts.flat(receipt)["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("execution_failed", "closing_freeze_failed", "closing_freeze"),
        )
        self.assertEqual(state.get("boxes_not_empty", []), [])

    def test_unchanged_a_freeze_that_was_seen_empty_is_not_listed(self):
        state, receipt = state_after(scenes.scene())
        self.assertEqual(state.get("boxes_not_empty", []), [])
        self.assertEqual(receipts.flat(receipt)["ending"]["ending"], "ended_by_itself")


class TheFreezeAfterTheSetupCallNotSeenEmpty(unittest.TestCase):
    def world(self, make=unreadable_from):
        return make(tcc.asked_thrice(None, None, None, tcc.document()), 1)

    def test_ends_the_run_before_the_instruction_as_stop_not_confirmed(self):
        for make in (unreadable_from, still_active):
            with self.subTest(make.__name__):
                world = self.world(make)
                state, receipt = state_after(world)
                ending = receipts.flat(receipt)["ending"]
                self.assertEqual(
                    (ending["ending"], ending["reason"], ending["failed_step"]),
                    ("execution_failed", "stop_not_confirmed", "stop_not_confirmed"),
                )
                self.assertNotIn("instruction_sent", state)
                self.assertEqual(len(world.started), 1)  # only the setup call was made

    def test_is_listed_and_says_it_in_the_one_sentence(self):
        for make in (unreadable_from, still_active):
            with self.subTest(make.__name__):
                state, receipt = state_after(self.world(make))
                self.assertEqual(state["boxes_not_empty"], ["setup_freeze"])
                self.assertEqual(receipt["execution"]["anomalies"]["value"], listed("setup_freeze"))
                self.assertEqual(
                    receipts.flat(receipt)["ending"]["reason_text"],
                    boundary.not_seen_empty_line("setup_freeze"),
                )

    def test_a_stop_that_raised_lists_it_too(self):
        for name, make in RAISED.items():
            with self.subTest(name):
                world = the_stop_of(self.world(lambda w, n: w), "shuttle-freeze-", make)
                state, receipt = state_after(world)
                self.assertEqual(state["boxes_not_empty"], ["setup_freeze"])
                self.assertEqual(receipts.flat(receipt)["ending"]["reason"], "stop_not_confirmed")

    def test_unchanged_a_freeze_that_failed_and_was_seen_empty_ends_the_run_as_before(self):
        world = tcc.asked_thrice(None, None, None, tcc.document())
        world.the_freeze = "fails"
        state, receipt = state_after(world)
        ending = receipts.flat(receipt)["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("could_not_start", "place_not_compared_after_setup", "setup_call"),
        )
        self.assertEqual(state.get("boxes_not_empty", []), [])


class ASetupCallWhoseStopRaised(unittest.TestCase):
    """The setup step fails, but its box was not seen empty first: the run ends as that, as it
    does when the stop returned and the look showed the box not settled."""

    def test_ends_the_run_as_stop_not_confirmed(self):
        for name, make in RAISED.items():
            with self.subTest(name):
                world = the_stop_of(
                    tcc.asked_thrice(None, None, None, tcc.document()), "shuttle-setup-", make
                )
                _, receipt = state_after(world)
                ending = receipts.flat(receipt)["ending"]
                self.assertEqual(
                    (ending["ending"], ending["reason"], ending["failed_step"]),
                    ("execution_failed", "stop_not_confirmed", "stop_not_confirmed"),
                )


if __name__ == "__main__":
    unittest.main()
