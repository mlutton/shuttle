"""By value, through the real run on the simulated world: what a receipt says of a call that did
not finish, or of a step that failed around one; and the core decisions behind it.

A test whose name says `unchanged` pins what a run recorded before.
"""

import hashlib
import importlib
import itertools
import os
import sys
import unittest

from shuttle.core import decisions, fixed, parts, run_area, unconfirmed
from shuttle.core import setup as core_setup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat
tcc = importlib.import_module("by_value.test_closing_call")
box = importlib.import_module("by_value.test_a_receipt_where_a_box_was_not_seen_empty")

UNKNOWN = fixed.CANNOT_TELL
NONE = fixed.NONE
END = ("exit_code", "signal", "ended_at", "duration_executor_seconds")
STATEMENT_FILE = {run_area.statement_path(tcc.AREA): tcc.saved("last-message-statement.json")}
INSTRUCTION_REPLY = f"{scenes.RECORDS}/{scenes.REQUEST_ID}.instruction-work/reply.json"


def ran(world):
    scenes.run_in(world)
    return flat(scenes.outcome(world)["receipt"])


def fault(operation, error, nth, **options):
    world = tcc.asked_thrice(**options)
    world.will_raise(operation, error("injected"), nth=nth)
    return world


def during(start, how):
    """A run of three calls stopped from outside while its `start`th call runs."""
    world = tcc.asked_thrice(**{("setup", "first")[start - 1]: {"hangs": True}})
    arrives = {
        "signal": lambda: world.deliver("SIGTERM"),
        "stop_record": lambda: world.put_file(f"{scenes.RECORDS}/inj-1.stop.json", "{}"),
    }[how]
    world.on_call("processes.start", arrives, nth=start)
    return world


class ASetupCallThatDidNotEnd(unittest.TestCase):
    def answer(self, world):
        return ran(world)["execution"]["setup_part"]["answer"]

    def test_a_call_that_could_not_be_started(self):
        self.assertEqual(self.answer(fault("processes.start", OSError, 1)), UNKNOWN)

    def test_a_call_that_could_not_be_watched(self):
        self.assertEqual(self.answer(box.broken("processes.poll")), UNKNOWN)

    def test_a_call_stopped_by_a_signal(self):
        self.assertEqual(self.answer(during(1, "signal")), UNKNOWN)

    def test_a_call_stopped_by_a_stop_record(self):
        self.assertEqual(self.answer(during(1, "stop_record")), UNKNOWN)

    def test_unchanged_a_call_past_its_limit(self):
        world = tcc.asked_thrice(setup={"times_out": True})
        self.assertEqual(self.answer(world), "no_answer")

    def test_unchanged_a_call_that_failed_by_itself(self):
        self.assertEqual(self.answer(tcc.asked_thrice(setup={"exit_code": 1})), "no_answer")

    def test_unchanged_a_reply_of_the_right_shape(self):
        self.assertEqual(self.answer(tcc.asked_thrice()), "right_shape")

    def test_unchanged_a_whole_stream_with_no_reply(self):
        self.assertEqual(self.answer(box.setup_stream_as(box.no_message)), "no_answer")

    def test_unchanged_a_program_that_was_not_executed(self):
        self.assertEqual(self.answer(tcc.asked_thrice(setup={"cannot_exec": True})), "no_answer")


class TheInstructionsSentText(unittest.TestCase):
    def test_a_launch_that_failed_after_the_text_was_kept(self):
        world = fault("processes.start", OSError, 2)
        held = ran(world)["execution"]["instruction_sent_kept"]
        self.assertNotIn(held, (NONE, UNKNOWN))
        data = world.text_of(held["kept_at"]).encode()
        self.assertEqual(held["hash"], hashlib.sha256(data).hexdigest())

    def test_a_copy_that_failed(self):
        got = ran(fault("files.copy_private", OSError, 2))
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")
        self.assertEqual(got["execution"]["instruction_sent_kept"], UNKNOWN)

    def test_unchanged_a_run_the_setup_call_ended(self):
        for setup in ({"times_out": True}, {"exit_code": 1}):
            with self.subTest(setup=setup):
                got = ran(tcc.asked_thrice(setup=setup))
                self.assertEqual(got["execution"]["instruction_sent_kept"], NONE)

    def test_unchanged_a_run_of_three_calls_with_no_fault(self):
        got = ran(tcc.asked_thrice())
        self.assertIn("kept_at", got["execution"]["instruction_sent_kept"])

    def test_unchanged_a_run_that_asks_once(self):
        self.assertEqual(ran(once())["execution"]["instruction_sent_kept"], NONE)


