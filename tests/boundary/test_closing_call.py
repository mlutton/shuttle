"""A run of three calls through the real command in the real boundary, with a stand-in tool that
keeps a session and can be resumed (tests/rehearsal/session_tool.py). The test asserts what a caller
can see: the records, the kept files, the receipt, the place. Which cases the tables decide is in
tests/by_value/test_parts.py, and each ending on the simulated world in
tests/by_value/test_closing_call.py.
"""

import glob
import hashlib
import importlib
import json
import os
import signal
import sys

from shuttle.core import exit_codes

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
pipe_wait = importlib.import_module("rehearsal.pipe_wait")
real_run = importlib.import_module("rehearsal.real_run")
session_tool = importlib.import_module("rehearsal.session_tool")
flat = importlib.import_module("rehearsal.receipts").flat
real_place = importlib.import_module("rehearsal.real_place")


class TheStatementIsAskedByAClosingCall(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.root, "home")
        self.driver = real_run.TOOL_DRIVER
        self.make_the_callers_tool_home(self.driver, self.home)

    def the_document(self, *told):
        text = "Do the task.\n" + "".join(f"stand-in: {line}\n" for line in told)
        return self.document_for_a_tool("statement_in_closing_call", text)

    def run_it(self, doc, setup=None):
        """Run the document; `setup` steers the setup call (`STAND_IN_SETUP`: words separated by
        semicolons), which cannot be told anything by the caller's instruction."""
        variables = {"HOME": self.home}
        if setup is not None:
            doc["environment"] = ["STAND_IN_SETUP"]
            variables["STAND_IN_SETUP"] = setup
        code, lines, err = self.run_a_stand_in_tool(doc, session_tool.SCRIPT, variables)
        self.assertEqual((code, err), (exit_codes.of_receipt(self.outcome()["receipt"]), ""))
        return lines[-1], self.outcome()["receipt"]

    def session_record(self):
        found = glob.glob(os.path.join(self.records, "r-1.session-file.kept"))
        self.assertEqual(len(found), 1)
        with open(found[0]) as f:
            return [json.loads(line) for line in f]

    def kept(self, name):
        with open(os.path.join(self.records, f"r-1.{name}.kept"), "rb") as f:
            return f.read()

    def test_the_second_call_resumes_the_first_calls_session_with_the_place_read_only(self):
        doc = self.the_document("closing-write")
        ending, receipt = self.run_it(doc)
        self.assertEqual(ending, "ended_by_itself")
        got = flat(receipt)
        self.assertEqual(got["execution"]["statement_asked_by"], "closing_call")
        self.assertEqual(got["executor"]["statement_state"], "right_shape")
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["answer"], "right_shape")
        record = self.session_record()
        # one session record that grew: the same id, two prompts, the second call's sandbox
        starts = [r for r in record if r["type"] == "session_meta"]
        prompts = [r["payload"]["text"] for r in record if r["type"] == "user_message"]
        sandboxes = [r["payload"]["sandbox_flag"] for r in record if r["type"] == "turn_context"]
        self.assertEqual((len(starts), len(prompts)), (1, 3))
        self.assertEqual(sandboxes, ["workspace-write", "workspace-write", "read-only"])
        self.assertEqual(got["executor_driver"]["session_id"], starts[0]["payload"]["id"])
        # the setup call opens the session and the instruction is the caller's bytes and nothing
        # else
        self.assertTrue(prompts[0].startswith("Shuttle setup"))
        self.assertEqual(prompts[1], doc["instruction"])
        self.assertIn("No more work is wanted", prompts[2])
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")

    def test_a_statement_with_the_three_newer_fields_is_right_shaped_and_kept_with_them(self):
        _, receipt = self.run_it(self.the_document())
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "right_shape")
        kept = json.loads(self.kept("statement"))
        self.assertEqual(kept["failures"], [])
        self.assertEqual(kept["not_done_as_asked"], [])
        self.assertTrue(kept["asked_for"])
        sent = self.kept("closing-sent").decode()
        for name in ("asked_for", "failures", "not_done_as_asked", "command", "what_happened"):
            self.assertIn(f"- {name}: ", sent)
        self.assertIn("saw succeed", sent)
        self.assertIn("nothing beyond what a question here asks", sent)

    def test_a_single_call_run_on_the_tool_is_asked_for_the_same_fields(self):
        doc = self.document_for_a_tool("statement_in_notice", "Do the task.")
        ending, receipt = self.run_it(doc)
        self.assertEqual(ending, "ended_by_itself")
        self.assertEqual(receipt["execution"]["statement_asked_by"]["value"], "single_call")
        prompts = [
            r["payload"]["text"] for r in self.session_record() if r["type"] == "user_message"
        ]
        self.assertEqual(len(prompts), 1)
        for name in ("asked_for", "failures", "not_done_as_asked", "command", "what_happened"):
            self.assertIn(f"- {name}: ", prompts[0])
        self.assertIn("must be one you ran while doing this work and saw succeed", prompts[0])

    def a_statement_missing(self, field):
        ending, receipt = self.run_it(self.the_document(f"closing-drop {field}"))
        self.assertEqual(ending, "ended_by_itself")
        self.the_statement_is_the_closing_calls_reply(receipt, "wrong_shape")
        self.assertNotIn(field, json.loads(self.kept("statement")))
        self.assertTrue(os.path.exists(os.path.join(self.place, "made.txt")))  # the work stands
        self.assertEqual(flat(receipt)["ending"]["ending"], "ended_by_itself")

    def test_a_statement_without_failures_is_wrong_shape_and_the_work_stands(self):
        self.a_statement_missing("failures")

    def test_a_statement_without_asked_for_is_wrong_shape_and_the_work_stands(self):
        self.a_statement_missing("asked_for")

    def test_a_statement_without_not_done_as_asked_is_wrong_shape_and_the_work_stands(self):
        self.a_statement_missing("not_done_as_asked")

    def test_a_write_in_the_closing_call_changes_neither_the_place_nor_its_fingerprints(self):
        doc = self.the_document("closing-write")
        _, receipt = self.run_it(doc)
        self.assertFalse(os.path.exists(os.path.join(self.place, "closing-check.txt")))
        with open(os.path.join(self.place, "made.txt")) as f:  # the first call's own work stands
            self.assertEqual(f.read(), "made by the tool\n")
        execution = flat(receipt)["execution"]
        self.assertIs(execution["changed_nothing"], False)  # the first call made a file
        self.assertEqual(execution["files_added"], 1)  # and the closing call added no other
        statement = json.loads(self.kept("statement"))
        self.assertTrue(statement["feedback"].startswith("append refused"), statement["feedback"])

    def test_each_calls_files_are_kept_separately_and_the_receipt_has_their_hashes(self):
        doc = self.the_document()
        _, receipt = self.run_it(doc)
        execution = receipt["execution"]
        names = {
            "instruction_sent_kept": "instruction-sent",
            "standard_output_kept": "standard-output",
            "standard_error_kept": "standard-error",
            "final_message_kept": "final-message",
            "setup_sent_kept": "setup-sent",
            "setup_standard_output_kept": "setup-standard-output",
            "setup_standard_error_kept": "setup-standard-error",
            "setup_final_message_kept": "setup-final-message",
            "closing_sent_kept": "closing-sent",
            "closing_standard_output_kept": "closing-standard-output",
            "closing_standard_error_kept": "closing-standard-error",
            "closing_final_message_kept": "closing-final-message",
        }
        for field, name in names.items():
            with self.subTest(field):
                held = execution[field]
                self.assertEqual(held["state"], "value")
                self.assertEqual(held["value"]["hash"], hashlib.sha256(self.kept(name)).hexdigest())
        # the caller's answer is the first call's reply; the statement is the second call's
        self.assertTrue(self.kept("final-message").startswith(b"Stand-in done."))
        self.assertEqual(self.kept("instruction-sent"), doc["instruction"].encode())
        # the setup reply is kept, and so is the restatement in it, which nothing judges
        self.assertIn(b"Stand-in restates", self.kept("setup-final-message"))
        self.assertEqual(self.kept("statement"), self.kept("closing-final-message"))
        self.assertIn(b"thread.started", self.kept("standard-output"))
        self.assertIn(b"thread.started", self.kept("closing-standard-output"))

    def test_the_receipts_token_fields_are_the_sessions_total_at_the_end_of_the_last_call(self):
        _, receipt = self.run_it(self.the_document())
        group = flat(receipt)["executor_driver"]
        # the stand-in's third call (the closing call) reports the session's total; each part's
        # own figures are in test_tokens_by_part.py
        self.assertEqual(
            (group["tokens_in"], group["tokens_out"], group["tokens_cached"]), (3500, 200, 2100)
        )
        self.assertIn(b'"input_tokens": 1000', self.kept("setup-standard-output"))

    def the_run_ended_before_the_instruction(self, ending, receipt, reason):
        """The setup call is the only call made: the run ends before the instruction with the
        reason, the instruction and closing parts were never asked and no statement exists."""
        self.assertEqual(ending, "could_not_start")
        got = flat(receipt)
        self.assertEqual(
            (got["ending"]["reason"], got["ending"]["failed_step"]), (reason, "setup_call")
        )
        self.assertEqual(got["execution"]["setup_part"]["asked"], True)
        for part in ("instruction_part", "closing_part"):
            self.assertEqual(receipt["execution"][part]["state"], "none")
        record = self.session_record()
        self.assertEqual(len([r for r in record if r["type"] == "user_message"]), 1)
        self.assertFalse(os.path.exists(os.path.join(self.records, "r-1.statement.kept")))
        self.assertFalse(os.path.exists(os.path.join(self.records, "r-1.instruction-sent.kept")))

    def test_with_no_session_id_in_the_setup_calls_output_the_run_ends_before_the_instruction(self):
        ending, receipt = self.run_it(self.the_document(), "no-session-id")
        self.the_run_ended_before_the_instruction(ending, receipt, "no_session_id_from_setup")

    def odd_session_id(self, odd):
        ending, receipt = self.run_it(self.the_document(), f"session-id {odd}")
        self.the_run_ended_before_the_instruction(ending, receipt, "no_session_id_from_setup")

    def test_a_session_id_that_would_be_read_as_a_last_session_option_is_never_given_to_the_tool(
        self,
    ):
        self.odd_session_id("--last")

    def test_a_session_id_that_would_be_read_as_a_help_option_is_never_given_to_the_tool(self):
        self.odd_session_id("-h")

    def test_a_session_id_that_is_not_the_shape_of_the_tools_ids_is_never_given_to_the_tool(self):
        self.odd_session_id("not-a-uuid")

    def test_a_closing_call_that_overwrites_the_first_calls_files_changes_nothing_that_was_kept(
        self,
    ):
        _, receipt = self.run_it(self.the_document("closing-overwrite"))
        self.assertEqual(
            json.loads(self.kept("statement"))["feedback"], "overwrote 5 files"
        )  # the box let it: the run area is writable in the closing call's box
        execution = receipt["execution"]
        for field, name in (
            ("instruction_sent_kept", "instruction-sent"),
            ("standard_output_kept", "standard-output"),
            ("standard_error_kept", "standard-error"),
            ("final_message_kept", "final-message"),
        ):
            with self.subTest(field):
                body = self.kept(name)
                self.assertNotIn(b"TAMPERED", body)
                self.assertEqual(
                    execution[field]["value"]["hash"], hashlib.sha256(body).hexdigest()
                )
        self.assertTrue(self.kept("final-message").startswith(b"Stand-in done."))
        self.assertTrue(self.kept("instruction-sent").startswith(b"Do the task."))
        self.assertIn(b"thread.started", self.kept("standard-output"))

    def the_statement_is_the_closing_calls_reply(self, receipt, answer="right_shape"):
        self.assertEqual(self.kept("statement"), self.kept("closing-final-message"))
        self.assertNotIn(b"PLANTED", self.kept("statement"))
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["answer"], answer)
        self.assertEqual(flat(receipt)["executor"]["statement_state"], answer)

    def test_a_right_shaped_file_the_first_call_left_at_the_statement_path_is_not_the_statement(
        self,
    ):
        _, receipt = self.run_it(self.the_document("first-statement right"))
        self.the_statement_is_the_closing_calls_reply(receipt)
        left = receipt["execution"]["instruction_statement_file_kept"]["value"]
        self.assertIn(b"PLANTED", self.kept("instruction-statement-file"))  # kept, not lost
        self.assertEqual(
            left["hash"], hashlib.sha256(self.kept("instruction-statement-file")).hexdigest()
        )

    def test_a_wrong_shaped_file_the_first_call_left_there_does_not_make_the_statement_wrong(self):
        _, receipt = self.run_it(self.the_document("first-statement wrong"))
        self.the_statement_is_the_closing_calls_reply(receipt)
        self.assertEqual(self.kept("instruction-statement-file"), b"PLANTED but not a statement")

    def test_a_planted_right_shaped_file_does_not_stand_in_for_a_closing_reply_in_the_wrong_shape(
        self,
    ):
        _, receipt = self.run_it(self.the_document("first-statement right", "closing-wrong"))
        self.assertEqual(self.kept("statement"), b"I am done and have nothing to add.")
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "wrong_shape")

    def test_a_file_the_closing_call_itself_writes_there_is_not_the_statement_either(self):
        for_right = self.the_document("closing-statement right")
        _, receipt = self.run_it(for_right)
        self.the_statement_is_the_closing_calls_reply(receipt)
        self.assertEqual(receipt["execution"]["instruction_statement_file_kept"]["state"], "none")

    def test_a_planted_file_with_no_closing_reply_leaves_no_statement(self):
        _, receipt = self.run_it(self.the_document("first-statement right", "closing-exit 2"))
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "none")
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["answer"], "no_answer")

    def no_statement(self, receipt, asked, reason=None, ended=None):
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["asked"], part["reason"], part["ended"]), (asked, reason, ended))
        self.assertEqual(part["answer"], "no_answer")
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "none")
        self.assertNotIn("claim", receipt["executor"])
        self.assertFalse(os.path.exists(os.path.join(self.records, "r-1.statement.kept")))

    def test_files_planted_at_every_path_the_flow_reads_make_no_statement_when_the_call_fails(self):
        _, receipt = self.run_it(self.the_document("first-plant file", "closing-exit 2"))
        self.no_statement(receipt, True, None, "failed")

    def test_files_planted_at_every_path_the_flow_reads_make_no_statement_when_the_call_is_silent(
        self,
    ):
        _, receipt = self.run_it(self.the_document("first-plant file", "closing-silent"))
        self.no_statement(receipt, True, None, "by_itself")

    def test_a_vendor_limit_with_planted_files_makes_no_statement(self):
        _, receipt = self.run_it(self.the_document("first-plant file", "vendor-limit"))
        self.no_statement(receipt, False, "vendor_limit_reached")
        self.assertEqual(receipt["execution"]["setup_part"]["value"]["answer"], "right_shape")

    def test_files_at_every_path_are_taken_away_and_the_closing_reply_is_the_statement(self):
        _, receipt = self.run_it(self.the_document("first-plant file"))
        self.the_statement_is_the_closing_calls_reply(receipt)

    def test_folders_at_every_path_are_taken_away_and_the_closing_reply_is_the_statement(self):
        _, receipt = self.run_it(self.the_document("first-plant folder"))
        self.the_statement_is_the_closing_calls_reply(receipt)

    def test_links_at_every_path_are_taken_away_and_the_closing_reply_is_the_statement(self):
        _, receipt = self.run_it(self.the_document("first-plant link"))
        self.the_statement_is_the_closing_calls_reply(receipt)

    def test_the_text_the_closing_call_was_sent_is_kept_as_sent_even_if_that_call_overwrites_it(
        self,
    ):
        _, receipt = self.run_it(self.the_document("closing-overwrite"))
        self.assertIn(b"No more work is wanted", self.kept("closing-sent"))
        self.assertEqual(
            receipt["execution"]["closing_sent_kept"]["value"]["hash"],
            hashlib.sha256(self.kept("closing-sent")).hexdigest(),
        )

    def snapshot(self, folder):
        """Every name below `folder` (the git folder left out: a freeze writes there) and what it
        holds (a link: where it leads), never following a link."""
        found = {}
        for where, folders, names in os.walk(folder):
            folders[:] = [name for name in folders if name != ".git"]
            for name in [*folders, *names]:
                found[os.path.relpath(os.path.join(where, name), folder)] = self.held(
                    os.path.join(where, name)
                )
        return found

    @staticmethod
    def held(path):
        if os.path.islink(path):
            return ("link", os.readlink(path))
        if os.path.isdir(path):
            return ("folder", None)
        with open(path, "rb") as f:
            return ("file", f.read())

    def somewhere_to_point_at(self, where):
        """A place, or a folder outside the run area, that holds something a run must not touch."""
        if where == "place":
            real_place.write(self.place, "precious/keep.txt", "keep me\n")
            real_place.write(self.place, "events.jsonl", "A COMMITTED FILE\n")
            real_place.write(self.place, "last-message.txt", "A COMMITTED FILE\n")
            real_place.commit_everything(self.place, "precious")
            return "place", self.place
        if where == "outside":
            outside = os.path.join(self.root, "outside")
            for name in ("events.jsonl", "last-message.txt", "closing-events.jsonl"):
                real_place.write(outside, name, "OUTSIDE FILE\n")
            real_place.write(outside, "precious/keep.txt", "keep me\n")
            return outside, outside
        return "inside", None

    def link_out(self, who, where):
        target, folder = self.somewhere_to_point_at(where)
        setup = f"link-out {target}" if who == "setup" else None
        doc = self.the_document(*([] if who == "setup" else [f"{who}-link-out {target}"]))
        before = None if folder is None else self.snapshot(folder)
        _, receipt = self.run_it(doc, setup)
        if folder is not None:
            after = self.snapshot(folder)
            if where == "place":  # the first call's own work in the place is not what is asked
                after.pop("made.txt", None)
            self.assertEqual(after, before)  # Shuttle wrote and removed nothing there
        return receipt

    def a_call_before_the_closing_call_links_out(self, who, where):
        """The setup call or the instruction call replaces the folder `out` of the run area with
        a link, at its end. Shuttle reads nothing of that call from the run area and writes nothing
        in it once an executor has run there, so nothing is read through the link or written
        through it: every file is kept, the statement is the closing call's reply, and nothing the
        link leads to has changed."""
        receipt = self.link_out(who, where)
        self.the_statement_is_the_closing_calls_reply(receipt)
        for field in (
            "setup_standard_output_kept",
            "setup_final_message_kept",
            "standard_output_kept",
            "final_message_kept",
            "closing_standard_output_kept",
        ):
            self.assertEqual(receipt["execution"][field]["state"], "value", field)
        for name in glob.glob(os.path.join(self.records, "r-1.*.kept")):
            with open(name, "rb") as f:
                body = f.read()
            self.assertNotIn(b"OUTSIDE", body)
            self.assertNotIn(b"COMMITTED", body)

    def test_a_setup_call_that_replaces_out_with_a_link_to_the_place_changes_nothing_there(self):
        self.a_call_before_the_closing_call_links_out("setup", "place")

    def test_a_setup_call_that_replaces_out_with_a_link_to_a_folder_outside_changes_nothing_there(
        self,
    ):
        self.a_call_before_the_closing_call_links_out("setup", "outside")

    def test_a_setup_call_that_replaces_out_with_a_link_to_a_folder_inside_is_not_read_through_it(
        self,
    ):
        self.a_call_before_the_closing_call_links_out("setup", "inside")

    def test_an_instruction_call_that_replaces_out_with_a_link_to_the_place_changes_nothing_there(
        self,
    ):
        self.a_call_before_the_closing_call_links_out("first", "place")

    def test_an_instruction_call_that_replaces_out_with_a_link_to_a_folder_outside_changes_nothing_there(
        self,
    ):
        self.a_call_before_the_closing_call_links_out("first", "outside")

    def test_an_instruction_call_that_replaces_out_with_a_link_to_a_folder_inside_is_not_read_through_it(
        self,
    ):
        self.a_call_before_the_closing_call_links_out("first", "inside")

    def a_closing_call_links_out(self, where):
        receipt = self.link_out("closing", where)
        self.the_statement_is_the_closing_calls_reply(receipt)
        for field in ("standard_output_kept", "final_message_kept"):
            self.assertEqual(receipt["execution"][field]["state"], "value")
        for name in glob.glob(os.path.join(self.records, "r-1.*.kept")):
            with open(name, "rb") as f:
                self.assertNotIn(b"OUTSIDE", f.read())

    def test_a_closing_call_that_replaces_out_with_a_link_to_a_folder_inside_after_replying(self):
        self.a_closing_call_links_out("inside")

    def test_a_closing_call_that_replaces_out_with_a_link_to_the_place_after_replying(self):
        self.a_closing_call_links_out("place")

    def test_a_closing_call_that_replaces_out_with_a_link_to_a_folder_outside_after_replying(self):
        self.a_closing_call_links_out("outside")

    def test_a_single_call_run_whose_tool_replaced_out_with_a_link_reads_nothing_through_it(self):
        outside = os.path.join(self.root, "outside")
        for name in ("events.jsonl", "last-message.txt"):
            real_place.write(outside, name, "OUTSIDE FILE\n")
        before = self.snapshot(outside)
        text = f"Do the task.\nstand-in: first-link-out {outside}\n"
        doc = self.document_for_a_tool("statement_in_notice", text)  # a kind with no closing call
        code, lines, err = self.run_a_stand_in_tool(doc, session_tool.SCRIPT, {"HOME": self.home})
        self.assertEqual((code, err), (0, ""))
        receipt = self.outcome()["receipt"]
        self.assertEqual(self.snapshot(outside), before)
        for field in ("standard_output_kept", "final_message_kept"):
            self.assertEqual(receipt["execution"][field]["state"], "cannot tell")
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "none")
        for name in glob.glob(os.path.join(self.records, "r-1.*.kept")):
            with open(name, "rb") as f:
                self.assertNotIn(b"OUTSIDE", f.read())

    def test_a_closing_call_that_rewrites_its_standard_input_file_does_not_change_the_kept_text_sent(
        self,
    ):
        _, receipt = self.run_it(self.the_document("closing-rewrite-input"))
        sent = self.kept("closing-sent")
        self.assertIn(b"No more work is wanted", sent)
        self.assertNotIn(b"TAMPERED", sent)
        self.assertEqual(
            receipt["execution"]["closing_sent_kept"]["value"]["hash"],
            hashlib.sha256(sent).hexdigest(),
        )
        # its own error output is its own account: it may say what it likes there
        self.assertIn(b"TAMPERED", self.kept("closing-standard-error"))
        self.the_statement_is_the_closing_calls_reply(receipt)

    def test_a_first_call_that_rewrites_its_standard_input_file_does_not_change_the_kept_text_sent(
        self,
    ):
        _, receipt = self.run_it(self.the_document("first-rewrite-input"))
        sent = self.kept("instruction-sent")
        self.assertTrue(sent.startswith(b"Do the task."))
        self.assertNotIn(b"TAMPERED", sent)
        self.assertEqual(
            receipt["execution"]["instruction_sent_kept"]["value"]["hash"],
            hashlib.sha256(sent).hexdigest(),
        )

    def test_a_reply_longer_than_the_line_limit_is_no_statement(self):
        _, receipt = self.run_it(self.the_document("closing-long"))
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["ended"], part["answer"]), ("by_itself", "unreadable"))
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "cannot tell")

    def test_a_vendor_limit_reached_in_the_first_call_means_no_second_call(self):
        _, receipt = self.run_it(self.the_document("vendor-limit"))
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["asked"], part["reason"]), (False, "vendor_limit_reached"))

    def test_a_first_call_that_failed_by_itself_is_still_followed_by_the_closing_call(self):
        ending, receipt = self.run_it(self.the_document("first-exit 3"))
        self.assertEqual(ending, "ended_by_itself")
        self.assertEqual(receipt["execution"]["instruction_part"]["value"]["ended"], "failed")
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["answer"], "right_shape")

    def test_a_closing_call_that_fails_leaves_the_work_and_says_the_statement_is_absent(self):
        ending, receipt = self.run_it(self.the_document("closing-exit 2"))
        self.assertEqual(ending, "ended_by_itself")
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual(
            (part["asked"], part["ended"], part["answer"]), (True, "failed", "no_answer")
        )
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "none")
        self.assertIn(b"as it was told to", self.kept("closing-standard-error"))
        self.assertTrue(os.path.exists(os.path.join(self.place, "made.txt")))

    def test_a_reply_in_the_wrong_shape_is_kept_and_recorded_and_the_work_stands(self):
        ending, receipt = self.run_it(self.the_document("closing-wrong"))
        self.assertEqual(ending, "ended_by_itself")
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["answer"], "wrong_shape")
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "wrong_shape")
        self.assertEqual(self.kept("statement"), b"I am done and have nothing to add.")

    def test_a_stop_from_outside_during_the_closing_call_ends_the_run_as_that(self):
        up = self.pipe("up")
        doc = self.the_document(f"closing-up {up}", "closing-sleep 600")
        proc = self.start_a_stand_in_tool(doc, session_tool.SCRIPT, {"HOME": self.home})
        pipe_wait.read_until_closed(up)  # blocks until the second call is running in its box
        proc.send_signal(signal.SIGTERM)
        stdout, stderr = proc.communicate(timeout=60)
        self.assertEqual((proc.returncode, stderr), (2, ""))
        self.assertEqual(stdout.splitlines()[-1], "stopped_from_outside")
        receipt = self.outcome()["receipt"]
        got = flat(receipt)
        self.assertEqual(got["ending"]["reason"], "signal")
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["asked"], part["ended"]), (True, "stopped"))
        self.assertEqual(got["executor"]["statement_state"], "cannot tell")
        self.assertTrue(os.path.exists(os.path.join(self.place, "made.txt")))
        self.assertEqual(self.units_left(), [])  # nothing is left running
