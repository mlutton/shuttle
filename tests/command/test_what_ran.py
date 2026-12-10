"""The command seam: the record's `execution_commit`, through the real command run from a copy of
the package in a scratch repository.

Each test makes the repository as one row of the rule says, runs the command from it with a
document that is refused (so nothing is launched and no boundary is needed), and reads the field
from the record. The decision by value is in tests/by_value/test_place.py.
"""

import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_place = importlib.import_module("rehearsal.real_place")

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CANNOT = {"state": "cannot tell", "value": None}


def at(commit):
    return {"state": "value", "value": commit}


class ACopyOfShuttle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.repo = os.path.join(self.root, "repo")
        self.records = os.path.join(self.root, "records")
        self.place = os.path.join(self.root, "place")
        os.mkdir(self.records)
        real_place.make_checkout(self.place)

    def copy_into(self, folder):
        shutil.copytree(
            os.path.join(REPO, "shuttle"),
            os.path.join(folder, "shuttle"),
            ignore=shutil.ignore_patterns("__pycache__"),
        )

    def a_checkout(self, ignored="__pycache__/\n"):
        """The package at the top of a clean checkout; returns the commit."""
        self.copy_into(self.repo)
        return real_place.make_checkout(self.repo, {".gitignore": ignored, "notes.txt": "n\n"})

    def git(self, *arguments):
        return real_place.git(self.repo, *arguments)

    def record(self, run_from=None, form="check", path=None, **extra):
        """The record the command run from `run_from` gives for a refused document."""
        document = {
            "format_version": 2,
            "request_id": "r-1",
            "records_location": self.records,
            "place": self.place,
            "thread": "t",
            "round": 1,
            "kind": "plain",
            "time_limit_seconds": 30,
            "executor": {
                "name": "command",
                "settings": {"command": "no-such-program-anywhere", "arguments": []},
            },
            **extra,
        }
        given = os.path.join(self.root, "document.json")
        with open(given, "w") as f:
            json.dump(document, f)
        environment = dict(os.environ)
        if path is not None:
            environment["PATH"] = path
        done = subprocess.run(
            [sys.executable, "-B", "-m", "shuttle", form, given],
            cwd=run_from or self.repo,
            env=environment,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if form == "check":
            lines = [line for line in done.stdout.splitlines() if line.startswith("{")]
            self.assertEqual(len(lines), 1, done.stdout + done.stderr)
            return json.loads(lines[0])
        with open(os.path.join(self.records, "r-1.outcome.json")) as f:
            return json.load(f)

    def commit_field(self, record):
        return record["receipt"]["execution"].get("execution_commit", "absent")


class ACleanCheckout(ACopyOfShuttle):
    def test_reads_its_commit_and_leaves_the_index_byte_for_byte(self):
        head = self.a_checkout()
        os.utime(os.path.join(self.repo, "notes.txt"), (1, 1))  # a status would want to refresh
        with open(os.path.join(self.repo, ".git", "index"), "rb") as f:
            before = f.read()
        self.assertEqual(self.commit_field(self.record()), at(head))
        with open(os.path.join(self.repo, ".git", "index"), "rb") as f:
            self.assertEqual(f.read(), before)

    def test_that_is_a_linked_worktree_reads_its_commit(self):
        self.a_checkout()
        linked = os.path.join(self.root, "linked")
        head = real_place.make_linked_checkout(self.repo, linked)
        self.assertEqual(self.commit_field(self.record(run_from=linked)), at(head))

    def test_with_only_ignored_files_added_reads_its_commit(self):
        head = self.a_checkout("__pycache__/\n*.log\n")
        real_place.write(self.repo, "shuttle/made.log", "ignored\n")
        self.assertEqual(self.commit_field(self.record()), at(head))

    def test_is_read_by_a_document_refused_for_an_unknown_field(self):
        head = self.a_checkout()
        record = self.record(surprise=1)
        self.assertEqual(record["receipt"]["ending"]["reason"]["value"], "unknown_field")
        self.assertEqual(self.commit_field(record), at(head))


class AChangedCheckout(ACopyOfShuttle):
    def test_with_a_tracked_file_modified_staged_or_deleted_cannot_tell(self):
        def modified():
            real_place.write(self.repo, "notes.txt", "other\n")

        def staged():
            modified()
            self.git("add", "notes.txt")

        def deleted():
            os.remove(os.path.join(self.repo, "notes.txt"))

        self.a_checkout()
        for change in (modified, staged, deleted):
            with self.subTest(change.__name__):
                change()
                self.assertEqual(self.commit_field(self.record()), CANNOT)
                self.git("reset", "-q", "--hard")

    def test_with_an_untracked_file_that_is_not_ignored_cannot_tell(self):
        self.a_checkout()
        for name in ("loose.txt", "shuttle/core/loose.py"):
            with self.subTest(name):
                made = real_place.write(self.repo, name, "x = 1\n")
                self.assertEqual(self.commit_field(self.record()), CANNOT)
                os.remove(made)

    def test_with_a_path_marked_to_hide_its_changes_cannot_tell(self):
        for mark, unmark in (
            ("--assume-unchanged", "--no-assume-unchanged"),
            ("--skip-worktree", "--no-skip-worktree"),
        ):
            with self.subTest(mark):
                if not os.path.exists(self.repo):
                    self.a_checkout()
                self.git("update-index", mark, "notes.txt")
                self.assertEqual(self.commit_field(self.record()), CANNOT)
                self.git("update-index", unmark, "notes.txt")

    def test_with_a_submodule_cannot_tell(self):
        head = self.a_checkout()
        self.git("update-index", "--add", "--cacheinfo", f"160000,{head},sub")
        os.mkdir(os.path.join(self.repo, "sub"))
        self.git("commit", "-q", "--no-verify", "-m", "a submodule")
        self.assertEqual(self.commit_field(self.record()), CANNOT)


class APackageThatIsNotTheCheckoutsOwn(ACopyOfShuttle):
    def test_committed_below_the_top_cannot_tell(self):
        below = os.path.join(self.repo, "vendor")
        self.copy_into(below)
        real_place.make_checkout(self.repo, {".gitignore": "__pycache__/\n"})
        self.assertEqual(self.commit_field(self.record(run_from=below)), CANNOT)

    def test_in_no_checkout_cannot_tell(self):
        self.copy_into(self.repo)
        self.assertEqual(self.commit_field(self.record()), CANNOT)

    def test_installed_in_an_ignored_folder_of_a_project_cannot_tell(self):
        real_place.make_checkout(self.repo, {".gitignore": "installed/\n__pycache__/\n"})
        installed = os.path.join(self.repo, "installed")
        self.copy_into(installed)
        self.assertEqual(self.commit_field(self.record(run_from=installed)), CANNOT)

    def test_ignored_at_the_top_of_a_project_cannot_tell(self):
        real_place.make_checkout(self.repo, {".gitignore": "shuttle/\n__pycache__/\n"})
        self.copy_into(self.repo)
        self.assertEqual(self.commit_field(self.record()), CANNOT)


class ACheckoutWithAFilter(ACopyOfShuttle):
    def test_cannot_tell_and_the_filter_does_not_run(self):
        self.a_checkout()
        real_place.write(self.repo, ".gitattributes", "notes.txt filter=mark\n")
        real_place.commit_everything(self.repo, "attributes")
        marker = os.path.join(self.root, "marker")
        for which in ("clean", "smudge"):
            self.git("config", f"filter.mark.{which}", f"sh -c 'touch {marker}; cat'")
        os.utime(os.path.join(self.repo, "notes.txt"), (1, 1))  # a status would read it again
        self.assertEqual(self.commit_field(self.record()), CANNOT)
        self.assertFalse(os.path.exists(marker))


class WhenGitCannotSay(ACopyOfShuttle):
    def test_with_no_git_on_the_path_cannot_tell(self):
        self.a_checkout()
        nothing = os.path.join(self.root, "empty")
        os.mkdir(nothing)
        record = self.record(form="run", path=nothing)
        self.assertEqual(self.commit_field(record), CANNOT)

    def test_with_git_failing_cannot_tell(self):
        self.a_checkout()
        with open(os.path.join(self.repo, ".git", "index"), "wb") as f:
            f.write(b"not an index")
        self.assertEqual(self.commit_field(self.record()), CANNOT)

    def test_with_no_commit_cannot_tell(self):
        self.copy_into(self.repo)
        real_place.write(self.repo, ".gitignore", "__pycache__/\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.assertEqual(self.commit_field(self.record()), CANNOT)


if __name__ == "__main__":
    unittest.main()
