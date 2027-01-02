"""By value: the tables that decide how the statement is asked for, whether a closing call is made
and why not, how a call ended and what the closing part's answer is. Nothing here starts a process.
"""

import importlib
import itertools
import json
import os
import sys
import unittest

from shuttle.core import decisions, fixed, notice, parts, run_area, setup
from shuttle.core.drivers import codex, command, table
from shuttle.core.shapes import LaunchContext
from shuttle.shell import kinds

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")

READY = {
    "takes_closing_call": True,
    "driver_resumes": True,
    "wait": "exited",
    "stop": "confirmed",
    "closing_freeze": "ok",
    "stop_signal_seen": False,
    "vendor_limit_reached": False,
    "session_id": "thread-1",
    "program_confirmed": True,
}


def with_(**changes):
    return {**READY, **changes}


class HowTheStatementIsAsked(unittest.TestCase):
    def test_by_what_the_kind_and_the_driver_offer(self):
        # (expects a statement, the kind takes a closing call, the driver resumes) -> how
        table_ = [
            (False, False, False, ""),
            (False, False, True, ""),
            (True, False, False, "single_call"),
            (True, False, True, "single_call"),
            (True, True, False, "single_call"),
            (True, True, True, "closing_call"),
        ]
        for expects, takes, resumes, how in table_:
            with self.subTest(expects=expects, takes=takes, resumes=resumes):
                self.assertEqual(parts.how_the_statement_is_asked(expects, takes, resumes), how)

    def test_every_word_is_on_the_fixed_list(self):
        for how in (parts.CLOSING_CALL, parts.SINGLE_CALL):
            self.assertIn(how, fixed.STATEMENT_ASKED_BY)


class WhetherTheClosingCallIsMade(unittest.TestCase):
    def test_a_session_that_can_be_asked_is_asked(self):
        self.assertEqual(parts.closing_decision(READY), (True, None))

    def test_an_instruction_that_failed_by_itself_is_still_followed_by_the_closing_call(self):
        # a failed exit is not a fact the decision reads: only whether the session can be asked
        self.assertEqual(parts.closing_decision(with_(exit_code=3)), (True, None))

    def test_each_case_that_cannot_ask_says_why_the_first_that_applies(self):
        table_ = [
            (with_(takes_closing_call=False), "kind_without_closing_call"),
            (with_(driver_resumes=False), "driver_cannot_resume"),
            (with_(takes_closing_call=False, driver_resumes=False), "kind_without_closing_call"),
            (with_(wait="signal"), "stopped"),
            (with_(wait="stop_record"), "stopped"),
            (with_(stop_signal_seen=True), "stopped"),
            (with_(wait="time_limit"), "limit_passed"),
            (with_(wait="memory_limit"), "limit_passed"),
            (with_(wait="error"), "place_not_frozen"),
            (with_(stop="not_confirmed"), "place_not_frozen"),
            (with_(closing_freeze="failed"), "place_not_frozen"),
            (with_(vendor_limit_reached=True), "vendor_limit_reached"),
            (with_(session_id=None), "no_session_id"),
            (with_(session_id=""), "no_session_id"),
            (with_(vendor_limit_reached=True, session_id=None), "vendor_limit_reached"),
            (with_(wait="time_limit", session_id=None), "limit_passed"),
            (with_(program_confirmed=False), "program_not_confirmed"),
            (with_(program_confirmed=None), "program_not_confirmed"),
            (with_(program_confirmed="yes"), "program_not_confirmed"),  # only True confirms
            (with_(session_id=None, program_confirmed=False), "no_session_id"),
        ]
        for facts, why in table_:
            with self.subTest(facts):
                self.assertEqual(parts.closing_decision(facts), (False, why))

    def test_a_vendor_limit_the_tool_did_not_say_does_not_stop_the_call(self):
        self.assertEqual(parts.closing_decision(with_(vendor_limit_reached=None)), (True, None))

    def test_a_missing_fact_does_not_hold_so_nothing_is_asked(self):
        for name in (
            "wait",
            "stop",
            "closing_freeze",
            "session_id",
            "takes_closing_call",
            "program_confirmed",
        ):
            facts = dict(READY)
            del facts[name]
            with self.subTest(name):
                self.assertFalse(parts.closing_decision(facts)[0])

    def test_every_reason_is_on_the_fixed_list(self):
        for reason in (
            "kind_without_closing_call",
            "driver_cannot_resume",
            "stopped",
            "limit_passed",
            "place_not_frozen",
            "vendor_limit_reached",
            "no_session_id",
            "program_not_confirmed",
        ):
            self.assertIn(reason, fixed.CLOSING_NOT_ASKED)
        self.assertEqual(len(set(fixed.CLOSING_NOT_ASKED)), len(fixed.CLOSING_NOT_ASKED))


