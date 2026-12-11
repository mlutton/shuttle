"""Output of the tool that the Codex driver does not take, through the real command in the real
boundary, with a stand-in tool that keeps a session and can be resumed
(tests/rehearsal/session_tool.py): the run ends by itself, and the receipt holds `cannot tell` for
what was in that output and keeps the rest. The driver's own reading is tested by value in
tests/by_value/test_codex_driver.py.
"""

import importlib
import os
import sys

from shuttle.core import exit_codes

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
flat = importlib.import_module("rehearsal.receipts").flat
real_run = importlib.import_module("rehearsal.real_run")
session_tool = importlib.import_module("rehearsal.session_tool")

# Each is a shell line the stand-in runs at the end of a call, its output going into that call's
# event stream.
DEEP_LINE = "python3 -c 'print(chr(91)*200000)'"
TWO_VERY_LONG_COUNTS = (
    """python3 -c 'u="9"*4300; print(("{\\"type\\":\\"turn.completed\\",\\"usage\\":"""
    """{\\"input_tokens\\":"+u+",\\"output_tokens\\":1,\\"cached_input_tokens\\":0}}\\n")*2)'"""
)
HALF_PAIR_REPLY = (
    r"""printf '%s\n' '{"type":"item.completed","item":{"type":"agent_message","text":"\ud800"}}' """
    r"""'{"type":"turn.completed","usage":{"input_tokens":2100,"cached_input_tokens":1000,"""
    r""""output_tokens":120}}'"""
)


class OutputTheDriverDoesNotTake(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.root, "home")
        self.make_the_callers_tool_home(real_run.TOOL_DRIVER, self.home)

    def run_it(self, kind, *told):
        doc = self.document_for_a_tool(
            kind, "Do the task.\n" + "".join(f"stand-in: {w}\n" for w in told)
        )
        code, _, err = self.run_a_stand_in_tool(doc, session_tool.SCRIPT, {"HOME": self.home})
        self.assertEqual(err, "")
        receipt = self.outcome()["receipt"]
        self.assertEqual(code, exit_codes.of_receipt(receipt))
        return receipt

    def closing_answer(self, receipt):
        part = receipt["execution"]["closing_part"]
        self.assertEqual(part["state"], "value")
        return part["value"]["answer"]

    def test_a_line_nested_too_deep_leaves_the_statement_and_the_own_commits_read(self):
        got = flat(self.run_it("statement_in_notice", f"first-at-end {DEEP_LINE}"))
        self.assertEqual(got["executor_driver"]["executor_driver_name"], real_run.TOOL_DRIVER)
        self.assertIn(got["executor_driver"]["tool_made_own_commits"], (True, False))
        # the stand-in's final message is kept and judged: it is not a statement
        self.assertEqual(got["executor"]["statement_state"], "wrong_shape")

    def test_a_line_nested_too_deep_in_the_closing_stream_leaves_the_reply_unreadable(self):
        receipt = self.run_it("statement_in_closing_call", f"closing-at-end {DEEP_LINE}")
        self.assertEqual(self.closing_answer(receipt), "unreadable")
        got = flat(receipt)["execution"]
        self.assertEqual(got["closing_tokens_in"], "cannot tell")
        self.assertEqual(got["framework_tokens_in"], "cannot tell")

    def test_counts_whose_sum_is_past_the_largest_cannot_tell(self):
        receipt = self.run_it("plain", f"first-at-end {TWO_VERY_LONG_COUNTS}")
        self.assertEqual(receipt["ending"]["ending"]["value"], "ended_by_itself")
        self.assertEqual(
            receipt["executor_driver"]["tokens_in"], {"state": "cannot tell", "value": None}
        )

    def test_after_a_reply_holding_half_a_surrogate_pair_the_closing_figures_are_read(self):
        receipt = self.run_it(
            "statement_in_closing_call", "first-usage none", f"first-at-end {HALF_PAIR_REPLY}"
        )
        self.assertEqual(self.closing_answer(receipt), "right_shape")
        got = flat(receipt)["execution"]
        self.assertEqual(got["closing_tokens_in"], 1400)
        self.assertEqual(got["framework_tokens_in"], 2400)


if __name__ == "__main__":
    import unittest

    unittest.main()
