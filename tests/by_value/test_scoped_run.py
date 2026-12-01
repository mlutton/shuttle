"""By value, on the simulated world: the module that runs a thing in a scope of its own.

What `finish` reports for a scope that ended, timed out, went over its cap or was not seen
empty; that only an identifier the run's `Scopes` issued is finished or started; that a second
`finish` gives the first answer after the scope was forgotten; that `start` stops by name when the
launch raises, a gate's included; and what the temporary switch does. A test whose name starts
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
from shuttle.shell import part_call, run, scoped_run, stop_and_confirm_empty

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
simulated = importlib.import_module("rehearsal.simulated_world")
scenes = importlib.import_module("rehearsal.scene")
tcc = importlib.import_module("by_value.test_closing_call")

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

    def begin(self, launch, *, a_process=True):
        return self.scopes.start(self.identifier, launch, a_process=a_process)

    def finish(self, **options):
        return self.scopes.finish(self.identifier, **options)


class AScopeInTheWorld(unittest.TestCase):
    def setUp(self):
        self.world = simulated.SimulatedWorld()
        self.ops = self.world.operations
        self.scopes = scoped_run.Scopes(self.ops, REQUEST, PART)

    def start(self, command="tool", gate=False):
        """What a caller's `launch` does: open the report, start the command in the scope. It is
        given the scope's name by the module, as every caller's is."""

        def launch(name):
            report = self.ops.processes.open_report()
            if gate:
                argv = boundary.gate_argv(name, 5, [command], report)
            else:
                argv = boundary.scoped_argv(name, 5, [command])
            return self.ops.processes.start(argv, {}, report)

        return launch

    def begun(self, scope, program=None, **behaviour):
        self.world.program("tool", **behaviour)
        return scope.begin(self.start())

    def scope(self, kind="executor", position=None, **options):
        return Bound(self.scopes, self.scopes.begin(kind, position=position, **options))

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
        self.assertEqual(scope.begin(lambda name: "its answer", a_process=False), "its answer")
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
        other_run = scoped_run.Scopes(self.ops, REQUEST, "f" * 32)
        same_identity = scoped_run.Scopes(self.ops, REQUEST, PART)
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

    def test_start_refuses_each_and_never_runs_what_it_was_given(self):
        for label, scope in self.stand_ins().items():
            with self.subTest(label):
                ran = []
                with self.assertRaises(scoped_run.NotThisRunsScope):
                    self.scopes.start(scope, ran.append)
                self.assertEqual((ran, self.world.log), ([], []))

    def test_the_refusal_is_neither_an_oserror_nor_a_valueerror(self):
        """Sites treat those two as a start that failed; this is a mistake in the program."""
        self.assertFalse(issubclass(scoped_run.NotThisRunsScope, (OSError, ValueError)))

    def test_an_identifier_finishes_only_in_the_object_that_issued_it(self):
        mine = self.scopes.begin("executor")
        other = scoped_run.Scopes(self.ops, REQUEST, "f" * 32)
        with self.assertRaises(scoped_run.NotThisRunsScope):
            other.finish(mine)
        self.assertEqual(self.world.calls("boundary.stop"), [])
        self.assertTrue(self.scopes.finish(mine).stop_sent)

    def test_two_runs_with_one_request_id_at_once_each_stop_only_their_own(self):
        self.world.program("tool", hangs=True)
        first, second = self.scopes, scoped_run.Scopes(self.ops, REQUEST, "e" * 32)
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

    def test_a_second_start_of_one_scope_is_refused_and_its_launch_never_runs(self):
        scope = self.scope()
        self.begun(scope)
        before, ran = len(self.world.log), []
        with self.assertRaises(scoped_run.OutOfOrder):
            scope.begin(ran.append)
        self.assertEqual((ran, len(self.world.log)), ([], before))

    def test_a_start_after_a_finish_is_refused_and_nothing_is_started(self):
        scope = self.scope()
        scope.finish()  # finishing a scope never started is allowed
        before, ran = len(self.world.log), []
        with self.assertRaises(scoped_run.OutOfOrder):
            scope.begin(ran.append)
        self.assertEqual((ran, len(self.world.log)), ([], before))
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
        """Why the first answer is held: a fresh look at a forgotten unit reads as ended."""
        scope = self.scope()
        process = self.begun(scope, times_out=True)
        self.ops.processes.wait(process, 0)
        scope.finish()
        elsewhere = scoped_run.Scopes(self.ops, REQUEST, PART)  # a record of its own
        again = Bound(elsewhere, elsewhere.begin("executor")).finish()
        self.assertEqual(again.why, boundary.ENDED)


class BeginStopsByNameWhenTheStartFails(AScopeInTheWorld):
    def starts_then(self, error):
        def launch(name):
            self.start()(name)
            raise error

        return launch

    def test_any_exception_from_the_start_stops_the_scope_and_goes_on(self):
        for error in (OSError("injected"), KeyboardInterrupt(), SystemExit(2)):
            with self.subTest(error=type(error).__name__):
                self.world = simulated.SimulatedWorld()
                self.ops = self.world.operations
                self.scopes = scoped_run.Scopes(self.ops, REQUEST, PART)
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

    def test_a_stop_that_fails_in_begin_never_reads_as_empty_later(self):
        for error in (OSError("injected"), RuntimeError("injected")):
            with self.subTest(error=type(error).__name__):
                self.setUp()
                self.world.program("tool", hangs=True)
                scope = self.scope()
                self.world.will_raise("boundary.show", error, nth=1)
                with self.assertRaises(KeyError):
                    scope.begin(lambda name: {}["no"])
                ended = scope.finish()
                self.assertEqual((ended.empty, ended.why), (False, boundary.CANNOT_TELL))
                self.assertEqual(self.shows(), 1)  # the state is not read a second time

    def test_a_failing_stop_does_not_hide_the_exception_being_handled(self):
        self.world.will_raise("boundary.show", RuntimeError("the manager failed"), nth=None)
        with self.assertRaises(KeyError):
            self.scope().begin(lambda name: {}["no"])


class TheTemporarySwitch(AScopeInTheWorld):
    def gate_scope(self, **options):
        return self.scope("gate", 0, start_reported=boundary.gate_started, **options)

    def test_a_gate_whose_start_was_not_reported_is_stopped_all_the_same(self):
        scope = self.gate_scope()
        self.world.program("tool", fails_to_start=True)
        process = scope.begin(self.start(gate=True))
        self.ops.processes.wait(process, 0)
        ended = scope.finish()
        self.assertEqual((ended.start_reported, ended.stop_sent), (False, True))
        self.assertEqual([a[0] for a, _ in self.world.calls("boundary.stop")], [GATE_UNIT])

    def test_a_gate_whose_start_was_reported_is_stopped(self):
        scope = self.gate_scope()
        self.world.program("tool", exit_code=0)
        process = scope.begin(self.start(gate=True))
        self.ops.processes.wait(process, 0)
        ended = scope.finish()
        self.assertEqual((ended.start_reported, ended.stop_sent, ended.empty), (True, True, True))

    def test_a_gate_whose_start_raised_is_stopped_by_name_too(self):
        scope = self.gate_scope()
        with self.assertRaises(OSError):
            scope.begin(self.start("no-such-gate", gate=True))
        self.assertEqual([a[0] for a, _ in self.world.calls("boundary.stop")], [GATE_UNIT])
        self.assertTrue(scope.finish().stop_sent)

    def settled_reads(self, capped, switch, exited):
        world = simulated.SimulatedWorld()
        world.program("tool", hangs=True)
        ops = world.operations
        scopes = scoped_run.Scopes(ops, REQUEST, PART)
        scope = Bound(scopes, scopes.begin("executor", capped=capped, settle_a_capped_scope=switch))
        report = ops.processes.open_report()
        scope.begin(
            lambda name: ops.processes.start(boundary.scoped_argv(name, 5, ["tool"]), {}, report)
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


class EveryCallerPassesWhatItKnows(unittest.TestCase):
    """The settle switch is the only thing that makes the setup call differ from the instruction
    call: with it on, a capped call that exited by itself is read until it settles."""

    def settle_reads_of_the_setup_call(self, switch):
        world = scenes.scene(scenes.document(memory_limit_bytes=64 * 1024 * 1024))
        world.put_file("/sent.txt", "the text")

        def the_call(state):
            part_call.make_the_call(
                state,
                "setup",
                "setup",
                30,
                ["tool"],
                False,
                ("/sent.txt", None, None),
                settle_a_capped_scope=switch,
            )

        steps = [*run.STEPS[: [n for n, _ in run.STEPS].index("ask_the_setup_call")]]
        scenes.run_in(world, steps=[*steps, ("ask_the_setup_call", the_call)])
        shows = world.calls("boundary.show")
        return len([a for a, _ in shows if a[0].startswith("shuttle-setup-")])

    def test_with_the_switch_on_a_capped_setup_call_that_exited_by_itself_is_settled(self):
        self.assertGreater(self.settle_reads_of_the_setup_call(True), boundary.SETTLE_READS)

    def test_unchanged_with_the_switch_off_the_setup_call_is_read_once_after_the_stop(self):
        self.assertEqual(self.settle_reads_of_the_setup_call(False), 1)


class TheCallsAsTheyAreMade(unittest.TestCase):
    def test_unchanged_the_setup_and_closing_calls_do_not_settle_a_capped_scope(self):
        """The default of the switch parameter of `make_the_call` is pinned here, through a whole
        run: each call's scope is read once, after its stop."""
        world = tcc.asked_thrice(doc=tcc.document(memory_limit_bytes=64 * 1024 * 1024))
        scenes.run_in(world)
        for prefix in ("shuttle-setup-", "shuttle-closing-"):
            with self.subTest(prefix=prefix):
                shows = [a for a, _ in world.calls("boundary.show") if a[0].startswith(prefix)]
                self.assertEqual(len(shows), 1)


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
        elsewhere = scoped_run.Scopes(world.operations, "other", "f" * 32)
        state["boundary_scope"] = elsewhere.begin("executor")
        stops_before = len(world.calls("boundary.stop"))
        run.guarded("stop_everything_and_confirm_empty", stop_and_confirm_empty.step, state)
        self.assertEqual(len(world.calls("boundary.stop")), stops_before)
        self.assertEqual(state["facts"]["stop"], "not_confirmed")
        self.assertEqual(state["boxes_not_empty"], ["instruction"])
        self.assertIn("NotThisRunsScope", state["problems"]["stop_not_confirmed"])


if __name__ == "__main__":
    unittest.main()