class WhetherTheInstructionReplyCannotBeTold(unittest.TestCase):
    def function(self):
        found = getattr(parts, "instruction_reply_unknown", None)
        if found is None:
            self.fail("parts has no instruction_reply_unknown")
        return found

    def test_a_run_of_three_calls_is_told_by_what_the_driver_said_and_the_write_that_followed(self):
        unknown = self.function()
        for found, expected in (
            ("replied", False),
            ("none", False),
            ("unreadable", True),
            (None, True),  # the stream was not read, the write failed or the box was not seen empty
            ("anything else", True),
        ):
            with self.subTest(found=found):
                self.assertEqual(unknown(False, "ok", found), expected)

    def test_files_in_the_run_area_leave_the_old_answer_whatever_was_found(self):
        unknown = self.function()
        for found in ("replied", "none", "unreadable", None):
            with self.subTest(found=found):
                self.assertFalse(unknown(True, "ok", found))

    def test_an_instruction_call_not_started_leaves_the_old_answer_whatever_was_found(self):
        unknown = self.function()
        for launch in ("failed", "program_not_started", "stopped_before", None):
            for found in ("replied", "none", "unreadable", None):
                with self.subTest(launch=launch, found=found):
                    self.assertFalse(unknown(False, launch, found))


class HowACallEnded(unittest.TestCase):
    def test_by_the_cause_and_the_exit_code(self):
        table_ = [
            ("exited", 0, "by_itself"),
            ("exited", 1, "failed"),
            ("exited", None, "failed"),
            ("time_limit", None, "limit_passed"),
            ("memory_limit", 137, "limit_passed"),
            ("signal", None, "stopped"),
            ("stop_record", 0, "stopped"),
            ("error", None, "cannot tell"),
            ("cannot tell", 0, "cannot tell"),
            (None, 0, "cannot tell"),
        ]
        for cause, code, ended in table_:
            with self.subTest(cause=cause, code=code):
                got = parts.how_a_call_ended(cause, code)
                self.assertEqual(got, ended)
                self.assertIn(got, fixed.CALL_ENDINGS)


class TheClosingAnswer(unittest.TestCase):
    def test_by_whether_it_replied_and_the_shape_the_statement_was_judged_to_have(self):
        table_ = [
            ("none", None, "no_answer"),
            ("none", "right_shape", "no_answer"),
            ("unreadable", None, "unreadable"),
            ("unreadable", "right_shape", "unreadable"),
            ("replied", "right_shape", "right_shape"),
            ("replied", "wrong_shape", "wrong_shape"),
            ("replied", None, "cannot tell"),
            ("replied", "", "cannot tell"),
            ("nonsense", "right_shape", "no_answer"),
        ]
        for replied, state, answer in table_:
            with self.subTest(replied=replied, state=state):
                self.assertEqual(parts.closing_answer(replied, state), answer)


def stream(*events, raw=()):
    lines = [(json.dumps(e).encode(), False) for e in events]
    return [*lines, *raw]


MESSAGE = {"type": "item.completed", "item": {"type": "agent_message", "text": "the reply"}}
DONE = {"type": "turn.completed", "usage": {}}
STARTED = {"type": "thread.started", "thread_id": "x"}


