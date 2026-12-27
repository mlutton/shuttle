"""By value, through the real run on the simulated world: what a receipt says where a box was
not seen empty, or a step failed after it asked for a call's start, and where the tool's final
message is the statement.

A test whose name says `unchanged` pins what a run recorded before.
"""

import importlib
import itertools
import os
import sys
import unittest

from shuttle.core import fixed, pairs, parts, run_area, unconfirmed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat
tcc = importlib.import_module("by_value.test_closing_call")
late = importlib.import_module("by_value.test_late_reads")
writing = importlib.import_module("by_value.test_a_call_that_may_still_be_writing")
freezes = importlib.import_module("by_value.test_a_freeze_not_seen_empty_ends_the_run")
phases = importlib.import_module("by_value.test_phase_limits")

UNKNOWN = fixed.CANNOT_TELL
NONE = fixed.NONE
STATEMENT_FIELDS = writing.STATEMENT_FIELDS
TOKENS_IN = ("setup_tokens_in", "framework_tokens_in")
INNER = run_area.statement_path(tcc.AREA)
OUT = f"{tcc.AREA}/out"


def ran(world):
    scenes.run_in(world)
    receipt = scenes.outcome(world)["receipt"]
    return receipt, flat(receipt)


def at_start(world, start, operation, error, nth=1):
    """The `nth` call of `operation` after the `start`th start of the tool raises `error`; every
    call after it when `nth` is None."""

    def arm():
        number = None if nth is None else world.counts.get(operation, 0) + nth
        world.will_raise(operation, error, nth=number)

    world.on_call("processes.start", arm, nth=start)
    return world


def unseen(world, start, error=None):
    """The box of the `start`th start, and every look after it, cannot be read."""
    return at_start(world, start, "boundary.show", error or OSError("injected"), nth=None)


def setup_stream_as(change):
    """A run of three calls whose setup call streams what `change` makes of its usual stream."""
    world = tcc.asked_thrice()
    usual = tcc.setup_answers(world, {})

    def bent(prompt, argv):
        made = usual(prompt, argv)
        return {**made, "output": change(made["output"])}

    world.program(tcc.PROGRAM, responds=bent)
    return world


def not_json_first(stream):
    return "this line is not JSON\n" + stream


def no_message(stream):
    return "".join(s for s in stream.splitlines(True) if '"agent_message"' not in s)


def stopped(how):
    world = tcc.asked_thrice(setup={"hangs": True})
    arrives = {
        "signal": lambda: world.deliver("SIGTERM"),
        "stop_record": lambda: world.put_file(f"{scenes.RECORDS}/inj-1.stop.json", "{}"),
    }[how]
    world.on_call("processes.start", arrives, nth=1)
    return world


def reply_unsaved():
    world = tcc.asked_thrice()
    reply = f"{scenes.RECORDS}/{scenes.REQUEST_ID}.setup-work/reply.json"

    def maybe():
        if world.log[-1][1][0] == reply:
            raise OSError("injected")

    world.on_call("files.write_new", maybe, nth=None)
    return world


def broken(operation, nth=1, **setup):
    world = tcc.asked_thrice(setup=setup or None)
    world.will_raise(operation, RuntimeError("injected"), nth=nth)
    return world


def listed(got):
    return [e["call"] for e in got["execution"]["anomalies"] if e["kind"] == "box_not_seen_empty"]


