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


class TheFreezeOnlyCreatesTheReference(unittest.TestCase):
    """The freeze script on real git: create if absent, never move, never write through a link."""

    REFERENCE = "refs/shuttle/freeze/r-1"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = os.path.realpath(tmp.name)
        self.caller = os.path.join(root, "caller")
        self.place = os.path.join(root, "place")
        real_place.make_checkout(self.caller)
        self.opening = real_place.make_linked_checkout(self.caller, self.place)
        self.common = os.path.join(self.caller, ".git")

    def git_that_replaces_a_link(self):
        """A folder with a `git` that first deletes a link at the name `update-ref` is given."""
        folder = os.path.join(self.root, "replacing-git")
        os.mkdir(folder)
        real = shutil.which("git")
        with open(os.path.join(folder, "git"), "w", opener=lambda p, f: os.open(p, f, 0o755)) as f:
            f.write(
                '#!/bin/sh\nif [ "$1" = update-ref ] && [ "$2" = --no-deref ]; then\n'
                f"    '{real}' symbolic-ref --delete \"$3\" 2> /dev/null\nfi\n"
                f"exec '{real}' \"$@\"\n"
            )
        return folder

    def freeze(self, path_first=None):
        path = os.environ["PATH"] if path_first is None else f"{path_first}:{os.environ['PATH']}"
        environment = {
            **git_place.git_environment(path),
            "GIT_DIR": os.path.realpath(git(self.place, "rev-parse", "--absolute-git-dir")),
            "GIT_COMMON_DIR": self.common,
            "GIT_WORK_TREE": self.place,
        }
        return subprocess.run(
            [
                "sh",
                "-c",
                git_place.FREEZE_SCRIPT,
                "sh",
                self.place,
                self.opening,
                self.REFERENCE,
                "m",
            ],
            env=environment,
            capture_output=True,
            timeout=60,
        )

    def lead_to(self):
        return git(self.caller, "rev-parse", "--verify", "--quiet", self.REFERENCE, check=False)

    def test_an_absent_reference_is_made(self):
        real_place.write(self.place, "one.txt", "1\n")
        done = self.freeze()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotEqual(self.lead_to(), "")

    def test_a_reference_that_is_there_is_not_moved_and_the_freeze_fails(self):
        real_place.write(self.place, "one.txt", "1\n")
        self.assertEqual(self.freeze().returncode, 0)
        first = self.lead_to()
        real_place.write(self.place, "two.txt", "2\n")
        done = self.freeze()
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.lead_to(), first)

    def test_a_symbolic_reference_at_the_name_is_not_written_through(self):
        git(self.caller, "symbolic-ref", self.REFERENCE, "refs/heads/not-made")
        real_place.write(self.place, "one.txt", "1\n")
        self.assertNotEqual(self.freeze().returncode, 0)
        self.assertEqual(
            git(
                self.caller, "rev-parse", "--verify", "--quiet", "refs/heads/not-made", check=False
            ),
            "",
        )

    def test_a_link_to_a_missing_branch_is_refused_even_by_a_git_that_would_replace_it(self):
        git(self.caller, "symbolic-ref", self.REFERENCE, "refs/heads/not-made")
        real_place.write(self.place, "one.txt", "1\n")
        done = self.freeze(self.git_that_replaces_a_link())
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(git(self.caller, "symbolic-ref", self.REFERENCE), "refs/heads/not-made")
        self.assertEqual(
            git(
                self.caller, "rev-parse", "--verify", "--quiet", "refs/heads/not-made", check=False
            ),
            "",
        )

    def test_a_link_to_a_branch_that_is_there_is_refused_even_by_a_git_that_would_replace_it(self):
        git(self.caller, "branch", "other")
        other = git(self.caller, "rev-parse", "refs/heads/other")
        git(self.caller, "symbolic-ref", self.REFERENCE, "refs/heads/other")
        real_place.write(self.place, "one.txt", "1\n")
        done = self.freeze(self.git_that_replaces_a_link())
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(git(self.caller, "symbolic-ref", self.REFERENCE), "refs/heads/other")
        self.assertEqual(git(self.caller, "rev-parse", "refs/heads/other"), other)

    def test_a_link_at_the_name_and_nothing_changed_makes_no_reference_and_succeeds(self):
        """Pins behaviour that did not change: the link check is only made when a commit is."""
        git(self.caller, "symbolic-ref", self.REFERENCE, "refs/heads/not-made")
        done = self.freeze()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"commit {self.opening}\n".encode(), done.stdout)
        self.assertEqual(git(self.caller, "symbolic-ref", self.REFERENCE), "refs/heads/not-made")

    def test_a_reference_file_git_cannot_read_is_not_replaced_and_the_freeze_fails(self):
        for text in ("garbage\n", ""):
            with self.subTest(text=text):
                real_place.write(self.common, self.REFERENCE, text)
                real_place.write(self.place, "one.txt", "1\n")
                self.assertNotEqual(self.freeze().returncode, 0)
                with open(os.path.join(self.common, self.REFERENCE)) as f:
                    self.assertEqual(f.read(), text)

    def test_files_equal_to_the_opening_commit_make_no_reference_and_succeed(self):
        done = self.freeze()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.lead_to(), "")