class TheReplyInTheClosingCallsOwnStream(unittest.TestCase):
    def test_by_what_the_stream_holds(self):
        other = {"type": "item.completed", "item": {"type": "command_execution", "command": "ls"}}
        table_ = [
            ("a whole turn", stream(STARTED, MESSAGE, DONE), ("replied", "the reply")),
            (
                "the last message of the turn",
                stream(
                    MESSAGE,
                    {"type": "item.completed", "item": {"type": "agent_message", "text": "later"}},
                    DONE,
                ),
                ("replied", "later"),
            ),
            (
                "other items are not messages",
                stream(other, MESSAGE, other, DONE),
                ("replied", "the reply"),
            ),
            (
                "a blank line holds nothing",
                stream(MESSAGE, DONE, raw=[(b"  ", False)]),
                ("replied", "the reply"),
            ),
            ("no turn completed", stream(STARTED, MESSAGE), ("none", None)),
            ("no message", stream(STARTED, DONE), ("none", None)),
            (
                "an empty message",
                stream(
                    {"type": "item.completed", "item": {"type": "agent_message", "text": "  "}},
                    DONE,
                ),
                ("none", None),
            ),
            ("the turn failed", stream(MESSAGE, {"type": "turn.failed"}), ("none", None)),
            ("an error", stream(MESSAGE, {"type": "error"}, DONE), ("none", None)),
            (
                "a message that is not text",
                stream(
                    {"type": "item.completed", "item": {"type": "agent_message", "text": 5}}, DONE
                ),
                ("none", None),
            ),
            ("an empty stream", [], ("none", None)),
            (
                "a line cut for its length",
                [(b'{"type":"item.completed","item":{"ty', True), *stream(DONE)],
                ("unreadable", None),
            ),
            (
                "a cut line after the turn",
                [*stream(MESSAGE, DONE), (b'{"type":"item', True)],
                ("unreadable", None),
            ),
            (
                "a line that is not JSON",
                stream(MESSAGE, DONE, raw=[(b"not json", False)]),
                ("unreadable", None),
            ),
            (
                "JSON that is not an object",
                stream(MESSAGE, DONE, raw=[(b"[1]", False)]),
                ("unreadable", None),
            ),
            (
                "a message after the turn ended",
                stream(MESSAGE, DONE, MESSAGE),
                ("unreadable", None),
            ),
        ]
        for name, lines, expected in table_:
            with self.subTest(name):
                self.assertEqual(codex.closing_reply(lines), expected)

    def test_a_stream_that_could_not_be_opened_is_unreadable(self):
        self.assertEqual(codex.closing_reply(None), ("unreadable", None))

    def test_the_reply_is_never_a_partial_one(self):
        # the first message is whole and a turn ended after it, but a later line was cut
        got = codex.closing_reply([*stream(MESSAGE, DONE), (b"x" * 10, True)])
        self.assertEqual(got, ("unreadable", None))


AREA = "/tmp/shuttle-run-area-x"


class TheRunAreaIsReachedPlainly(unittest.TestCase):
    def test_the_folders_a_name_is_reached_through(self):
        table_ = [
            (f"{AREA}/f", [AREA]),
            (f"{AREA}/out/f", [AREA, f"{AREA}/out"]),
            (
                f"{AREA}/home/.codex/sessions/r.jsonl",
                [AREA, *[f"{AREA}/home", f"{AREA}/home/.codex", f"{AREA}/home/.codex/sessions"]],
            ),
            (f"{AREA}", None),
            ("/elsewhere/f", None),
            (f"{AREA}x/f", None),
            (f"{AREA}/../f", None),
            (f"{AREA}/./f", None),
            (f"{AREA}//f", None),
        ]
        for name, expected in table_:
            with self.subTest(name):
                self.assertEqual(run_area.folders_above(AREA, name), expected)

    def test_a_link_or_anything_but_a_folder_on_the_way_means_the_name_is_not_reached(self):
        table_ = [
            (["folder"], "file", "file"),
            (["folder", "folder"], "file", "file"),
            (["folder", "folder"], "missing", "missing"),
            (["folder", "link"], "file", "other"),
            (["link", "folder"], "file", "other"),
            (["folder", "file"], "file", "other"),
            (["folder", "other"], "file", "other"),
            (["folder", "missing"], "missing", "missing"),
            (["folder", "missing"], "file", "missing"),
            (["folder"], "link", "link"),
            (["folder"], "folder", "folder"),
        ]
        for looks, last, got in table_:
            with self.subTest(looks=looks, last=last):
                self.assertEqual(run_area.reached_plainly(looks, last), got)


