"""By value, on the simulated world: a scope whose stop raised was not seen empty.

The module says so (`Scopes.not_seen_empty`), and a call's site (the setup call and the closing
call) lists its box, ends the run as a box not seen empty does and says the stop was not confirmed,
where it recorded that everything was stopped while the closing call's unit was still active. The
cases are the closing call's stop raising a `RuntimeError`, a `KeyboardInterrupt` or a `SystemExit`,
with the call ending by itself, by its time limit and killed for the memory cap (nine runs).
"""

import importlib
import io
import os
import sys
import unittest

from shuttle.core import boundary
from shuttle.shell import run, scoped_run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
simulated = importlib.import_module("rehearsal.simulated_world")
scenes = importlib.import_module("rehearsal.scene")
receipts = importlib.import_module("rehearsal.receipts")
tcc = importlib.import_module("by_value.test_closing_call")

REQUEST = "sw"
PART = "0123456789abcdef0123456789abcdef"
CAP = 64 * 1024 * 1024
RAISED = {
    "RuntimeError": lambda: RuntimeError("injected"),
    "KeyboardInterrupt": KeyboardInterrupt,
    "SystemExit": lambda: SystemExit(2),
}
ENDINGS = {
    "by_itself": ({}, {}),
    "time_limit": ({"times_out": True}, {}),
    "memory_cap": ({"oom_kills": True}, {"memory_limit_bytes": CAP}),
}


class AScope(unittest.TestCase):
    def setUp(self):
        self.world = simulated.SimulatedWorld()
        self.ops = self.world.operations
        self.scopes = scoped_run.Scopes(self.ops, REQUEST, PART)

    def begun(self, kind="closing"):
        self.world.program("tool")
        scope = self.scopes.begin(kind)

        def launch(name):
            report = self.ops.processes.open_report()
            return self.ops.processes.start(boundary.scoped_argv(name, 5, ["tool"]), {}, report)

        self.scopes.start(scope, launch)
        return scope


class TheModuleSaysWhenItDidNotSeeTheScopeEmpty(AScope):
    def test_a_scope_never_started_has_nothing_in_it(self):
        scope = self.scopes.begin("closing")
        self.assertFalse(self.scopes.not_seen_empty(scope))

    def test_a_scope_that_is_running_was_not_seen_empty(self):
        scope = self.begun()
        self.assertTrue(self.scopes.not_seen_empty(scope))

    def test_a_scope_whose_stop_raised_was_not_seen_empty(self):
        scope = self.begun()
        self.world.will_raise("boundary.stop", RuntimeError("injected"), nth=1)
        with self.assertRaises(RuntimeError):
            self.scopes.finish(scope)
        self.assertTrue(self.scopes.not_seen_empty(scope))

    def test_a_scope_found_settled_after_its_stop_was_seen_empty_though_a_read_after_it_failed(
        self,
    ):
        scope = self.begun()
        self.world.will_raise("processes.wait", RuntimeError("injected"), nth=1)
        self.scopes.finish(scope)  # a failed read after the stop is the answer's, never raised
        self.assertFalse(self.scopes.not_seen_empty(scope))

    def test_a_scope_finished_and_found_empty_was_seen_empty(self):
        scope = self.begun()
        self.assertTrue(self.scopes.finish(scope).empty)
        self.assertFalse(self.scopes.not_seen_empty(scope))

    def test_a_scope_finished_and_not_found_empty_was_not_seen_empty(self):
        scope = self.begun()
        self.world.will_raise("boundary.show", OSError("no bus"), nth=None)
        self.assertFalse(self.scopes.finish(scope).empty)
        self.assertTrue(self.scopes.not_seen_empty(scope))


def the_stop_of(world, prefix, error):
    """The stop of the unit whose name starts with `prefix` raises `error`; others are stopped."""

    def maybe():
        _, args, _ = world.log[-1]
        if args[0].startswith(prefix):
            raise error

    world.on_call("boundary.stop", maybe, nth=None)


def state_after(world):
    state = {
        "document_path": scenes.DOCUMENT,
        "out": io.StringIO(),
        "err": io.StringIO(),
        "world": world.operations,
        "facts": {},
        "stand_ins": {},
        "problems": {},
        "signal": None,
    }
    run._the_run(run.STEPS, state)
    return state


class AClosingCallWhoseStopRaised(unittest.TestCase):
    def run_it(self, ending, raised):
        behaviour, extra = ENDINGS[ending]
        world = tcc.asked_thrice(None, None, behaviour, tcc.document(**extra))
        the_stop_of(world, "shuttle-closing-", RAISED[raised]())
        state = state_after(world)
        return world, state, scenes.outcome(world)["receipt"]

    def test_lists_its_box_and_ends_the_run_with_the_stop_not_confirmed(self):
        for ending in ENDINGS:
            for raised in RAISED:
                with self.subTest(ending=ending, raised=raised):
                    world, state, receipt = self.run_it(ending, raised)
                    self.assertEqual(state["boxes_not_empty"], ["closing"])
                    self.assertEqual(state["facts"]["stop"], "not_confirmed")
                    self.assertEqual(
                        receipts.flat(receipt)["ending"]["reason"], "stop_not_confirmed"
                    )
                    self.assertEqual(
                        receipt["execution"]["anomalies"]["value"],
                        [{"kind": "box_not_seen_empty", "call": "closing"}],
                    )

    def test_does_not_say_everything_was_stopped(self):
        for ending in ENDINGS:
            for raised in RAISED:
                with self.subTest(ending=ending, raised=raised):
                    world, state, receipt = self.run_it(ending, raised)
                    self.assertTrue(any(u.startswith("shuttle-closing-") for u in world.units))
                    self.assertIs(receipt["ending"]["everything_stopped"]["value"], False)

    def test_says_it_in_the_one_sentence_with_the_error_that_made_it_unseen(self):
        for raised in RAISED:
            with self.subTest(raised=raised):
                _, state, _ = self.run_it("by_itself", raised)
                self.assertEqual(
                    state["problems"]["stop_not_confirmed"],
                    boundary.not_seen_empty_line("closing", raised),
                )


class ASetupCallWhoseStopRaised(unittest.TestCase):
    def test_lists_its_box(self):
        for raised in RAISED:
            with self.subTest(raised=raised):
                world = tcc.asked_thrice(None, None, None, tcc.document())
                the_stop_of(world, "shuttle-setup-", RAISED[raised]())
                state = state_after(world)
                self.assertEqual(state["boxes_not_empty"], ["setup"])
                self.assertEqual(
                    scenes.outcome(world)["receipt"]["execution"]["anomalies"]["value"],
                    [{"kind": "box_not_seen_empty", "call": "setup"}],
                )


if __name__ == "__main__":
    unittest.main()
