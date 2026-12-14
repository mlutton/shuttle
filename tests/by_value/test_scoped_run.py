"""By value, on the simulated world: the module that runs a thing in a scope of its own.

What `finish` reports for a scope that ended, timed out, went over its cap or was not seen
empty; that only an identifier the run's `Scopes` issued is finished or started; that a second
`finish` gives the first answer after the scope was forgotten; that `start` stops by name when the
start raises, a gate's included. A test whose name starts
with `unchanged` pins what the sites did before the module existed.
"""

import copy
import importlib
import io
import os
import sys
import types
import unittest

from shuttle.core import boundary, scope_names
from shuttle.core.scope_runs import FreezeRun, GateRun, scope_command
from shuttle.shell import run, scoped_run, stop_and_confirm_empty

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
simulated = importlib.import_module("rehearsal.simulated_world")
scenes = importlib.import_module("rehearsal.scene")
tcc = importlib.import_module("by_value.test_closing_call")
box_calls = importlib.import_module("by_value.box_calls")

REQUEST = "sr"
PART = "0123456789abcdef0123456789abcdef"
NAME = scope_names.scope_name("executor", REQUEST, PART)
GATE_NAME = scope_names.scope_name("gate", REQUEST, PART, 0)
UNIT = boundary.unit_of(NAME)
GATE_UNIT = boundary.unit_of(GATE_NAME)
STARTED = '{"child-pid": 2}\n'  # what a started scope's report holds in the simulated world


class Bound:
    """One scope of a run's `Scopes`, held with its identifier so a test reads as the module did."""

    def __init__(self, scopes, identifier):
        self.scopes, self.identifier = scopes, identifier

    def begin(self, run):
        return self.scopes.start(self.identifier, run)

    def finish(self, **options):
        return self.scopes.finish(self.identifier, **options)


class AScopeInTheWorld(unittest.TestCase):
    def setUp(self):
        self.world = simulated.SimulatedWorld()
        self.ops = self.world.operations
        self.scopes = scoped_run.Scopes(self.ops, self.world.means, REQUEST, PART)

    def start(self, command="tool", capped=False):
        """What a box call hands the module: the call, its report opened as a site opens it."""
        return box_calls.opened(self.ops, command, capped=capped)

    def begun(self, scope, program=None, capped=False, **behaviour):
        self.world.program("tool", **behaviour)
        return scope.begin(self.start(capped=capped))

    def scope(self, kind="executor", position=None):
        return Bound(self.scopes, self.scopes.begin(kind, position=position))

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
                scope = self.scope()
                process = self.begun(scope, capped=capped, oom_kills=True)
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
        scope = self.scope("freeze")
        scope.begin(FreezeRun(30, "/place", "a" * 40, "req-1", {}, "t-1", 1))
        ended = scope.finish()
        self.assertEqual((ended.returncode, ended.report, ended.stop_sent), (None, "", True))

    def test_a_scope_never_begun_is_still_stopped_by_name(self):
        ended = self.scope().finish()
        self.assertEqual(
            ([a[0] for a, _ in self.world.calls("boundary.stop")], ended.seconds), ([UNIT], 0.0)
        )


