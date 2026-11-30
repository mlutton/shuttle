"""By value, on the simulated world: the module that runs a thing in a scope of its own.

What `finish` reports for a scope that ended, timed out, went over its cap or was not seen
empty; that a second `finish` gives the first answer after the scope was forgotten; that `begin`
stops by name when the start raises; and what each of the two temporary switches does. A test
whose name starts with `unchanged` pins what the sites did before the module existed.
"""

import importlib
import os
import sys
import unittest

from shuttle.core import boundary
from shuttle.shell import scoped_run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
simulated = importlib.import_module("rehearsal.simulated_world")

NAME = "shuttle-run-sr-0123456789abcdef0123456789abcdef"
UNIT = boundary.unit_of(NAME)


class AScopeInTheWorld(unittest.TestCase):
    def setUp(self):
        self.world = simulated.SimulatedWorld()
        self.ops = self.world.operations

    def start(self, command="tool", gate=False):
        """What a caller's `launch` does: open the report, start the command in the scope."""
        report = self.ops.processes.open_report()
        if gate:
            argv = boundary.gate_argv(NAME, 5, [command], report)
        else:
            argv = boundary.scoped_argv(NAME, 5, [command])
        return self.ops.processes.start(argv, {}, report)

    def begun(self, scope, program=None, **behaviour):
        self.world.program("tool", **behaviour)
        return scope.begin(self.start)

    def scope(self, **options):
        return scoped_run.Scope(self.ops, NAME, **options)

    def shows(self):
        return len(self.world.calls("boundary.show"))


class WhatFinishReports(AScopeInTheWorld):
    def test_a_scope_that_ended_by_itself_is_seen_empty_with_the_status_and_the_report(self):
        scope = self.scope()
        process = self.begun(scope, exit_code=3)
        self.ops.processes.wait(process, 0)
        ended = scope.finish()
        self.assertEqual(
            (ended.why, ended.empty, ended.stop_sent, ended.returncode),
            (boundary.ENDED, True, True, 3),
        )
        self.assertIn("child-pid", ended.report)

    def test_a_scope_ended_by_its_limit_reads_as_timed_out(self):
        scope = self.scope()
        process = self.begun(scope, times_out=True)
        self.ops.processes.wait(process, 0)
        ended = scope.finish()
        self.assertEqual((ended.why, ended.empty), (boundary.TIMED_OUT, True))

    def test_a_scope_the_kernel_ended_reads_as_over_its_cap_only_when_it_has_one(self):
        for capped, why in ((True, boundary.OVER_ITS_MEMORY_CAP), (False, boundary.ENDED)):
            with self.subTest(capped=capped):
                self.setUp()
                scope = self.scope(capped=capped)
                process = self.begun(scope, oom_kills=True)
                self.ops.processes.wait(process, 0)
                self.assertEqual(scope.finish().why, why)

    def test_a_scope_that_survives_the_stop_is_not_seen_empty(self):
        scope = self.scope()
        self.begun(scope, hangs=True, survives_stop=True)
        ended = scope.finish()
        self.assertEqual(
            (ended.empty, ended.why, ended.stop_sent), (False, boundary.CANNOT_TELL, True)
        )

    def test_a_scope_that_cannot_be_read_is_never_empty(self):
        scope = self.scope()
        self.begun(scope, exit_code=0)
        self.world.will_raise("boundary.show", OSError("no bus"), nth=None)
        ended = scope.finish()
        self.assertEqual((ended.empty, ended.why), (False, boundary.CANNOT_TELL))

    def test_a_blocking_operation_has_no_process_and_so_no_status_or_report(self):
        scope = self.scope()
        self.assertEqual(scope.begin(lambda: "its answer", a_process=False), "its answer")
        ended = scope.finish()
        self.assertEqual((ended.returncode, ended.report, ended.stop_sent), (None, "", True))

    def test_a_scope_never_begun_is_still_stopped_by_name(self):
        ended = self.scope().finish()
        self.assertEqual(
            ([a[0] for a, _ in self.world.calls("boundary.stop")], ended.seconds), ([UNIT], 0.0)
        )


class FinishTwice(AScopeInTheWorld):
    def test_the_second_answer_is_the_first_when_the_stop_forgot_the_failed_unit(self):
        scope = self.scope()
        process = self.begun(scope, times_out=True)
        self.ops.processes.wait(process, 0)
        first = scope.finish()
        self.assertEqual(first.why, boundary.TIMED_OUT)
        self.assertEqual(self.world.units, {})  # the failed unit was forgotten after the read
        self.assertEqual(scope.finish(), first)
        self.assertEqual(self.shows(), 1)

    def test_a_finish_that_failed_after_the_stop_read_keeps_what_the_read_found(self):
        scope = self.scope()
        process = self.begun(scope, times_out=True)
        self.ops.processes.wait(process, 0)
        self.world.will_raise("processes.read_report", RuntimeError("injected"), nth=1)
        with self.assertRaises(RuntimeError):
            scope.finish()
        self.assertEqual(scope.finish().why, boundary.TIMED_OUT)
        self.assertEqual(self.shows(), 1)

    def test_a_scope_made_again_from_the_same_name_has_no_such_memory(self):
        """Why the first answer is held: a fresh look at a forgotten unit reads as ended."""
        scope = self.scope()
        process = self.begun(scope, times_out=True)
        self.ops.processes.wait(process, 0)
        scope.finish()
        again = scoped_run.Scope(self.ops, NAME, process=process).finish()
        self.assertEqual(again.why, boundary.ENDED)


