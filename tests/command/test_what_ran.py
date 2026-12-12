"""The command seam: the record's `execution_commit`, through the real command run from a copy of
the package in a scratch repository.

The document each test gives is refused, so nothing is launched and no boundary is needed. The
decision by value is in tests/by_value/test_place.py.

Also the identity of a program file, read with the real operations and judged by the same
comparison a call's start makes (`TheProgramFileAtACallsStart`): the answer for each way a file
can be changed or lost between the check's look and a call. The decision by value is in
tests/by_value/test_program_not_confirmed.py.
"""

import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from shuttle.core import program_held
from shuttle.world import boundary as real_boundary
from shuttle.world import files as real_files

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_place = importlib.import_module("rehearsal.real_place")
caller_environment = importlib.import_module("rehearsal.caller_environment").caller_environment

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CANNOT = {"state": "cannot tell", "value": None}


def at(commit):
    return {"state": "value", "value": commit}


class ACopyOfShuttle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.caller_home = os.path.join(self.root, "caller-home")
        os.mkdir(self.caller_home)
        self.temporary = os.path.join(self.root, "temporary")
        os.mkdir(self.temporary)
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
            "format_version": 3,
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
        overrides = None if path is None else {"PATH": path}
        done = subprocess.run(
            [sys.executable, "-B", "-m", "shuttle", form, given],
            cwd=run_from or self.repo,
            env=caller_environment(
                os.environ, self.caller_home, self.temporary, overrides=overrides
            ),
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


def looked_at(found):
    """The look the check makes at a program found at `found`, with the real operations."""
    leads_to = real_boundary.resolve(found)
    return {
        "returned": True,
        "found_at": found,
        "resolves_to": leads_to,
        "identity": real_files.identity(leads_to),
    }


def refusal_now(held):
    """What a call's start answers, looking at the found path again with the real operations."""
    leads_to = real_boundary.resolve(held["found_at"])
    return program_held.refusal(held, leads_to, real_files.identity(leads_to))


class TheProgramFileAtACallsStart(unittest.TestCase):
    """Two changes close together can carry the same change time on some kernels, so before the
    first look the test rewrites a probe file until the probe's change time is later than the
    fixture's: every change a case makes afterwards is made at a later change time."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.bin = os.path.join(self.root, "bin")
        os.mkdir(self.bin)
        self.tool = os.path.join(self.bin, "tool")
        self.write(self.tool, "#!/bin/sh\necho one\n", 0o755)

    def write(self, path, text, mode=None):
        with open(path, "w") as f:
            f.write(text)
        if mode is not None:
            os.chmod(path, mode)

    def later_change_time_than(self, path):
        probe = os.path.join(self.root, "probe")
        fixture = os.stat(path).st_ctime_ns
        for number in range(200000):
            self.write(probe, str(number))
            if os.stat(probe).st_ctime_ns > fixture:
                return
        self.fail("the clock for change times did not move")

    def look(self, found=None):
        self.later_change_time_than(found or self.tool)
        return looked_at(found or self.tool)

    def test_an_untouched_file_starts(self):
        held = self.look()
        self.assertIsInstance(held["identity"], str)
        self.assertIsNone(refusal_now(held))

    def test_a_link_retargeted_and_put_back_starts(self):
        other = os.path.join(self.bin, "other")
        self.write(other, "#!/bin/sh\necho two\n", 0o755)
        link = os.path.join(self.root, "link")
        os.symlink(self.tool, link)
        held = self.look(link)
        os.remove(link)
        os.symlink(other, link)
        self.assertEqual(refusal_now(held), program_held.DIFFERS)  # while it leads elsewhere
        os.remove(link)
        os.symlink(self.tool, link)
        self.assertIsNone(refusal_now(held))

    def test_another_file_renamed_over_it_is_refused(self):
        held = self.look()
        other = os.path.join(self.bin, "other")
        self.write(other, "#!/bin/sh\necho one\n", 0o755)  # the same bytes, another file
        os.rename(other, self.tool)
        self.assertEqual(refusal_now(held), program_held.DIFFERS)

    def test_a_file_rewritten_in_place_is_refused(self):
        held = self.look()
        self.write(self.tool, "#!/bin/sh\necho two\n")
        self.assertEqual(refusal_now(held), program_held.DIFFERS)

    def test_a_file_rewritten_with_its_modification_time_put_back_is_refused(self):
        before = os.stat(self.tool)
        held = self.look()
        self.write(self.tool, "#!/bin/sh\necho two\n")  # the same size
        os.utime(self.tool, ns=(before.st_atime_ns, before.st_mtime_ns))
        after = os.stat(self.tool)
        self.assertEqual((after.st_size, after.st_mtime_ns), (before.st_size, before.st_mtime_ns))
        self.assertEqual(refusal_now(held), program_held.DIFFERS)

    def test_a_changed_mode_is_refused(self):
        held = self.look()
        os.chmod(self.tool, 0o700)
        self.assertEqual(refusal_now(held), program_held.DIFFERS)

    def test_a_hard_link_added_elsewhere_is_refused(self):
        held = self.look()
        os.link(self.tool, os.path.join(self.root, "elsewhere"))
        self.assertEqual(refusal_now(held), program_held.DIFFERS)

    def test_a_hard_link_removed_elsewhere_is_refused(self):
        elsewhere = os.path.join(self.root, "elsewhere")
        os.link(self.tool, elsewhere)
        held = self.look()
        os.remove(elsewhere)
        self.assertEqual(refusal_now(held), program_held.DIFFERS)

    def test_the_found_link_retargeted_is_refused(self):
        other = os.path.join(self.bin, "other")
        self.write(other, "#!/bin/sh\necho two\n", 0o755)
        link = os.path.join(self.root, "link")
        os.symlink(self.tool, link)
        held = self.look(link)
        os.remove(link)
        os.symlink(other, link)
        self.assertEqual(refusal_now(held), program_held.DIFFERS)

    def test_a_folder_on_the_path_replaced_by_a_link_is_refused_though_it_is_the_same_file(self):
        held = self.look()
        moved = os.path.join(self.root, "moved")
        os.rename(self.bin, moved)
        os.symlink(moved, self.bin)
        self.assertEqual(real_files.identity(self.tool), held["identity"])  # the very same file
        self.assertEqual(refusal_now(held), program_held.DIFFERS)

    def test_a_file_removed_is_refused_as_unknown(self):
        held = self.look()
        os.remove(self.tool)
        self.assertEqual(refusal_now(held), program_held.UNKNOWN)

    def test_a_link_that_leads_nowhere_is_refused_as_unknown(self):
        link = os.path.join(self.root, "link")
        os.symlink(self.tool, link)
        held = self.look(link)
        os.remove(self.tool)
        self.assertEqual(refusal_now(held), program_held.UNKNOWN)

    def test_a_file_that_cannot_be_looked_at_now_is_refused_as_unknown(self):
        if os.geteuid() == 0:
            self.skipTest("a folder with no search permission does not stop this user")
        held = self.look()
        os.chmod(self.bin, 0)
        self.addCleanup(os.chmod, self.bin, 0o755)
        self.assertEqual(refusal_now(held), program_held.UNKNOWN)

    def test_a_file_that_could_not_be_looked_at_by_the_check_is_never_started(self):
        if os.geteuid() == 0:
            self.skipTest("a folder with no search permission does not stop this user")
        os.chmod(self.bin, 0)
        held = {
            "returned": True,
            "found_at": self.tool,
            "resolves_to": self.tool,
            "identity": real_files.identity(self.tool),
        }
        self.assertIsNone(held["identity"])
        os.chmod(self.bin, 0o755)
        self.assertEqual(refusal_now(held), program_held.UNKNOWN)  # readable now: still refused


if __name__ == "__main__":
    unittest.main()