def once(fail=False):
    """A run of one call, with a right-shaped file left at the statement path; with `fail`, the
    closing step's read of the shipped kinds raises."""
    doc = scenes.document(kind="statement_in_notice", statement_location="/out/statement.json")
    world = scenes.scene(doc, writes=STATEMENT_FILE)
    world.make_folder("/out")
    if fail:
        world.will_raise("files.read", OSError("injected"), nth=10)
    return world


def reply_look_raises():
    """The closing step's first look at the instruction's reply file raises."""
    world = tcc.asked_thrice(first={"writes": STATEMENT_FILE})
    seen = []

    def look():
        if world.log[-1][1][0] == INSTRUCTION_REPLY and not seen:
            seen.append(True)
            raise RuntimeError("injected")

    world.on_call("files.look_at", look, nth=None)
    return world


class AClosingStepThatFailsBeforeItAsks(unittest.TestCase):
    def test_the_instruction_call_and_who_was_asked_are_recorded(self):
        got = ran(fault("files.read", OSError, 11))
        execution = got["execution"]
        self.assertNotIn(execution["instruction_part"], (NONE, UNKNOWN))
        self.assertEqual(execution["instruction_part"]["ended"], "by_itself")
        self.assertEqual(execution["instruction_part"]["answer"], "answered")
        self.assertEqual(execution["statement_asked_by"], "closing_call")
        self.assertEqual(execution["instruction_tokens_in"], 70)

    def test_unchanged_the_closing_part_of_a_step_that_had_not_read_the_kinds(self):
        got = ran(fault("files.read", OSError, 11))
        self.assertEqual(got["execution"]["closing_part"], NONE)

    def test_the_instructions_file_is_kept_and_is_not_the_statement(self):
        got = ran(fault("files.read", OSError, 11, first={"writes": STATEMENT_FILE}))
        self.assertEqual(got["executor"]["statement_state"], NONE)
        self.assertEqual(got["executor"]["statement_location"], NONE)
        self.assertIn("kept_at", got["execution"]["instruction_statement_file_kept"])

    def test_a_run_that_asks_once(self):
        got = ran(once(fail=True))
        self.assertEqual(got["execution"]["statement_asked_by"], "single_call")
        self.assertEqual(got["executor"]["statement_state"], "right_shape")
        self.assertEqual(got["execution"]["instruction_part"]["ended"], "by_itself")

    def test_an_instruction_part_that_could_not_be_built(self):
        got = ran(reply_look_raises())
        self.assertEqual(got["execution"]["instruction_part"], UNKNOWN)
        self.assertEqual(got["execution"]["statement_asked_by"], "closing_call")
        self.assertEqual(got["executor"]["statement_state"], NONE)
        self.assertIn("kept_at", got["execution"]["instruction_statement_file_kept"])

    def test_unchanged_a_step_that_failed_after_it_read_the_kinds(self):
        got = ran(fault("files.read", OSError, 12))
        self.assertEqual(got["execution"]["closing_part"], UNKNOWN)

    def test_unchanged_runs_with_no_fault(self):
        got = ran(tcc.asked_thrice(first={"writes": STATEMENT_FILE}))
        self.assertEqual(got["executor"]["statement_state"], "right_shape")
        self.assertIn("kept_at", got["execution"]["instruction_statement_file_kept"])
        got = ran(once())
        self.assertEqual(got["execution"]["statement_asked_by"], "single_call")
        self.assertEqual(got["executor"]["statement_state"], "right_shape")


