"""Rule: nothing in the suite or the checks starts the program named pi.

A real pi on the machine that runs the suite would reach whatever model server its settings name.
This is the rule of `test_no_codex_in_the_suite.py` for the second tool, and it reads files the same
way:

- a Python file under `tests/` or `checks/` that can start a real process holds no string that names
  the program: a string that is, or ends a path with, the word followed by nothing or a space;
- no file under checks/ that is not Python names it at all, as a word.

A test runs the driver's tool only through `run_a_stand_in_tool` (tests/rehearsal/real_run.py), and
takes the driver's name from `rehearsal.pi_tool`, which can start nothing. These rules read source
text only, so they cannot see which helper a file hands that name to; they start nothing.
"""

import ast
import importlib
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
other = importlib.import_module("by_value.test_no_codex_in_the_suite")

PROGRAM = "p" + "i"  # written in two parts so this file never holds the word whole
NAMES_IT = re.compile(rf"(^|/){PROGRAM}(\s|$)")
WORD = re.compile(rf"\b{PROGRAM}\b", re.IGNORECASE)


def strings_naming_the_program(source):
    tree = ast.parse(source)
    if not other.can_start_a_process(tree):
        return []
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and NAMES_IT.search(node.value)
    ]


def problems(folder, python):
    found = []
    for shown, text in other.files_under(folder):
        if python and shown.endswith(".py") and strings_naming_the_program(text):
            found.append(f"{shown} can start a process and names the program {PROGRAM}")
        elif not python and not shown.endswith(".py") and WORD.search(text):
            found.append(f"{shown} names the program {PROGRAM}")
    return found


class TheSuiteNeverStartsTheTool(unittest.TestCase):
    def test_no_test_file_that_can_start_a_process_names_the_program(self):
        self.assertEqual(problems("tests", True), [])

    def test_no_check_script_that_can_start_a_process_names_the_program(self):
        self.assertEqual(problems("checks", True), [])

    def test_no_file_under_checks_that_is_not_python_names_the_program(self):
        self.assertEqual(problems("checks", False), [])

    def test_the_rule_refuses_each_way_a_file_names_it_and_accepts_the_helper(self):
        starts = "import rehearsal.real_run as real_run\n"
        for label, line in {
            "a list": f'x = ["{PROGRAM}", "-p"]',
            "a path": f'x = "/usr/bin/{PROGRAM}"',
            "a string with arguments": f'x = "{PROGRAM} -p"',
            "a document naming the executor": f'doc = {{"executor": {{"name": "{PROGRAM}"}}}}',
        }.items():
            with self.subTest(label):
                self.assertTrue(strings_naming_the_program(starts + line + "\n"))
        uses_the_stand_in = starts + "self.run_a_stand_in_tool(doc, pi_tool.SETTLED)\n"
        self.assertEqual(strings_naming_the_program(uses_the_stand_in), [])

    def test_a_file_that_starts_nothing_may_hold_the_word_and_other_words_pass(self):
        self.assertEqual(strings_naming_the_program(f'DRIVER = "{PROGRAM}"\n'), [])
        for text in (f"{PROGRAM}-saw.json", f"home/.{PROGRAM}/agent", f"{PROGRAM}_tool", "pipe"):
            with self.subTest(text):
                self.assertEqual(
                    strings_naming_the_program(f'import subprocess\nx = "{text}"\n'), []
                )


if __name__ == "__main__":
    unittest.main()