class OnlyAScopeThisRunBeganIsFinished(AScopeInTheWorld):
    """`finish` and `start` take only an identifier this run's `Scopes` issued: anything else is
    refused before the world is asked anything, so no stop is sent."""

    def stand_ins(self):
        other_run = scoped_run.Scopes(self.ops, self.world.means, REQUEST, "f" * 32)
        same_identity = scoped_run.Scopes(self.ops, self.world.means, REQUEST, PART)
        made = {"kind": "executor", "position": None}
        return {
            "an identifier this run did not issue": scoped_run.ScopeId("executor", None),
            "one from another run's object": other_run.begin("executor"),
            "one from another object of the same identity": same_identity.begin("executor"),
            "a bare string": NAME,
            "a bare unit name": UNIT,
            "None": None,
            "a stand-in with the same attributes": types.SimpleNamespace(**made),
            "a stand-in of the same class": copy.copy(self.scopes.begin("closing")),
            "a subclass of the identifier": type("Imitation", (scoped_run.ScopeId,), {})(
                "executor", None
            ),
        }

    def test_finish_refuses_each_before_the_world_is_asked_anything(self):
        self.scopes.begin("executor")  # a scope of this run exists, with the same name
        for label, scope in self.stand_ins().items():
            with self.subTest(label):
                before = len(self.world.log)
                with self.assertRaises(scoped_run.NotThisRunsScope):
                    self.scopes.finish(scope)
                self.assertEqual(len(self.world.log), before)
                self.assertEqual(self.world.calls("boundary.stop"), [])

    def test_start_refuses_each_and_starts_nothing(self):
        for label, scope in self.stand_ins().items():
            with self.subTest(label):
                with self.assertRaises(scoped_run.NotThisRunsScope):
                    self.scopes.start(scope, box_calls.a_box_call(3))
                self.assertEqual(self.world.log, [])

    def test_the_refusal_is_neither_an_oserror_nor_a_valueerror(self):
        """Sites treat those two as a start that failed; this is a mistake in the program."""
        self.assertFalse(issubclass(scoped_run.NotThisRunsScope, (OSError, ValueError)))

    def test_an_identifier_finishes_only_in_the_object_that_issued_it(self):
        mine = self.scopes.begin("executor")
        other = scoped_run.Scopes(self.ops, self.world.means, REQUEST, "f" * 32)
        with self.assertRaises(scoped_run.NotThisRunsScope):
            other.finish(mine)
        self.assertEqual(self.world.calls("boundary.stop"), [])
        self.assertTrue(self.scopes.finish(mine).stop_sent)

    def test_two_runs_with_one_request_id_at_once_each_stop_only_their_own(self):
        self.world.program("tool", hangs=True)
        first, second = (
            self.scopes,
            scoped_run.Scopes(self.ops, self.world.means, REQUEST, "e" * 32),
        )
        mine, theirs = first.begin("executor"), second.begin("executor")
        first.start(mine, self.start())
        second.start(theirs, self.start())
        self.assertEqual(len(self.world.units), 2)
        first.finish(mine)
        stopped = [a[0] for a, _ in self.world.calls("boundary.stop")]
        self.assertEqual(stopped, [UNIT])
        self.assertEqual(
            sorted(self.world.units),
            [boundary.unit_of(scope_names.scope_name("executor", REQUEST, "e" * 32))],
        )
        with self.assertRaises(scoped_run.NotThisRunsScope):
            first.finish(theirs)
        self.assertEqual(len(self.world.calls("boundary.stop")), 1)


