"""By value, through the whole run on the simulated world: the delivery step.

The choice of the branch is a table in test_delivery.py. Here the step is looked at in a run: the
one write it makes (and the value it must find), what it leaves alone, what the receipt says, and
the run that could not deliver. There is no git in these runs; the world records each call.
"""

import importlib
import os
import sys
import unittest

from shuttle.core import decisions, fixed
from shuttle.core.shapes import LimitPassed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat

PLACE = scenes.PLACE
FILES = {"README": "the place\n"}
NAMED = {"kind": "branch", "branch": "work"}
REPOSITORY = {"kind": "repository"}


def receipt_of(world):
    return flat(scenes.outcome(world)["receipt"])


def a_world(destination=None, changes=True, at_opening=("work",), **program):
    """A run with `destination`, that adds a file to the place when it is waited on unless
    `changes` is false; each branch named in `at_opening` is at the opening commit."""
    extra = {} if destination is None else {"destination": destination}
    doc = scenes.document(**extra)
    world = scenes.scene(doc, **program)
    head = world.make_place(PLACE, FILES)
    for branch in at_opening:
        world.point_branch_at(PLACE, branch, head)
    if changes:
        world.on_call("processes.wait", lambda: world.put_file(f"{PLACE}/made.txt", "made"), nth=1)
    return world


def moved_away(world, branch="work"):
    """The branch is moved to another commit while the executor runs, as another process could."""
    other = world.commit_on_branch(PLACE, "elsewhere")
    world.on_call("processes.wait", lambda: world.point_branch_at(PLACE, branch, other), nth=1)
    return other


class WhatTheStepWrites(unittest.TestCase):
    def test_a_run_that_ended_by_itself_writes_the_named_branch_once_from_the_opening_commit(self):
        world = a_world(NAMED)
        scenes.run_in(world)
        saw = receipt_of(world)["execution"]
        opening = saw["fingerprint_before"]
        closing = saw["fingerprint_after"]
        self.assertNotEqual(opening, closing)
        writes = world.calls("git.update_ref")
        self.assertEqual(len(writes), 1)
        (place, _, reference, new, old, _), _ = writes[0]
        self.assertEqual((place, reference, new, old), (PLACE, "refs/heads/work", closing, opening))
        self.assertEqual(world.places[PLACE]["refs"]["work"], closing)
        self.assertEqual(
            (saw["delivered"], saw["delivery_branch"], saw["delivery_branch_reason"]),
            (closing, "work", "asked_branch"),
        )
        self.assertIsInstance(saw["duration_delivery_seconds"], float)

    def test_a_named_branch_that_is_not_there_is_written_with_the_value_that_means_must_not_exist(
        self,
    ):
        world = a_world(NAMED, at_opening=())
        scenes.run_in(world)
        (((_, _, reference, _, old, _), _),) = world.calls("git.update_ref")
        self.assertEqual((reference, old), ("refs/heads/work", ""))
        self.assertEqual(receipt_of(world)["execution"]["delivery_branch"], "work")

    def test_a_run_that_hits_its_time_limit_leaves_the_named_branch_and_writes_the_request_id_one(
        self,
    ):
        world = a_world(NAMED, times_out=True)
        scenes.run_in(world)
        saw = receipt_of(world)["execution"]
        (((_, _, reference, new, old, _), _),) = world.calls("git.update_ref")
        self.assertEqual(
            (reference, new, old), ("refs/heads/shuttle/inj-1", saw["fingerprint_after"], "")
        )
        self.assertEqual(world.places[PLACE]["refs"]["work"], saw["fingerprint_before"])
        self.assertEqual(
            (saw["delivered"], saw["delivery_branch"], saw["delivery_branch_reason"]),
            (saw["fingerprint_after"], "shuttle/inj-1", "ending_not_ended_by_itself"),
        )

    def test_a_destination_of_the_repository_alone_is_written_to_the_request_id_branch(self):
        world = a_world(REPOSITORY, at_opening=())
        scenes.run_in(world)
        saw = receipt_of(world)["execution"]
        self.assertEqual(
            (saw["delivery_branch"], saw["delivery_branch_reason"]),
            ("shuttle/inj-1", "repository_destination"),
        )


