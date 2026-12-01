"""By value, on the simulated world: the scope module starts a gate and a freeze itself, from a
`GateRun` or a `FreezeRun` (shuttle.core.scope_runs), and gives the executor's start times.

What is pinned: the command `scope_command` builds for each kind of run; the world calls the module
makes for a gate and for a freeze, and their order, which is the order the sites' own functions made
them in before the module started the process; a run of the wrong kind for the scope, a function for
a scope that has a run, and a value that is neither, each refused before the world is asked
anything; the executor's two clock reads kept where they always were; and, through a whole run,
that the receipt still carries the start stamp of an instruction call whose start failed.
"""

import dataclasses
import importlib
import itertools
import os
import sys
import unittest

from shuttle.core import boundary, place, scope_names
from shuttle.core.scope_runs import FreezeRun, GateRun, scope_command
from shuttle.shell import scoped_run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
simulated = importlib.import_module("rehearsal.simulated_world")
scenes = importlib.import_module("rehearsal.scene")
receipts = importlib.import_module("rehearsal.receipts")

REQUEST = "sr"
PART = "0123456789abcdef0123456789abcdef"
OPENING = "a" * 40
GATE_NAME = scope_names.scope_name("gate", REQUEST, PART, 0)


ERRORS = (RuntimeError, OSError, KeyboardInterrupt, lambda *_: SystemExit(2))


def a_gate(**changes):
    return dataclasses.replace(GateRun(5, ("gate", "--fast"), {"PATH": "/bin"}), **changes)


def a_freeze(**changes):
    return dataclasses.replace(
        FreezeRun(30, "/place", OPENING, "req-1", {"PATH": "/bin"}), **changes
    )


class ScopeCommandByValue(unittest.TestCase):
    def test_a_gate_run_gives_the_gate_command_with_its_report(self):
        self.assertEqual(
            scope_command(GATE_NAME, a_gate(report=7)),
            boundary.gate_argv(GATE_NAME, 5.0, ["gate", "--fast"], 7),
        )

    def test_a_gate_run_whose_report_was_not_opened_has_no_command(self):
        with self.assertRaises(ValueError):
            scope_command(GATE_NAME, a_gate())

    def test_a_freeze_run_gives_the_freeze_command_in_the_place_it_names(self):
        self.assertEqual(
            scope_command("n", a_freeze(place="/resolved")),
            place.freeze_argv("n", 30.0, "/resolved", OPENING, "req-1"),
        )

    def test_a_freeze_run_with_a_bad_opening_commit_is_a_valueerror(self):
        with self.assertRaises(ValueError):
            scope_command("n", a_freeze(opening="--upload-pack=x"))

    def test_a_run_of_no_known_kind_has_no_command(self):
        with self.assertRaises(TypeError):
            scope_command("n", object())  # type: ignore[arg-type]

    def test_each_run_is_frozen(self):
        for run in (a_gate(), a_freeze()):
            with (
                self.subTest(type(run).__name__),
                self.assertRaises(dataclasses.FrozenInstanceError),
            ):
                run.limit_seconds = 1  # type: ignore[misc]


class AScopeInTheWorld(unittest.TestCase):
    def setUp(self):
        self.world = simulated.SimulatedWorld()
        self.ops = self.world.operations
        self.scopes = scoped_run.Scopes(self.ops, REQUEST, PART)

    def operations(self):
        return [op for op, _, _ in self.world.log]


class AGateIsStartedByTheModule(AScopeInTheWorld):
    def gate_scope(self):
        return self.scopes.begin("gate", position=0, start_reported=boundary.gate_started)

    def test_the_calls_are_the_clock_then_the_report_then_the_start_in_that_order(self):
        self.world.program("gate", exit_code=0)
        self.scopes.start(self.gate_scope(), a_gate())
        self.assertEqual(
            self.operations(), ["clock.now", "processes.open_report", "processes.start"]
        )

    def test_the_process_started_has_the_gate_command_and_the_environment_given(self):
        self.world.program("gate", exit_code=0)
        process = self.scopes.start(self.gate_scope(), a_gate())
        ((args, _),) = self.world.calls("processes.start")
        self.assertEqual(args[0], boundary.gate_argv(GATE_NAME, 5.0, ["gate", "--fast"], 3))
        self.assertEqual(args[1], {"PATH": "/bin"})
        self.assertEqual(self.ops.processes.wait(process, 0), 0)

    def test_it_is_a_process_the_scope_holds_and_finish_reads_the_report_of(self):
        self.world.program("gate", exit_code=0)
        scope = self.gate_scope()
        process = self.scopes.start(scope, a_gate())
        self.ops.processes.wait(process, 0)
        ended = self.scopes.finish(scope)
        self.assertEqual((ended.start_reported, ended.stop_sent, ended.empty), (True, True, True))

    def test_a_start_that_fails_stops_the_scope_by_name_and_the_error_goes_on(self):
        scope = self.gate_scope()  # no program of that name: the start raises
        with self.assertRaises(OSError):
            self.scopes.start(scope, a_gate())
        self.assertEqual(
            [a[0] for a, _ in self.world.calls("boundary.stop")], [boundary.unit_of(GATE_NAME)]
        )

    def test_a_fault_at_each_call_stops_the_scope_by_name_and_goes_on(self):
        for operation, make in itertools.product(
            ("processes.open_report", "processes.start"), ERRORS
        ):
            with self.subTest(operation=operation, error=make("x").__class__.__name__):
                self.setUp()
                self.world.program("gate", exit_code=0)
                self.world.will_raise(operation, make("injected"))
                scope = self.gate_scope()
                with self.assertRaises(type(make("x"))):
                    self.scopes.start(scope, a_gate())
                self.assertEqual(len(self.world.calls("boundary.stop")), 1)