class TheCallsAreMadeInTheirOrder(AScopeInTheWorld):
    """Each of these is a mistake in the program, refused as the wrong identifier is, before the
    world is asked anything."""

    def test_a_second_begin_of_one_kind_and_position_is_refused(self):
        self.scopes.begin("executor")
        self.scopes.begin("gate", position=0)
        for kind, position in (("executor", None), ("gate", 0)):
            with self.subTest(kind=kind), self.assertRaises(scoped_run.OutOfOrder):
                self.scopes.begin(kind, position=position)
        self.scopes.begin("gate", position=1)  # another position is another scope
        self.assertEqual(self.world.log, [])

    def test_a_second_start_of_one_scope_is_refused_and_nothing_is_started(self):
        scope = self.scope()
        self.begun(scope)
        call = self.start()
        before = len(self.world.log)
        with self.assertRaises(scoped_run.OutOfOrder):
            scope.begin(call)
        self.assertEqual(len(self.world.log), before)

    def test_a_start_after_a_finish_is_refused_and_nothing_is_started(self):
        scope = self.scope()
        scope.finish()  # finishing a scope never started is allowed
        call = self.start()
        before = len(self.world.log)
        with self.assertRaises(scoped_run.OutOfOrder):
            scope.begin(call)
        self.assertEqual(len(self.world.log), before)
        self.assertEqual(self.world.units, {})

    def test_the_refusals_are_not_an_oserror_nor_a_valueerror(self):
        self.assertTrue(issubclass(scoped_run.OutOfOrder, scoped_run.ScopeMisuse))
        self.assertFalse(issubclass(scoped_run.ScopeMisuse, (OSError, ValueError)))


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

    def test_a_read_that_fails_after_the_stop_is_handed_back_with_what_the_stop_read(self):
        scope = self.scope()
        process = self.begun(scope, times_out=True)
        self.ops.processes.wait(process, 0)
        self.world.will_raise("processes.read_report", RuntimeError("injected"), nth=1)
        ended = scope.finish()
        self.assertEqual((ended.why, ended.empty, ended.report), (boundary.TIMED_OUT, True, ""))
        self.assertEqual(str(ended.late_read_error), "injected")
        self.assertEqual(scope.finish(), ended)
        self.assertEqual(self.shows(), 1)

    def test_a_wait_that_fails_after_the_stop_is_handed_back_and_the_report_is_still_read(self):
        scope = self.scope()
        process = self.begun(scope, times_out=True)
        self.ops.processes.wait(process, 0)
        self.world.will_raise("processes.wait", RuntimeError("injected"), nth=2)
        ended = scope.finish()
        self.assertEqual(
            (ended.why, ended.returncode, ended.report), (boundary.TIMED_OUT, None, STARTED)
        )
        self.assertIsNotNone(ended.late_read_error)
        self.assertEqual(len(self.world.calls("processes.read_report")), 1)

    def test_both_late_reads_failing_are_each_handed_back_with_their_own_error(self):
        scope = self.scope()
        process = self.begun(scope, times_out=True)
        self.ops.processes.wait(process, 0)
        self.world.will_raise("processes.wait", RuntimeError("the wait"), nth=2)
        self.world.will_raise("processes.read_report", OSError("the report"), nth=1)
        ended = scope.finish()
        self.assertEqual(
            (str(ended.wait_error), str(ended.report_error), ended.late_read_error),
            ("the wait", "the report", ended.wait_error),
        )
        self.assertEqual((ended.why, ended.empty), (boundary.TIMED_OUT, True))

    def test_only_the_report_failing_leaves_the_wait_error_empty(self):
        scope = self.scope()
        process = self.begun(scope, exit_code=0)
        self.ops.processes.wait(process, 0)
        self.world.will_raise("processes.read_report", OSError("the report"), nth=1)
        ended = scope.finish()
        self.assertEqual((ended.wait_error, str(ended.report_error)), (None, "the report"))
        self.assertEqual(ended.returncode, 0)

    def test_a_clock_that_fails_after_the_reads_is_its_own_fact_and_changes_nothing_else(self):
        scope = self.scope()
        process = self.begun(scope, times_out=True)
        self.ops.processes.wait(process, 0)
        calls = []

        def the_clock_after_the_stop():
            calls.append(1)
            if len(self.world.calls("processes.read_report")) == 1:  # the reads are done
                raise RuntimeError("the clock")

        self.world.on_call("clock.now", the_clock_after_the_stop, nth=None)
        ended = scope.finish()
        self.assertEqual(
            (ended.why, ended.empty, ended.stop_sent), (boundary.TIMED_OUT, True, True)
        )
        self.assertEqual((ended.seconds, str(ended.clock_error)), (None, "the clock"))
        self.assertEqual((ended.wait_error, ended.report_error), (None, None))
        with self.assertRaises(RuntimeError):
            ended.the_seconds()
        self.assertIs(scope.finish(), ended)

    def test_the_single_view_of_the_late_errors_puts_an_interrupt_before_an_ordinary_error(self):
        scope = self.scope()
        process = self.begun(scope, exit_code=0)
        self.ops.processes.wait(process, 0)
        self.world.will_raise("processes.wait", RuntimeError("the wait"), nth=2)
        self.world.will_raise("processes.read_report", KeyboardInterrupt(), nth=1)
        ended = scope.finish()
        self.assertIsInstance(ended.late_read_error, KeyboardInterrupt)
        self.assertEqual(str(ended.wait_error), "the wait")  # the ordinary one is kept as its own

    def test_the_second_finish_is_the_first_answer_and_reads_nothing_again(self):
        scope = self.scope()
        process = self.begun(scope, exit_code=0)
        self.ops.processes.wait(process, 0)
        first = scope.finish()

        def calls():
            return [len(self.world.calls(op)) for op in ("processes.wait", "processes.read_report")]

        before = calls()
        self.world.will_raise("processes.wait", RuntimeError("injected"), nth=None)
        self.assertIs(scope.finish(), first)
        self.assertEqual(calls(), before)

    def test_a_scope_made_again_from_the_same_name_has_no_such_memory(self):
        """Why the first answer is held: a fresh look at a forgotten unit reads as a name nothing made."""
        scope = self.scope()
        process = self.begun(scope, times_out=True)
        self.ops.processes.wait(process, 0)
        scope.finish()
        elsewhere = scoped_run.Scopes(
            self.ops, self.world.means, REQUEST, PART
        )  # a record of its own
        again = Bound(elsewhere, elsewhere.begin("executor")).finish()
        # nothing showed this scope start, and the name reads as one nothing ever made: not the
        # time limit the first scope showed, and not an exit either
        self.assertEqual(again.why, boundary.NEVER_STARTED)