class WhatTheStepLeavesAlone(unittest.TestCase):
    def assert_nothing_delivered(self, world):
        self.assertEqual(world.calls("git.update_ref"), [])
        saw = receipt_of(world)["execution"]
        for field in ("delivered", "delivery_branch", "delivery_branch_reason"):
            self.assertEqual(saw[field], "none", field)

    def test_a_destination_of_none_and_a_request_without_one_write_nothing(self):
        for destination in (None, {"kind": "none"}):
            with self.subTest(destination):
                world = a_world(destination)
                scenes.run_in(world)
                self.assert_nothing_delivered(world)
                self.assertEqual(receipt_of(world)["ending"]["ending"], "ended_by_itself")

    def test_a_run_that_changed_nothing_writes_nothing(self):
        for destination in (NAMED, REPOSITORY):
            with self.subTest(destination):
                world = a_world(destination, changes=False)
                scenes.run_in(world)
                self.assert_nothing_delivered(world)
                self.assertIs(receipt_of(world)["execution"]["changed_nothing"], True)

    def test_a_run_whose_stop_was_not_confirmed_writes_nothing_and_ends_execution_failed(self):
        world = a_world(NAMED, hangs=True, survives_stop=True)
        world.on_call("processes.poll", lambda: world.deliver("SIGINT"), nth=2)
        scenes.run_in(world)
        self.assert_nothing_delivered(world)
        ending = receipt_of(world)["ending"]
        self.assertEqual(ending["ending"], "execution_failed")
        self.assertEqual(ending["reason"], "stop_not_confirmed")

    def test_a_refused_request_writes_nothing(self):
        world = a_world(NAMED, at_opening=())
        world.point_branch_at(PLACE, "shuttle/inj-1", world.places[PLACE]["head"])
        scenes.run_in(world)
        self.assertEqual(receipt_of(world)["ending"]["ending"], "could_not_start")
        self.assertEqual(world.calls("git.update_ref"), [])


class TheWriteGoesThroughTheRecordedRepository(unittest.TestCase):
    def test_the_environment_of_the_write_names_the_repository_the_freeze_was_given(self):
        world = a_world(NAMED)
        scenes.run_in(world)
        (((_, environment, *_), _),) = world.calls("git.update_ref")
        recorded = world.calls("git.freeze")[0][0][1]
        for name in ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE"):
            self.assertTrue(environment.get(name), name)
            self.assertEqual(environment[name], recorded[name], name)


