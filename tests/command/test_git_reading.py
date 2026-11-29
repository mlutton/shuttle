"""The command seam: the two ways the real git operations read a place's references.

`ref_tips` and `commits_beyond` run the real git on a checkout the test makes. Each case makes a
change a tool could make to the place's history, and says what the pair of calls answers: the
count of commits the place reaches now that it did not at the tips taken before.
"""

import importlib
import os
import sys
import tempfile
import unittest

from shuttle.core import place
from shuttle.world import git as real_git

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_place = importlib.import_module("rehearsal.real_place")
git = real_place.git


def commit_on_a_side_branch(folder):
    git(folder, "checkout", "-q", "-b", "side")
    real_place.commit_everything(folder, "on the side")
    git(folder, "checkout", "-q", "main")


def commit_on_a_detached_head(folder):
    git(folder, "checkout", "-q", "--detach")
    real_place.commit_everything(folder, "detached")


def commit_on_the_checked_out_branch(folder):
    real_place.commit_everything(folder, "on main")


def commit_under_a_ref_of_its_own(folder):
    git(folder, "update-ref", "refs/custom/x", git(folder, "commit-tree", "HEAD^{tree}", "-m", "x"))


def commit_under_a_tag(folder):
    commit = git(folder, "commit-tree", "HEAD^{tree}", "-m", "tagged")
    git(folder, "tag", "-a", "-m", "tag", "tagged", commit)


def move_a_branch_to_an_old_commit(folder):
    git(folder, "branch", "old", "HEAD")
    commit_on_the_checked_out_branch(folder)
    git(folder, "branch", "-f", "old", "HEAD")


def delete_a_branch(folder):
    git(folder, "branch", "gone", "HEAD")
    git(folder, "branch", "-D", "gone")


def freeze_reference_is_made(folder):
    git(
        folder,
        "update-ref",
        "refs/shuttle/freeze/r-1",
        git(folder, "commit-tree", "HEAD^{tree}", "-m", "freeze"),
    )


def tag_a_tree(folder):
    git(folder, "tag", "-a", "-m", "tree", "of-a-tree", "HEAD^{tree}")


def nothing(folder):
    pass


# (label, what is done to the place after the tips were taken, commits it reaches that it did not)
CASES = [
    ("nothing is done", nothing, 0),
    ("a commit on the checked-out branch", commit_on_the_checked_out_branch, 1),
    ("a commit on a branch that is not checked out", commit_on_a_side_branch, 1),
    ("a commit on a detached head", commit_on_a_detached_head, 1),
    ("a commit under a reference of no branch or tag name", commit_under_a_ref_of_its_own, 1),
    ("a commit under an annotated tag", commit_under_a_tag, 1),
    ("a branch moved onto a commit already there", move_a_branch_to_an_old_commit, 1),
    ("a branch deleted", delete_a_branch, 0),
    ("Shuttle's own freeze reference made", freeze_reference_is_made, 0),
    ("a tag on a tree", tag_a_tree, 0),
]


def environment():
    return place.git_environment(os.environ["PATH"])


class ReadingTheReferences(unittest.TestCase):
    def a_place(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = os.path.join(os.path.realpath(tmp.name), "place")
        real_place.make_checkout(folder)
        return folder

    def test_each_change_to_the_history_counts_as_commits_or_not(self):
        for label, make, expected in CASES:
            with self.subTest(label):
                folder = self.a_place()
                tips = real_git.ref_tips(folder, environment())
                make(folder)
                self.assertEqual(real_git.commits_beyond(folder, environment(), tips), expected)

    def test_a_branch_moved_back_to_a_commit_already_reached_adds_no_commit(self):
        folder = self.a_place()
        commit_on_the_checked_out_branch(folder)
        tips = real_git.ref_tips(folder, environment())
        git(folder, "branch", "-f", "behind", "HEAD~1")
        git(folder, "checkout", "-q", "behind")
        self.assertEqual(real_git.commits_beyond(folder, environment(), tips), 0)

    def test_an_annotated_tag_on_a_commit_no_branch_reaches_is_a_tip_before_the_run(self):
        folder = self.a_place()
        unreached = git(folder, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "unreached")
        git(folder, "tag", "-a", "-m", "tag", "holds-it", unreached)
        tips = real_git.ref_tips(folder, environment())
        self.assertIn(unreached, tips)
        self.assertEqual(real_git.commits_beyond(folder, environment(), tips), 0)

    def test_a_detached_head_on_a_commit_no_branch_reaches_is_a_tip_before_the_run(self):
        folder = self.a_place()
        git(folder, "checkout", "-q", "--detach")
        unreached = real_place.commit_everything(folder, "unreached")
        tips = real_git.ref_tips(folder, environment())
        self.assertIn(unreached, tips)
        self.assertEqual(real_git.commits_beyond(folder, environment(), tips), 0)

    def test_a_reset_that_drops_a_commit_adds_none(self):
        folder = self.a_place()
        commit_on_the_checked_out_branch(folder)
        tips = real_git.ref_tips(folder, environment())
        git(folder, "reset", "-q", "--hard", "HEAD~1")
        self.assertEqual(real_git.commits_beyond(folder, environment(), tips), 0)

    def test_the_tips_hold_each_reference_once_the_checkout_and_no_shuttle_reference(self):
        folder = self.a_place()
        head = git(folder, "rev-parse", "HEAD")
        git(folder, "branch", "same")
        git(folder, "tag", "-a", "-m", "t", "chain", "HEAD")
        git(folder, "tag", "-a", "-m", "t", "chain-of-chain", "chain")
        tag_a_tree(folder)
        freeze_reference_is_made(folder)
        self.assertEqual(real_git.ref_tips(folder, environment()), [head])

    def test_a_tip_the_repository_no_longer_has_cannot_be_counted_from(self):
        folder = self.a_place()
        with self.assertRaises(OSError):
            real_git.commits_beyond(folder, environment(), ["c" * 40])

    def test_a_tip_that_is_not_a_commit_id_is_refused(self):
        folder = self.a_place()
        with self.assertRaises(ValueError):
            real_git.commits_beyond(folder, environment(), ["--all"])

    def test_a_folder_that_is_not_a_checkout_cannot_be_read(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with self.assertRaises(OSError):
            real_git.ref_tips(os.path.realpath(tmp.name), environment())


if __name__ == "__main__":
    unittest.main()
