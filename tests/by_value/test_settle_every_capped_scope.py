"""By value, on the simulated world: a capped scope whose process exited by itself is read until it
settles before it is stopped, at every site that is capped (the instruction call, the setup call
and the closing call) and in the run's clean-up, with the manager's verdict arriving after the
process has gone. It crosses the module (`Scopes`) and the real steps. A test whose name starts
with `unchanged` pins what the sites did before.
"""

import importlib
import io
import os
import sys
import unittest

from shuttle.core import boundary, scope_names
from shuttle.shell import run, scoped_run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
simulated = importlib.import_module("rehearsal.simulated_world")
scenes = importlib.import_module("rehearsal.scene")
tcc = importlib.import_module("by_value.test_closing_call")

REQUEST = "sw"
PART = "0123456789abcdef0123456789abcdef"
CAP = 64 * 1024 * 1024
KILLED = {"LoadState": "loaded", "ActiveState": "failed", "Result": "oom-kill"}
STOP_STEP = "stop_everything_and_confirm_empty"


def verdict_arrives(world, prefix, read=3):
    """The `read`th look at a scope whose unit name starts with `prefix` finds the manager has
    ended it for the kernel's kill: the verdict arrives after the process has gone."""
    seen = {"reads": 0}

    def on_show():
        _, args, _ = world.log[-1]
        if args[0].startswith(prefix):
            seen["reads"] += 1
            if seen["reads"] == read:
                world.units[args[0]] = dict(KILLED)

    world.on_call("boundary.show", on_show, nth=None)


def boundary_calls(world, prefix, suffix=""):
    """The operations on a unit whose name starts with `prefix` and ends with `suffix`, in order."""
    return [
        operation
        for operation, args, _ in world.log
        if operation.startswith("boundary.")
        and args
        and str(args[0]).startswith(prefix)
        and str(args[0]).endswith(suffix)
    ]


class AScope(unittest.TestCase):
    def setUp(self):
        self.world = simulated.SimulatedWorld()
        self.ops = self.world.operations
        self.scopes = scoped_run.Scopes(self.ops, REQUEST, PART)

    def launch(self, command="tool"):
        def launch(name):
            report = self.ops.processes.open_report()
            return self.ops.processes.start(boundary.scoped_argv(name, 5, [command]), {}, report)

        return launch

    def begun(self, kind="executor", position=None, program=None, **options):
        self.world.program("tool", **(program or {}))
        scope = self.scopes.begin(kind, position=position, **options)
        process = self.scopes.start(scope, self.launch())
        return scope, process


class EveryCappedScopeIsSettledOnceItsProcessHasExited(AScope):
    def unit(self, kind="executor"):
        return boundary.unit_of(scope_names.scope_name(kind, REQUEST, PART))

    def test_a_capped_scope_that_exited_by_itself_is_read_until_the_verdict_arrives(self):
        for kind in ("executor", "setup", "closing"):
            with self.subTest(kind=kind):
                self.setUp()
                scope, process = self.begun(kind, capped=True, program={"exit_code": 137})
                unit = self.unit(kind)
                self.world.on_call(
                    "boundary.show",
                    lambda unit=unit: self.world.units.update({unit: dict(KILLED)}),
                    nth=3,
                )
                self.ops.processes.wait(process, 0)
                ended = self.scopes.finish(scope)
                self.assertEqual(ended.why, boundary.OVER_ITS_MEMORY_CAP)
                order = [op for op, _, _ in self.world.log if op.startswith("boundary.")]
                self.assertEqual(order[:4], ["boundary.show"] * 3 + ["boundary.stop"])

    def test_unchanged_a_capped_scope_whose_process_is_still_running_is_stopped_without_the_reads(
        self,
    ):
        scope, _ = self.begun(capped=True, program={"hangs": True})
        self.scopes.finish(scope)
        order = [op for op, _, _ in self.world.log if op.startswith("boundary.")]
        self.assertEqual(order, ["boundary.stop", "boundary.show"])

    def test_unchanged_a_scope_with_no_cap_is_read_once_after_the_stop(self):
        scope, process = self.begun(program={"exit_code": 0})
        self.ops.processes.wait(process, 0)
        self.scopes.finish(scope)
        order = [op for op, _, _ in self.world.log if op.startswith("boundary.")]
        self.assertEqual(order, ["boundary.stop", "boundary.show"])

    def test_a_capped_scope_that_never_settles_is_read_a_bounded_number_of_times(self):
        scope, process = self.begun(capped=True, program={"exit_code": 0})
        self.ops.processes.wait(process, 0)
        self.scopes.finish(scope)
        self.assertEqual(len(self.world.calls("boundary.show")), boundary.SETTLE_READS + 1)
        self.assertEqual(len(self.world.calls("boundary.stop")), 1)

    def test_an_error_from_a_read_before_the_stop_never_skips_the_stop(self):
        errors = {
            "RuntimeError": lambda: RuntimeError("injected"),
            "KeyboardInterrupt": KeyboardInterrupt,
            "SystemExit": lambda: SystemExit(2),
        }
        for what, operation, nth in (
            ("a settle read", "boundary.show", 2),
            ("the look at the process", "processes.poll", 1),
        ):
            for name, make in errors.items():
                with self.subTest(f"{what}: {name}"):
                    self.assert_stopped_after(operation, nth, make)

    def assert_stopped_after(self, operation, nth, make):
        self.setUp()
        scope, process = self.begun(capped=True, program={"exit_code": 0})
        self.ops.processes.wait(process, 0)
        self.world.will_raise(operation, make(), nth=nth)
        with self.assertRaises(type(make())):
            self.scopes.finish(scope)
        self.assertEqual(len(self.world.calls("boundary.stop")), 1)
        self.assertTrue(self.scopes.finish(scope).empty)  # the stop's read was kept