class AWriteThatCannotBeMade(unittest.TestCase):
    def test_a_branch_moved_after_the_run_began_is_not_overwritten_and_the_work_goes_beside_it(
        self,
    ):
        world = a_world(NAMED)
        other = moved_away(world)
        scenes.run_in(world)
        receipt = receipt_of(world)
        saw = receipt["execution"]
        self.assertEqual(world.places[PLACE]["refs"]["work"], other)
        self.assertEqual(world.places[PLACE]["refs"]["shuttle/inj-1"], saw["fingerprint_after"])
        self.assertEqual(
            (saw["delivered"], saw["delivery_branch"], saw["delivery_branch_reason"]),
            (saw["fingerprint_after"], "shuttle/inj-1", "asked_branch_write_failed"),
        )
        self.assertEqual(len(world.calls("git.update_ref")), 2)
        self.assertEqual(receipt["ending"]["ending"], "ended_by_itself")

    def test_a_branch_that_became_a_link_after_the_start_is_not_written_and_the_work_goes_beside_it(
        self,
    ):
        world = a_world(NAMED)
        world.on_call(
            "processes.wait",
            lambda: world.places[PLACE].setdefault("symbolic", []).append("work"),
            nth=1,
        )
        scenes.run_in(world)
        saw = receipt_of(world)["execution"]
        self.assertEqual(world.places[PLACE]["refs"]["work"], saw["fingerprint_before"])
        self.assertEqual(
            (saw["delivery_branch"], saw["delivery_branch_reason"]),
            ("shuttle/inj-1", "asked_branch_write_failed"),
        )

    def assert_the_run_fails_at_delivery(self, world):
        scenes.run_in(world)
        receipt = receipt_of(world)
        ending = receipt["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("execution_failed", "delivery_failed", "delivery"),
        )
        saw = receipt["execution"]
        self.assertNotEqual(saw["fingerprint_after"], "cannot tell")
        self.assertEqual(
            world.refs[f"refs/shuttle/freeze/{scenes.REQUEST_ID}"], saw["fingerprint_after"]
        )
        self.assertEqual(saw["delivered"], "cannot tell")

    def test_a_moved_branch_and_a_branch_named_shuttle_fail_the_run_at_delivery(self):
        world = a_world(NAMED)
        moved_away(world)
        head = world.places[PLACE]["head"]
        world.on_call(
            "processes.wait", lambda: world.point_branch_at(PLACE, "shuttle", head), nth=1
        )
        self.assert_the_run_fails_at_delivery(world)

    def test_a_moved_branch_and_a_repository_that_cannot_be_written_fail_the_run_at_delivery(self):
        world = a_world(NAMED)
        moved_away(world)
        world.on_call("processes.wait", lambda: world.places[PLACE].update(write_fails=True), nth=1)
        self.assert_the_run_fails_at_delivery(world)

    def test_a_time_limit_run_with_no_named_branch_whose_request_id_branch_cannot_be_made_fails(
        self,
    ):
        world = a_world(REPOSITORY, at_opening=(), times_out=True)
        head = world.places[PLACE]["head"]
        world.on_call(
            "processes.wait", lambda: world.point_branch_at(PLACE, "shuttle", head), nth=1
        )
        scenes.run_in(world)
        ending = receipt_of(world)["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("execution_failed", "delivery_failed", "delivery"),
        )

    def test_a_listing_git_cannot_give_leaves_the_named_branch_untried_and_the_work_beside_it(self):
        world = a_world(NAMED)
        world.on_call(
            "processes.wait", lambda: world.places[PLACE].update(refs_unreadable=True), nth=1
        )
        scenes.run_in(world)
        saw = receipt_of(world)["execution"]
        self.assertEqual(
            (saw["delivery_branch"], saw["delivery_branch_reason"]),
            ("shuttle/inj-1", "asked_branch_write_failed"),
        )
        self.assertEqual(len(world.calls("git.update_ref")), 1)


def the_exit_code_of_an_ordinary_delivery_failure():
    world = a_world(NAMED)
    moved_away(world)
    world.on_call("processes.wait", lambda: world.places[PLACE].update(write_fails=True), nth=1)
    return scenes.run_in(world)[0]


class ADeliveryThatRanOutOfTime(unittest.TestCase):
    """`git.branch_tips` call 1 is the start check's, call 2 is delivery's."""

    def assert_the_run_is_not_confirmed(self, world):
        code = scenes.run_in(world)
        whole = scenes.outcome(world)["receipt"]
        receipt = flat(whole)
        ending = receipt["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("execution_failed", "delivery_failed", "delivery"),
        )
        self.assertEqual(code[0], the_exit_code_of_an_ordinary_delivery_failure())
        self.assertEqual(code[0], 2)
        self.assertEqual(decisions.check_receipt(whole), [])
        saw = receipt["execution"]
        for field in ("delivered", "delivery_branch", "delivery_branch_reason"):
            self.assertEqual(saw[field], "cannot tell", field)
        self.assertIsInstance(saw["duration_delivery_seconds"], float)
        self.assertIn(f"within {fixed.DELIVERY_LIMIT_SECONDS:g} seconds", ending["reason_text"])
        self.assertIn("may or may not", ending["reason_text"])
        self.assertEqual(
            world.refs[f"refs/shuttle/freeze/{scenes.REQUEST_ID}"], saw["fingerprint_after"]
        )

    def test_a_write_that_passes_its_limit_is_not_confirmed_and_no_other_branch_is_tried(self):
        world = a_world(NAMED)
        world.will_raise("git.update_ref", LimitPassed("injected"), nth=1)
        self.assert_the_run_is_not_confirmed(world)
        self.assertEqual(len(world.calls("git.update_ref")), 1)

    def test_a_listing_that_passes_its_limit_is_not_confirmed_and_nothing_is_written(self):
        world = a_world(NAMED)
        world.will_raise("git.branch_tips", LimitPassed("injected"), nth=2)
        self.assert_the_run_is_not_confirmed(world)
        self.assertEqual(world.calls("git.update_ref"), [])

    def test_a_delivery_with_no_time_left_makes_no_write(self):
        world = a_world(NAMED)
        world.on_call("git.branch_tips", lambda: setattr(world, "t", world.t + 1000.0), nth=2)
        self.assert_the_run_is_not_confirmed(world)
        self.assertEqual(world.calls("git.update_ref"), [])