class BeginStopsByNameWhenTheStartFails(AScopeInTheWorld):
    def starts_then(self, call, error):
        """The scope is made and then the start raises, as a signal that arrives in it does: the
        tool is running, and only the stop by name can end it."""

        def start_then_raise():
            self.world.means.start_process(scope_command(NAME, call), {}, call.report)
            raise error

        self.world.on_call("processes.start", start_then_raise, nth=1)

    def test_any_exception_from_the_start_stops_the_scope_and_goes_on(self):
        for error in (OSError("injected"), KeyboardInterrupt(), SystemExit(2)):
            with self.subTest(error=type(error).__name__):
                self.world = simulated.SimulatedWorld()
                self.ops = self.world.operations
                self.scopes = scoped_run.Scopes(self.ops, self.world.means, REQUEST, PART)
                self.world.program("tool", hangs=True)
                scope = self.scope()
                call = self.start()
                self.starts_then(call, error)
                with self.assertRaises(type(error)):
                    scope.begin(call)
                self.assertEqual([a[0] for a, _ in self.world.calls("boundary.stop")], [UNIT])
                self.assertEqual(self.world.units, {})  # nothing is left running

    def test_what_was_read_by_that_stop_is_what_finish_reports(self):
        self.world.program("tool", hangs=True)
        scope = self.scope()
        call = self.start()
        self.starts_then(call, OSError("injected"))
        with self.assertRaises(OSError):
            scope.begin(call)
        ended = scope.finish()
        self.assertEqual((ended.empty, ended.stop_sent), (True, True))
        self.assertEqual(len(self.world.calls("boundary.stop")), 1)

    def test_a_stop_that_fails_in_begin_never_reads_as_empty_later(self):
        for error in (OSError("injected"), RuntimeError("injected")):
            with self.subTest(error=type(error).__name__):
                self.setUp()
                self.world.program("tool", hangs=True)
                scope = self.scope()
                self.world.will_raise("boundary.show", error, nth=1)
                self.world.will_raise("processes.start", KeyError("no"))
                with self.assertRaises(KeyError):
                    scope.begin(self.start())
                ended = scope.finish()
                self.assertEqual((ended.empty, ended.why), (False, boundary.CANNOT_TELL))
                self.assertEqual(self.shows(), 1)  # the state is not read a second time

    def test_a_failing_stop_does_not_hide_the_exception_being_handled(self):
        self.world.will_raise("boundary.show", RuntimeError("the manager failed"), nth=None)
        self.world.will_raise("processes.start", KeyError("no"))
        call = self.start()
        with self.assertRaises(KeyError):
            self.scope().begin(call)


class AGatesScopeIsAlwaysStopped(AScopeInTheWorld):
    def gate_scope(self, **options):
        return self.scope("gate", 0, **options)

    def test_a_gate_whose_start_was_not_reported_is_stopped_all_the_same(self):
        scope = self.gate_scope()
        self.world.program("tool", fails_to_start=True)
        process = scope.begin(GateRun(5, ("tool",), {}))
        self.ops.processes.wait(process, 0)
        ended = scope.finish()
        self.assertEqual((ended.start_reported, ended.stop_sent), (False, True))
        self.assertEqual([a[0] for a, _ in self.world.calls("boundary.stop")], [GATE_UNIT])

    def test_a_gate_whose_start_was_reported_is_stopped(self):
        scope = self.gate_scope()
        self.world.program("tool", exit_code=0)
        process = scope.begin(GateRun(5, ("tool",), {}))
        self.ops.processes.wait(process, 0)
        ended = scope.finish()
        self.assertEqual((ended.start_reported, ended.stop_sent, ended.empty), (True, True, True))

    def test_a_gate_whose_start_raised_is_stopped_by_name_too(self):
        scope = self.gate_scope()
        with self.assertRaises(OSError):
            scope.begin(GateRun(5, ("no-such-gate",), {}))
        self.assertEqual([a[0] for a, _ in self.world.calls("boundary.stop")], [GATE_UNIT])
        self.assertTrue(scope.finish().stop_sent)


