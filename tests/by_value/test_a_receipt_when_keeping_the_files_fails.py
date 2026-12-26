"""By value, through the real run on the simulated world: what a receipt says of the kept files, the
statement and the closing answer when the step that keeps the files fails, and when the closing
call's reply was never read or kept.

A test whose name says `unchanged` pins what a run recorded before.
"""

import hashlib
import importlib
import itertools
import os
import sys
import unittest

from shuttle.core import fixed, unconfirmed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
tcc = importlib.import_module("by_value.test_closing_call")
unseen_boxes = importlib.import_module("by_value.test_a_receipt_where_a_box_was_not_seen_empty")

UNKNOWN = fixed.CANNOT_TELL
NONE = fixed.NONE
ERR = RuntimeError("injected")
KEPT = (
    "session_file_kept_at",
    "standard_output_kept",
    "standard_error_kept",
    "final_message_kept",
    "instruction_sent_kept",
    "instruction_statement_file_kept",
    "setup_sent_kept",
    "setup_standard_output_kept",
    "setup_standard_error_kept",
    "setup_final_message_kept",
    "closing_sent_kept",
    "closing_standard_output_kept",
    "closing_standard_error_kept",
    "closing_final_message_kept",
)
# kept before the step that keeps the files began, in a run of three calls
EARLIER = (
    "standard_output_kept",
    "standard_error_kept",
    "final_message_kept",
    "instruction_sent_kept",
    "setup_sent_kept",
    "closing_sent_kept",
)
STATEMENT = ("statement_state", "statement_hash", "statement_location")


def ran(world):
    scenes.run_in(world)
    return scenes.outcome(world)["receipt"]


def held(pair):
    """ "value" for a field that holds one, else the state it reads."""
    return pair["state"]


def kept_of(receipt):
    return {name: held(receipt["execution"][name]) for name in KEPT}


def statement_of(receipt):
    return {name: held(receipt["executor"][name]) for name in STATEMENT}


def answer_of(receipt):
    """The closing part's answer; the part's state where the part itself holds no value."""
    part = receipt["execution"]["closing_part"]
    return part["value"]["answer"] if part["state"] == "value" else part["state"]


def asked_thrice_with(operation, error, nth):
    world = tcc.asked_thrice()
    world.will_raise(operation, error, nth=nth)
    return world


def expected_kept(*valued):
    return {name: "value" if name in valued else UNKNOWN for name in KEPT}


