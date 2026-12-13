"""The fault sweep run as a command on this tree: it runs, its records compare equal to a second
sweep's, and a planted difference in a record shows in the comparison. One small scenario of each
shape (a run and a check) keeps it short; the full sweep is run by hand (docs/checks.md, "The fault sweep").
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOL = os.path.join(REPO, "tests", "fault_sweep", "sweep.py")
SCENARIOS = "one_call,check_gate_no"


def tool(*args):
    return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True)


class TheSweepCommand(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.first = os.path.join(folder.name, "first.json")
        self.second = os.path.join(folder.name, "second.json")

    def sweep(self, out):
        return tool("sweep", REPO, out, "--scenarios", SCENARIOS)

    def test_a_sweep_writes_a_record_for_every_case_and_says_how_many(self):
        done = self.sweep(self.first)
        with open(self.first, encoding="utf-8") as f:
            records = json.load(f)
        self.assertEqual((done.returncode, done.stdout), (0, f"{len(records)} cases\n"))
        self.assertIn("one_call|none", records)
        self.assertTrue(any(key.startswith("check_gate_no|") for key in records))
        self.assertTrue(any(key.endswith("|KeyboardInterrupt") for key in records))

    def test_two_sweeps_of_the_same_tree_compare_equal(self):
        self.sweep(self.first)
        self.sweep(self.second)
        done = tool("compare", self.first, self.second)
        self.assertEqual(done.returncode, 0)
        self.assertRegex(done.stdout, r"^0 differences of \d+\n$")

    def test_a_planted_difference_is_named_and_fails_the_comparison(self):
        self.sweep(self.first)
        with open(self.first, encoding="utf-8") as f:
            records = json.load(f)
        planted = "one_call|none"
        records[planted]["code"] = "planted"
        with open(self.second, "w", encoding="utf-8") as f:
            json.dump(records, f)
        done = tool("compare", self.first, self.second)
        self.assertEqual(done.returncode, 1)
        self.assertIn(f"{planted} {{'code': (", done.stdout)
        self.assertTrue(done.stdout.endswith(f"1 differences of {len(records)}\n"))

    def test_an_empty_sweep_is_refused_in_one_line(self):
        self.sweep(self.first)
        with open(self.second, "w", encoding="utf-8") as f:
            f.write("{}")
        done = tool("compare", self.first, self.second)
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertEqual(len(done.stderr.splitlines()), 1)

    def test_a_missing_or_malformed_file_is_refused_in_one_line(self):
        with open(self.second, "w", encoding="utf-8") as f:
            f.write("not json")
        self.sweep(self.first)
        for base, head in ((self.first, self.first + ".missing"), (self.first, self.second)):
            done = tool("compare", base, head)
            self.assertEqual((done.returncode, done.stdout), (2, ""), head)
            self.assertEqual(len(done.stderr.splitlines()), 1, head)

    def test_a_change_to_the_swept_trees_behaviour_shows_in_the_comparison(self):
        tree = os.path.join(os.path.dirname(self.first), "tree")
        for folder in ("shuttle", "tests"):
            shutil.copytree(
                os.path.join(REPO, folder),
                os.path.join(tree, folder),
                ignore=shutil.ignore_patterns("__pycache__"),
            )
        before, after = (os.path.join(tree, "out.json"), os.path.join(tree, "out2.json"))
        self.assertEqual(tool("sweep", tree, before, "--scenarios", "one_call").returncode, 0)
        self.plant(os.path.join(tree, "shuttle", "core", "decisions.py"))
        self.assertEqual(tool("sweep", tree, after, "--scenarios", "one_call").returncode, 0)
        done = tool("compare", before, after)
        self.assertEqual(done.returncode, 1)
        self.assertIn("one_call|none", done.stdout)

    @staticmethod
    def plant(path):
        """Changes what a run that ends by itself reports as its reason, in the copy only."""
        with open(path, encoding="utf-8") as f:
            text = f.read()
        old = '("ended_by_itself", fixed.NONE)'
        assert old in text, "the planted line has moved; pick another in decisions.py"
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace(old, '("ended_by_itself", "planted")'))

    def test_an_unknown_scenario_is_refused_in_one_line(self):
        done = tool("sweep", REPO, self.first, "--scenarios", "nonesuch")
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertEqual(len(done.stderr.splitlines()), 1)
        self.assertIn("nonesuch", done.stderr)

    def test_arguments_it_does_not_know_are_refused_with_the_usage(self):
        done = tool("sweep")
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("usage:", done.stderr)


if __name__ == "__main__":
    unittest.main()
