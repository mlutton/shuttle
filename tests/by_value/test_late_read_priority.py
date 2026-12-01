"""By value, through the real steps on the simulated world: when both reads after a stop fail, an
interrupt or an exit is never the one a caller drops, and a failing clock never decides whether a
stop was confirmed.

Last, which callers raise the clock's error (made after the answer is complete) and which ignore
it: the gate, the setup and closing calls and the closing freeze raise it; the freeze after the
setup call raises an interrupt and reads an ordinary error as "cannot tell"; the instruction
call's stop step and the run's clean-up ignore it, because they never read the clock for a
duration.

Both reads after the stop (the wait for the exit status and the read of the report) fail in the
same finish, with an ordinary error from one and an interrupt or an exit from the other, in each
order. The callers that look at one error (the instruction call's stop step, the run's clean-up,
the setup call and the closing call) must go on with the interrupt. The cells of
`test_late_reads.py` fail one read at a time and are not touched.
"""

import importlib
import io
import os
import sys
import unittest

from shuttle.core import boundary
from shuttle.shell import gates, run, scoped_run, stop_and_confirm_empty

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
simulated = importlib.import_module("rehearsal.simulated_world")
scenes = importlib.import_module("rehearsal.scene")
tcc = importlib.import_module("by_value.test_closing_call")
waiting = importlib.import_module("by_value.test_waiting")

STOP_STEP = "stop_everything_and_confirm_empty"
INTERRUPTS = {"KeyboardInterrupt": KeyboardInterrupt, "SystemExit": lambda: SystemExit(2)}
ORDINARY = RuntimeError


def arm(world, wait_error, report_error, target=1):
    """The `target`th wait for an exit status after a stop (the grace wait) raises `wait_error`
    and the `target`th report read raises `report_error`; the scope's own finish makes both."""
    seen = {"wait": 0, "report": 0}

    def on_wait():
        _, args, _ = world.log[-1]
        if len(args) > 1 and args[1] == boundary.GRACE_SECONDS:
            seen["wait"] += 1
            if seen["wait"] == target:
                raise wait_error

    def on_report():
        seen["report"] += 1
        if seen["report"] == target:
            raise report_error

    world.on_call("processes.wait", on_wait, nth=None)
    world.on_call("processes.read_report", on_report, nth=None)


def fail_the_clock_after_the_stop(world, make):
    """The first read of the clock after a grace wait raises `make()`; returns what happened."""
    once = {"after": False, "done": False}

    def after_the_grace_wait():
        _, args, _ = world.log[-1]
        if len(args) > 1 and args[1] == boundary.GRACE_SECONDS:
            once["after"] = True

    def the_clock():
        if once["after"] and not once["done"]:
            once["done"] = True
            raise make()

    world.on_call("processes.wait", after_the_grace_wait, nth=None)
    world.on_call("clock.now", the_clock, nth=None)
    return once


def orders():
    """(label, wait error, report error) for each type of interrupt, in each order."""
    for name, make in INTERRUPTS.items():
        yield f"wait ordinary, report {name}", ORDINARY("wait"), make()
        yield f"wait {name}, report ordinary", make(), ORDINARY("report")


class TheStopStep(unittest.TestCase):
    def test_goes_on_with_the_interrupt_and_has_written_what_the_stop_read(self):
        for label, wait_error, report_error in orders():
            with self.subTest(label):
                world = simulated.SimulatedWorld()
                state = waiting.a_state(world, exit_code=0)
                arm(world, wait_error, report_error)
                with self.assertRaises((KeyboardInterrupt, SystemExit)):
                    stop_and_confirm_empty.step(state)
                self.assertEqual(state["facts"]["stop"], "confirmed")


class TheCleanUp(unittest.TestCase):
    def test_goes_on_with_the_interrupt_so_the_stop_reads_as_not_confirmed(self):
        for label, wait_error, report_error in orders():
            with self.subTest(label):
                world = scenes.scene()
                arm(world, wait_error, report_error)
                steps = [step for step in run.STEPS if step[0] != STOP_STEP]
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
                self.assertEqual(state["facts"]["stop"], "not_confirmed")


class TheSetupAndClosingCalls(unittest.TestCase):
    def what_the_step_raised(self, which, wait_error, report_error):
        world = tcc.asked_thrice()
        arm(world, wait_error, report_error, target=1 if which == "setup" else 3)
        name = f"ask_the_{which}_call"
        caught = []

        def watched(real):
            def step(state):
                try:
                    real(state)
                except BaseException as error:
                    caught.append(error)
                    raise

            return step

        steps = [(n, watched(f) if n == name else f) for n, f in run.STEPS]
        scenes.run_in(world, steps=steps)
        return caught

    def test_the_call_fails_its_step_with_the_interrupt_not_the_ordinary_error(self):
        for which in ("setup", "closing"):
            for label, wait_error, report_error in orders():
                with self.subTest(f"{which}: {label}"):
                    caught = self.what_the_step_raised(which, wait_error, report_error)
                    interrupt = (
                        wait_error if not isinstance(wait_error, Exception) else report_error
                    )
                    self.assertEqual([type(error) for error in caught], [type(interrupt)])