class AnEndThatWasNotRead(unittest.TestCase):
    def end(self, world):
        execution = ran(world)["execution"]
        return tuple(execution[name] for name in END)

    def assert_values(self, held):
        for name, value in zip(END[2:], held[2:], strict=True):
            self.assertNotIn(value, (NONE, UNKNOWN), name)

    def test_a_report_that_could_not_be_read(self):
        self.assertEqual(self.end(fault("processes.read_report", OSError, 2)), (UNKNOWN,) * 4)

    def test_a_wait_that_raised(self):
        self.assertEqual(self.end(fault("processes.wait", OSError, 2)), (UNKNOWN,) * 4)

    def test_an_end_time_that_could_not_be_read(self):
        got = self.end(fault("clock.timestamp", OSError, 3))
        self.assertEqual(got, (0, UNKNOWN, UNKNOWN, 0.0))

    def test_an_end_time_of_a_program_that_did_not_start(self):
        world = tcc.asked_thrice(first={"cannot_exec": True})
        world.will_raise("clock.timestamp", OSError("injected"), nth=3)
        self.assertEqual(self.end(world), (NONE, NONE, UNKNOWN, 0.0))

    def test_unchanged_a_call_stopped_from_outside_or_past_its_limit(self):
        for world in (during(2, "signal"), tcc.asked_thrice(first={"times_out": True})):
            got = self.end(world)
            self.assertEqual(got[:2], (NONE, UNKNOWN))
            self.assert_values(got)

    def test_unchanged_a_box_that_never_started_the_program(self):
        for first in ({"cannot_exec": True}, {"fails_to_start": True, "exit_code": 1}):
            with self.subTest(first=first):
                got = self.end(tcc.asked_thrice(first=first))
                self.assertEqual(got[:2], (NONE, NONE))
                self.assert_values(got)

    def test_unchanged_a_launch_that_could_not_be_started(self):
        self.assertEqual(self.end(fault("processes.start", OSError, 2)), (NONE,) * 4)


ENDINGS = (None, "by_itself", "limit_passed", "failed", "stopped")
CAUSES = (None, "exited", "error", "cannot tell")


class TheDecisionsByValue(unittest.TestCase):
    def test_unchanged_whether_a_calls_answer_is_untold(self):
        for asked, ended, cause in itertools.product((True, False), ENDINGS, CAUSES):
            untold = (
                asked
                and ended not in ("by_itself", "limit_passed")
                and (ended, cause) != ("failed", "exited")
            )
            with self.subTest(asked=asked, ended=ended, cause=cause):
                self.assertIs(unconfirmed.closing_answer_untold(asked, ended, cause), untold)

    def test_the_sent_text_laid_over_the_kept_files(self):
        field = "instruction_sent_kept"
        a_file = {"kept_at": "/records/a.kept", "hash": "h"}
        other = {"standard_output_kept": ""}
        for before in (dict(other), {**other, field: ""}):
            for sent, expected in (
                (None, before),
                ({}, other),
                ({field: a_file}, {**other, field: a_file}),
            ):
                with self.subTest(before=before, sent=sent):
                    got = unconfirmed.with_the_sent_text(before, sent)
                    self.assertEqual(got, expected)

    def test_an_end_field(self):
        unknown = {"state": UNKNOWN, "value": None}
        nothing = {"state": NONE, "value": None}
        for held, began, end_read in itertools.product(
            (0, 0.0, "2026-01-01T00:00:00.000+00:00", None, UNKNOWN), (True, False), (True, False)
        ):
            if held == UNKNOWN or (held is None and began and not end_read):
                expected = unknown
            elif held is None:
                expected = nothing
            else:
                expected = {"state": fixed.VALUE, "value": held}
            with self.subTest(held=held, began=began, end_read=end_read):
                self.assertEqual(unconfirmed.end_field(held, began, end_read), expected)


def unseen_after_signal(start):
    """A run of three calls stopped by a signal in its `start`th call, whose box stays."""
    name = ("setup", "first", "closing")[start - 1]
    world = tcc.asked_thrice(**{name: {"hangs": True, "survives_stop": True}})
    world.on_call("processes.start", lambda: world.deliver("SIGTERM"), nth=start)
    return world


def every_field(world):
    return {name: held for group in ran(world).values() for name, held in group.items()}


