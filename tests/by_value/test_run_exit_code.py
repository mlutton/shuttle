"""By value: the run form's exit code, decided from the written receipt.

The table has a row for every ending, so adding an ending fails the test until its exit code is
decided; the documents that state the codes are held to the same table. A pull request that
changes what an exit code means changes this file, so it is a guard file.
"""

import ast
import os
import re
import unittest

from shuttle.core import decisions, exit_codes, fixed, pairs

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

NOT_KNOWN = object()  # an exit code the receipt could not tell

# (ending, executor exit code, expected process exit code). An ending other than
# `ended_by_itself` is not a success whatever exit code is recorded with it.
ROWS = (
    ("ended_by_itself", 0, 0),
    ("ended_by_itself", 1, 2),
    ("ended_by_itself", 7, 2),
    ("ended_by_itself", NOT_KNOWN, 2),
    ("ended_by_itself", None, 2),
    ("time_limit", 0, 2),
    ("time_limit", NOT_KNOWN, 2),
    ("memory_limit", NOT_KNOWN, 2),
    ("stopped_from_outside", 0, 2),
    ("stopped_from_outside", NOT_KNOWN, 2),
    ("asked_for_a_human", 0, 2),
    ("asked_for_a_human", NOT_KNOWN, 2),
    ("could_not_start", 0, 2),
    ("could_not_start", NOT_KNOWN, 2),
    ("execution_failed", 0, 2),
    ("execution_failed", NOT_KNOWN, 2),
)


def receipt_of(ending, exit_code):
    """The minimal receipt for `ending`, with the executor's exit code as given."""
    receipt = decisions.minimal_receipt({"ending": ending, "reason": "r", "failed_step": "none"})
    if exit_code is None:
        receipt["execution"]["exit_code"] = pairs.none()
    elif exit_code is not NOT_KNOWN:
        receipt["execution"]["exit_code"] = pairs.value(exit_code)
    return receipt


class RunExitCode(unittest.TestCase):
    def test_every_row_of_the_table_gets_its_exit_code(self):
        for ending, exit_code, expected in ROWS:
            with self.subTest(ending=ending, exit_code=exit_code):
                self.assertEqual(exit_codes.of_receipt(receipt_of(ending, exit_code)), expected)

    def test_the_table_has_a_row_for_every_ending_so_a_new_ending_fails_until_it_is_decided(self):
        self.assertEqual({ending for ending, _, _ in ROWS}, set(fixed.ENDINGS))

    def test_an_exit_code_that_is_not_a_number_is_not_a_success(self):
        for held in (False, "0", 0.5, [0]):
            with self.subTest(held=held):
                self.assertEqual(
                    exit_codes.of_receipt(receipt_of("ended_by_itself", held)),
                    2,
                )

    def test_a_receipt_that_cannot_tell_its_ending_is_not_a_success(self):
        receipt = receipt_of("ended_by_itself", 0)
        receipt["ending"]["ending"] = pairs.cannot_tell()
        self.assertEqual(exit_codes.of_receipt(receipt), 2)

    def test_a_record_not_written_is_exit_1_and_only_that(self):
        self.assertEqual(
            [code for code, _ in exit_codes.TABLE], [0, 1, 2], "one row for each exit code"
        )
        for kind in ("write_failed", "not_recorded", "unreadable"):
            with self.subTest(kind=kind):
                outcome = {
                    "kind": kind,
                    "decision": {"ending": "could_not_start"},
                    "receipt_text": "",
                    "problem": "p",
                }
                self.assertEqual(decisions.conclude(outcome)["exit"], exit_codes.NO_RECORD)


class TheDocumentsStateTheTable(unittest.TestCase):
    def read(self, *path):
        with open(os.path.join(REPO, *path)) as f:
            return f.read()

    def test_the_module_docstring_of_the_command_line_lists_the_table(self):
        docstring = ast.get_docstring(ast.parse(self.read("shuttle", "shell", "cli.py"))) or ""
        listed = re.findall(r"^  (\d)  (.+)$", docstring, re.MULTILINE)
        self.assertEqual(listed, [(str(code), text) for code, text in exit_codes.TABLE])

    def test_the_records_guide_lists_the_table(self):
        listed = re.findall(r"^\| (\d) \| (.+) \|$", self.read("docs", "records.md"), re.MULTILINE)
        self.assertEqual(listed, [(str(code), text) for code, text in exit_codes.TABLE])


if __name__ == "__main__":
    unittest.main()