class AFreezeIsStartedByTheModule(AScopeInTheWorld):
    def freeze_scope(self, kind="freeze"):
        return self.scopes.begin(kind)

    def test_the_calls_are_the_clock_then_the_place_then_the_freeze_in_that_order(self):
        self.scopes.start(self.freeze_scope(), a_freeze())
        self.assertEqual(self.operations(), ["clock.now", "boundary.resolve", "git.freeze"])

    def test_the_freeze_is_run_in_the_place_as_resolved_and_gives_its_answer(self):
        self.world.links["/place"] = "/real/place"
        answer = self.scopes.start(self.freeze_scope(), a_freeze())
        ((args, _),) = self.world.calls("git.freeze")
        name = scope_names.scope_name("freeze", REQUEST, PART)
        self.assertEqual(args[0], place.freeze_argv(name, 30.0, "/real/place", OPENING, "req-1"))
        self.assertEqual(args[1], {"PATH": "/bin"})
        self.assertEqual(answer.status, 128)  # the simulated place is not there

    def test_the_setup_freeze_is_started_the_same_way(self):
        self.scopes.start(self.freeze_scope("setup_freeze"), a_freeze())
        self.assertEqual(self.operations(), ["clock.now", "boundary.resolve", "git.freeze"])

    def test_no_process_is_held_for_a_freeze(self):
        scope = self.freeze_scope()
        self.scopes.start(scope, a_freeze())
        ended = self.scopes.finish(scope)
        self.assertEqual((ended.returncode, ended.report), (None, ""))
        self.assertIs(ended.seen_to_start, None)
        self.assertIsNone(ended.wait_error)
        self.assertEqual(self.world.calls("processes.wait"), [])  # nothing was waited for

    def test_a_bad_opening_commit_is_a_valueerror_after_the_place_was_resolved(self):
        scope = self.freeze_scope()
        with self.assertRaises(ValueError):
            self.scopes.start(scope, a_freeze(opening="x"))
        self.assertEqual(self.operations()[:2], ["clock.now", "boundary.resolve"])
        self.assertEqual(self.world.calls("git.freeze"), [])
        self.assertEqual(len(self.world.calls("boundary.stop")), 1)
        self.assertIs(self.scopes.finish(scope).seen_to_start, False)  # could not be started

    def test_a_fault_at_each_call_stops_the_scope_by_name_and_goes_on(self):
        for operation, make in itertools.product(("boundary.resolve", "git.freeze"), ERRORS):
            with self.subTest(operation=operation, error=make("x").__class__.__name__):
                self.setUp()
                self.world.will_raise(operation, make("injected"))
                scope = self.freeze_scope()
                with self.assertRaises(type(make("x"))):
                    self.scopes.start(scope, a_freeze())
                self.assertEqual(len(self.world.calls("boundary.stop")), 1)


class ARunOfTheWrongKindIsRefusedBeforeTheWorldIsAsked(AScopeInTheWorld):
    def test_each_pairing_that_is_not_a_gate_or_a_freeze_is_refused(self):
        wrong = [
            (kind, run)
            for kind in ("executor", "setup", "closing", "freeze", "setup_freeze")
            for run in (a_gate(),)
        ] + [
            (kind, run)
            for kind in ("executor", "setup", "closing", "gate")
            for run in (a_freeze(),)
        ]
        for kind, run in wrong:
            with self.subTest(kind=kind, run=type(run).__name__):
                self.setUp()
                scope = self.scopes.begin(kind, position=0 if kind == "gate" else None)
                with self.assertRaises(scoped_run.WrongRun):
                    self.scopes.start(scope, run)
                self.assertEqual(self.world.log, [])
                self.assertEqual(self.world.units, {})

    def test_the_refusal_is_a_misuse_and_neither_an_oserror_nor_a_valueerror(self):
        self.assertTrue(issubclass(scoped_run.WrongRun, scoped_run.ScopeMisuse))
        self.assertFalse(issubclass(scoped_run.WrongRun, (OSError, ValueError)))

    def test_a_refused_run_leaves_the_scope_not_started_so_the_right_one_can_follow(self):
        scope = self.scopes.begin("freeze")
        with self.assertRaises(scoped_run.WrongRun):
            self.scopes.start(scope, a_gate())
        self.assertFalse(self.scopes.not_seen_empty(scope))
        self.scopes.start(scope, a_freeze())
        self.assertEqual(self.operations()[0], "clock.now")

    def test_a_run_says_its_own_kind_so_a_third_word_about_it_is_refused(self):
        scope = self.scopes.begin("freeze")
        with self.assertRaises(scoped_run.WrongRun):
            self.scopes.start(scope, a_freeze(), a_process=True)
        self.assertEqual(self.world.log, [])

    def test_an_identifier_the_run_did_not_issue_is_still_that_refusal_first(self):
        with self.assertRaises(scoped_run.NotThisRunsScope):
            self.scopes.start("not an identifier", a_gate())
        self.assertEqual(self.world.log, [])