class TheReadinessChecksOfACallThatDidNotEnd(unittest.TestCase):
    def checks(self, world):
        return ran(world)["execution"]["setup_part"]["checks"]

    def all_read(self, world, state):
        self.assertEqual(self.checks(world), dict.fromkeys(fixed.READINESS_CHECKS, state))

    def test_a_call_that_could_not_be_started(self):
        self.all_read(fault("processes.start", OSError, 1), UNKNOWN)

    def test_a_call_that_could_not_be_watched(self):
        self.all_read(box.broken("processes.poll"), UNKNOWN)

    def test_a_call_stopped_by_a_signal(self):
        self.all_read(during(1, "signal"), UNKNOWN)

    def test_a_call_stopped_by_a_stop_record(self):
        self.all_read(during(1, "stop_record"), UNKNOWN)

    def test_unchanged_a_reply_of_the_right_shape(self):
        self.all_read(tcc.asked_thrice(), "passed")

    def test_unchanged_a_call_that_failed_or_passed_its_limit(self):
        for setup_call in ({"times_out": True}, {"exit_code": 1}, {"cannot_exec": True}):
            with self.subTest(setup=setup_call):
                self.all_read(tcc.asked_thrice(setup=setup_call), "failed")

    def test_unchanged_a_write_check_that_is_not_asked(self):
        world = tcc.asked_thrice(doc=tcc.document(changes_to_place="not"))
        world.will_raise("processes.start", OSError("injected"), nth=1)
        self.assertEqual(self.checks(world)["write_file"], "not_asked")

    def test_unchanged_a_box_that_was_not_seen_empty(self):
        self.all_read(box.unseen(tcc.asked_thrice(), 1), "not_run")

    def test_unchanged_the_write_checks_name_is_removed_once(self):
        world = during(1, "signal")
        ran(world)
        self.assertEqual(len(world.calls("files.remove_in_held")), 1)


class TheCallsWhoseEndWasNotRead(unittest.TestCase):
    def ended(self, world, part):
        return ran(world)["execution"][part]["ended"]

    def test_the_part_says_the_end_was_not_read(self):
        rows = {
            "E1": (fault("processes.read_report", OSError, 2), "instruction_part"),
            "E2": (fault("processes.wait", OSError, 2), "instruction_part"),
            "IW": (fault("processes.poll", RuntimeError, 2), "instruction_part"),
            "S1": (fault("processes.start", OSError, 1), "setup_part"),
            "S2": (box.broken("processes.poll"), "setup_part"),
            "P1": (fault("clock.now", RuntimeError, 7), "setup_part"),
            "C1": (fault("processes.start", OSError, 3), "closing_part"),
            "C2": (fault("processes.poll", RuntimeError, 3), "closing_part"),
            "B1": (box.unseen(tcc.asked_thrice(), 1), "setup_part"),
            "B2": (box.unseen(tcc.asked_thrice(), 2), "instruction_part"),
            "B3": (box.unseen(tcc.asked_thrice(), 3), "closing_part"),
        }
        for row, (world, part) in rows.items():
            with self.subTest(row=row):
                self.assertEqual(self.ended(world, part), UNKNOWN)

    def test_a_box_not_seen_empty_after_a_signal(self):
        for row, start, part in (("BS", 1, "setup_part"), ("BC", 3, "closing_part")):
            with self.subTest(row=row):
                self.assertEqual(self.ended(unseen_after_signal(start), part), UNKNOWN)

    def test_a_setup_call_whose_end_was_not_read_ends_the_run(self):
        rows = {"S1": fault("processes.start", OSError, 1), "S2": box.broken("processes.poll")}
        for row, world in rows.items():
            with self.subTest(row=row):
                got = every_field(world)
                self.assertEqual(
                    (got["reason"], got["failed_step"]), ("execution_error", "setup_call")
                )
                self.assertIn("how the setup call ended was not read", got["reason_text"])
                self.assertNotIn("failed", got["reason_text"])

    def test_unchanged_an_end_that_was_read(self):
        rows = {
            "IX": (tcc.asked_thrice(first={"exit_code": 1}), "instruction_part", "failed"),
            "C4": (tcc.asked_thrice(closing={"exit_code": 1}), "closing_part", "failed"),
            "IS": (during(2, "signal"), "instruction_part", "stopped"),
            "IL": (tcc.asked_thrice(first={"times_out": True}), "instruction_part", "limit_passed"),
            "OOM": (tcc.asked_thrice(first={"oom_kills": True}), "instruction_part", "failed"),
        }
        for row, (world, part, ended) in rows.items():
            with self.subTest(row=row):
                self.assertEqual(self.ended(world, part), ended)

    def test_unchanged_a_setup_call_past_its_limit_or_failed(self):
        rows = {
            "S5": ({"times_out": True}, "limit_passed", "setup_limit_passed"),
            "S6": ({"exit_code": 1}, "failed", "readiness_run_command_failed"),
            "S9": ({"cannot_exec": True}, "failed", "readiness_run_command_failed"),
        }
        for row, (setup_call, ended, reason) in rows.items():
            with self.subTest(row=row):
                got = every_field(tcc.asked_thrice(setup=setup_call))
                self.assertEqual((got["setup_part"]["ended"], got["reason"]), (ended, reason))

    def test_unchanged_a_clock_that_fails_after_the_exit_was_read(self):
        for row, operation, nth in (("K1", "clock.now", 16), ("K2", "clock.timestamp", 3)):
            with self.subTest(row=row):
                world = fault(operation, OSError, nth)
                self.assertEqual(self.ended(world, "instruction_part"), "by_itself")

    def test_unchanged_an_instruction_call_stopped_whose_box_was_not_seen_empty(self):
        self.assertEqual(self.ended(unseen_after_signal(2), "instruction_part"), "stopped")


