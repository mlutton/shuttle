"""A run of three calls through the real command in the real boundary, with a stand-in tool that
keeps a session and can be resumed (tests/rehearsal/session_tool.py): the setup call, the readiness
checks Shuttle decides itself, and each way the setup call ends the run before the instruction. The
test asserts what a caller can see: the records, the kept files, the receipt and the place.

The setup call cannot be told anything by the caller's instruction, so what the stand-in does in it
is set by the variable `STAND_IN_SETUP`. Which cases the tables decide is in
tests/by_value/test_setup.py, and each on the simulated world in tests/by_value/test_closing_call.py.
"""

import glob
import hashlib
import importlib
import json
import os
import signal
import sys

from shuttle.core import exit_codes, fixed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
pipe_wait = importlib.import_module("rehearsal.pipe_wait")
real_run = importlib.import_module("rehearsal.real_run")
session_tool = importlib.import_module("rehearsal.session_tool")
flat = importlib.import_module("rehearsal.receipts").flat
real_place = importlib.import_module("rehearsal.real_place")

INSTRUCTION = "Do the task.\n  Keep every byte of this: é \t tab, and no end of line"


class TheSetupCallIsTheFirstCallOfTheSession(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.root, "home")
        self.driver = real_run.TOOL_DRIVER
        self.make_the_callers_tool_home(self.driver, self.home)

    def run_it(
        self, setup=None, instruction=INSTRUCTION, kind="statement_in_closing_call", **extra
    ):
        doc = self.document_for_a_tool(kind, instruction, **extra)
        variables = {"HOME": self.home}
        if setup is not None:
            doc["environment"] = ["STAND_IN_SETUP"]
            variables["STAND_IN_SETUP"] = setup
        code, lines, err = self.run_a_stand_in_tool(doc, session_tool.SCRIPT, variables)
        self.assertEqual((code, err), (exit_codes.of_receipt(self.outcome()["receipt"]), ""))
        return doc, lines[-1], self.outcome()["receipt"]

    def kept(self, name):
        with open(os.path.join(self.records, f"r-1.{name}.kept"), "rb") as f:
            return f.read()

    def prompts(self):
        with open(os.path.join(self.records, "r-1.session-file.kept")) as f:
            record = [json.loads(line) for line in f]
        return [r["payload"]["text"] for r in record if r["type"] == "user_message"]

    def strays(self):
        """What is in the place besides the checkout's own file and the tool's own work."""
        return sorted(
            n
            for n in os.listdir(self.place)
            if n.startswith("shuttle-") or n == "setup-leftover.txt"
        )

    def ended_before_the_instruction(self, ending, receipt, reason):
        self.assertEqual(ending, "could_not_start")
        got = flat(receipt)
        self.assertEqual(
            (got["ending"]["reason"], got["ending"]["failed_step"]), (reason, "setup_call")
        )
        self.assertEqual(len(self.prompts()), 1)  # only the setup text was ever sent
        self.assertFalse(os.path.exists(os.path.join(self.records, "r-1.instruction-sent.kept")))
        self.assertFalse(os.path.exists(os.path.join(self.records, "r-1.statement.kept")))
        for part in ("instruction_part", "closing_part"):
            self.assertEqual(receipt["execution"][part]["state"], "none")
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "none")
        self.assertEqual(self.units_left(), [])  # nothing is left running
        return got

    # --------------------------------------------------------------- an ordinary run

    def test_an_ordinary_run_sends_the_instruction_as_the_callers_bytes_and_nothing_else(self):
        doc, ending, receipt = self.run_it()
        self.assertEqual(ending, "ended_by_itself")
        prompts = self.prompts()
        self.assertEqual(len(prompts), 3)  # setup, instruction, closing
        self.assertTrue(prompts[0].startswith("Shuttle setup, version 1\n"))
        self.assertEqual(prompts[1], INSTRUCTION)
        self.assertEqual(prompts[1].encode(), doc["instruction"].encode())
        self.assertTrue(prompts[2].startswith("Shuttle closing call."))
        self.assertEqual(self.kept("instruction-sent"), INSTRUCTION.encode())
        execution = receipt["execution"]
        self.assertEqual(
            execution["instruction_sent_kept"]["value"]["hash"],
            hashlib.sha256(INSTRUCTION.encode()).hexdigest(),
        )
        part = execution["setup_part"]["value"]
        self.assertEqual(
            {k: part[k] for k in ("asked", "reason", "ended", "answer")},
            {"asked": True, "reason": None, "ended": "by_itself", "answer": "right_shape"},
        )
        self.assertEqual(
            part["checks"],
            {"run_command": "passed", "read_reference": "passed", "write_file": "passed"},
        )
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "right_shape")

    def test_the_place_is_as_it_was_but_for_the_work_after_the_checks_file_is_removed(self):
        _, _, receipt = self.run_it()
        self.assertEqual(self.strays(), [])
        execution = flat(receipt)["execution"]
        self.assertEqual(execution["files_added"], 1)  # the instruction's own file, no other
        with open(os.path.join(self.place, "made.txt")) as f:
            self.assertEqual(f.read(), "made by the tool\n")

    def test_the_setup_reply_and_its_restatement_are_kept_and_never_judged(self):
        _, _, receipt = self.run_it()
        reply = json.loads(self.kept("setup-final-message"))
        self.assertEqual(set(reply), {"restatement", "check_results"})
        self.assertIn("restates the rules", reply["restatement"])
        held = receipt["execution"]["setup_final_message_kept"]["value"]
        self.assertEqual(held["hash"], hashlib.sha256(self.kept("setup-final-message")).hexdigest())
        for name in ("setup-sent", "setup-standard-output", "setup-standard-error"):
            self.assertTrue(os.path.exists(os.path.join(self.records, f"r-1.{name}.kept")), name)

    def test_the_setup_text_says_nothing_about_the_closing_questions(self):
        self.run_it()
        text = self.prompts()[0].lower()
        for word in ("closing", "statement", "evidence", "feedback", "not_tested"):
            self.assertNotRegex(text, rf"\b{word}\b")
        self.assertNotIn(INSTRUCTION, self.prompts()[0])

    def test_the_rules_of_the_run_are_in_the_setup_text_and_not_in_the_instruction(self):
        ref = os.path.join(self.root, "spec.md")
        with open(ref, "w") as f:
            f.write("a reference\n")
        digest = hashlib.sha256(b"a reference\n").hexdigest()
        reference = {
            "name": "spec",
            "path": ref,
            "hash": digest,
            "size": 12,
            "hash_source": "caller",
        }
        _, ending, _ = self.run_it(references=[reference])
        self.assertEqual(ending, "ended_by_itself")
        prompts = self.prompts()
        self.assertIn(f"- spec: {ref}", prompts[0])
        self.assertIn("A reference wins over a file of the same name in the place.", prompts[0])
        self.assertIn("You cannot commit in the place", prompts[0])
        self.assertEqual(prompts[1], INSTRUCTION)

    # --------------------------------------------------------------- a check that fails

    def test_each_check_that_fails_ends_the_run_before_the_instruction_naming_the_check(self):
        rows = [
            ("run_command", "skip-command"),
            ("read_reference", "bad-reference"),
            ("read_reference", "not-json"),
            ("write_file", "skip-write"),
            ("write_file", "write-wrong"),
        ]
        for check, word in rows:
            with self.subTest(word):
                self.tearDown_records()
                _, ending, receipt = self.run_it(word)
                got = self.ended_before_the_instruction(
                    ending, receipt, f"readiness_{check}_failed"
                )
                self.assertIn(check, got["ending"]["reason_text"])
                self.assertEqual(
                    receipt["execution"]["setup_part"]["value"]["checks"][check], "failed"
                )
                self.assertEqual(self.strays(), [])  # a file the call made is removed

    def tearDown_records(self):
        """A fresh request id's worth of records for the next row of a table: this test's
        records folder is reused, so the earlier run's files are put away."""
        for name in glob.glob(os.path.join(self.records, "r-1.*")):
            os.remove(name)

    def test_a_statement_the_setup_call_leaves_is_no_statement_when_the_run_ends_there(self):
        _, ending, receipt = self.run_it("skip-command;setup-statement right;setup-plant link")
        self.ended_before_the_instruction(ending, receipt, "readiness_run_command_failed")
        execution = receipt["execution"]
        for field in (
            "standard_output_kept",
            "standard_error_kept",
            "final_message_kept",
            "instruction_sent_kept",
            "instruction_statement_file_kept",
        ):
            self.assertEqual(execution[field]["state"], "none", field)  # never sent
        self.assertEqual(execution["anomalies"]["state"], "none")

    def test_a_stop_from_outside_during_the_setup_call_keeps_nothing_the_call_left_as_the_statement(
        self,
    ):
        up = self.pipe("up")
        doc = self.document_for_a_tool("statement_in_closing_call", INSTRUCTION)
        doc["environment"] = ["STAND_IN_SETUP"]
        words = f"setup-statement right;setup-plant file;setup-late-up {up};setup-late-sleep 600"
        proc = self.start_a_stand_in_tool(
            doc, session_tool.SCRIPT, {"HOME": self.home, "STAND_IN_SETUP": words}
        )
        pipe_wait.read_until_closed(
            up
        )  # blocks until the setup call has left its files and is waiting
        proc.send_signal(signal.SIGTERM)
        stdout, stderr = proc.communicate(timeout=60)
        self.assertEqual((proc.returncode, stderr), (2, ""))
        self.assertEqual(stdout.splitlines()[-1], "could_not_start")
        receipt = self.outcome()["receipt"]
        self.assertEqual(flat(receipt)["ending"]["reason"], "stopped")
        self.assertEqual(receipt["execution"]["setup_part"]["value"]["ended"], "stopped")
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "none")
        self.assertFalse(os.path.exists(os.path.join(self.records, "r-1.statement.kept")))
        for field in (
            "standard_output_kept",
            "standard_error_kept",
            "final_message_kept",
            "instruction_sent_kept",
            "instruction_statement_file_kept",
        ):
            self.assertEqual(receipt["execution"][field]["state"], "none", field)
        self.assertEqual(receipt["execution"]["anomalies"]["state"], "none")
        self.assertEqual(self.units_left(), [])

    def test_a_run_that_ended_at_the_setup_call_lists_no_link_on_a_path_it_never_reads(self):
        _, ending, receipt = self.run_it("skip-command;setup-plant link;link-out inside")
        self.ended_before_the_instruction(ending, receipt, "readiness_run_command_failed")
        self.assertEqual(receipt["execution"]["anomalies"], {"state": "none", "value": None})

    def test_a_file_the_setup_call_leaves_at_the_statement_path_is_kept_as_left_by_a_call_before_the_closing_call(
        self,
    ):
        _, ending, receipt = self.run_it("setup-statement right")
        self.assertEqual(ending, "ended_by_itself")
        self.assertEqual(receipt["execution"]["instruction_statement_file_kept"]["state"], "value")
        self.assertIn(b"PLANTED", self.kept("instruction-statement-file"))
        self.assertNotIn(b"PLANTED", self.kept("statement"))  # never the statement
        self.assertEqual(self.kept("statement"), self.kept("closing-final-message"))

    def test_a_run_that_ended_at_the_setup_call_does_not_report_a_closing_freeze_duration(self):
        _, ending, receipt = self.run_it("skip-command;change-place")
        got = self.ended_before_the_instruction(ending, receipt, "readiness_run_command_failed")
        self.assertEqual(receipt["execution"]["duration_closing_freeze_seconds"]["state"], "none")
        self.assertEqual(got["execution"]["files_added"], 1)  # the comparison's result stays

    def test_a_stop_between_the_setup_call_and_the_instruction_carries_the_comparison(self):
        up = self.pipe("up")
        doc = self.document_for_a_tool("statement_in_closing_call", INSTRUCTION)
        doc["environment"] = ["STAND_IN_SETUP"]
        words = f"change-place;setup-late-up {up};setup-late-sleep 0"
        proc = self.start_a_stand_in_tool(
            doc, session_tool.SCRIPT, {"HOME": self.home, "STAND_IN_SETUP": words}
        )
        pipe_wait.read_until_closed(up)
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=60)
        receipt = self.outcome()["receipt"]
        got = flat(receipt)
        # whichever side of the setup call's end the signal fell, the run ended before the
        # instruction and its place fields say what the comparison found
        self.assertEqual(got["ending"]["ending"], "could_not_start")
        self.assertEqual(len(self.prompts()), 1)
        self.assertIn(got["execution"]["files_added"], (1, "cannot tell"))
        self.assertNotEqual(receipt["execution"]["files_added"]["state"], "none")
        self.assertEqual(receipt["execution"]["duration_closing_freeze_seconds"]["state"], "none")

    # --------------------------------------------------------------- the place, and what is asked

    def test_a_failed_check_does_not_hide_a_change_the_setup_call_made_in_the_place(self):
        _, ending, receipt = self.run_it("skip-command;change-place")
        got = self.ended_before_the_instruction(ending, receipt, "readiness_run_command_failed")
        execution = got["execution"]
        self.assertIs(execution["changed_nothing"], False)
        self.assertEqual(execution["files_added"], 1)
        self.assertNotEqual(execution["fingerprint_before"], execution["fingerprint_after"])
        self.assertEqual(self.strays(), ["setup-leftover.txt"])

    def test_a_run_whose_place_is_not_to_be_changed_is_not_asked_to_write_and_reaches_the_instruction(
        self,
    ):
        _, ending, receipt = self.run_it(changes_to_place="not")
        self.assertEqual(ending, "ended_by_itself")
        prompts = self.prompts()
        self.assertEqual(len(prompts), 3)
        self.assertNotIn("Create a file", prompts[0])
        self.assertNotIn("write_file", prompts[0])
        self.assertIn("run_command, read_reference.", prompts[0])
        part = receipt["execution"]["setup_part"]["value"]
        self.assertEqual(
            part["checks"],
            {"run_command": "passed", "read_reference": "passed", "write_file": "not_asked"},
        )
        self.assertEqual(part["not_asked"], {"write_file": "changes_to_place_not_allowed"})
        self.assertEqual(part["answer"], "right_shape")
        self.assertEqual(self.strays(), [])

    # --------------------------------------------------------------- the reply's shape

    def test_a_wrong_shaped_setup_reply_is_recorded_and_the_run_goes_on(self):
        _, ending, receipt = self.run_it("wrong-shape")
        self.assertEqual(ending, "ended_by_itself")
        self.assertEqual(receipt["execution"]["setup_part"]["value"]["answer"], "wrong_shape")
        self.assertEqual(len(self.prompts()), 3)
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "right_shape")
        self.assertNotIn(b"restatement", self.kept("setup-final-message"))  # kept as it came

    def test_no_output_schema_is_given_to_the_tool_for_any_call(self):
        self.run_it()
        with open(os.path.join(self.records, "r-1.session-file.kept")) as f:
            record = [json.loads(line) for line in f]
        flags = [r["payload"]["last_message"] for r in record if r["type"] == "turn_context"]
        self.assertEqual(flags, [None, None, None])  # no `-o` file for any call

    # --------------------------------------------------------------- no session id, the limit

    def test_no_session_id_from_the_setup_call_ends_the_run_before_the_instruction(self):
        _, ending, receipt = self.run_it("no-session-id")
        self.ended_before_the_instruction(ending, receipt, "no_session_id_from_setup")

    def test_the_run_limit_passing_during_the_setup_call_ends_the_run_before_the_instruction(self):
        doc = self.document_for_a_tool("statement_in_closing_call", INSTRUCTION)
        doc["time_limit_seconds"] = 2
        doc["environment"] = ["STAND_IN_SETUP"]
        code, lines, err = self.run_a_stand_in_tool(
            doc, session_tool.SCRIPT, {"HOME": self.home, "STAND_IN_SETUP": "setup-sleep 600"}
        )
        self.assertEqual((code, err), (2, ""))  # the ending is could_not_start
        receipt = self.outcome()["receipt"]
        got = self.ended_before_the_instruction(lines[-1], receipt, "setup_limit_passed")
        self.assertEqual(receipt["execution"]["setup_part"]["value"]["ended"], "limit_passed")
        self.assertIn("limit", got["ending"]["reason_text"])
        self.assertEqual(self.strays(), [])

    # --------------------------------------------------------------- the place

    def test_a_place_the_setup_call_changed_ends_the_run_and_only_the_one_name_was_removed(self):
        _, ending, receipt = self.run_it("change-place")
        self.ended_before_the_instruction(ending, receipt, "place_changed_by_setup")
        self.assertEqual(self.strays(), ["setup-leftover.txt"])  # the call's own file stays
        self.assertEqual(
            receipt["execution"]["setup_part"]["value"]["checks"]["write_file"], "passed"
        )

    def test_a_link_planted_at_the_write_checks_name_is_not_followed_and_not_removed(self):
        outside = os.path.join(self.root, "outside", "keep.txt")
        os.makedirs(os.path.dirname(outside))
        with open(outside, "w") as f:
            f.write("keep me\n")
        before = os.stat(outside)
        _, ending, receipt = self.run_it(f"write-link {outside}")
        got = self.ended_before_the_instruction(ending, receipt, "readiness_write_file_failed")
        self.assertIn("link", got["ending"]["reason_text"])
        links = [n for n in os.listdir(self.place) if os.path.islink(os.path.join(self.place, n))]
        self.assertEqual(len(links), 1)  # the link itself is still there
        self.assertEqual(os.readlink(os.path.join(self.place, links[0])), outside)
        with open(outside) as f:
            self.assertEqual(f.read(), "keep me\n")  # nothing outside the place was touched
        self.assertEqual(os.stat(outside).st_mtime_ns, before.st_mtime_ns)

    def test_a_folder_planted_at_the_write_checks_name_is_not_removed(self):
        _, ending, receipt = self.run_it("write-folder")
        got = self.ended_before_the_instruction(ending, receipt, "readiness_write_file_failed")
        self.assertIn("folder", got["ending"]["reason_text"])
        folders = [n for n in os.listdir(self.place) if n.startswith("shuttle-write-check-")]
        self.assertEqual(len(folders), 1)
        self.assertTrue(os.path.isdir(os.path.join(self.place, folders[0])))

    def test_a_link_to_a_folder_with_the_checks_file_in_it_leaves_that_file_alone(self):
        elsewhere = os.path.join(self.root, "elsewhere")
        os.makedirs(elsewhere)
        _, ending, receipt = self.run_it(f"write-link {elsewhere}")
        self.ended_before_the_instruction(ending, receipt, "readiness_write_file_failed")
        self.assertEqual(os.listdir(elsewhere), [])
        self.assertTrue(os.path.isdir(elsewhere))

    # --------------------------------------------------------------- runs that have no setup call

    def test_a_plain_run_is_sent_what_it_always_was_and_has_no_setup_call(self):
        _, ending, receipt = self.run_it(kind="plain")
        self.assertEqual(ending, "ended_by_itself")
        prompts = self.prompts()
        self.assertEqual(len(prompts), 1)
        self.assertTrue(
            prompts[0].startswith(
                INSTRUCTION + f"\n\nShuttle notice, version {fixed.NOTICE_VERSION}\n"
            )
        )
        part = receipt["execution"]["setup_part"]["value"]
        self.assertEqual((part["asked"], part["reason"]), (False, "kind_without_setup_call"))
        self.assertEqual(receipt["execution"]["setup_sent_kept"]["state"], "none")

    def test_a_statement_in_notice_run_is_sent_the_instruction_with_the_notice_and_has_no_setup_call(
        self,
    ):
        _, ending, receipt = self.run_it(kind="statement_in_notice")
        self.assertEqual(ending, "ended_by_itself")
        prompts = self.prompts()
        self.assertEqual(len(prompts), 1)
        self.assertTrue(
            prompts[0].startswith(
                INSTRUCTION + f"\n\nShuttle notice, version {fixed.NOTICE_VERSION}\n"
            )
        )
        self.assertIn("Give your statement as your final message", prompts[0])
        part = receipt["execution"]["setup_part"]["value"]
        self.assertEqual((part["asked"], part["reason"]), (False, "kind_without_setup_call"))
        self.assertEqual(receipt["execution"]["statement_asked_by"]["value"], "single_call")

    def test_a_run_on_the_command_driver_is_one_call_with_the_notice_whatever_its_kind(self):
        script = self.script(
            "echo.py", "import sys\nopen('got.txt', 'w').write(sys.stdin.read())\n"
        )
        doc = self.document(script)
        self.expecting_a_statement(doc, os.path.join(self.root, "statement.json"), INSTRUCTION)
        doc["kind"], doc["changes_to_place"] = "statement_in_closing_call", "allowed"
        code, lines, err = self.run_to_the_end(doc)
        self.assertEqual((code, err), (0, ""))
        receipt = self.outcome()["receipt"]
        part = receipt["execution"]["setup_part"]["value"]
        self.assertEqual((part["asked"], part["reason"]), (False, "driver_cannot_resume"))
        with open(os.path.join(self.place, "got.txt")) as f:
            sent = f.read()
        self.assertTrue(
            sent.startswith(INSTRUCTION + f"\n\nShuttle notice, version {fixed.NOTICE_VERSION}\n")
        )
        self.assertEqual(receipt["execution"]["statement_asked_by"]["value"], "single_call")