class AKeptFilesStepThatFailed(unittest.TestCase):
    def assert_files_named(self, world, receipt):
        for name in KEPT:
            pair = receipt["execution"][name]
            if pair["state"] != "value":
                continue
            kept = pair["value"]
            self.assertIn(kept["kept_at"], world.files, name)
            self.assertEqual(
                hashlib.sha256(bytes(world.files[kept["kept_at"]])).hexdigest(), kept["hash"], name
            )

    def assert_reads(self, world, valued, statement):
        receipt = ran(world)
        self.assertEqual(receipt["execution"]["anomalies"]["state"], UNKNOWN)
        self.assertEqual(kept_of(receipt), expected_kept(*valued))
        self.assertEqual(receipt["execution"]["files_list_kept_file"]["state"], "not built")
        self.assertEqual(statement_of(receipt), statement)
        self.assert_files_named(world, receipt)
        return receipt

    def no_statement(self, **also):
        return {**dict.fromkeys(STATEMENT, UNKNOWN), **also}

    def test_a_step_that_fails_before_its_first_copy_names_only_what_was_kept_earlier(self):
        world = asked_thrice_with("limits.gated", ERR, 2)
        receipt = self.assert_reads(world, EARLIER, self.no_statement())
        self.assertEqual(receipt["executor"]["statement_shape_hash"]["state"], "value")

    def test_a_step_that_fails_during_the_statement_copy_reads_cannot_tell_for_the_statement(self):
        world = asked_thrice_with("files.copy", ERR, 1)
        self.assert_reads(world, EARLIER, self.no_statement())

    def test_a_step_that_fails_after_the_statement_is_judged_names_the_kept_copy(self):
        world = asked_thrice_with("boundary.resolve", ERR, 28)
        self.assert_reads(
            world,
            EARLIER,
            self.no_statement(statement_hash="value", statement_location="value"),
        )

    def test_a_step_interrupted_among_its_copies_reads_value_for_each_file_it_copied(self):
        judged = dict.fromkeys(STATEMENT, "value")
        calls = ("closing_standard_output_kept", "closing_standard_error_kept")
        reply = ("closing_final_message_kept",)
        cases = {
            7: (),
            8: calls[:1],
            9: calls,
            10: calls + reply,
            11: calls + reply + ("setup_standard_output_kept",),
            12: calls + reply + ("setup_standard_output_kept", "setup_standard_error_kept"),
        }
        for nth, also in cases.items():
            with self.subTest(nth=nth):
                world = asked_thrice_with("files.copy_private", KeyboardInterrupt("x"), nth)
                receipt = self.assert_reads(world, EARLIER + also, judged)
                self.assertEqual(receipt["executor"]["statement_state"]["value"], "right_shape")
                self.assertEqual(answer_of(receipt), "right_shape")

    def test_a_step_past_its_limit_names_only_what_was_kept_before_it_began(self):
        world = tcc.asked_thrice()
        world.will_pass_limit(nth=2)
        self.assert_reads(world, EARLIER, self.no_statement())

    def test_a_run_of_one_call_reads_cannot_tell_in_every_field_and_no_shape(self):
        world = scenes.scene()
        world.will_raise("files.copy_private", KeyboardInterrupt("x"), nth=1)
        receipt = self.assert_reads(world, (), self.no_statement())
        self.assertEqual(receipt["executor"]["statement_shape_hash"]["state"], NONE)

    def test_a_run_of_one_call_reads_value_for_the_file_it_copied(self):
        world = scenes.scene()
        world.will_raise("files.copy_private", KeyboardInterrupt("x"), nth=2)
        self.assert_reads(world, ("standard_output_kept",), self.no_statement())

    def test_a_session_record_the_step_copied_reads_value(self):
        world = tcc.asked_thrice()

        def leave():
            world.make_folder(tcc.RECORD.rpartition("/")[0])
            world.put_file(tcc.RECORD, "{}\n")

        world.on_call("processes.start", leave, nth=1)
        world.will_raise("files.copy_private", KeyboardInterrupt("x"), nth=8)
        judged = dict.fromkeys(STATEMENT, "value")
        self.assert_reads(world, EARLIER + ("session_file_kept_at",), judged)

    def test_a_closing_box_not_seen_empty_never_gives_a_shape(self):
        world = unseen_boxes.unseen(tcc.asked_thrice(), 3)
        world.will_raise("files.copy_private", KeyboardInterrupt("x"), nth=10)
        copied = (
            "closing_standard_output_kept",
            "closing_standard_error_kept",
            "setup_standard_output_kept",
        )
        self.assert_reads(world, EARLIER + copied, self.no_statement())

    def test_a_setup_call_that_ended_the_run_reads_none_for_the_statement(self):
        world = tcc.asked_thrice(setup={"exit_code": 1})
        world.will_raise("files.copy_private", KeyboardInterrupt("x"), nth=2)
        self.assert_reads(world, ("setup_sent_kept",), dict.fromkeys(STATEMENT, NONE))


CLOSING_REPLY = f"{scenes.RECORDS}/{scenes.REQUEST_ID}.closing-work/reply.json"


def unsaved_reply():
    world = tcc.asked_thrice()

    def maybe():
        if world.log[-1][1][0] == CLOSING_REPLY:
            raise OSError("injected")

    world.on_call("files.write_new", maybe, nth=None)
    return world


def long_reply():
    return tcc.asked_thrice(closing={"output": tcc.closing_events("x" * (2 << 20))})


