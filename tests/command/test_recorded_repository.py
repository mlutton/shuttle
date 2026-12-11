"""The command seam: which repository Shuttle's git works in, and which places are refused for
where their repository is.

The freeze is run as it is, by `sh`, told where the repository is while the place's `.git` names
another. The refusals are read from the real `check` form. For a place refused because its
repository could be moved from inside it, a `git` put first on the PATH writes down every call:
nothing that reads a commit or a file of the place is made.
"""

import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from shuttle.core import place as git_place

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_run = importlib.import_module("rehearsal.real_run")
real_place = importlib.import_module("rehearsal.real_place")
git = real_place.git

NAMING_THE_FOLDERS = [
    "rev-parse --path-format=absolute --git-dir",
    "rev-parse --path-format=absolute --git-common-dir",
]


class TheFreezeIsToldWhereTheRepositoryIs(unittest.TestCase):
    def test_a_pointer_naming_another_repository_changes_nothing_of_what_the_freeze_does(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = os.path.realpath(tmp.name)
        caller, other = os.path.join(root, "caller"), os.path.join(root, "other")
        real_place.make_checkout(caller)
        real_place.make_checkout(other, {"theirs": "theirs\n"})
        place = os.path.join(root, "place")
        opening = real_place.make_linked_checkout(caller, place)
        own = os.path.realpath(git(place, "rev-parse", "--absolute-git-dir"))
        common = os.path.join(caller, ".git")
        marker = os.path.join(root, "driver-ran")
        git(caller, "config", "filter.mark.clean", f"touch '{marker}'; cat")
        real_place.write(common, "info/attributes", "marked.txt filter=mark\n")
        real_place.write(common, "info/exclude", "left-out.txt\n")
        for name in ("marked.txt", "left-out.txt"):
            real_place.write(place, name, "made\n")
        real_place.write(place, ".git", f"gitdir: {os.path.join(other, '.git')}\n")
        environment = {
            **git_place.git_environment(os.environ["PATH"]),
            "GIT_DIR": own,
            "GIT_COMMON_DIR": common,
            "GIT_WORK_TREE": place,
        }
        reference = "refs/shuttle/freeze/r-1"

        done = subprocess.run(
            ["sh", "-c", git_place.FREEZE_SCRIPT, "sh", place, opening, reference, "frozen"],
            env=environment,
            capture_output=True,
            timeout=60,
        )

        self.assertEqual(done.returncode, 0, done.stderr)
        commit = git(caller, "rev-parse", "--verify", reference)
        self.assertIn(f"commit {commit}\n".encode(), done.stdout)
        self.assertEqual(git(other, "for-each-ref", "refs/shuttle"), "")
        frozen = git(caller, "ls-tree", "-r", "--name-only", commit).split("\n")
        self.assertEqual(sorted(frozen), ["README", "marked.txt"])
        self.assertFalse(os.path.exists(marker))


class WhichPlacesAreRefused(real_run.RealRun):
    def logging_git(self):
        """A folder holding a `git` that writes each call down and passes it on."""
        folder = os.path.join(self.root, "logging-git")
        os.mkdir(folder)
        log = os.path.join(self.root, "git-calls")
        wrapper = os.path.join(folder, "git")
        with open(wrapper, "w") as f:
            f.write(
                f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{log}'\n"
                f"exec '{shutil.which('git')}' \"$@\"\n"
            )
        os.chmod(wrapper, 0o755)
        return folder, log

    def check(self, place):
        """(the check's verdict line, the calls of git it made in the place)."""
        folder, log = self.logging_git()
        doc = self.document(self.script("unused.py", ""))
        doc["place"] = place
        proc = self.start(doc, path_first=folder, form="check")
        stdout, stderr = proc.communicate(timeout=60)
        self.assertEqual((proc.returncode, stderr), (0, ""), stdout)
        in_place = f"-C {os.path.realpath(place)} "
        with open(log) if os.path.exists(log) else open(os.devnull) as f:
            calls = [line[len(in_place) :] for line in f.read().splitlines() if in_place in line]
        return stdout.splitlines()[-2], calls

    def a_checkout(self):
        place = os.path.join(self.root, "a-place")
        real_place.make_checkout(place)
        return place

    def test_a_dot_git_that_is_a_link_is_refused_and_no_git_is_run_in_the_place(self):
        place = self.a_checkout()
        kept = os.path.join(self.root, "kept-outside.git")
        os.rename(os.path.join(place, ".git"), kept)
        os.symlink(kept, os.path.join(place, ".git"))
        verdict, calls = self.check(place)
        self.assertEqual(verdict, "check: refused: place_not_a_git_checkout")
        self.assertEqual(calls, [])

    def test_a_git_folder_inside_the_place_is_refused_and_git_only_names_the_folders(self):
        place = self.a_checkout()
        os.rename(os.path.join(place, ".git"), os.path.join(place, "kept.git"))
        real_place.write(place, ".git", f"gitdir: {os.path.join(place, 'kept.git')}\n")
        verdict, calls = self.check(place)
        self.assertEqual(verdict, "check: refused: place_not_a_git_checkout")
        self.assertEqual(calls, NAMING_THE_FOLDERS)

    def test_a_place_that_is_a_file_is_missing_as_before(self):
        place = real_place.write(self.root, "a-file", "not a folder\n")
        self.assertEqual(self.check(place), ("check: refused: place_missing", []))

    @unittest.skipIf(os.geteuid() == 0, "root enters any folder")
    def test_a_place_that_cannot_be_entered_is_not_a_checkout_as_before(self):
        place = self.a_checkout()
        os.chmod(place, 0o600)
        self.addCleanup(os.chmod, place, 0o700)
        self.assertEqual(self.check(place), ("check: refused: place_not_a_git_checkout", []))

    def assert_passes(self, place):
        verdict, calls = self.check(place)
        self.assertNotIn("refused", verdict)
        self.assertGreater(len(calls), len(NAMING_THE_FOLDERS))  # it was looked at in full

    def test_a_plain_checkout_passes_as_before(self):
        self.assert_passes(self.a_checkout())

    def test_a_linked_working_copy_passes_as_before(self):
        place = os.path.join(self.root, "linked")
        real_place.make_linked_checkout(self.a_checkout(), place)
        self.assert_passes(place)

    def test_a_git_folder_kept_outside_the_place_passes_as_before(self):
        place = self.a_checkout()
        git(place, "init", "-q", f"--separate-git-dir={os.path.join(self.root, 'apart.git')}")
        self.assert_passes(place)


if __name__ == "__main__":
    unittest.main()