class ScopesThatHaveARunTakeNoFunction(AScopeInTheWorld):
    """Temporary, until the box calls are runs: a function is still taken by the scopes of the
    box calls, and by no other."""

    def test_a_function_is_refused_for_a_gate_and_the_freezes_before_the_world_is_asked(self):
        for kind in ("gate", "freeze", "setup_freeze"):
            with self.subTest(kind):
                self.setUp()
                scope = self.scopes.begin(kind, position=0 if kind == "gate" else None)
                ran = []
                with self.assertRaises(scoped_run.WrongRun):
                    self.scopes.start(scope, ran.append)
                self.assertEqual((ran, self.world.log), ([], []))

    def test_unchanged_a_function_is_still_taken_for_each_box_call(self):
        for kind in ("executor", "setup", "closing"):
            with self.subTest(kind):
                self.setUp()
                scope = self.scopes.begin(kind)
                self.assertEqual(self.scopes.start(scope, lambda name: "answer"), "answer")

    def test_a_value_that_is_neither_a_run_nor_a_function_is_refused_before_the_world_is_asked(
        self,
    ):
        kinds = ("executor", "gate", "freeze")
        for kind, value in itertools.product(kinds, (None, 42, "a command", ("tool",))):
            with self.subTest(kind=kind, value=value):
                self.setUp()
                scope = self.scopes.begin(kind, position=0 if kind == "gate" else None)
                with self.assertRaises(scoped_run.WrongRun):
                    self.scopes.start(scope, value)
                self.assertEqual(self.world.log, [])


class TheInstructionCallsStampSurvivesAFailedStart(unittest.TestCase):
    def test_the_receipt_has_the_start_stamp_when_the_start_raised(self):
        world = scenes.scene()
        world.will_raise("processes.start", OSError("injected"))
        scenes.run_in(world)
        flat = receipts.flat(scenes.outcome(world)["receipt"])
        self.assertEqual(flat["ending"]["reason"], "launch_failed")
        self.assertEqual(flat["execution"]["started_at"], "2026-01-01T00:00:00.000+00:00")


class TheExecutorsStartTimes(AScopeInTheWorld):
    def test_the_two_reads_are_between_the_began_at_read_and_the_launch(self):
        scope = self.scopes.begin("executor")
        seen = []
        self.scopes.start(scope, lambda name: seen.append(self.operations()[:]))
        self.assertEqual(seen, [["clock.now", "clock.timestamp", "clock.now"]])

    def test_they_are_given_by_start_times(self):
        self.world.t = 12.5
        scope = self.scopes.begin("executor")
        self.scopes.start(scope, lambda name: None)
        self.assertEqual(self.scopes.start_times(scope), ("2026-01-01T00:00:12.500+00:00", 12.5))

    def test_they_are_there_after_a_launch_that_raised(self):
        scope = self.scopes.begin("executor")
        with self.assertRaises(OSError):
            self.scopes.start(scope, lambda name: (_ for _ in ()).throw(OSError("no")))
        started_at, clock_start = self.scopes.start_times(scope)
        self.assertIsNotNone(started_at)
        self.assertEqual(clock_start, 0.0)

    def test_a_clock_that_fails_leaves_what_was_not_read_none(self):
        for operation, expected in (
            ("clock.timestamp", (False, False)),
            ("clock.now", (True, False)),
        ):
            with self.subTest(operation):
                self.setUp()
                scope = self.scopes.begin("executor")
                self.world.will_raise(
                    operation, RuntimeError("injected"), nth=2 if operation == "clock.now" else 1
                )
                with self.assertRaises(RuntimeError):
                    self.scopes.start(scope, lambda name: None)
                got = self.scopes.start_times(scope)
                self.assertEqual((got[0] is not None, got[1] is not None), expected)
                self.assertEqual(len(self.world.calls("boundary.stop")), 1)

    def test_a_scope_of_another_kind_has_none_and_reads_no_extra_clock(self):
        scope = self.scopes.begin("closing")
        self.scopes.start(scope, lambda name: None)
        self.assertEqual(self.scopes.start_times(scope), (None, None))
        self.assertEqual(self.operations(), ["clock.now"])

    def test_before_the_start_there_is_none(self):
        scope = self.scopes.begin("executor")
        self.assertEqual(self.scopes.start_times(scope), (None, None))

    def test_an_identifier_the_run_did_not_issue_is_refused(self):
        with self.assertRaises(scoped_run.NotThisRunsScope):
            self.scopes.start_times("no")


if __name__ == "__main__":
    unittest.main()
