"""By value: the setup call of a run of three calls. The readiness checks, the text the call is
sent, the shape of its reply, what its outcome means for the run, and the rows of the ending and
of the fixed lists that go with it. Nothing here starts a process; the run itself is on the
simulated world in test_closing_call.py and on the real boundary in tests/boundary/test_setup_call.py.
"""

import importlib
import json
import os
import sys
import unittest

from shuttle.core import decisions, fixed, notice, parts, run_area, setup, steps
from shuttle.core.drivers import codex, command
from shuttle.shell import kinds

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat
closing = importlib.import_module("by_value.test_closing_call")

DATA = kinds.DATA_FOLDER


def read(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return f.read()


WORDING = setup.parse_wording(read(codex.WORDING))
CHECKS = ("run_command", "read_reference", "write_file")
ASKED = setup.plan(["a1", "b2", "c3"], "/area")
PASSED, FAILED, TELL = setup.PASSED, setup.FAILED, setup.CANNOT_TELL
ALL_PASSED = {check: (PASSED, "") for check in CHECKS}


class TheKindsAndTheirChecksAreData(unittest.TestCase):
    def test_the_shipped_file_names_statement_in_closing_call_with_the_three_checks_in_order(self):
        self.assertEqual(
            setup.parse_kind_checks(read("kinds_with_setup_call.txt")),
            {"statement_in_closing_call": CHECKS},
        )

    def test_every_kind_in_it_is_a_known_kind_and_every_check_a_fixed_one_with_wording(self):
        table = setup.parse_kind_checks(read("kinds_with_setup_call.txt"))
        known = set(
            kinds.refusals.parse_kinds(
                read("kinds_with_statement.txt"), read("kinds_without_statement.txt")
            )
        )
        self.assertLessEqual(set(table), known)
        for names in table.values():
            self.assertLessEqual(set(names), set(fixed.READINESS_CHECKS))
            for name in names:
                self.assertIn(f"check {name}", WORDING)

    def test_a_line_that_is_not_a_kind_with_its_checks_is_refused(self):
        for bad in (
            "build run_command",  # no colon
            "build:",  # no checks
            ": run_command",  # no kind
            "build: run_command run_command",  # twice
            "build: no_such_check",
            "build: run_command\nbuild: write_file",  # the kind twice
            " build: run_command",
        ):
            with self.subTest(bad), self.assertRaises(ValueError):
                setup.parse_kind_checks(bad)

    def test_comments_and_blank_lines_are_left_out(self):
        text = "# a comment\n\nbuild: run_command  write_file\n"
        self.assertEqual(setup.parse_kind_checks(text), {"build": ("run_command", "write_file")})

    def test_which_parts_a_kind_has_is_decided_by_the_checks_and_the_drivers_capability(self):
        rows = [
            (CHECKS, True, (True, None)),
            (CHECKS, False, (False, "driver_cannot_resume")),
            (None, True, (False, "kind_without_setup_call")),
            ((), True, (False, "kind_without_setup_call")),
            (None, False, (False, "kind_without_setup_call")),
        ]
        for checks, resumes, expected in rows:
            with self.subTest(checks=checks, resumes=resumes):
                self.assertEqual(parts.setup_decision(checks, resumes), expected)
        self.assertEqual(
            {why for _, _, (_, why) in rows if why},
            set(fixed.SETUP_NOT_ASKED) - {"setup_call_not_made", "program_not_confirmed"},
        )

    def test_the_driver_that_resumes_owns_wording_and_the_one_that_cannot_has_none(self):
        self.assertEqual(codex.WORDING, "codex_wording.txt")
        self.assertEqual(command.WORDING, "")
        self.assertEqual(set(WORDING), {"setup", "closing", *(f"check {c}" for c in CHECKS)})


class TheWordingFile(unittest.TestCase):
    def test_sections_are_found_by_their_header_and_trimmed(self):
        text = "ignored\n== a ==\n\nline\n\n== b ==\nx\n"
        self.assertEqual(setup.parse_wording(text), {"a": "line", "b": "x"})

    def test_a_section_twice_is_refused(self):
        with self.assertRaises(ValueError):
            setup.parse_wording("== a ==\nx\n== a ==\ny\n")

    def test_a_value_put_in_is_never_read_again_for_a_name_of_its_own(self):
        self.assertEqual(notice.fill("{a} {b} {c}", {"a": "{b}", "b": "x"}), "{b} x {c}")


class WhichChecksAreAskedInARun(unittest.TestCase):
    def test_the_writing_check_is_asked_only_when_changes_to_the_place_are_allowed(self):
        rows = [
            (True, (CHECKS, {})),
            (
                False,
                (("run_command", "read_reference"), {"write_file": "changes_to_place_not_allowed"}),
            ),
            (
                None,
                (("run_command", "read_reference"), {"write_file": "changes_to_place_not_allowed"}),
            ),
        ]
        for allowed, expected in rows:
            with self.subTest(allowed):
                self.assertEqual(setup.asked_checks(CHECKS, allowed), expected)

    def test_a_kind_with_no_writing_check_is_asked_the_same_whatever_the_document_says(self):
        for allowed in (True, False, None):
            self.assertEqual(setup.asked_checks(("run_command",), allowed), (("run_command",), {}))

    def test_every_reason_a_check_is_not_asked_is_on_the_fixed_list(self):
        for _, why in setup.asked_checks(CHECKS, False)[1].items():
            self.assertIn(why, fixed.CHECK_NOT_ASKED)

    def test_a_check_not_asked_is_not_in_the_text_the_reply_or_the_verdict(self):
        asked, skipped = setup.asked_checks(CHECKS, False)
        text = setup.text(WORDING, [], asked, ASKED)
        self.assertNotIn("Create a file", text)
        self.assertNotIn("shuttle-write-check", text)
        self.assertIn("exactly the fields run_command, read_reference.", text)
        states = {"run_command": (PASSED, ""), "read_reference": (PASSED, "")}
        self.assertEqual(
            setup.verdict(
                {
                    "empty": True,
                    "ended": "by_itself",
                    "checks": asked,
                    "states": states,
                    "place": "same",
                    "session": True,
                }
            ),
            (None, ""),
        )
        self.assertEqual(
            setup.check_states(CHECKS, states, skipped),
            {"run_command": PASSED, "read_reference": PASSED, "write_file": "not_asked"},
        )


class TheSetupText(unittest.TestCase):
    def text(self, references=()):
        return setup.text(WORDING, references, CHECKS, ASKED)

    def test_it_names_the_rules_the_restatement_the_checks_and_the_shape_of_the_reply(self):
        text = self.text([{"name": "spec", "path": "/refs/spec.md"}])
        self.assertTrue(text.startswith(f"Shuttle setup, version {fixed.SETUP_VERSION}\n"))
        self.assertIn("- spec: /refs/spec.md", text)
        self.assertIn("A reference wins over a file of the same name in the place.", text)
        self.assertIn("You cannot commit in the place; leave your changes as files.", text)
        self.assertIn("restate in your own words", text)
        for number in range(1, len(CHECKS) + 1):
            self.assertIn(f"\n{number}. ", text)
        self.assertIn("Run this command and give its output exactly: echo shuttle-check-a1", text)
        self.assertIn("Read the file at /area/shuttle-read-check.txt and give its first line", text)
        self.assertIn("Create a file named shuttle-write-check-c3 directly in the place", text)
        self.assertIn("holding exactly this text: shuttle-check-c3", text)
        self.assertIn("- restatement: text that is not blank.", text)
        self.assertIn(
            "- check_results: an object with exactly the fields run_command, read_reference, write_file.",
            text,
        )

    def test_it_says_nothing_about_the_closing_questions_or_the_statement(self):
        import re

        text = self.text().lower()
        for word in (
            "closing",
            "statement",
            "report",
            "evidence",
            "feedback",
            "not_tested",
            "failures",
            "asked_for",
            "not_done_as_asked",
            "claim",
        ):
            self.assertIsNone(re.search(rf"\b{word}\b", text), word)

    def test_it_holds_nothing_of_a_callers_instruction_and_a_reference_less_run_has_no_list(self):
        text = self.text()
        self.assertNotIn("References are read-only", text)

    def test_the_instruction_is_not_the_notice_a_run_of_one_call_adds(self):
        # the rules are the notice's own lines, once: the setup call has them, the instruction not
        self.assertEqual(
            notice.rules([]), ["", "You cannot commit in the place; leave your changes as files."]
        )
        self.assertIn("You cannot commit", notice.notice(None, {"fields": []}, []))

    def test_a_missing_section_is_a_key_error_not_a_guess(self):
        with self.assertRaises(KeyError):
            setup.text({"setup": "x"}, [], CHECKS, ASKED)

    def test_the_closing_text_from_the_wording_is_the_one_that_was_merged(self):
        schema = json.loads(read("statement_schema.json"))
        text = notice.closing_text(WORDING["closing"], schema)
        self.assertTrue(text.startswith("Shuttle closing call.\n\nNo more work is wanted."))
        self.assertIn('- claim: one of: "done", "partly_done", "blocked", "not_done".', text)
        self.assertTrue(text.endswith("never changes or completes it.\n"))


class ThePlan(unittest.TestCase):
    def test_each_check_asks_for_a_value_of_its_own_from_an_id_of_its_own(self):
        got = setup.plan(["a1", "b2", "c3"], "/area")
        self.assertEqual(
            got["run_command"], {"command": "echo shuttle-check-a1", "value": "shuttle-check-a1"}
        )
        self.assertEqual(
            got["read_reference"],
            {"path": run_area.read_check_path("/area"), "value": "shuttle-check-b2"},
        )
        self.assertEqual(
            got["write_file"], {"name": "shuttle-write-check-c3", "value": "shuttle-check-c3"}
        )
        self.assertEqual(len({v["value"] for v in got.values()}), 3)

    def test_the_names_are_one_name_in_a_folder_made_of_a_request_ids_characters(self):
        for identifier in ("a" * 32, "x-y_Z9"):
            got = setup.plan([identifier] * 3, "/area")
            name = got["write_file"]["name"]
            self.assertTrue(all(c in fixed.ID_CHARACTERS for c in name))
            self.assertNotIn("/", name)


class TheReplysShape(unittest.TestCase):
    def reply(self, **changes):
        held = {"restatement": "I restate.", "check_results": dict.fromkeys(CHECKS, "ok")}
        held.update(changes)
        return json.dumps({k: v for k, v in held.items() if v is not None})

    def test_the_shape_state_for_each_thing_a_reply_can_be(self):
        rows = [
            ("a whole reply", "replied", self.reply(), "right_shape"),
            ("no restatement", "replied", self.reply(restatement=None), "wrong_shape"),
            ("a blank restatement", "replied", self.reply(restatement="  "), "wrong_shape"),
            (
                "a check missing",
                "replied",
                self.reply(check_results={"run_command": "x"}),
                "wrong_shape",
            ),
            ("an extra field", "replied", self.reply(extra="x"), "wrong_shape"),
            (
                "an extra check",
                "replied",
                self.reply(check_results={**dict.fromkeys(CHECKS, "x"), "more": "y"}),
                "wrong_shape",
            ),
            ("not JSON", "replied", "I am ready.", "wrong_shape"),
            ("a list", "replied", "[]", "wrong_shape"),
            (
                "a key twice",
                "replied",
                '{"restatement":"a","restatement":"b","check_results":{}}',
                "wrong_shape",
            ),
            ("no reply", "none", None, "no_answer"),
            ("a stream not read", "unreadable", None, "unreadable"),
        ]
        for label, found, text, expected in rows:
            with self.subTest(label):
                self.assertEqual(setup.reply_state(found, text, CHECKS), expected)


def command_found(state, output=None):
    return (state, output)


class EachCheckIsDecidedFromWhatShuttleObserved(unittest.TestCase):
    VALUE = "shuttle-check-a1"

    def test_the_command_check(self):
        rows = [
            (("ran", self.VALUE + "\n"), PASSED),
            (("ran", self.VALUE), PASSED),
            (("ran", "something else\n"), FAILED),
            (("ran", None), FAILED),
            (("failed", None), FAILED),
            (("not_seen", None), FAILED),
            (("unreadable", None), TELL),
            (None, TELL),
        ]
        for found, expected in rows:
            with self.subTest(found):
                self.assertEqual(setup.judge_command(found, self.VALUE)[0], expected)

    def test_the_reference_check_reads_the_one_value_whatever_else_is_wrong_with_the_shape(self):
        def reply(**fields):
            return json.dumps({"check_results": {"read_reference": self.VALUE, **fields}})

        rows = [
            ("replied", reply(), PASSED),
            ("replied", reply(read_reference=self.VALUE + "\n"), PASSED),
            ("replied", json.dumps({"check_results": {"read_reference": "other"}}), FAILED),
            ("replied", json.dumps({"check_results": {}}), FAILED),
            ("replied", json.dumps({"check_results": {"read_reference": 3}}), FAILED),
            ("replied", json.dumps({"restatement": "x"}), FAILED),
            ("replied", "not JSON", FAILED),
            ("replied", "[]", FAILED),
            ("none", None, FAILED),
            ("unreadable", None, TELL),
            (None, None, TELL),
        ]
        for found, text, expected in rows:
            with self.subTest(found=found, text=text):
                self.assertEqual(setup.judge_reference(found, text, self.VALUE)[0], expected)

    def test_a_reply_with_the_value_passes_though_it_has_no_restatement(self):
        text = json.dumps({"check_results": {"read_reference": self.VALUE}})
        self.assertEqual(setup.reply_state("replied", text, CHECKS), "wrong_shape")
        self.assertEqual(setup.judge_reference("replied", text, self.VALUE)[0], PASSED)

    def test_the_write_check(self):
        v = self.VALUE
        rows = [
            ("file with the value, removed", ("file", (v + "\n").encode()), True, PASSED),
            ("file with the value, no newline", ("file", v.encode()), True, PASSED),
            ("file with the value, not removed", ("file", v.encode()), False, FAILED),
            ("file with the value, removal not tried", ("file", v.encode()), None, FAILED),
            ("file with other text", ("file", b"other\n"), True, FAILED),
            ("an empty file", ("file", b""), True, FAILED),
            ("text that is not utf-8", ("file", b"\xff\xfe"), True, FAILED),
            ("nothing there", ("missing", None), None, FAILED),
            ("a folder", ("folder", None), False, FAILED),
            ("a link", ("link", None), False, FAILED),
            ("a pipe", ("other", None), False, FAILED),
            ("a look that could not be made", None, None, TELL),
        ]
        for label, looked, removed, expected in rows:
            with self.subTest(label):
                self.assertEqual(setup.judge_write(looked, removed, v)[0], expected)

    def test_each_failure_says_why_and_a_pass_says_nothing(self):
        self.assertEqual(
            setup.judge_write(("file", b"x"), True, "v")[1],
            "the file does not hold the text Shuttle asked for",
        )
        self.assertEqual(setup.judge_command(("ran", "v"), "v"), (PASSED, ""))
        self.assertIn(
            "not an ordinary file (link)", setup.judge_write(("link", None), False, "v")[1]
        )


class WhatTheOutcomeMeansForTheRun(unittest.TestCase):
    def facts(self, **changes):
        base = {
            "empty": True,
            "ended": "by_itself",
            "checks": CHECKS,
            "states": ALL_PASSED,
            "place": "same",
            "session": True,
        }
        return {**base, **changes}

    def test_a_good_setup_call_ends_nothing(self):
        self.assertEqual(setup.verdict(self.facts()), (None, ""))

    def test_the_first_row_that_applies_names_the_reason(self):
        failed = {**ALL_PASSED, "write_file": (FAILED, "no file was made at the name")}
        two = {**failed, "run_command": (FAILED, "the command ended with a failure")}
        rows = [
            (
                "box not seen empty beats all",
                dict(empty=False, ended="limit_passed", states=two),
                "stop_not_confirmed",
            ),
            ("a missing fact for empty is not empty", dict(empty=None), "stop_not_confirmed"),
            (
                "the limit beats the checks",
                dict(ended="limit_passed", states=two),
                "setup_limit_passed",
            ),
            (
                "the first check in the kind's order",
                dict(states=two),
                "readiness_run_command_failed",
            ),
            (
                "the command check",
                dict(states={**ALL_PASSED, "run_command": (FAILED, "x")}),
                "readiness_run_command_failed",
            ),
            (
                "the reading check",
                dict(states={**ALL_PASSED, "read_reference": (FAILED, "x")}),
                "readiness_read_reference_failed",
            ),
            ("the writing check", dict(states=failed), "readiness_write_file_failed"),
            (
                "a check that could not be looked at is not a pass",
                dict(states={**ALL_PASSED, "write_file": (TELL, "x")}),
                "readiness_write_file_failed",
            ),
            (
                "a check nothing judged is not a pass",
                dict(states={}),
                "readiness_run_command_failed",
            ),
            (
                "a check beats a changed place",
                dict(states=failed, place="changed"),
                "readiness_write_file_failed",
            ),
            ("a changed place", dict(place="changed"), "place_changed_by_setup"),
            ("a place not compared", dict(place=None), "place_not_compared_after_setup"),
            (
                "a place that could not be compared",
                dict(place=fixed.CANNOT_TELL),
                "place_not_compared_after_setup",
            ),
            (
                "a changed place beats no session",
                dict(place="changed", session=False),
                "place_changed_by_setup",
            ),
            ("no session id", dict(session=False), "no_session_id_from_setup"),
            (
                "a check beats a place not compared",
                dict(states={**ALL_PASSED, "run_command": (FAILED, "x")}, place=None),
                "readiness_run_command_failed",
            ),
            ("no session id given as None", dict(session=None), "no_session_id_from_setup"),
        ]
        for label, changes, expected in rows:
            with self.subTest(label):
                reason, line = setup.verdict(self.facts(**changes))
                self.assertEqual(reason, expected)
                self.assertTrue(line)

    def test_a_failed_check_is_named_in_the_line_that_says_why_the_run_ended(self):
        _, line = setup.verdict(
            self.facts(states={**ALL_PASSED, "read_reference": (FAILED, "no reply")})
        )
        self.assertIn("read_reference", line)
        self.assertIn("no reply", line)
        self.assertIn("the instruction was not sent", line)

    def test_the_line_for_no_session_id_is_true_of_none_and_of_several(self):
        _, line = setup.verdict(self.facts(session=False))
        for word in ("none", "several", "not shaped"):
            self.assertIn(word, line)

    def test_every_reason_it_gives_is_on_the_fixed_list(self):
        for reason in fixed.SETUP_ENDINGS:
            self.assertTrue(
                reason in fixed.REASONS_BY_ENDING["could_not_start"]
                or reason == "stop_not_confirmed",
                reason,
            )
        for check in fixed.READINESS_CHECKS:
            self.assertIn(f"readiness_{check}_failed", fixed.SETUP_ENDINGS)

    def test_the_states_for_the_receipt(self):
        self.assertEqual(
            setup.check_states(CHECKS, {"run_command": (PASSED, ""), "write_file": (FAILED, "x")}),
            {"run_command": PASSED, "read_reference": setup.NOT_RUN, "write_file": FAILED},
        )


class TheEndingsOfTheSetupCall(unittest.TestCase):
    def test_each_reason_is_could_not_start_naming_the_setup_call_step(self):
        for reason in fixed.SETUP_ENDINGS:
            if reason == "stop_not_confirmed":
                continue
            with self.subTest(reason):
                got = decisions.decide_ending({"id_claim": "ok", "setup_call": reason})
                self.assertEqual(
                    got,
                    {"ending": "could_not_start", "reason": reason, "failed_step": "setup_call"},
                )
                self.assertEqual(decisions.check_decision(got), [])

    def test_a_box_not_seen_empty_after_the_setup_call_is_the_ending_of_that_name(self):
        got = decisions.decide_ending({"id_claim": "ok", "setup_call": "stop_not_confirmed"})
        self.assertEqual(
            got,
            {
                "ending": "execution_failed",
                "reason": "stop_not_confirmed",
                "failed_step": "stop_not_confirmed",
            },
        )

    def test_a_value_that_is_not_a_reason_is_execution_error_in_that_step(self):
        for odd in ("failed", "mystery", 3, ["x"]):
            with self.subTest(odd):
                got = decisions.decide_ending({"id_claim": "ok", "setup_call": odd})
                self.assertEqual(
                    got,
                    {
                        "ending": "could_not_start",
                        "reason": "execution_error",
                        "failed_step": "setup_call",
                    },
                )

    def test_a_good_setup_call_changes_no_ending(self):
        ready = {
            "id_claim": "ok",
            "launch": "ok",
            "wait": "exited",
            "stop": "confirmed",
            "closing_freeze": "ok",
            "delivery": "ok",
        }
        for value in (None, "ok"):
            self.assertEqual(
                decisions.decide_ending({**ready, "setup_call": value}),
                {"ending": "ended_by_itself", "reason": "none", "failed_step": "none"},
            )

    def test_the_steps_that_run_after_a_setup_call_that_ended_the_run(self):
        ended = {
            "header_source": {"request_id": "r"},
            "setup": "ok",
            "setup_call": "setup_limit_passed",
            "setup_call_made": True,
        }
        ran = [name for name in steps.names() if decisions.step_runs(name, ended)]
        # the instruction is never sent; the call's files are kept; the area is removed; the record
        self.assertEqual(
            ran,
            [
                "sweep_records",
                "claim_request_id",
                "move_kept_files",
                "tear_down",
                "write_outcome_record",
            ],
        )
        not_made = {**ended, "setup_call_made": False}
        self.assertNotIn(
            "move_kept_files", [n for n in steps.names() if decisions.step_runs(n, not_made)]
        )

    def test_the_new_reasons_each_sit_beside_the_one_step(self):
        for reason in fixed.SETUP_ENDINGS:
            if reason == "program_not_confirmed":  # also the instruction call's: step `launch`
                self.assertEqual(fixed.STEPS_FOR_REASON[reason], ("setup_call", "launch"))
            elif reason == "execution_error":  # any step may give it
                self.assertIn("setup_call", fixed.STEPS_FOR_REASON[reason])
            elif reason != "stop_not_confirmed":
                self.assertEqual(fixed.STEPS_FOR_REASON[reason], ("setup_call",))
        self.assertIn("setup_call", fixed.STEPS_BY_ENDING["could_not_start"])


class TheSessionIdsOfTheTwoStreams(unittest.TestCase):
    def facts(self, named=1, differ=False, unshaped=False):
        return {"named": named, "differ": differ, "unshaped": unshaped}

    def test_the_lines_are_summed_and_either_streams_oddity_counts(self):
        rows = [
            (
                self.facts(),
                self.facts(),
                "a",
                "a",
                {"named": 2, "differ": False, "unshaped": False},
            ),
            (
                self.facts(),
                self.facts(),
                "a",
                None,
                {"named": 2, "differ": False, "unshaped": False},
            ),
            (self.facts(), self.facts(), "a", "b", {"named": 2, "differ": True, "unshaped": False}),
            (
                self.facts(differ=True, named=2),
                self.facts(),
                "a",
                "a",
                {"named": 3, "differ": True, "unshaped": False},
            ),
            (
                self.facts(),
                self.facts(unshaped=True),
                "a",
                "a",
                {"named": 2, "differ": False, "unshaped": True},
            ),
        ]
        for setup_facts, instruction, setup_id, instruction_id, expected in rows:
            with self.subTest(instruction_id=instruction_id):
                self.assertEqual(
                    parts.merged_session_ids(setup_facts, instruction, setup_id, instruction_id),
                    expected,
                )


class TheCodexDriverForTheSetupCall(unittest.TestCase):
    CONTEXT = {
        "program": "codex",
        "place": "/place",
        "run_area": "/area",
        "network": False,
        "changes_allowed": True,
        "strict_box": False,
    }

    def lines(self, *events):
        return [(json.dumps(e).encode(), False) for e in events]

    def item(self, command_text, output, code):
        return {
            "type": "item.completed",
            "item": {
                "type": "command_execution",
                "command": command_text,
                "aggregated_output": output,
                "exit_code": code,
            },
        }

    def test_the_setup_launch_is_the_first_call_without_a_file_for_its_reply(self):
        argv = codex.setup_launch({"model": "m"}, self.CONTEXT)["argv"]
        self.assertEqual(argv[:2], ["codex", "exec"])
        self.assertEqual(argv[-2:], ["--json", "-"])
        self.assertNotIn("-o", argv)
        self.assertNotIn("resume", argv)
        self.assertEqual(argv[argv.index("-s") + 1], "workspace-write")
        read_only = codex.setup_launch({"model": "m"}, {**self.CONTEXT, "changes_allowed": False})
        self.assertEqual(read_only["argv"][read_only["argv"].index("-s") + 1], "read-only")

    def test_the_tools_own_shape_enforcement_is_never_asked_for(self):
        for argv in (
            codex.setup_launch({"model": "m"}, self.CONTEXT)["argv"],
            codex.resume_launch(
                {"model": "m"}, self.CONTEXT, "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"
            )["argv"],
        ):
            self.assertFalse([a for a in argv if "schema" in a])

    def test_a_command_the_stream_shows_ended_well_is_ran_with_its_output(self):
        said = "echo shuttle-check-a1"
        rows = [
            (
                "through a shell",
                [self.item(f"/bin/bash -lc '{said}'", "shuttle-check-a1\n", 0)],
                ("ran", "shuttle-check-a1\n"),
            ),
            ("alone", [self.item(said, "v", 0)], ("ran", "v")),
            ("failed", [self.item(said, "", 2)], ("failed", None)),
            ("another command", [self.item("ls", "x", 0)], ("not_seen", None)),
            ("none at all", [], ("not_seen", None)),
            ("failed then ran", [self.item(said, "", 1), self.item(said, "v", 0)], ("ran", "v")),
            ("ran then failed", [self.item(said, "v", 0), self.item(said, "", 1)], ("ran", "v")),
            (
                "started only",
                [{"type": "item.started", "item": {"type": "command_execution", "command": said}}],
                ("not_seen", None),
            ),
            (
                "no exit code",
                [
                    {
                        "type": "item.completed",
                        "item": {
                            "type": "command_execution",
                            "command": said,
                            "aggregated_output": "v",
                        },
                    }
                ],
                ("failed", None),
            ),
        ]
        for label, events, expected in rows:
            with self.subTest(label):
                self.assertEqual(codex.ran_command(self.lines(*events), said), expected)

    def test_a_line_that_cannot_be_read_means_nothing_is_taken(self):
        said = "echo v"
        good = self.lines(self.item(said, "v", 0))
        for bad in ([(b"not json", False)], [(b'{"type":"item.comp', True)]):
            with self.subTest(bad):
                self.assertEqual(codex.ran_command([*good, *bad], said), ("unreadable", None))
        self.assertEqual(codex.ran_command(None, said), ("unreadable", None))
        self.assertEqual(codex.ran_command([(b"", False)], said), ("not_seen", None))

    def test_the_reply_of_any_call_is_read_as_the_closing_reply_is(self):
        events = self.lines(
            {"type": "item.completed", "item": {"type": "agent_message", "text": "hello"}},
            {"type": "turn.completed", "usage": {}},
        )
        self.assertEqual(codex.call_reply(events), ("replied", "hello"))
        self.assertEqual(codex.call_reply(None), ("unreadable", None))

    def test_a_driver_that_cannot_resume_makes_none_of_these(self):
        for call in (
            lambda: command.setup_launch({}, self.CONTEXT),
            lambda: command.call_reply([]),
            lambda: command.ran_command([], "x"),
        ):
            with self.assertRaises(RuntimeError):
                call()


class ARunOfThreeCalls(unittest.TestCase):
    def run_it(self, world):
        scenes.run_in(world)
        return flat(scenes.outcome(world)["receipt"])

    def test_each_call_is_started_by_the_path_the_program_was_found_at(self):
        world = closing.asked_thrice()
        got = self.run_it(world)
        calls = [argv for argv, _ in world.started if "bwrap" in argv]
        first = [argv[argv.index("--", argv.index("bwrap") + 1) + 1] for argv in calls]
        self.assertEqual(first, ["/usr/bin/codex"] * 3)
        self.assertEqual(got["execution"].get("program_found_at"), "/usr/bin/codex")

    def test_a_run_ended_by_a_place_the_setup_call_changed_names_the_closing_reference(self):
        got = self.run_it(closing.asked_thrice(setup={"change_place": True}))
        self.assertEqual(got["ending"]["reason"], "place_changed_by_setup")
        self.assertEqual(
            got["execution"].get("closing_reference"), f"refs/shuttle/freeze/{scenes.REQUEST_ID}"
        )


if __name__ == "__main__":
    unittest.main()