class WhichEndingEachNewCaseHas(unittest.TestCase):
    """The ending of a run is the instruction's, except a stop from outside while the session was
    to be asked. Every case below is one of the fixed list."""

    BASE = {
        "launch": "ok",
        "wait": "exited",
        "stop": "confirmed",
        "closing_freeze": "ok",
        "delivery": "ok",
    }

    def test_by_what_the_closing_call_did(self):
        table_ = [
            ({}, ("ended_by_itself", "none")),
            ({"closing_wait": "exited"}, ("ended_by_itself", "none")),  # answered, or failed
            ({"closing_wait": "time_limit"}, ("ended_by_itself", "none")),
            ({"closing_wait": "signal"}, ("stopped_from_outside", "signal")),
            ({"closing_wait": "stop_record"}, ("stopped_from_outside", "stop_record")),
            ({"wait": "time_limit", "closing_wait": "signal"}, ("time_limit", "time_limit")),
            ({"wait": "signal", "closing_wait": "signal"}, ("stopped_from_outside", "signal")),
            (
                {"stop": "not_confirmed", "closing_wait": "exited"},
                ("execution_failed", "stop_not_confirmed"),
            ),
        ]
        for extra, (ending, reason) in table_:
            with self.subTest(extra):
                got = decisions.decide_ending({**self.BASE, **extra})
                self.assertEqual((got["ending"], got["reason"]), (ending, reason))
                self.assertEqual(decisions.check_decision(got), [])