ALL_CAUSES = (
    "exited",
    "error",
    "cannot tell",
    "time_limit",
    "memory_limit",
    "stop_record",
    "signal",
    None,
)
CALLS = tuple(itertools.product(ALL_CAUSES, (0, 1, None), (True, False), (True, False)))


class TheNewDecisionsByValue(unittest.TestCase):
    def test_how_a_call_ended(self):
        for cause, code, started, end_read in CALLS:
            if cause in ("time_limit", "memory_limit"):
                expected = "limit_passed"
            elif cause in ("stop_record", "signal"):
                expected = "stopped"
            elif cause != "exited" or not end_read:
                expected = UNKNOWN
            else:
                expected = "by_itself" if code == 0 and started else "failed"
            with self.subTest(cause=cause, code=code, started=started, end_read=end_read):
                got = parts.how_a_call_ended(cause, code, started, end_read)
                self.assertEqual(got, expected)

    def test_a_box_not_seen_empty_ranks_above_every_cause(self):
        for cause, code, started, end_read in CALLS:
            with self.subTest(cause=cause, code=code, started=started, end_read=end_read):
                got = parts.how_a_call_ended(cause, code, started, end_read, empty=False)
                self.assertEqual(got, UNKNOWN)

    def test_the_part_of_a_setup_step_that_recorded_no_call(self):
        left = parts.part_record(False, None, None, "no_answer", None)
        got = unconfirmed.failed_setup_part(left, True, False, False)
        self.assertEqual(got["ended"], UNKNOWN)

    def test_the_setup_checks_of_a_call(self):
        given = {
            "run_command": ("passed", ""),
            "read_reference": ("failed", "a reason"),
            "write_file": (UNKNOWN, "another"),
        }
        ends = (None, "by_itself", "limit_passed", "failed", "stopped", UNKNOWN)
        for asked, ended, cause in itertools.product((True, False), ends, ALL_CAUSES):
            unread = (
                asked
                and ended not in ("by_itself", "limit_passed")
                and (ended, cause) != ("failed", "exited")
            )
            with self.subTest(asked=asked, ended=ended, cause=cause):
                got = unconfirmed.setup_check_states(given, asked, ended, cause)
                states = {check: state for check, (state, _) in got.items()}
                if unread:
                    self.assertEqual(states, dict.fromkeys(given, UNKNOWN))
                else:
                    self.assertEqual(got, given)

    def test_the_verdict_on_a_setup_call_whose_end_was_not_read(self):
        reason, _ = core_setup.verdict({"empty": True, "ended": UNKNOWN})
        self.assertEqual(reason, "execution_error")
        reason, _ = core_setup.verdict({"empty": False, "ended": UNKNOWN})
        self.assertEqual(reason, "stop_not_confirmed")

    def test_the_setup_call_can_end_a_run_with_an_execution_error(self):
        self.assertIn("execution_error", fixed.SETUP_ENDINGS)

    def test_unchanged_the_ending_of_a_setup_call_with_an_execution_error(self):
        got = decisions.decide_ending({"id_claim": "ok", "setup_call": "execution_error"})
        self.assertEqual(
            (got["ending"], got["reason"], got["failed_step"]),
            ("could_not_start", "execution_error", "setup_call"),
        )


if __name__ == "__main__":
    unittest.main()