def stopped(how):
    world = tcc.asked_thrice(closing={"hangs": True})
    arrives = {
        "signal": lambda: world.deliver("SIGTERM"),
        "record": lambda: world.put_file(f"{scenes.RECORDS}/inj-1.stop.json", "{}"),
    }[how]
    world.on_call("processes.start", arrives, nth=3)
    return world


def then_totals_raise(world):
    return unseen_boxes.at_start(world, 3, "files.read_lines", ERR, 2)


class AClosingReplyThatWasNotRead(unittest.TestCase):
    def assert_unknown(self, world, answer):
        receipt = ran(world)
        self.assertEqual(held(receipt["execution"]["closing_final_message_kept"]), UNKNOWN)
        self.assertEqual(statement_of(receipt), dict.fromkeys(STATEMENT, UNKNOWN))
        self.assertEqual(answer_of(receipt), answer)

    def test_a_call_that_could_not_be_watched_reads_cannot_tell(self):
        world = asked_thrice_with("processes.poll", ERR, 3)
        self.assert_unknown(world, UNKNOWN)

    def test_a_reply_that_could_not_be_saved_reads_cannot_tell_and_unreadable(self):
        self.assert_unknown(unsaved_reply(), "unreadable")

    def test_a_reply_line_over_the_limit_reads_cannot_tell_and_unreadable(self):
        self.assert_unknown(long_reply(), "unreadable")

    def test_a_call_stopped_from_outside_reads_cannot_tell(self):
        for how in ("signal", "record"):
            with self.subTest(how=how):
                self.assert_unknown(stopped(how), UNKNOWN)

    def test_a_reply_not_kept_before_the_totals_read_raised_reads_cannot_tell(self):
        for name, make in (("unsaved", unsaved_reply), ("over the limit", long_reply)):
            with self.subTest(name):
                self.assert_unknown(then_totals_raise(make()), UNKNOWN)

    def test_a_call_that_could_not_be_started_reads_cannot_tell(self):
        world = asked_thrice_with("processes.start", OSError("x"), 3)
        self.assert_unknown(world, UNKNOWN)