class AFailingClockDoesNotDecideWhetherAStopWasConfirmed(unittest.TestCase):
    def test_the_stop_step_keeps_what_the_stop_read_when_the_clock_fails_after_it(self):
        for name, make in {**INTERRUPTS, "RuntimeError": lambda: RuntimeError("clock")}.items():
            with self.subTest(name):
                world = simulated.SimulatedWorld()
                state = waiting.a_state(world, exit_code=0)
                once = fail_the_clock_after_the_stop(world, make)
                try:
                    stop_and_confirm_empty.step(state)
                except BaseException as error:  # not a failure the unittest runner would survive
                    self.fail(f"the stop step failed with {type(error).__name__}")
                self.assertTrue(once["done"])  # the clock did fail, after the stop and its reads
                self.assertEqual(state["facts"]["stop"], "confirmed")


CLOCK_ERRORS = {**INTERRUPTS, "RuntimeError": lambda: RuntimeError("clock")}


def fail_the_clock_after(world, operation, make, nth=1):
    """The first read of the clock after the `nth` call of `operation` raises `make()`. A scope's
    answer makes that read after its reads of the status and the report."""
    seen = {"calls": 0, "armed": False, "done": False}

    def after_the_operation():
        seen["calls"] += 1
        if seen["calls"] == nth:
            seen["armed"] = True

    def the_clock():
        if seen["armed"] and not seen["done"]:
            seen["done"] = True
            raise make()

    world.on_call(operation, after_the_operation, nth=None)
    world.on_call("clock.now", the_clock, nth=None)
    return seen


class WhoRaisesTheClocksError(unittest.TestCase):
    def what_the_step_raised(self, world, name):
        caught = []

        def watched(real):
            def step(state):
                self.state = state
                try:
                    real(state)
                except BaseException as error:
                    caught.append(error)
                    raise

            return step

        steps = [(n, watched(f) if n == name else f) for n, f in run.STEPS]
        scenes.run_in(world, steps=steps)
        return caught

    def test_unchanged_the_gate_raises_it(self):
        for name, make in CLOCK_ERRORS.items():
            with self.subTest(name):
                world = simulated.SimulatedWorld()
                world.program("gate")
                ops = world.operations
                seen = fail_the_clock_after(world, "processes.read_report", make)
                scopes = scoped_run.Scopes(ops, world.means, "w-req", "w-part")
                gate = {"name": "g", "command": "gate", "arguments": [], "limit_seconds": 5}
                with self.assertRaises(type(make())):
                    gates.ask_gate(ops, scopes, gate, {}, 0, lambda: None)
                self.assertTrue(seen["done"])

    def test_unchanged_the_setup_and_closing_calls_raise_it(self):
        for which, nth in (("setup", 1), ("closing", 3)):
            for name, make in CLOCK_ERRORS.items():
                with self.subTest(f"{which}: {name}"):
                    world = tcc.asked_thrice()
                    seen = fail_the_clock_after(world, "processes.read_report", make, nth)
                    caught = self.what_the_step_raised(world, f"ask_the_{which}_call")
                    self.assertTrue(seen["done"])
                    self.assertEqual([type(error) for error in caught], [type(make())])

    def test_unchanged_the_closing_freeze_raises_it(self):
        for name, make in CLOCK_ERRORS.items():
            with self.subTest(name):
                world = scenes.scene()
                seen = fail_the_clock_after(world, "git.freeze", make)
                caught = self.what_the_step_raised(world, "take_closing_freeze")
                self.assertTrue(seen["done"])
                self.assertEqual([type(error) for error in caught], [type(make())])

    def test_unchanged_the_setup_freeze_raises_an_interrupt_and_reads_any_other_error_as_cannot_tell(
        self,
    ):
        for name, make in CLOCK_ERRORS.items():
            with self.subTest(name):
                world = tcc.asked_thrice()
                seen = fail_the_clock_after(world, "git.freeze", make)
                caught = self.what_the_step_raised(world, "ask_the_setup_call")
                self.assertTrue(seen["done"])
                if isinstance(make(), Exception):
                    self.assertEqual(caught, [])
                    self.assertFalse(self.state["setup_comparison"]["ok"])
                else:
                    self.assertEqual([type(error) for error in caught], [type(make())])

    def test_unchanged_the_cleanup_ignores_it(self):
        for name, make in CLOCK_ERRORS.items():
            with self.subTest(name):
                world = scenes.scene()
                seen = fail_the_clock_after(world, "processes.read_report", make)
                steps = [step for step in run.STEPS if step[0] != STOP_STEP]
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
                self.assertTrue(seen["done"])
                self.assertEqual(state["facts"]["stop"], "confirmed")


if __name__ == "__main__":
    unittest.main()
