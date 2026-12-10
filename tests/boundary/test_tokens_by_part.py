"""What each part of a run cost, and the version of the questions it was asked, through the real
command in the real boundary, with a stand-in tool that keeps a session and can be resumed
(tests/rehearsal/session_tool.py). Its calls report a running total of the session: the setup call
1000 in, 50 out, 0 cached, the instruction call 2100, 120, 1000 and the closing call 3500, 200,
2100. The arithmetic is decided by tests/by_value/test_tokens.py; these runs show it on a receipt.
"""

import importlib
import os
import re
import sys

from shuttle.core import exit_codes, fixed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_run = importlib.import_module("rehearsal.real_run")
session_tool = importlib.import_module("rehearsal.session_tool")

COUNTS = ("in", "out", "cached")
NONE = {"state": "none", "value": None}
CANNOT_TELL = {"state": "cannot tell", "value": None}


# the fields of the receipt's execution group, bar the token figures, that an ordinary three-part
# run does not give a value (none, cannot tell or not built)
ORDINARY_NOT_A_VALUE = {
    "anomalies",
    "delivered",
    "delivery_branch",
    "delivery_branch_reason",
    "duration_delivery_seconds",
    "files_list_kept_file",
    "instruction_statement_file_kept",
    "observed_runtime",
    "peak_memory_bytes",
    "processor_time_seconds",
    "reference_hashes",
    "signal",
    "stop_asker",
    "stop_reason",
    "teardown_failure",
}


def value(number):
    return {"state": "value", "value": number}


def figures(receipt, part):
    return [receipt["execution"][f"{part}_tokens_{count}"] for count in COUNTS]