class EverythingStopped(unittest.TestCase):
    def check(self, world, box):
        _, got = ran(world)
        self.assertIs(got["ending"]["everything_stopped"], False)
        self.assertIn(box, listed(got))

    def test_a_gate_box_not_seen_empty(self):
        self.check(late.world_of("gate", "not_seen_empty"), "gate")

    def test_a_setup_box_not_seen_empty(self):
        self.check(unseen(tcc.asked_thrice(), 1), "setup")

    def test_a_setup_freeze_box_not_seen_empty(self):
        # the first freeze of this run is the one after the setup call
        self.check(freezes.unreadable_from(tcc.asked_thrice(), 1), "setup_freeze")

    def test_an_instruction_box_not_seen_empty_and_a_failed_late_read(self):
        for read in late.LATE_READS:
            with self.subTest(read=read):
                world = late.world_of("instruction", "not_seen_empty")
                late.arm(world, "instruction", read, RuntimeError("injected"))
                self.check(world, "instruction")

    def test_a_box_seen_empty_that_the_failed_stop_step_lists_cannot_tell(self):
        world = late.world_of("instruction", "by_itself")
        for read in late.LATE_READS:
            late.arm(world, "instruction", read, RuntimeError("injected"))
        _, got = ran(world)
        self.assertEqual(got["ending"]["everything_stopped"], UNKNOWN)

    def test_unchanged_where_no_box_is_listed_or_the_stop_was_confirmed(self):
        refused = scenes.scene(scenes.document(gates=[late.GATE]))
        refused.program("gate", exit_code=1)
        clock = scenes.scene()
        clock.will_raise("clock.timestamp", RuntimeError("injected"), nth=3)
        cases = [
            ("a gate seen empty that refuses", refused, NONE),
            ("a freeze box", freezes.unreadable_from(scenes.scene(), 1), False),
            ("a closing box", unseen(tcc.asked_thrice(), 3), False),
            ("a clock after the stop was confirmed", clock, True),
        ]
        for name, world, expected in cases:
            with self.subTest(name):
                self.assertEqual(ran(world)[1]["ending"]["everything_stopped"], expected)


