"""The command seam: whether the tool made commits, read from a real place with the real git.

The box makes the place's git folders read-only, so no executor started through the command can
make a commit that lands (tests/boundary/test_git_in_the_box.py shows each attempt failing, and
tests/boundary/test_tool_output.py shows the receipt saying so). The case that answers "true"
is therefore tried one step below the command: the shell's two calls (`before` at the opening
fingerprint, `after` once the boundary was seen empty) on a real place, with a commit made in
between by a test that is not inside a box and so can write the git folder, as a place whose git
folder an executor could write would let it.
"""

import importlib
import os
import sys
import tempfile
import unittest

from shuttle.core import place as git_place
from shuttle.shell import own_commits
from shuttle.world import real

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_place = importlib.import_module("rehearsal.real_place")
git = real_place.git


def a_commit_on_the_checked_out_branch(place, main):
    real_place.write(place, "made.txt", "made\n")
    real_place.commit_everything(place, "made by the tool")


def a_commit_on_another_branch(place, main):
    made = git(place, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "made by the tool")
    git(place, "update-ref", "refs/heads/side", made)


def a_commit_on_a_detached_head(place, main):
    git(place, "checkout", "-q", "--detach")
    real_place.commit_everything(place, "detached")


def a_commit_in_the_repository_the_place_was_made_from(place, main):
    real_place.commit_everything(main, "made in the shared repository")


def a_new_tag_on_the_commit_already_there(place, main):
    git(place, "tag", "-a", "-m", "tag", "marker", "HEAD")


def a_branch_deleted_and_another_moved(place, main):
    git(place, "branch", "extra")
    git(place, "branch", "-D", "extra")
    git(place, "branch", "-f", "moved", "HEAD")


def nothing(place, main):
    pass


def a_file_changed_and_not_committed(place, main):
    real_place.write(place, "README", "changed\n")


# (what happens in the place while the executor runs, whether a commit was made)
ROWS = [
    ("a commit on the checked-out branch", a_commit_on_the_checked_out_branch, True),
    ("a commit on another branch", a_commit_on_another_branch, True),
    ("a commit on a detached head", a_commit_on_a_detached_head, True),
    (
        "a commit in the repository the place was made from, seen on a branch the place shares",
        a_commit_in_the_repository_the_place_was_made_from,
        True,
    ),
    (
        "a tag, a deleted branch and a moved one, and no commit",
        a_new_tag_on_the_commit_already_there,
        False,
    ),
    (
        "a branch made and deleted and another made at the same commit",
        a_branch_deleted_and_another_moved,
        False,
    ),
    ("nothing", nothing, False),
    ("a file changed and not committed", a_file_changed_and_not_committed, False),
]


class TheShellsTwoCalls(unittest.TestCase):
    def a_run_on_a_linked_place(self, happens, confirmed=True):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        main = os.path.join(os.path.realpath(tmp.name), "callers-repo")
        real_place.make_checkout(main)
        place = os.path.join(os.path.realpath(tmp.name), "linked")
        real_place.make_linked_checkout(main, place)
        environment = git_place.git_environment(os.environ["PATH"])
        folders = real.OPERATIONS.git.git_folders(place, environment)
        state = {
            "world": real.OPERATIONS,
            "repository": git_place.recorded_repository({"at": place, "git_folders": folders}),
            "facts": {"stop": "confirmed" if confirmed else "not_confirmed"},
        }
        own_commits.before(state)
        happens(place, main)
        return own_commits.after(state)

    def test_each_row(self):
        for label, happens, made in ROWS:
            with self.subTest(label):
                self.assertEqual(
                    self.a_run_on_a_linked_place(happens), {"state": "value", "value": made}
                )

    def test_a_boundary_not_seen_empty_cannot_be_told(self):
        got = self.a_run_on_a_linked_place(a_commit_on_the_checked_out_branch, confirmed=False)
        self.assertEqual(got, {"state": "cannot tell", "value": None})

    def test_a_place_that_cannot_be_read_before_cannot_be_told(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        nowhere = os.path.realpath(tmp.name)  # not a checkout
        state = {
            "world": real.OPERATIONS,
            "repository": {"git_dir": nowhere, "common_dir": nowhere, "work_tree": nowhere},
            "facts": {"stop": "confirmed"},
        }
        own_commits.before(state)
        self.assertIsNone(state["tips_before"])
        self.assertEqual(own_commits.after(state), {"state": "cannot tell", "value": None})


if __name__ == "__main__":
    unittest.main()