class EachPartHasItsFigures(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.root, "home")
        self.driver = real_run.tool_driver_names()[0]
        self.make_the_callers_tool_home(self.driver, self.home)

    def run_it(self, *told, setup=None, kind="statement_in_closing_call"):
        doc = self.document_for_a_tool(
            kind, "Do the task.\n" + "".join(f"stand-in: {w}\n" for w in told)
        )
        variables = {"HOME": self.home}
        if setup is not None:
            doc["environment"] = ["STAND_IN_SETUP"]
            variables["STAND_IN_SETUP"] = setup
        code, _, err = self.run_a_stand_in_tool(doc, session_tool.SCRIPT, variables)
        self.assertEqual((code, err), (exit_codes.of_receipt(self.outcome()["receipt"]), ""))
        return self.outcome()["receipt"]

    def test_an_ordinary_run_gives_each_part_its_own_figures_and_they_add_up_to_the_total(self):
        receipt = self.run_it()
        self.the_rest_of_the_receipt_is_as_in_an_ordinary_run(receipt)
        self.assertEqual(figures(receipt, "setup"), [value(1000), value(50), value(0)])
        self.assertEqual(figures(receipt, "instruction"), [value(1100), value(70), value(1000)])
        self.assertEqual(figures(receipt, "closing"), [value(1400), value(80), value(1100)])
        self.assertEqual(figures(receipt, "framework"), [value(2400), value(130), value(1100)])
        # the existing token fields are the session's total, the closing call's included: the
        # parts add up to them
        for position, field in enumerate(("tokens_in", "tokens_out", "tokens_cached")):
            parts = [
                figures(receipt, part)[position]["value"]
                for part in ("setup", "instruction", "closing")
            ]
            self.assertEqual(receipt["executor_driver"][field], value(sum(parts)))
            self.assertEqual(sum(parts), (3500, 200, 2100)[position])

    def test_a_run_that_ended_at_setup_has_the_setup_figures_and_nothing_for_the_rest(self):
        receipt = self.run_it(setup="skip-command")
        self.assertEqual(receipt["ending"]["failed_step"]["value"], "setup_call")
        self.assertEqual(figures(receipt, "setup"), [value(1000), value(50), value(0)])
        self.assertEqual(figures(receipt, "instruction"), [NONE] * 3)
        self.assertEqual(figures(receipt, "closing"), [NONE] * 3)
        self.assertEqual(figures(receipt, "framework"), [value(1000), value(50), value(0)])
        # the setup call is the last call that ran: its total is the session's
        group = receipt["executor_driver"]
        self.assertEqual(
            [group[f"tokens_{count}"] for count in COUNTS], [value(1000), value(50), value(0)]
        )

    def test_a_run_that_ended_at_setup_with_no_total_to_read_cannot_tell(self):
        receipt = self.run_it(setup="skip-command;setup-usage none")
        self.assertEqual(receipt["ending"]["failed_step"]["value"], "setup_call")
        group = receipt["executor_driver"]
        self.assertEqual([group[f"tokens_{count}"] for count in COUNTS], [CANNOT_TELL] * 3)
        self.assertEqual(group["activity"], NONE)

    def test_a_closing_call_that_failed_cannot_be_told_and_so_cannot_the_framework(self):
        receipt = self.run_it("closing-exit 2")
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["ended"], "failed")
        self.assertEqual(figures(receipt, "setup"), [value(1000), value(50), value(0)])
        self.assertEqual(figures(receipt, "instruction"), [value(1100), value(70), value(1000)])
        self.assertEqual(figures(receipt, "closing"), [CANNOT_TELL] * 3)
        self.assertEqual(figures(receipt, "framework"), [CANNOT_TELL] * 3)
        # the true total is unknown, so the existing fields are not the instruction call's
        for field in ("tokens_in", "tokens_out", "tokens_cached"):
            self.assertEqual(receipt["executor_driver"][field], CANNOT_TELL)
        self.assertEqual(receipt["execution"]["closing_questions_version"]["state"], "value")

    def test_a_closing_call_that_was_not_made_reads_none_and_the_framework_is_the_setup(self):
        receipt = self.run_it("vendor-limit")
        # no closing call: the session's total is the instruction call's
        self.assertEqual(receipt["executor_driver"]["tokens_in"], value(2100))
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["asked"], False)
        self.assertEqual(figures(receipt, "closing"), [NONE] * 3)
        self.assertEqual(figures(receipt, "framework"), [value(1000), value(50), value(0)])
        self.assertEqual(receipt["execution"]["closing_questions_version"], NONE)

    def test_with_no_closing_call_a_total_below_the_setups_is_not_the_sessions(self):
        receipt = self.run_it("vendor-limit", "first-usage down")
        self.assertEqual(figures(receipt, "instruction"), [CANNOT_TELL, CANNOT_TELL, value(0)])
        group = receipt["executor_driver"]
        self.assertEqual(
            [group[f"tokens_{count}"] for count in COUNTS], [CANNOT_TELL, CANNOT_TELL, value(0)]
        )

    def test_a_closing_stream_with_no_usable_total_cannot_be_told(self):
        # the stand-in's closing call finishes its turn without giving any total
        receipt = self.run_it("closing-usage none")
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["ended"], "by_itself")
        self.assertEqual(figures(receipt, "setup"), [value(1000), value(50), value(0)])
        self.assertEqual(figures(receipt, "instruction"), [value(1100), value(70), value(1000)])
        self.assertEqual(figures(receipt, "closing"), [CANNOT_TELL] * 3)
        self.assertEqual(figures(receipt, "framework"), [CANNOT_TELL] * 3)
        self.assertEqual(receipt["executor_driver"]["tokens_in"], CANNOT_TELL)

    def test_a_total_that_went_down_at_the_instruction_leaves_the_parts_measured_from_it_unknown(
        self,
    ):
        receipt = self.run_it("first-usage down")  # in and out fall below the setup call's
        self.assertEqual(figures(receipt, "setup"), [value(1000), value(50), value(0)])
        self.assertEqual(figures(receipt, "instruction"), [CANNOT_TELL, CANNOT_TELL, value(0)])
        self.assertEqual(figures(receipt, "closing"), [CANNOT_TELL, CANNOT_TELL, value(2100)])
        self.assertEqual(figures(receipt, "framework"), [CANNOT_TELL, CANNOT_TELL, value(2100)])
        # the closing call's total is above every total before it, so it is the session's
        group = receipt["executor_driver"]
        self.assertEqual(
            [group[f"tokens_{count}"] for count in COUNTS], [value(3500), value(200), value(2100)]
        )

    def the_rest_of_the_receipt_is_as_in_an_ordinary_run(self, receipt):
        """Every field that is no token figure reads the state it reads in an ordinary run (the
        fields that are not a value there are named), and the run ended as an ordinary one."""
        # execution_commit says where the code under test sits, not how the run went: a copy with
        # no git data, as the pre-push hook checks, cannot tell it
        states = {
            name: held["state"]
            for name, held in receipt["execution"].items()
            if "tokens" not in name and name != "execution_commit"
        }
        self.assertEqual(
            {name for name, state in states.items() if state != "value"}, ORDINARY_NOT_A_VALUE
        )
        self.assertEqual(receipt["ending"]["ending"]["value"], "ended_by_itself")
        self.assertEqual(receipt["executor"]["statement_state"]["value"], "right_shape")
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["answer"], "right_shape")

    def test_a_count_too_large_for_a_decimal_number_in_the_setup_call(self):
        receipt = self.run_it(setup="setup-usage huge")
        self.the_rest_of_the_receipt_is_as_in_an_ordinary_run(receipt)
        self.assertEqual(figures(receipt, "setup")[0], CANNOT_TELL)
        self.assertEqual(figures(receipt, "instruction")[0], CANNOT_TELL)
        self.assertEqual(figures(receipt, "closing")[0], CANNOT_TELL)
        self.assertEqual(figures(receipt, "framework")[0], CANNOT_TELL)
        self.assertEqual(figures(receipt, "framework")[1:], [value(130), value(1100)])
        # the closing call's total is usable and above every total before it that is
        self.assertEqual(receipt["executor_driver"]["tokens_in"], value(3500))

    def test_a_count_too_large_for_a_decimal_number_in_the_instruction_call(self):
        receipt = self.run_it("first-usage huge")
        self.the_rest_of_the_receipt_is_as_in_an_ordinary_run(receipt)
        self.assertEqual(figures(receipt, "setup")[0], value(1000))
        self.assertEqual(figures(receipt, "instruction")[0], CANNOT_TELL)
        self.assertEqual(figures(receipt, "closing")[0], CANNOT_TELL)
        self.assertEqual(figures(receipt, "framework")[0], CANNOT_TELL)
        self.assertEqual(figures(receipt, "closing")[1:], [value(80), value(1100)])
        self.assertEqual(receipt["executor_driver"]["tokens_in"], value(3500))

    def test_a_count_too_large_for_a_decimal_number_in_the_closing_call(self):
        receipt = self.run_it("closing-usage huge")
        self.the_rest_of_the_receipt_is_as_in_an_ordinary_run(receipt)
        self.assertEqual(figures(receipt, "instruction")[0], value(1100))
        self.assertEqual(figures(receipt, "closing")[0], CANNOT_TELL)
        self.assertEqual(figures(receipt, "framework")[0], CANNOT_TELL)
        self.assertEqual(receipt["executor_driver"]["tokens_in"], CANNOT_TELL)

    def test_a_total_that_went_down_cannot_be_told_and_the_stream_after_it_is_measured_from_it(
        self,
    ):
        receipt = self.run_it("closing-usage down")
        self.assertEqual(figures(receipt, "instruction"), [value(1100), value(70), value(1000)])
        self.assertEqual(figures(receipt, "closing"), [CANNOT_TELL] * 3)
        self.assertEqual(figures(receipt, "framework"), [CANNOT_TELL] * 3)
        self.assertEqual(receipt["executor_driver"]["tokens_in"], CANNOT_TELL)

    def test_the_questions_have_a_version_that_is_the_same_in_every_run_of_the_same_words(self):
        first = self.run_it()["execution"]
        self.assertTrue(re.fullmatch(r"[0-9a-f]{12}", first["setup_questions_version"]["value"]))
        self.assertTrue(re.fullmatch(r"[0-9a-f]{12}", first["closing_questions_version"]["value"]))
        self.assertNotEqual(first["setup_questions_version"], first["closing_questions_version"])