class TheDataAndTheDrivers(unittest.TestCase):
    def test_statement_in_closing_call_takes_a_closing_call_and_the_other_kinds_do_not(self):
        world = scenes.scene()
        takes = kinds.read_closing_call_kinds(world.operations)
        self.assertEqual(takes, frozenset({"statement_in_closing_call"}))
        with_statement = {k for k, expects in kinds.read_kinds(world.operations).items() if expects}
        self.assertLessEqual(takes, with_statement)

    def test_the_codex_driver_resumes_and_the_command_driver_does_not_unchanged(self):
        self.assertIs(table.DRIVERS["codex"].RESUMES, True)
        self.assertIs(table.DRIVERS["command"].RESUMES, False)

    def test_each_driver_has_a_wording_exactly_when_it_resumes_unchanged(self):
        for name, driver in table.DRIVERS.items():
            with self.subTest(driver=name):
                self.assertIs(type(driver.RESUMES), bool)
                self.assertEqual(bool(driver.WORDING), driver.RESUMES)

    def test_a_driver_that_cannot_resume_has_nothing_to_ask_with_unchanged(self):
        calls = (
            ("resume_launch", ({}, {}, "x")),
            ("closing_output_files", ("/work",)),
            ("closing_reply", ([],)),
            ("call_reply", ([],)),
            ("setup_launch", ({}, {})),
            ("ran_command", ([], "x")),
        )
        cannot = [(name, driver) for name, driver in table.DRIVERS.items() if not driver.RESUMES]
        for (name, driver), (function, arguments) in itertools.product(cannot, calls):
            if function == "call_reply" and driver.REPLY_IN_OUTPUT:
                continue
            with self.subTest(driver=name, function=function), self.assertRaises(RuntimeError):
                getattr(driver, function)(*arguments)

    def test_a_session_id_has_the_shape_of_the_tools_ids_or_it_is_not_one(self):
        good = ["0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b", "0190A1B2-C3D4-7E5F-8A9B-0C1D2E3F4A5B"]
        bad = [
            "",
            "--last",
            "-h",
            "-",
            "resume",
            "thread-0001",
            "0190a1b2c3d47e5f8a9b0c1d2e3f4a5b",
            "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b ",
            " 0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b",
            "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b\n",
            "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b-x",
            "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5g",
        ]
        for text in good:
            self.assertTrue(codex.is_session_id(text), text)
        for text in bad:
            self.assertFalse(codex.is_session_id(text), text)
            self.assertFalse(command.is_session_id(text))

    CONTEXT: LaunchContext = {
        "program": "codex",
        "place": "/p",
        "run_area": "/area",
        "network": False,
        "changes_allowed": False,
        "strict_box": False,
    }

    def test_the_resume_command_has_every_option_before_the_resume_word_and_the_prompt_on_standard_input(
        self,
    ):
        settings = {"model": "m", "effort": "low"}
        argv = codex.resume_launch(settings, self.CONTEXT, "thread-1")["argv"]
        self.assertEqual(argv[-3:], ["resume", "thread-1", "-"])
        self.assertEqual(argv.count("resume"), 1)
        before = argv[: argv.index("resume")]
        self.assertEqual(before[:2], [codex.PROGRAM, "exec"])
        for option in ("-C", "-m", "-s", "--json"):
            self.assertIn(option, before)
        self.assertEqual(before[before.index("-s") + 1], "read-only")
        self.assertNotIn("-o", argv)  # no file to leave the reply in: it is read from the stream
        files = codex.closing_output_files("/work")
        self.assertEqual(files["events"], "/work/events.jsonl")
        self.assertEqual(files["standard_error"], "/work/standard-error.txt")
        self.assertNotIn("last_message", files)

    def test_the_first_call_is_unchanged_and_the_closing_files_are_not_the_first_calls(self):
        argv = codex.launch({"model": "m"}, {**self.CONTEXT, "changes_allowed": True})["argv"]
        self.assertEqual(argv[-4:], ["--json", "-o", "/area/out/last-message.txt", "-"])
        self.assertEqual(argv[-1], "-")
        self.assertNotIn("resume", argv)
        first, closing = codex.output_files("/area"), codex.closing_output_files("/work")
        self.assertEqual(set(first.values()) & set(closing.values()), set())

    def test_the_closing_text_says_no_more_work_is_wanted_and_asks_for_the_statement(self):
        schema = {"fields": [{"name": "claim", "kind": "text", "about": "x"}]}
        with open(os.path.join(kinds.DATA_FOLDER, codex.WORDING), encoding="utf-8") as f:
            wording = setup.parse_wording(f.read())["closing"]
        text = notice.closing_text(wording, schema)
        self.assertIn("No more work is wanted", text)
        self.assertIn("from your memory", text)
        self.assertNotIn("saw succeed", text)  # Shuttle says nothing of evidence
        self.assertIn(
            "Run no command to find an answer, and nothing beyond what a question here asks", text
        )
        self.assertNotIn("evidence", text)
        self.assertIn("- claim: text that is not blank", text)
        self.assertNotIn("Shuttle notice", text)

    def test_the_notice_for_the_instruction_has_nothing_of_the_statement_when_it_is_asked_at_the_close(
        self,
    ):
        schema = {"fields": [{"name": "claim", "kind": "text", "about": "x"}]}
        text = notice.with_notice("Do it.", False, "/area/s.json", schema, [], "reply")
        self.assertNotIn("statement", text)
        self.assertIn("You cannot commit in the place", text)

    def test_the_closing_limit_is_one_fixed_number(self):
        self.assertGreater(fixed.CLOSING_LIMIT_SECONDS, 0)


class ReplyFromOutput(unittest.TestCase):
    def test_only_a_whole_saved_reply_is_kept(self):
        for launched, stopped, look, found, saved, expected in (
            (True, True, "file", "replied", True, "copy"),
            (True, True, "file", "none", False, "none"),
            (True, True, "file", "unreadable", False, "cannot tell"),
            (True, True, "file", "replied", False, "cannot tell"),
            (True, True, "file", None, False, "cannot tell"),
            (True, True, "link", None, False, "cannot tell"),
            (True, False, "file", "replied", True, "cannot tell"),
            (False, False, "unlooked", None, False, "none"),
        ):
            with self.subTest(
                launched=launched, stopped=stopped, look=look, found=found, saved=saved
            ):
                self.assertEqual(
                    parts.output_reply_to_keep(launched, stopped, look, found, saved), expected
                )