class ASetupCallThatWasAskedFor(unittest.TestCase):
    def check(self, world):
        receipt, got = ran(world)
        part = receipt["execution"]["setup_part"]["value"]
        self.assertEqual(
            part,
            {
                "asked": True,
                "reason": None,
                "ended": "cannot tell",
                "answer": UNKNOWN,
                "seconds": None,
            },
        )
        for name in TOKENS_IN:
            self.assertEqual(got["execution"][name], UNKNOWN, name)
        self.assertEqual(got["executor_driver"]["tokens_in"], UNKNOWN)

    def test_the_step_raises_with_its_box_not_seen_empty(self):
        for error in (RuntimeError("injected"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                self.check(unseen(tcc.asked_thrice(), 1, error))

    def test_the_step_raises_with_every_box_seen_empty(self):
        for error in (RuntimeError("injected"), OSError("injected")):
            with self.subTest(error=type(error).__name__):
                self.check(at_start(tcc.asked_thrice(), 1, "clock.now", error))

    def test_a_reply_the_judging_raised_on_cannot_tell(self):
        world = tcc.asked_thrice()
        # the first look through the handle is made before the call, at the write check's name
        world.will_raise("files.look_in_held", RuntimeError("injected"), nth=2)
        receipt, _ = ran(world)
        part = receipt["execution"]["setup_part"]["value"]
        self.assertEqual(
            (part["asked"], part["ended"], part["answer"]), (True, "by_itself", UNKNOWN)
        )

    def test_unchanged_a_step_that_fails_before_the_start_or_after_the_reply_was_judged(self):
        before = tcc.asked_thrice()
        before.will_raise("processes.open_report", RuntimeError("injected"), nth=1)
        after = at_start(tcc.asked_thrice(), 1, "files.release_held", RuntimeError("injected"))
        cases = [
            ("before the start", before, False, "no_answer"),
            ("after the judged reply", after, True, "right_shape"),
        ]
        for name, world, asked, answer in cases:
            with self.subTest(name):
                receipt, got = ran(world)
                self.assertEqual(got["ending"]["failed_step"], "setup_call")
                part = receipt["execution"]["setup_part"]["value"]
                self.assertEqual((part["asked"], part["answer"]), (asked, answer))


class AClosingCallThatWasAskedFor(unittest.TestCase):
    FIELDS = ("closing_tokens_in", "framework_tokens_in")

    def version(self):
        return ran(tcc.asked_thrice())[1]["execution"]["closing_questions_version"]

    def test_the_step_fails_after_the_start(self):
        version = self.version()
        cases = []
        for read in late.LATE_READS:
            world = tcc.asked_thrice()
            late.arm(world, "closing_call", read, RuntimeError("injected"))
            cases.append((f"a failed late {read}", world))
        cases.append(
            ("a box not seen empty", unseen(tcc.asked_thrice(), 3, RuntimeError("injected")))
        )
        for name, world in cases:
            with self.subTest(name):
                _, got = ran(world)
                for field in self.FIELDS:
                    self.assertEqual(got["execution"][field], UNKNOWN, field)
                self.assertEqual(got["executor_driver"]["tokens_in"], UNKNOWN)
                self.assertEqual(got["execution"]["closing_questions_version"], version)
                for field in STATEMENT_FIELDS:
                    self.assertEqual(got["executor"][field], UNKNOWN, field)
                self.assertEqual(got["execution"]["closing_final_message_kept"], UNKNOWN)

    def test_a_reply_whose_read_raised_cannot_tell(self):
        world = tcc.asked_thrice()
        events = f"{tcc.WORK}/events.jsonl"
        seen = []

        def maybe():
            if world.log[-1][1][0] == events and not seen:
                seen.append(True)
                raise RuntimeError("injected")

        world.on_call("files.read_lines", maybe, nth=None)
        _, got = ran(world)
        self.assertTrue(seen)
        self.assertEqual(got["executor"]["statement_state"], UNKNOWN)

    def test_unchanged_a_step_that_fails_before_the_start(self):
        world = tcc.asked_thrice()
        world.will_raise("processes.open_report", RuntimeError("injected"), nth=3)
        _, got = ran(world)
        self.assertEqual(got["execution"]["closing_part"], UNKNOWN)  # the step did fail
        self.assertEqual(got["execution"]["closing_tokens_in"], NONE)
        self.assertEqual(got["execution"]["closing_questions_version"], NONE)
        for field in STATEMENT_FIELDS:
            self.assertEqual(got["executor"][field], NONE, field)
        self.assertEqual(got["execution"]["closing_final_message_kept"], NONE)


def replying(**writes):
    """A run of one call whose final message is the statement."""
    return writing.codex(
        output=writing.stream(),
        writes={
            writing.MESSAGE: writing.statement_text(),
            tcc.RECORD: writing.SESSION_RECORD,
            **writes,
        },
    )


class TheFinalMessageAsTheStatement(unittest.TestCase):
    def fields(self, got):
        return [got["executor"][field] for field in STATEMENT_FIELDS]

    def test_it_is_kept_from_where_the_tool_left_it_and_nothing_is_written_in_the_area(self):
        world = replying()
        _, got = ran(world)
        self.assertEqual(got["executor"]["statement_state"], "right_shape")
        kept = got["executor"]["statement_location"]
        self.assertEqual(world.text_of(kept), writing.statement_text())
        written = [args[1] for args, _ in world.calls("files.copy")]
        self.assertEqual([name for name in written if name.startswith(tcc.AREA + "/")], [])

    def test_unchanged_a_file_left_at_the_statement_path_is_the_statement(self):
        world = replying(**{INNER: "{}"})
        _, got = ran(world)
        self.assertEqual(got["executor"]["statement_state"], "wrong_shape")
        self.assertEqual(world.text_of(got["executor"]["statement_location"]), "{}")

    def test_a_folder_on_the_way_that_became_a_link_is_not_followed(self):
        world = replying()
        world.make_folder("/elsewhere")

        def swap():
            for name in [n for n in world.files if n.startswith(OUT + "/")]:
                del world.files[name]
            world.put_link(OUT, "/elsewhere")

        # the closing freeze comes after observing and before the files are kept
        world.on_call("git.freeze", swap, nth=1)
        _, got = ran(world)
        self.assertEqual(got["executor"]["statement_state"], "wrong_shape")
        self.assertEqual(got["executor"]["statement_location"], NONE)
        self.assertNotIn(f"{scenes.RECORDS}/{scenes.REQUEST_ID}.statement.kept", world.files)

    def test_a_reply_that_cannot_be_copied_cannot_tell(self):
        world = replying()

        def maybe():
            if world.log[-1][1][0] == writing.MESSAGE:
                raise OSError("injected")

        world.on_call("files.copy", maybe, nth=None)
        _, got = ran(world)
        self.assertEqual(self.fields(got), [UNKNOWN] * 3)

    def test_observing_that_passes_its_limit_cannot_tell(self):
        world = replying()
        world.will_pass_limit(nth=phases.OBSERVING)
        _, got = ran(world)
        self.assertEqual(self.fields(got), [UNKNOWN] * 3)

    def test_unchanged_no_reply_given_reads_none(self):
        world = writing.codex(output=writing.stream(), writes={tcc.RECORD: writing.SESSION_RECORD})
        _, got = ran(world)
        self.assertEqual(self.fields(got), [NONE] * 3)

    def test_observing_that_raised_cannot_tell(self):
        world = replying()
        world.will_raise("git.commits_beyond", RuntimeError("injected"))
        _, got = ran(world)
        self.assertEqual(self.fields(got), [UNKNOWN] * 3)


class ASetupReplyThatWasNotRead(unittest.TestCase):
    def check(self, world, expected, ended, answer):
        receipt, got = ran(world)
        part = receipt["execution"]["setup_part"]["value"]
        self.assertEqual((part["ended"], part["answer"]), (ended, answer))
        held = got["execution"]["setup_final_message_kept"]
        self.assertEqual("value" if isinstance(held, dict) else held, expected)

    def test_a_step_that_fails_before_the_call_returns(self):
        world = at_start(tcc.asked_thrice(), 1, "clock.now", RuntimeError("injected"))
        self.check(world, UNKNOWN, "cannot tell", UNKNOWN)

    def test_a_step_that_fails_in_the_judging(self):
        # the first look through the handle is made before the call, at the write check's name
        self.check(broken("files.look_in_held", nth=2), UNKNOWN, "by_itself", UNKNOWN)

    def test_a_reply_stream_that_cannot_be_read(self):
        self.check(setup_stream_as(not_json_first), UNKNOWN, "by_itself", "unreadable")

    def test_a_reply_file_that_cannot_be_written(self):
        self.check(reply_unsaved(), UNKNOWN, "by_itself", "unreadable")

    def test_a_call_past_its_limit_whose_end_was_never_recorded(self):
        world = tcc.asked_thrice(setup={"times_out": True})
        at_start(world, 1, "clock.now", RuntimeError("injected"))
        self.check(world, UNKNOWN, "cannot tell", UNKNOWN)

    def test_a_call_that_could_not_be_watched(self):
        self.check(broken("processes.poll"), UNKNOWN, "cannot tell", UNKNOWN)

    def test_a_call_stopped_by_a_signal(self):
        self.check(stopped("signal"), UNKNOWN, "stopped", UNKNOWN)

    def test_a_call_stopped_by_a_stop_record(self):
        self.check(stopped("stop_record"), UNKNOWN, "stopped", UNKNOWN)

    def test_unchanged_no_fault(self):
        self.check(tcc.asked_thrice(), "value", "by_itself", "right_shape")

    def test_unchanged_a_whole_stream_with_no_reply(self):
        self.check(setup_stream_as(no_message), NONE, "by_itself", "no_answer")

    def test_unchanged_a_call_past_its_limit(self):
        self.check(tcc.asked_thrice(setup={"times_out": True}), NONE, "limit_passed", "no_answer")

    def test_unchanged_a_call_that_failed_by_itself(self):
        self.check(tcc.asked_thrice(setup={"exit_code": 1}), NONE, "failed", "no_answer")

    def test_unchanged_a_step_that_fails_after_the_limit_was_recorded(self):
        world = broken("files.look_in_held", nth=2, times_out=True)
        self.check(world, NONE, "limit_passed", UNKNOWN)

    def test_unchanged_a_step_that_fails_before_the_start(self):
        self.check(broken("processes.open_report"), NONE, None, "no_answer")

    def test_unchanged_a_step_that_fails_after_a_reply_was_judged(self):
        world = at_start(tcc.asked_thrice(), 1, "files.release_held", RuntimeError("injected"))
        self.check(world, "value", "by_itself", "right_shape")

    def test_unchanged_a_step_that_fails_after_no_answer_was_judged(self):
        world = setup_stream_as(no_message)
        at_start(world, 1, "files.release_held", RuntimeError("injected"))
        self.check(world, NONE, "by_itself", "no_answer")

    def test_a_box_not_seen_empty(self):
        self.check(unseen(tcc.asked_thrice(), 1), UNKNOWN, "cannot tell", UNKNOWN)


class TheMappings(unittest.TestCase):
    def test_everything_stopped(self):
        unknown = pairs.cannot_tell()
        cases = [
            (pairs.value(True), ["setup"], [], pairs.value(True)),
            (pairs.value(False), [], [], pairs.value(False)),
            (pairs.none(), [], [], pairs.none()),
            (pairs.none(), ["gate"], [], pairs.value(False)),
            (pairs.none(), ["gate", "instruction"], ["instruction"], pairs.value(False)),
            (pairs.none(), ["instruction"], ["instruction"], unknown),
        ]
        for confirmed, boxes, seen_empty, expected in cases:
            with self.subTest(confirmed=confirmed, boxes=boxes, seen_empty=seen_empty):
                got = unconfirmed.everything_stopped(confirmed, boxes, seen_empty)
                self.assertEqual(got, expected)

    def test_the_part_of_a_setup_step_that_failed(self):
        left = parts.part_record(False, None, None, "no_answer", None)
        made = parts.part_record(True, None, "by_itself", "no_answer", 1.0)
        no_record = parts.part_record(True, None, "cannot tell", UNKNOWN, None)
        cases = [
            ("not asked", left, False, False, False, left),
            ("asked, no record", left, True, False, False, no_record),
            ("not judged", made, True, False, False, {**made, "answer": UNKNOWN}),
            ("judged", made, True, True, False, made),
            ("judged, unseen", made, True, True, True, {**made, "answer": UNKNOWN}),
        ]
        for name, part, asked, judged, unseen_box, expected in cases:
            with self.subTest(name):
                got = unconfirmed.failed_setup_part(part, asked, judged, unseen_box)
                self.assertEqual(got, expected)

    def test_a_setup_reply_that_cannot_be_told(self):
        endings = (None, "by_itself", "limit_passed", "failed", "stopped")
        causes = (None, "exited", "error")
        answers = ("no_answer", UNKNOWN, "unreadable", "right_shape", "wrong_shape")
        for asked, ended, cause, answer in itertools.product(
            (True, False), endings, causes, answers
        ):
            none_to_read = (
                not asked
                or ended == "limit_passed"
                or (ended, cause) == ("failed", "exited")
                or (ended, answer) == ("by_itself", "no_answer")
            )
            with self.subTest(asked=asked, ended=ended, cause=cause, answer=answer):
                got = unconfirmed.setup_reply_untold(asked, ended, cause, answer)
                self.assertIs(got, not none_to_read)

    def test_a_closing_call_asked_and_its_reply_lost(self):
        for part_asked, start_asked in ((False, False), (False, True), (True, False)):
            with self.subTest(part_asked=part_asked, start_asked=start_asked):
                got = unconfirmed.closing_asked(part_asked, start_asked)
                self.assertEqual(got, part_asked or start_asked)
        cases = [
            (True, False, False, True),
            (False, False, False, False),
            (True, True, False, False),
            (True, False, True, False),
        ]
        for start_asked, recorded, read, expected in cases:
            with self.subTest(start_asked=start_asked, recorded=recorded, read=read):
                got = unconfirmed.closing_reply_lost(start_asked, recorded, read)
                self.assertIs(got, expected)

    def test_a_statement_nothing_looked_for(self):
        cases = [
            (True, False, True, False, True),
            (False, False, True, False, False),
            (True, True, True, False, False),
            (True, False, False, False, False),
            (True, False, True, True, False),
        ]
        for launched, finished, to_come, found, expected in cases:
            with self.subTest(launched=launched, finished=finished, to_come=to_come, found=found):
                got = unconfirmed.statement_unlooked(launched, finished, to_come, found)
                self.assertIs(got, expected)


if __name__ == "__main__":
    unittest.main()