class BeginStopsByNameWhenTheStartFails(AScopeInTheWorld):
    def starts_then(self, error):
        def launch():
            self.start()
            raise error

        return launch

    def test_any_exception_from_the_start_stops_the_scope_and_goes_on(self):
        for error in (OSError("injected"), KeyboardInterrupt(), SystemExit(2)):
            with self.subTest(error=type(error).__name__):
                self.world = simulated.SimulatedWorld()
                self.ops = self.world.operations
                self.world.program("tool", hangs=True)
                scope = self.scope()
                with self.assertRaises(type(error)):
                    scope.begin(self.starts_then(error))
                self.assertEqual([a[0] for a, _ in self.world.calls("boundary.stop")], [UNIT])
                self.assertEqual(self.world.units, {})  # nothing is left running

    def test_what_was_read_by_that_stop_is_what_finish_reports(self):
        self.world.program("tool", hangs=True)
        scope = self.scope()
        with self.assertRaises(OSError):
            scope.begin(self.starts_then(OSError("injected")))
        ended = scope.finish()
        self.assertEqual((ended.empty, ended.stop_sent), (True, True))
        self.assertEqual(len(self.world.calls("boundary.stop")), 1)

    def test_a_failing_stop_does_not_hide_the_exception_being_handled(self):
        self.world.will_raise("boundary.show", RuntimeError("the manager failed"), nth=None)
        with self.assertRaises(KeyError):
            self.scope().begin(lambda: {}["no"])


class TheTwoTemporarySwitches(AScopeInTheWorld):
    def gate_scope(self, **options):
        return self.scope(start_reported=boundary.gate_started, **options)

    def test_a_switch_that_waits_for_the_report_needs_a_reader_of_it(self):
        with self.assertRaises(ValueError):
            self.scope(stop_only_if_the_start_was_reported=True)

    def test_unchanged_a_gate_whose_start_was_not_reported_is_not_stopped(self):
        scope = self.gate_scope(stop_only_if_the_start_was_reported=True)
        self.world.program("tool", fails_to_start=True)
        process = scope.begin(lambda: self.start(gate=True))
        self.ops.processes.wait(process, 0)
        ended = scope.finish()
        self.assertEqual(
            (ended.start_reported, ended.stop_sent, self.world.calls("boundary.stop")),
            (False, False, []),
        )

    def test_unchanged_a_gate_whose_start_was_reported_is_stopped(self):
        scope = self.gate_scope(stop_only_if_the_start_was_reported=True)
        self.world.program("tool", exit_code=0)
        process = scope.begin(lambda: self.start(gate=True))
        self.ops.processes.wait(process, 0)
        ended = scope.finish()
        self.assertEqual((ended.start_reported, ended.stop_sent, ended.empty), (True, True, True))

    def test_unchanged_a_gate_whose_start_raised_is_not_stopped_either(self):
        scope = self.gate_scope(stop_only_if_the_start_was_reported=True)
        with self.assertRaises(OSError):
            scope.begin(lambda: self.start("no-such-gate", gate=True))
        self.assertEqual(self.world.calls("boundary.stop"), [])
        self.assertFalse(scope.finish().stop_sent)

    def test_without_the_switch_a_start_that_was_not_reported_is_stopped(self):
        scope = self.gate_scope()
        self.world.program("tool", fails_to_start=True)
        process = scope.begin(lambda: self.start(gate=True))
        self.ops.processes.wait(process, 0)
        ended = scope.finish()
        self.assertEqual((ended.start_reported, ended.stop_sent), (False, True))

    def settled_reads(self, capped, switch, exited):
        world = simulated.SimulatedWorld()
        world.program("tool", hangs=True)
        ops = world.operations
        scope = scoped_run.Scope(ops, NAME, capped=capped, settle_a_capped_scope=switch)
        report = ops.processes.open_report()
        scope.begin(
            lambda: ops.processes.start(boundary.scoped_argv(NAME, 5, ["tool"]), {}, report)
        )
        scope.finish(exited_by_itself=exited)
        return len(world.calls("boundary.show"))

    def test_unchanged_only_a_scope_with_the_switch_is_read_until_it_settles(self):
        """A capped scope whose process went away by itself is read up to the bound (every read
        finds the hung child's scope active) before the stop's one read."""
        self.assertEqual(self.settled_reads(True, True, True), boundary.SETTLE_READS + 1)
        for capped, switch, exited in (
            (True, False, True),
            (False, True, True),
            (True, True, False),
        ):
            with self.subTest(capped=capped, switch=switch, exited=exited):
                self.assertEqual(self.settled_reads(capped, switch, exited), 1)


if __name__ == "__main__":
    unittest.main()