class TheCallsOfAPlace(real_run.RealRun):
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

    def calls_in(self, place, log):
        in_place = f"-C {os.path.realpath(place)} "
        with open(log) if os.path.exists(log) else open(os.devnull) as f:
            return [line[len(in_place) :] for line in f.read().splitlines() if in_place in line]

    def check(self, place):
        """(the check's verdict line, the calls of git it made in the place)."""
        folder, log = self.logging_git()
        doc = self.document(self.script("unused.py", ""))
        doc["place"] = place
        proc = self.start(doc, path_first=folder, form="check")
        stdout, stderr = proc.communicate(timeout=60)
        self.assertEqual((proc.returncode, stderr), (0, ""), stdout)
        return stdout.splitlines()[-2], self.calls_in(place, log)

    def a_checkout(self):
        place = os.path.join(self.root, "a-place")
        real_place.make_checkout(place)
        return place


class WhichPlacesAreRefused(TheCallsOfAPlace):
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


def asked_for_status(calls):
    return any(call.split()[0] == "status" for call in calls)


class APlaceWithASubmoduleEntry(TheCallsOfAPlace):
    REFUSED = "check: refused: place_has_nested_repository"

    def an_entry(self, place, name="sub"):
        head = git(place, "rev-parse", "HEAD")
        git(place, "update-index", "--add", "--cacheinfo", f"160000,{head},{name}")
        git(place, "commit", "-q", "--no-verify", "-m", "an entry")
        os.makedirs(os.path.join(place, name))

    def a_repository_at(self, place, name="sub"):
        real_place.make_checkout(os.path.join(place, name))

    def assert_refused_without_status(self, place):
        verdict, calls = self.check(place)
        self.assertEqual(verdict, self.REFUSED)
        self.assertFalse(asked_for_status(calls), calls)

    def test_an_entry_whose_folder_is_empty_is_refused_and_no_status_is_asked(self):
        place = self.a_checkout()
        self.an_entry(place)
        self.assert_refused_without_status(place)

    def test_an_entry_with_a_repository_at_its_path_is_refused_and_no_status_is_asked(self):
        place = self.a_checkout()
        self.an_entry(place)
        self.a_repository_at(place)
        self.assert_refused_without_status(place)

    def test_an_entry_outside_the_cone_of_a_sparse_index_is_refused_and_no_status_is_asked(self):
        place = os.path.join(self.root, "sparse")
        real_place.make_checkout(place, {"kept/a": "a\n", "out/b": "b\n"})
        self.an_entry(place, "out/sub")
        os.rmdir(os.path.join(place, "out", "sub"))
        git(place, "sparse-checkout", "set", "--cone", "--sparse-index", "kept")
        self.assertFalse(os.path.exists(os.path.join(place, "out")))
        self.assert_refused_without_status(place)

    def test_the_run_refuses_the_same_place_and_asks_for_no_status(self):
        self.an_entry(self.place)
        self.a_repository_at(self.place)
        folder, log = self.logging_git()
        doc = self.document(self.script("unused.py", ""))
        code, stdout, stderr = self.run_to_the_end(doc, path_first=folder)
        ending = self.outcome()["receipt"]["ending"]
        self.assertEqual(
            (ending["reason"]["value"], ending["failed_step"]["value"]),
            ("place_has_nested_repository", "input_check"),
            (code, stdout, stderr),
        )
        self.assertFalse(asked_for_status(self.calls_in(self.place, log)))

    def test_a_filter_attribute_is_still_named_first_unchanged_behaviour(self):
        place = os.path.join(self.root, "attributed")
        real_place.make_checkout(place, {".gitattributes": "a filter=anything\n", "a": "a\n"})
        self.an_entry(place)
        verdict, calls = self.check(place)
        self.assertEqual(verdict, "check: refused: place_has_filter_attribute")
        self.assertFalse(asked_for_status(calls), calls)

    def assert_looked_at_in_full(self, place, expected):
        verdict, calls = self.check(place)
        self.assertEqual(verdict, expected)
        self.assertTrue(asked_for_status(calls), calls)

    def test_a_gitmodules_file_with_no_entry_passes_unchanged_behaviour(self):
        place = os.path.join(self.root, "listed")
        real_place.make_checkout(place, {".gitmodules": '[submodule "x"]\n\tpath = x\n'})
        self.assert_looked_at_in_full(place, "check: no refusal found")

    def test_an_entry_removed_from_the_index_only_is_uncommitted_unchanged_behaviour(self):
        place = self.a_checkout()
        self.an_entry(place)
        git(place, "rm", "-q", "--cached", "sub")
        self.assert_looked_at_in_full(place, "check: refused: place_has_uncommitted_changes")

    def test_a_repository_where_the_entry_was_removed_is_nested_unchanged_behaviour(self):
        place = self.a_checkout()
        self.an_entry(place)
        git(place, "rm", "-q", "--cached", "sub")
        self.a_repository_at(place)
        self.assert_looked_at_in_full(place, self.REFUSED)

    def test_an_executable_file_and_a_link_pass_unchanged_behaviour(self):
        place = self.a_checkout()
        os.chmod(real_place.write(place, "tool", "#!/bin/sh\n"), 0o755)
        os.symlink("README", os.path.join(place, "link"))
        real_place.commit_everything(place)
        modes = {line.split()[0] for line in git(place, "ls-files", "-s").splitlines()}
        self.assertEqual(modes, {"100644", "100755", "120000"})
        self.assert_looked_at_in_full(place, "check: no refusal found")


if __name__ == "__main__":
    unittest.main()