class RunsWithNoSetupOrClosingCallAreAsTheyWere(real_run.RealRun):
    FIELDS = tuple(
        f"{part}_tokens_{count}"
        for part in ("setup", "instruction", "closing", "framework")
        for count in COUNTS
    ) + ("setup_questions_version", "closing_questions_version")

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.root, "home")
        self.driver = real_run.tool_driver_names()[0]
        self.make_the_callers_tool_home(self.driver, self.home)

    def the_new_fields_are_none(self, receipt):
        self.assertEqual(receipt["ending"]["ending"]["value"], "ended_by_itself")
        for name in self.FIELDS:
            self.assertEqual(receipt["execution"][name], NONE, name)

    def test_a_plain_run_keeps_its_token_fields_and_the_new_ones_are_none(self):
        doc = self.document_for_a_tool("plain", "Do the task.")
        code, _, err = self.run_a_stand_in_tool(doc, session_tool.SCRIPT, {"HOME": self.home})
        self.assertEqual((code, err), (0, ""))
        receipt = self.outcome()["receipt"]
        self.the_new_fields_are_none(receipt)
        self.assertEqual(receipt["executor_driver"]["tokens_in"], value(1000))
        self.assertEqual(receipt["executor_driver"]["tokens_out"], value(50))
        self.assertEqual(receipt["executor_driver"]["tokens_cached"], value(0))
        self.assertEqual(self.outcome()["header"]["record_version"], fixed.RECORD_VERSION)

    def test_a_statement_in_notice_run_keeps_its_token_fields_and_the_new_ones_are_none(self):
        doc = self.document_for_a_tool("statement_in_notice", "Do the task.")
        code, _, err = self.run_a_stand_in_tool(doc, session_tool.SCRIPT, {"HOME": self.home})
        self.assertEqual((code, err), (0, ""))
        receipt = self.outcome()["receipt"]
        self.the_new_fields_are_none(receipt)
        self.assertEqual(receipt["executor_driver"]["tokens_in"], value(1000))

    def test_a_run_on_the_command_driver_has_no_figures_and_the_new_fields_are_none(self):
        script = self.script("quiet.py", "pass\n")
        doc = self.document(script)
        doc["kind"], doc["changes_to_place"] = "statement_in_closing_call", "allowed"
        self.expecting_a_statement(doc, os.path.join(self.root, "statement.json"), "Do the task.")
        code, _, err = self.run_to_the_end(doc)
        self.assertEqual((code, err), (0, ""))
        receipt = self.outcome()["receipt"]
        self.the_new_fields_are_none(receipt)
        self.assertEqual(receipt["executor_driver"]["tokens_in"], NONE)