class WhatAHealthyRunStillSays(unittest.TestCase):
    def assert_closing(self, world, reply, state, answer):
        receipt = ran(world)
        self.assertEqual(held(receipt["execution"]["closing_final_message_kept"]), reply)
        self.assertEqual(held(receipt["executor"]["statement_state"]), state)
        self.assertEqual(answer_of(receipt), answer)

    def test_unchanged_a_run_of_three_calls_with_no_fault(self):
        receipt = ran(tcc.asked_thrice())
        expected = {name: "value" for name in KEPT}
        expected["instruction_statement_file_kept"] = NONE
        expected["session_file_kept_at"] = NONE
        self.assertEqual(kept_of(receipt), expected)
        self.assertEqual(statement_of(receipt), dict.fromkeys(STATEMENT, "value"))

    def test_unchanged_a_run_of_one_call_with_no_fault(self):
        receipt = ran(scenes.scene())
        self.assertEqual(statement_of(receipt), dict.fromkeys(STATEMENT, NONE))
        for name in ("setup_final_message_kept", "closing_final_message_kept"):
            self.assertEqual(held(receipt["execution"][name]), NONE, name)

    def test_unchanged_a_setup_call_that_ended_the_run(self):
        receipt = ran(tcc.asked_thrice(setup={"exit_code": 1}))
        valued = ("setup_sent_kept", "setup_standard_output_kept", "setup_standard_error_kept")
        self.assertEqual(kept_of(receipt), {n: "value" if n in valued else NONE for n in KEPT})
        self.assertEqual(statement_of(receipt), dict.fromkeys(STATEMENT, NONE))

    def test_unchanged_an_interrupt_after_the_kept_result_is_complete(self):
        clean = ran(tcc.asked_thrice())
        receipt = ran(asked_thrice_with("processes.unscoped_children", KeyboardInterrupt("x"), 1))
        self.assertEqual(receipt["execution"]["anomalies"]["state"], UNKNOWN)
        self.assertEqual(kept_of(receipt), kept_of(clean))
        self.assertEqual(statement_of(receipt), statement_of(clean))

    def test_unchanged_a_reply_read_and_holding_none(self):
        world = tcc.asked_thrice(closing={"output": tcc.closing_events(None)})
        self.assert_closing(world, NONE, NONE, "no_answer")

    def test_unchanged_a_call_past_its_limit(self):
        world = tcc.asked_thrice(closing={"times_out": True})
        self.assert_closing(world, NONE, NONE, "no_answer")

    def test_unchanged_a_call_that_failed_by_itself(self):
        world = tcc.asked_thrice(closing={"exit_code": 1})
        self.assert_closing(world, NONE, NONE, "no_answer")

    def test_unchanged_a_call_that_was_not_made(self):
        world = tcc.asked_thrice()
        world.on_call(
            "processes.start",
            lambda: world.make_folder(f"{scenes.RECORDS}/{scenes.REQUEST_ID}.closing-work"),
            nth=2,
        )
        self.assert_closing(world, NONE, NONE, "no_answer")

    def test_unchanged_a_reply_read_before_the_totals_read_raised(self):
        receipt = ran(then_totals_raise(tcc.asked_thrice()))
        self.assertEqual(held(receipt["execution"]["closing_final_message_kept"]), "value")
        self.assertEqual(receipt["executor"]["statement_state"]["value"], "right_shape")

    def test_unchanged_a_reply_holding_none_before_the_totals_read_raised(self):
        world = then_totals_raise(tcc.asked_thrice(closing={"output": tcc.closing_events(None)}))
        receipt = ran(world)
        self.assertEqual(held(receipt["execution"]["closing_final_message_kept"]), NONE)
        self.assertEqual(held(receipt["executor"]["statement_state"]), NONE)


ENDINGS = (None, "by_itself", "limit_passed", "failed", "stopped")
CAUSES = (None, "exited", "error")
FOUND = ("none", "replied", "unreadable", None)


class TheDecisionsByValue(unittest.TestCase):
    def test_whether_a_closing_reply_is_untold(self):
        for asked, ended, cause, found in itertools.product((True, False), ENDINGS, CAUSES, FOUND):
            none_or_read = (
                not asked
                or ended == "limit_passed"
                or (ended, cause) == ("failed", "exited")
                or found == "replied"
                or (ended, found) == ("by_itself", "none")
            )
            with self.subTest(asked=asked, ended=ended, cause=cause, found=found):
                got = unconfirmed.closing_reply_untold(asked, ended, cause, found)
                self.assertIs(got, not none_or_read)

    def test_whether_the_closing_answer_is_untold(self):
        for asked, ended, cause in itertools.product((True, False), ENDINGS, CAUSES):
            untold = (
                asked
                and ended not in ("by_itself", "limit_passed")
                and (ended, cause) != ("failed", "exited")
            )
            with self.subTest(asked=asked, ended=ended, cause=cause):
                got = unconfirmed.closing_answer_untold(asked, ended, cause)
                self.assertIs(got, untold)

    def test_a_failed_keeping_step_keeps_only_what_holds_something_and_the_shape_hash(self):
        a_file = {"kept_at": "/records/a.kept", "hash": "h"}
        for entry, shape_hash in itertools.product((a_file, "", None), ("s", "")):
            noted = {} if entry is None else {"standard_output_kept": entry}
            expected = {"statement_shape_hash": shape_hash}
            if entry == a_file:
                expected["standard_output_kept"] = a_file
            with self.subTest(entry=entry, shape_hash=shape_hash):
                self.assertEqual(unconfirmed.kept_after_a_failure(noted, shape_hash), expected)


if __name__ == "__main__":
    unittest.main()