class TheInstructionCallKeepsWhatTheStopRead(unittest.TestCase):
    """A read after the stop that raises fails the step, as before, and the receipt still says the
    call ended by its limit, which the stop's read had shown."""

    def ended_part(self, document, program, operation):
        world = scenes.scene(document, **program)
        # `operation` raises once the stop step has sent its stop: the tool has ended by then
        world.on_call(
            "boundary.stop",
            lambda: world.will_raise(operation, RuntimeError("injected"), nth=None),
            nth=1,
        )
        scenes.run_in(world)
        part = scenes.outcome(world)["receipt"]["execution"]["instruction_part"]
        return part["value"]["ended"]

    def test_a_time_limit_and_a_cap_still_show_when_the_report_or_the_grace_wait_raises(self):
        limit = scenes.document(time_limit_seconds=5)
        capped = scenes.document(memory_limit_bytes=64 * 1024 * 1024)
        for document, program, ended in (
            (limit, {"times_out": True}, "limit_passed"),
            (capped, {"oom_kills": True}, "limit_passed"),
        ):
            for operation in ("processes.read_report", "processes.wait"):
                with self.subTest(program=program, operation=operation):
                    self.assertEqual(self.ended_part(document, program, operation), ended)


class TheCleanUpFinishesTheInstructionScopeThroughTheRecord(unittest.TestCase):
    """In a real run the clean-up finishes the instruction scope only when the stop step never
    ran: a stop step that raises is recorded by `guarded` as not confirmed, so the clean-up does
    not look again. This is that case: the stop step is left out of the table, and the clean-up
    finishes the scope the launch step began, by the identifier the run's state holds."""

    def test_unchanged_a_scope_the_stop_step_never_finished_is_stopped_and_read_once(self):
        world = scenes.scene(scenes.document(time_limit_seconds=5), times_out=True)
        steps = [step for step in run.STEPS if step[0] != "stop_everything_and_confirm_empty"]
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
        mine = [a[0] for a, _ in world.calls("boundary.stop") if a[0].startswith("shuttle-run-")]
        read = [a[0] for a, _ in world.calls("boundary.show") if a[0].startswith("shuttle-run-")]
        self.assertEqual((len(mine), len(read)), (1, 1))
        self.assertEqual(state["facts"]["stop"], "confirmed")
        # what the record buys here is that the clean-up names the scope by the identifier the
        # launch step was given; the kept answer would matter only to a second finish, which a
        # real run does not make (see `FinishTwice` for what the module keeps)


class AStepThatMeetsTheRefusalFailsClosed(unittest.TestCase):
    def test_the_stop_step_given_another_runs_identifier_sends_no_stop_and_records_it(self):
        waiting = importlib.import_module("by_value.test_waiting")
        world = simulated.SimulatedWorld()
        state = waiting.a_state(world)
        elsewhere = scoped_run.Scopes(world.operations, world.means, "other", "f" * 32)
        state["boundary_scope"] = elsewhere.begin("executor")
        stops_before = len(world.calls("boundary.stop"))
        run.guarded("stop_everything_and_confirm_empty", stop_and_confirm_empty.step, state)
        self.assertEqual(len(world.calls("boundary.stop")), stops_before)
        self.assertEqual(state["facts"]["stop"], "not_confirmed")
        self.assertEqual(state["boxes_not_empty"], ["instruction"])
        self.assertIn("NotThisRunsScope", state["problems"]["stop_not_confirmed"])


if __name__ == "__main__":
    unittest.main()
