"""The command seam: the three refusals a destination can meet at the start, with real git.

The pure table is in tests/by_value/test_delivery.py. Here each refusal is reached by a real
repository the test made, through the real command, in the run form and in the check form: the
run ends `could_not_start` with the named reason and failed step `input_check`, no branch moves,
no reference of Shuttle's is made, and the executor never started (its witness file is not there).
"""

import importlib
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_place = importlib.import_module("rehearsal.real_place")
refusals = importlib.import_module("command.test_refusals")


class TheDestinationAtTheStart(refusals.RealCommand):
    def document(self, **extra):
        return super().document(format_version=5, **extra)

    def heads(self):
        return real_place.git(
            self.place, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads"
        )

    def all_refs(self):
        return real_place.git(self.place, "for-each-ref", "--format=%(refname) %(objectname)")

    def other_branch_ahead(self, name="other"):
        """A branch one commit ahead of the opening commit, with the place left where it was."""
        real_place.git(self.place, "checkout", "-q", "-b", name)
        real_place.write(self.place, "more.txt", "more\n")
        real_place.commit_everything(self.place, "ahead")
        real_place.git(self.place, "checkout", "-q", "main")

    def assert_refused_in_both_forms(self, destination, reason):
        before_heads, before_refs = self.heads(), self.all_refs()
        checked, lines = self.command("check", self.document(destination=destination))
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(lines[-2], f"check: refused: {reason}")
        self.command("run", self.document(destination=destination), name="run.json")
        self.assertEqual(self.ending(self.outcome()), ("could_not_start", reason, "input_check"))
        self.assertFalse(os.path.exists(self.witness), "the executor started")
        self.assertEqual(self.heads(), before_heads)
        self.assertEqual(self.all_refs(), before_refs)
        self.assertNotIn("refs/shuttle/", self.all_refs())

    def test_a_branch_at_another_commit_is_refused(self):
        self.other_branch_ahead()
        self.assert_refused_in_both_forms(
            {"kind": "branch", "branch": "other"}, "destination_branch_not_at_opening_commit"
        )

    def test_a_branch_checked_out_in_a_second_working_copy_is_refused(self):
        real_place.git(self.place, "branch", "taken")
        second = os.path.join(self.root, "second")
        real_place.git(self.place, "worktree", "add", "-q", second, "taken")
        self.assert_refused_in_both_forms(
            {"kind": "branch", "branch": "taken"}, "destination_branch_checked_out"
        )

    def test_the_branch_the_place_itself_has_checked_out_is_refused(self):
        self.assert_refused_in_both_forms(
            {"kind": "branch", "branch": "main"}, "destination_branch_checked_out"
        )

    def test_an_existing_request_id_branch_is_refused_for_a_branch_and_for_the_repository(self):
        real_place.git(self.place, "branch", "shuttle/req-1")
        for destination in ({"kind": "branch", "branch": "fresh"}, {"kind": "repository"}):
            with self.subTest(destination):
                checked, lines = self.command("check", self.document(destination=destination))
                self.assertEqual(lines[-2], "check: refused: request_id_branch_exists")

    def test_a_run_with_such_a_destination_ends_without_starting(self):
        real_place.git(self.place, "branch", "shuttle/req-1")
        self.assert_refused_in_both_forms({"kind": "repository"}, "request_id_branch_exists")

    def test_a_branch_named_shuttle_stops_the_request_id_branch_being_made(self):
        real_place.git(self.place, "branch", "shuttle")
        checked, lines = self.command("check", self.document(destination={"kind": "repository"}))
        self.assertEqual(lines[-2], "check: refused: request_id_branch_exists")

    def test_a_branch_that_is_not_there_and_a_branch_at_the_opening_commit_pass(self):
        real_place.git(self.place, "branch", "level")
        for branch in ("fresh", "level"):
            with self.subTest(branch):
                checked, lines = self.command(
                    "check", self.document(destination={"kind": "branch", "branch": branch})
                )
                self.assertEqual(lines[-2], "check: no refusal found", checked.stdout)

    def test_a_document_without_a_destination_and_one_of_none_pass_with_the_branch_there(self):
        real_place.git(self.place, "branch", "shuttle/req-1")
        for doc in (self.document(), self.document(destination={"kind": "none"})):
            checked, lines = self.command("check", doc)
            self.assertEqual(lines[-2], "check: no refusal found", checked.stdout)

    def test_a_branch_that_is_a_link_to_the_checked_out_branch_is_refused(self):
        real_place.git(self.place, "symbolic-ref", "refs/heads/alias", "refs/heads/main")
        self.assert_refused_in_both_forms(
            {"kind": "branch", "branch": "alias"}, "destination_not_valid"
        )

    def test_a_link_that_leads_nowhere_is_refused_as_a_destination(self):
        real_place.git(self.place, "symbolic-ref", "refs/heads/alias", "refs/heads/nowhere")
        self.assert_refused_in_both_forms(
            {"kind": "branch", "branch": "alias"}, "destination_not_valid"
        )

    def test_a_link_that_leads_nowhere_where_the_request_id_branch_would_go_is_refused(self):
        for link in ("shuttle", "shuttle/req-1"):
            with self.subTest(link):
                real_place.git(
                    self.place, "symbolic-ref", f"refs/heads/{link}", "refs/heads/nowhere"
                )
                checked, lines = self.command(
                    "check", self.document(destination={"kind": "repository"})
                )
                self.assertEqual(lines[-2], "check: refused: request_id_branch_exists")
                real_place.git(self.place, "update-ref", "--no-deref", "-d", f"refs/heads/{link}")

    def test_a_name_of_two_hundred_two_byte_characters_is_refused_as_not_valid(self):
        checked, lines = self.command(
            "check", self.document(destination={"kind": "branch", "branch": "é" * 200})
        )
        self.assertEqual(lines[-2], "check: refused: destination_not_valid")

    def test_a_broken_reference_is_an_error_not_a_pass(self):
        broken = os.path.join(
            real_place.git(self.place, "rev-parse", "--git-common-dir"), "refs", "heads"
        )
        broken = os.path.join(self.place, broken) if not os.path.isabs(broken) else broken
        with open(os.path.join(broken, "shuttle"), "w") as f:
            f.write("not a commit id\n")
        checked, lines = self.command("check", self.document(destination={"kind": "repository"}))
        self.assertNotIn("check: no refusal found", lines)
        self.assertIn("the check could not be completed", checked.stdout + checked.stderr)

    def test_a_hostile_branch_name_is_refused_before_anything_is_read(self):
        before = self.all_refs()
        checked, lines = self.command(
            "check", self.document(destination={"kind": "branch", "branch": "a..b"})
        )
        self.assertEqual(lines[-2], "check: refused: destination_not_valid")
        reason = json.loads(lines[1])["receipt"]["ending"]["reason"]["value"]
        self.assertEqual(reason, "destination_not_valid")
        self.assertEqual(self.all_refs(), before)

    def test_a_document_of_version_four_with_a_destination_is_refused_unknown_field(self):
        doc = self.document(destination={"kind": "none"})
        doc["format_version"] = 4
        checked, lines = self.command("check", doc)
        self.assertEqual(lines[-2], "check: refused: unknown_field")


if __name__ == "__main__":
    unittest.main()
