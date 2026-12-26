"""By value, through the real run on the simulated world: what a receipt says of a call that did
not finish, or of a step that failed around one; and the three core decisions behind it.

A test whose name says `unchanged` pins what a run recorded before.
"""

import hashlib
import importlib
import itertools
import os
import sys
import unittest

from shuttle.core import fixed, run_area, unconfirmed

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


if __name__ == "__main__":
    unittest.main()