class WhatEachGitCallOfDeliveryIsGiven(unittest.TestCase):
    def test_each_git_call_of_delivery_is_given_the_time_left_and_the_start_check_is_given_none(
        self,
    ):
        world = a_world(NAMED)
        scenes.run_in(world)
        listings = world.calls("git.branch_tips")
        self.assertIsNone(listings[0][0][-1])
        self.assertEqual(listings[1][0][-1], fixed.DELIVERY_LIMIT_SECONDS)
        taken = fixed.DELIVERY_LIMIT_SECONDS / 4
        world = a_world(NAMED)
        world.on_call("git.branch_tips", lambda: setattr(world, "t", world.t + taken), nth=2)
        scenes.run_in(world)
        ((write, _),) = world.calls("git.update_ref")
        self.assertEqual(write[-1], fixed.DELIVERY_LIMIT_SECONDS - taken)


class HookNamesForDelivery(unittest.TestCase):
    def world(self):
        world = a_world(NAMED)
        world.places[PLACE]["git_folders"] = ["/repo/.git/worktrees/place", "/repo/.git"]
        return world

    def test_failure_of_either_listing_leaves_all_branches_unwritten(self):
        for nth in (3, 4):
            for error, text in ((OSError, "git did not write"), (LimitPassed, "may or may not")):
                with self.subTest(nth=nth, error=error):
                    world = self.world()
                    world.will_raise("git.configured_hooks", error("listing"), nth=nth)
                    scenes.run_in(world)
                    receipt = receipt_of(world)
                    self.assertEqual(receipt["ending"]["reason"], "delivery_failed")
                    self.assertIn(text, receipt["ending"]["reason_text"])
                    self.assertEqual(receipt["execution"]["delivered"], "cannot tell")
                    self.assertEqual(world.calls("git.update_ref"), [])

    def test_the_second_listing_and_the_write_use_time_left_and_the_second_names_reach_the_write(
        self,
    ):
        world = self.world()
        world.on_call(
            "git.configured_hooks",
            lambda: world.places[PLACE].update(configured_hooks={"/repo/.git": ["common"]}),
            nth=4,
        )
        limit = fixed.DELIVERY_LIMIT_SECONDS
        taken = limit / 4
        world.on_call("git.configured_hooks", lambda: setattr(world, "t", world.t + taken), nth=3)
        scenes.run_in(world)
        calls = world.calls("git.configured_hooks")
        self.assertEqual(len(calls), 4)
        _, _, (first, _), (second, _) = calls
        self.assertEqual(first[1]["GIT_DIR"], "/repo/.git/worktrees/place")
        self.assertEqual(second[1]["GIT_DIR"], "/repo/.git")
        self.assertLessEqual(first[2], limit)
        self.assertEqual(second[2], limit - taken)
        (((_, environment, *_, seconds), _),) = world.calls("git.update_ref")
        self.assertEqual(seconds, limit - taken)
        index = int(environment["GIT_CONFIG_COUNT"]) - 1
        self.assertEqual(environment[f"GIT_CONFIG_KEY_{index}"], "hook.common.enabled")
        self.assertEqual(environment[f"GIT_CONFIG_VALUE_{index}"], "false")

    def test_with_no_seconds_left_delivery_makes_no_second_listing_and_no_write(self):
        world = self.world()
        limit = fixed.DELIVERY_LIMIT_SECONDS
        world.on_call("git.configured_hooks", lambda: setattr(world, "t", world.t + limit), nth=3)
        scenes.run_in(world)
        self.assertEqual(len(world.calls("git.configured_hooks")), 3)
        self.assertEqual(world.calls("git.update_ref"), [])
        ending = receipt_of(world)["ending"]
        self.assertEqual(ending["reason"], "delivery_failed")
        self.assertIn("may or may not", ending["reason_text"])


if __name__ == "__main__":
    unittest.main()