class TheCleanUpFinishesAScopeTheStopStepNeverFinished(unittest.TestCase):
    """The clean-up does not know how the process ended, and learns it from the process itself."""

    def clean_up(self, **program):
        world = scenes.scene(scenes.document(memory_limit_bytes=CAP), **program)
        steps = [step for step in run.STEPS if step[0] != STOP_STEP]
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
        run._the_run(steps, state)
        return world, state

    def test_a_process_that_exited_is_read_until_its_verdict_arrives_then_stopped(self):
        world = scenes.scene(scenes.document(memory_limit_bytes=CAP))
        verdict_arrives(world, "shuttle-run-")
        steps = [step for step in run.STEPS if step[0] != STOP_STEP]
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
        run._the_run(steps, state)
        self.assertEqual(
            boundary_calls(world, "shuttle-run-")[:4],
            ["boundary.show"] * 3 + ["boundary.stop"],
        )
        self.assertEqual(state["facts"]["stop"], "confirmed")

    def test_unchanged_a_process_still_running_is_stopped_without_the_reads(self):
        world, state = self.clean_up(hangs=True)
        self.assertEqual(boundary_calls(world, "shuttle-run-"), ["boundary.stop", "boundary.show"])
        self.assertEqual(state["facts"]["stop"], "confirmed")


class ACappedCallThatHasGoneIsReadUntilTheVerdictArrives(unittest.TestCase):
    CAPPED = {"memory_limit_bytes": CAP}

    def part(self, world, name):
        scenes.run_in(world)
        return scenes.outcome(world)["receipt"]["execution"][name]["value"]

    def test_a_setup_call_over_its_cap_reads_as_over_it(self):
        world = tcc.asked_thrice(doc=tcc.document(**self.CAPPED))
        verdict_arrives(world, "shuttle-setup-")
        self.assertEqual(self.part(world, "setup_part")["ended"], "limit_passed")
        self.assertEqual(boundary_calls(world, "shuttle-setup-")[:4].count("boundary.show"), 3)

    def test_a_closing_call_over_its_cap_reads_as_over_it(self):
        world = tcc.asked_thrice(doc=tcc.document(**self.CAPPED))
        verdict_arrives(world, "shuttle-closing-")
        self.assertEqual(self.part(world, "closing_part")["ended"], "limit_passed")

    def test_unchanged_an_instruction_call_over_its_cap_reads_as_over_it(self):
        world = scenes.scene(scenes.document(**self.CAPPED))
        verdict_arrives(world, "shuttle-run-")
        self.assertEqual(self.part(world, "instruction_part")["ended"], "limit_passed")

    def test_unchanged_a_call_that_ended_by_itself_with_no_verdict_is_still_by_itself(self):
        world = tcc.asked_thrice(doc=tcc.document(**self.CAPPED))
        self.assertEqual(self.part(world, "setup_part")["ended"], "by_itself")

    def test_unchanged_what_is_never_capped_is_read_once_after_its_stop(self):
        gate = {"name": "g", "command": "gate", "arguments": [], "limit_seconds": 5}
        world = tcc.asked_thrice(doc=tcc.document(memory_limit_bytes=CAP, gates=[gate]))
        world.program("gate")
        scenes.run_in(world)
        part = scenes.run_part(world)
        for kind, position in (("gate", 0), ("freeze", None), ("setup_freeze", None)):
            with self.subTest(kind):
                name = scope_names.scope_name(kind, scenes.REQUEST_ID, part, position)
                self.assertEqual(
                    boundary_calls(world, boundary.unit_of(name)),
                    ["boundary.stop", "boundary.show"],
                )


if __name__ == "__main__":
    unittest.main()
