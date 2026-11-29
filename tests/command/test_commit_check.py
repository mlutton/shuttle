"""The commit-message check, run for real against small git repositories it is given."""

import os
import subprocess
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(REPO, "checks", "commitmsgs.py")
GIT_ENV = {
    "PATH": os.environ["PATH"],
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "HOME": os.devnull,
}
BAD = "Fix\n\nClaude-Session: abc\n"
MIXED = (
    "changes tests/rehearsal/ and files outside it; "
    "split it so the tests/rehearsal/ change is a commit of its own, ahead of the code that needs it"
)
CANNOT = "commit messages: not checked, the commits this branch adds cannot be worked out: "


class CommitCheckTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.work = os.path.join(self.folder, "work")
        self.git("init", "-q", "-b", "main", self.work, cwd=self.folder)

    def git(self, *args, cwd):
        result = subprocess.run(
            ["git", *args], cwd=cwd, env=GIT_ENV, capture_output=True, text=True, timeout=60
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def commit(self, message, repo=None):
        repo = repo or self.work
        self.git("commit", "-q", "--allow-empty", "-m", message, cwd=repo)
        return self.git("rev-parse", "HEAD", cwd=repo)

    def check(self, repo=None, **env):
        full = {"PATH": os.environ["PATH"], **env}
        return subprocess.run(
            ["python3", SCRIPT],
            cwd=repo or self.work,
            env=full,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_a_commit_the_branch_adds_is_refused_by_short_hash_and_rule(self):
        self.commit("first")
        self.git("switch", "-q", "-c", "topic", cwd=self.work)
        bad = self.commit(BAD)
        result = self.check(COMMIT_CHECK_BASE="main")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, f"commit {bad[:7]}: Claude-Session line\n")

    def write(self, path, text="x\n"):
        full = os.path.join(self.work, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as handle:
            handle.write(text)
        self.git("add", path, cwd=self.work)

    def test_a_commit_that_mixes_the_harness_folder_with_other_files_is_refused(self):
        self.commit("first")
        self.git("switch", "-q", "-c", "topic", cwd=self.work)
        self.write("tests/rehearsal/helper.py")
        self.write("shuttle/code.py")
        mixed = self.commit("Add the helper and the code")
        result = self.check(COMMIT_CHECK_BASE="main")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, f"commit {mixed[:7]}: {MIXED}\n")

    def test_the_harness_folder_and_other_files_in_separate_commits_pass(self):
        self.commit("first")
        self.git("switch", "-q", "-c", "topic", cwd=self.work)
        self.write("tests/rehearsal/helper.py")
        self.commit("Add the helper")
        self.write("shuttle/code.py")
        self.commit("Add the code")
        result = self.check(COMMIT_CHECK_BASE="main")
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_a_mixed_commit_already_on_the_base_is_not_checked(self):
        self.write("tests/rehearsal/helper.py")
        self.write("shuttle/code.py")
        self.commit("mixed, long ago")
        self.git("switch", "-q", "-c", "topic", cwd=self.work)
        self.commit("clean")
        result = self.check(COMMIT_CHECK_BASE="main")
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_a_merge_commit_is_not_mixed_but_a_mixed_commit_it_brings_in_is(self):
        self.commit("first")
        self.git("switch", "-q", "-c", "side", cwd=self.work)
        self.write("tests/rehearsal/helper.py")
        self.write("shuttle/code.py")
        mixed = self.commit("Mixed on a side branch")
        self.git("switch", "-q", "-c", "topic", "main", cwd=self.work)
        self.write("docs/note.md")
        self.commit("topic work")
        self.git("merge", "-q", "--no-ff", "-m", "Merge the side branch", "side", cwd=self.work)
        result = self.check(COMMIT_CHECK_BASE="main")
        self.assertEqual(result.stdout, f"commit {mixed[:7]}: {MIXED}\n")

    def test_a_merge_that_changes_both_sides_in_its_own_result_is_refused_by_its_own_hash(self):
        self.write("tests/rehearsal/h.py")
        self.write("shuttle/c.py")
        self.commit("first")
        self.git("switch", "-q", "-c", "topic", cwd=self.work)
        self.commit("topic work")
        self.git("switch", "-q", "-c", "side", "main", cwd=self.work)
        self.write("shuttle/side.py")
        self.commit("side work")
        self.git("switch", "-q", "topic", cwd=self.work)
        self.git("merge", "-q", "--no-commit", "--no-ff", "side", cwd=self.work)
        self.write("tests/rehearsal/h.py", "edited in the merge\n")
        self.write("shuttle/c.py", "edited in the merge\n")
        self.git("commit", "-q", "-m", "Merge the side branch", cwd=self.work)
        merge = self.git("rev-parse", "HEAD", cwd=self.work)
        result = self.check(COMMIT_CHECK_BASE="main")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, f"commit {merge[:7]}: {MIXED}\n")

    def test_a_root_commit_in_the_range_that_mixes_the_two_is_refused(self):
        self.commit("first")
        self.git("switch", "-q", "--orphan", "other", cwd=self.work)
        self.write("tests/rehearsal/h.py")
        self.write("shuttle/c.py")
        root = self.commit("A new root")
        result = self.check(COMMIT_CHECK_BASE="main")
        self.assertEqual(result.stdout, f"commit {root[:7]}: {MIXED}\n")

    def test_files_git_cannot_list_for_a_commit_are_a_failure_saying_so_in_one_line(self):
        self.commit("first")
        self.git("switch", "-q", "-c", "topic", cwd=self.work)
        self.write("shuttle/c.py")
        broken = self.commit("Add the code")
        tree = self.git("rev-parse", f"{broken}^{{tree}}", cwd=self.work)
        loose = os.path.join(self.work, ".git", "objects", tree[:2], tree[2:])
        os.remove(loose)
        result = self.check(COMMIT_CHECK_BASE="main")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stdout,
            "commit files: not checked, git could not list the files a commit in the range changes\n",
        )

    def test_a_folder_that_only_starts_like_the_harness_folder_is_not_it(self):
        self.commit("first")
        self.git("switch", "-q", "-c", "topic", cwd=self.work)
        self.write("tests/rehearsal_notes/a.md")
        self.write("shuttle/code.py")
        self.commit("Add notes and code")
        result = self.check(COMMIT_CHECK_BASE="main")
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_a_commit_already_on_the_base_is_not_checked(self):
        self.commit(BAD)
        self.git("switch", "-q", "-c", "topic", cwd=self.work)
        self.commit("clean")
        result = self.check(COMMIT_CHECK_BASE="main")
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_a_merge_the_hosting_service_made_on_the_base_is_not_the_branchs(self):
        self.commit("first")
        self.git("switch", "-q", "-c", "topic", cwd=self.work)
        self.commit("topic work")
        self.git("switch", "-q", "main", cwd=self.work)
        self.git(
            "merge",
            "-q",
            "--no-ff",
            "-m",
            "Merge pull request #1 from x/topic",
            "topic",
            cwd=self.work,
        )
        result = self.check(COMMIT_CHECK_BASE="main")
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_the_head_comes_from_the_environment_not_from_what_is_checked_out(self):
        self.commit("first")
        self.git("switch", "-q", "-c", "topic", cwd=self.work)
        bad = self.commit(BAD)
        self.git("switch", "-q", "main", cwd=self.work)
        result = self.check(COMMIT_CHECK_BASE="main", COMMIT_CHECK_HEAD=bad)
        self.assertEqual(result.stdout, f"commit {bad[:7]}: Claude-Session line\n")

    def test_the_repository_comes_from_the_environment_for_a_folder_with_no_git_of_its_own(self):
        self.commit("first")
        self.git("switch", "-q", "-c", "topic", cwd=self.work)
        bad = self.commit(BAD)
        bare = os.path.join(self.folder, "copy")
        os.mkdir(bare)
        result = self.check(repo=bare, COMMIT_CHECK_REPO=self.work, COMMIT_CHECK_BASE="main")
        self.assertEqual(result.stdout, f"commit {bad[:7]}: Claude-Session line\n")

    def test_the_base_defaults_to_main_when_there_is_no_origin(self):
        self.commit("first")
        self.git("switch", "-q", "-c", "topic", cwd=self.work)
        self.commit(BAD)
        self.assertEqual(self.check().returncode, 1)

    def test_the_base_is_origin_main_when_both_it_and_main_exist(self):
        self.commit("first")
        clone = os.path.join(self.folder, "clone")
        self.git("clone", "-q", self.work, clone, cwd=self.folder)
        bad = self.commit(BAD, repo=clone)  # main is ahead of origin/main
        result = self.check(repo=clone)
        self.assertEqual(result.stdout, f"commit {bad[:7]}: Claude-Session line\n")

    def test_a_bad_commit_brought_in_by_merging_a_side_branch_is_refused(self):
        self.commit("first")
        self.git("switch", "-q", "-c", "side", cwd=self.work)
        bad = self.commit(BAD)
        self.git("switch", "-q", "-c", "topic", "main", cwd=self.work)
        self.commit("topic work")
        self.git("merge", "-q", "--no-ff", "-m", "Merge the side branch", "side", cwd=self.work)
        result = self.check(COMMIT_CHECK_BASE="main")
        self.assertEqual(result.stdout, f"commit {bad[:7]}: Claude-Session line\n")

    def test_a_folder_with_no_repository_is_a_failure_saying_so_in_one_line(self):
        bare = os.path.join(self.folder, "plain")
        os.mkdir(bare)
        result = self.check(repo=bare, GIT_CEILING_DIRECTORIES=self.folder)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stdout, CANNOT + "there is no git repository to read the commits from\n"
        )

    def test_a_base_that_is_not_in_the_clone_is_a_failure_saying_so_in_one_line(self):
        self.commit("first")
        result = self.check(COMMIT_CHECK_BASE="0" * 40)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, CANNOT + f"the base ({'0' * 40}) is not in this clone\n")

    def test_a_shallow_clone_that_does_not_reach_the_base_is_a_failure_not_a_pass(self):
        self.commit("first")
        base = self.commit("second")
        self.git("switch", "-q", "-c", "topic", cwd=self.work)
        self.commit(BAD)
        shallow = os.path.join(self.folder, "shallow")
        self.git(
            "clone",
            "-q",
            "--depth",
            "1",
            "--branch",
            "topic",
            "file://" + self.work,
            shallow,
            cwd=self.folder,
        )
        self.git("fetch", "-q", "--no-tags", "--depth=1", "origin", base, cwd=shallow)
        result = self.check(repo=shallow, COMMIT_CHECK_BASE=base)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stdout,
            CANNOT + "this clone is shallow and does not reach where the branch left the base\n",
        )


if __name__ == "__main__":
    unittest.main()
