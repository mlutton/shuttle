"""The command seam: Shuttle's branch-name check held to real git's.

The table is in tests/by_value/test_delivery.py. Here each name in it is given to
`git check-ref-format --branch` in a scratch repository, and the table's answer must be git's for
every row but the two that are Shuttle's own (more than 200 characters, beginning `refs/`). Each
name the table accepts is then made a branch with `git update-ref`, to show a run could write it.
A name with a NUL, or half a surrogate pair, cannot be an argument to a program, so git is not
asked about it.
"""

import importlib
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_place = importlib.import_module("rehearsal.real_place")
table = importlib.import_module("by_value.test_delivery")

from shuttle.core import delivery  # noqa: E402


def _cannot_be_an_argument(name):
    return "\0" in name or any("\ud800" <= c <= "\udfff" for c in name)


def _shuttles_own(name):
    return len(name.encode()) > delivery.LONGEST_BRANCH_NAME or name.startswith("refs/")


class TheCheckAgreesWithGit(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repository = os.path.join(self._tmp.name, "repository")
        self.commit = real_place.make_checkout(self.repository)

    def git(self, *arguments):
        return subprocess.run(
            ["git", "-C", self.repository, *arguments],
            env=real_place.environment(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
        )

    def test_the_table_answers_as_git_does_except_for_shuttles_two_rules(self):
        for name, accepted in table.BRANCH_NAMES:
            if _cannot_be_an_argument(name) or _shuttles_own(name):
                continue
            with self.subTest(name=name):
                git_says = self.git("check-ref-format", "--branch", name).returncode == 0
                self.assertEqual(accepted, git_says)

    def test_shuttles_two_rules_refuse_what_git_accepts(self):
        for name in ("a" * 201, "refs/x"):
            with self.subTest(name=name[:20]):
                self.assertIsNotNone(delivery.branch_name_problem(name))
        long_name = "a" * 300
        self.assertEqual(self.git("check-ref-format", "--branch", long_name).returncode, 0)
        made = self.git("update-ref", f"refs/heads/{long_name}", self.commit)
        self.assertNotEqual(made.returncode, 0, "git now writes a 300-character branch")

    def test_each_name_the_table_accepts_can_be_made_a_branch(self):
        for name, accepted in table.BRANCH_NAMES:
            if not accepted or _cannot_be_an_argument(name):
                continue
            with self.subTest(name=name):
                made = self.git("update-ref", f"refs/heads/{name}", self.commit)
                self.assertEqual(made.returncode, 0, made.stderr)
                self.assertEqual(
                    self.git("rev-parse", f"refs/heads/{name}").stdout.strip().decode(), self.commit
                )
                self.git("update-ref", "-d", f"refs/heads/{name}")


if __name__ == "__main__":
    unittest.main()
