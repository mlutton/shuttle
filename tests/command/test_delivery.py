"""The command seam: the delivery step, through the real command with real git.

Each test makes a real repository with a linked working copy for the place (the shape a place
has), runs the real command on a script in the real boundary, and reads what a caller can see: the
outcome record and the repository's branches. A test that needs the repository to change while the
executor runs holds the script on a pipe, changes the repository from outside the box, then lets
the script go on. The choice of branch is a table in tests/by_value/test_delivery.py; the run on
the simulated world is in tests/by_value/test_delivery_step.py.
"""

import contextlib
import importlib
import os
import select
import signal
import stat
import sys
import tempfile
import unittest

from shuttle.core import place as git_place
from shuttle.core.shapes import LimitPassed
from shuttle.world import git as world_git

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_place = importlib.import_module("rehearsal.real_place")
fingerprints = importlib.import_module("command.test_fingerprints")
flat = importlib.import_module("rehearsal.receipts").flat

# Writes a file in the place and ends.
MAKES_A_FILE = """
import os, sys
open(os.path.join(sys.argv[1], "made.txt"), "w").write("made\\n")
"""

# Writes a file, then waits for the test: it opens the go pipe before it says it is up, since a
# byte written to a pipe nobody has open is lost.
MAKES_A_FILE_AND_WAITS = """
import os, sys
place, up, go = sys.argv[1], sys.argv[2], sys.argv[3]
descriptor = os.open(go, os.O_RDWR)
open(os.path.join(place, "made.txt"), "w").write("made\\n")
open(up, "w").write("u")
os.read(descriptor, 1)
"""

# Writes a file and then never ends (the run's time limit does).
MAKES_A_FILE_AND_HANGS = """
import os, sys, time
open(os.path.join(sys.argv[1], "made.txt"), "w").write("made\\n")
time.sleep(600)
"""

# Writes a file and waits, as above, for a run that hits its time limit after the test has made
# its change.
MAKES_A_FILE_SAYS_IT_IS_UP_AND_HANGS = """
import os, sys, time
open(os.path.join(sys.argv[1], "made.txt"), "w").write("made\\n")
open(sys.argv[2], "w").write("u")
time.sleep(600)
"""


class DeliveryCase(fingerprints.FingerprintCase):
    def setUp(self):
        super().setUp()
        self.start_commit = self.head

    def request(self, script_text, destination=None, arguments=(), limit=60):
        doc = self.document(self.script("script.py", script_text), [self.place, *arguments])
        doc["limit"] = None
        del doc["limit"]
        doc["time_limit_seconds"] = limit
        if destination is not None:
            doc["destination"] = destination
        return doc

    def branches(self):
        lines = self.git(
            "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads", where=self.main
        )
        return dict(line.split(" ") for line in lines.splitlines())

    def finish(self, proc, code=0):
        """The command's end: 0 for a run that ended by itself and 2 for any other ending."""
        stdout, stderr = proc.communicate(timeout=120)
        self.assertEqual((proc.returncode, stderr), (code, ""), stdout)

    def run_with_the_repository_changed_meanwhile(self, doc, change, code=0):
        """The run, with `change()` made in the repository after the script said it is up and
        before it is let go."""
        up, go = doc["executor"]["settings"]["arguments"][-2:]
        proc = self.start(doc)
        said = os.open(up, os.O_RDWR)
        ended = os.pidfd_open(proc.pid)
        try:
            ready, _, _ = select.select([said, ended], [], [])
            if said not in ready:
                stdout, stderr = proc.communicate(timeout=120)
                self.fail(f"the command ended before the script was up: {stdout!r} {stderr!r}")
        finally:
            os.close(said)
            os.close(ended)
        change()
        let_go = os.open(go, os.O_RDWR)
        os.write(let_go, b"g")
        os.close(let_go)
        self.finish(proc, code)

    def moved_commit(self):
        """A commit that is not the opening one, made on no branch."""
        return self.git(
            "commit-tree",
            f"{self.start_commit}^{{tree}}",
            "-p",
            self.start_commit,
            "-m",
            "elsewhere",
        )

    def fields(self):
        return flat(self.outcome()["receipt"])

    def assert_the_commit_is_the_closing_one_and_only_that(self, branch, opening):
        saw = self.fields()["execution"]
        tip = self.branches()[branch]
        self.assertEqual(tip, saw["fingerprint_after"])
        self.assertEqual(
            self.git("rev-list", "--count", f"{opening}..{branch}", where=self.main), "1"
        )
        self.assertEqual(
            self.git("rev-parse", f"{branch}^", where=self.main), saw["fingerprint_before"]
        )
        return saw


class ARunThatEndedByItself(DeliveryCase):
    def test_a_named_branch_at_the_opening_commit_gets_one_commit_made_by_shuttle(self):
        self.git("branch", "work", where=self.main)
        self.finish(self.start(self.request(MAKES_A_FILE, {"kind": "branch", "branch": "work"})))
        saw = self.assert_the_commit_is_the_closing_one_and_only_that("work", self.start_commit)
        self.assertEqual(saw["fingerprint_before"], self.start_commit)
        self.assertEqual(
            self.git("log", "-1", "--format=%an|%ae|%cn|%ce", "work", where=self.main),
            "Shuttle||Shuttle|",
        )
        message = self.git("log", "-1", "--format=%B", "work", where=self.main).splitlines()
        self.assertEqual(message[1:], ['request: "r-1"', 'thread: "t"', "round: 1"])
        self.assertEqual(
            (saw["delivered"], saw["delivery_branch"], saw["delivery_branch_reason"]),
            (saw["fingerprint_after"], "work", "asked_branch"),
        )
        self.assertEqual(self.fields()["ending"]["ending"], "ended_by_itself")
        self.assertEqual(self.git("show", "work:made.txt", where=self.main), "made")

    def test_a_named_branch_that_is_not_there_is_made(self):
        self.finish(self.start(self.request(MAKES_A_FILE, {"kind": "branch", "branch": "fresh"})))
        saw = self.assert_the_commit_is_the_closing_one_and_only_that("fresh", self.start_commit)
        self.assertEqual(saw["delivery_branch_reason"], "asked_branch")

    def test_a_destination_of_the_repository_alone_makes_the_request_id_branch(self):
        self.finish(self.start(self.request(MAKES_A_FILE, {"kind": "repository"})))
        saw = self.assert_the_commit_is_the_closing_one_and_only_that(
            "shuttle/r-1", self.start_commit
        )
        self.assertEqual(
            (saw["delivery_branch"], saw["delivery_branch_reason"]),
            ("shuttle/r-1", "repository_destination"),
        )

    def test_the_branch_is_found_in_the_recorded_repository_and_the_place_still_names_it(self):
        self.git("branch", "work", where=self.main)
        self.finish(self.start(self.request(MAKES_A_FILE, {"kind": "branch", "branch": "work"})))
        common = self.git("rev-parse", "--path-format=absolute", "--git-common-dir")
        listed = self.git(
            "--git-dir", common, "for-each-ref", "--format=%(refname)", "refs/heads/work"
        )
        self.assertEqual(listed, "refs/heads/work")
        self.assertEqual(self.git("rev-parse", "work"), self.branches()["work"])


class ARunThatDeliversNothing(DeliveryCase):
    def assert_no_branch_moved(self, doc, expected_ending):
        before = self.branches()
        self.finish(self.start(doc), 0)
        self.assertEqual(self.branches(), before)
        self.assertEqual(
            self.git("for-each-ref", "--format=%(refname)", "refs/shuttle", where=self.main).count(
                "refs/shuttle/freeze"
            ),
            expected_ending,
        )
        saw = self.fields()["execution"]
        for field in ("delivered", "delivery_branch", "delivery_branch_reason"):
            self.assertEqual(saw[field], "none", field)

    def test_a_destination_of_none_delivers_nothing(self):
        self.assert_no_branch_moved(self.request(MAKES_A_FILE, {"kind": "none"}), 1)

    def test_a_request_without_a_destination_delivers_nothing(self):
        self.assert_no_branch_moved(self.request(MAKES_A_FILE), 1)

    def test_a_run_that_changed_nothing_delivers_nothing(self):
        self.git("branch", "work", where=self.main)
        self.assert_no_branch_moved(self.request("pass\n", {"kind": "branch", "branch": "work"}), 0)

    def test_a_refused_request_delivers_nothing_and_moves_no_branch(self):
        self.git("branch", "shuttle/r-1", where=self.main)
        before = self.branches()
        proc = self.start(self.request(MAKES_A_FILE, {"kind": "repository"}))
        self.finish(proc, 2)
        self.assertEqual(self.branches(), before)
        ending = self.fields()["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"]), ("could_not_start", "request_id_branch_exists")
        )
        self.assertEqual(self.fields()["execution"]["delivered"], "none")


class ARunThatHitItsTimeLimit(DeliveryCase):
    def test_the_named_branch_is_left_and_the_work_is_on_the_request_id_branch(self):
        self.git("branch", "work", where=self.main)
        self.finish(
            self.start(
                self.request(MAKES_A_FILE_AND_HANGS, {"kind": "branch", "branch": "work"}, limit=3)
            ),
            2,
        )
        self.assertEqual(self.branches()["work"], self.start_commit)
        saw = self.assert_the_commit_is_the_closing_one_and_only_that(
            "shuttle/r-1", self.start_commit
        )
        self.assertEqual(self.fields()["ending"]["ending"], "time_limit")
        self.assertEqual(
            (saw["delivery_branch"], saw["delivery_branch_reason"]),
            ("shuttle/r-1", "ending_not_ended_by_itself"),
        )


class ABranchThatMovedAfterTheRunBegan(DeliveryCase):
    def holding(self, destination):
        up, go = self.pipe("up"), self.pipe("go")
        return self.request(MAKES_A_FILE_AND_WAITS, destination, [up, go])

    def test_is_where_the_test_put_it_and_the_work_goes_beside_it(self):
        self.git("branch", "work", where=self.main)
        moved = self.moved_commit()
        self.run_with_the_repository_changed_meanwhile(
            self.holding({"kind": "branch", "branch": "work"}),
            lambda: self.git("update-ref", "refs/heads/work", moved, where=self.main),
        )
        self.assertEqual(self.branches()["work"], moved)
        saw = self.assert_the_commit_is_the_closing_one_and_only_that(
            "shuttle/r-1", self.start_commit
        )
        self.assertEqual(
            (saw["delivery_branch"], saw["delivery_branch_reason"]),
            ("shuttle/r-1", "asked_branch_write_failed"),
        )
        self.assertEqual(self.fields()["ending"]["ending"], "ended_by_itself")

    def test_a_branch_made_by_another_process_after_the_start_is_not_overwritten(self):
        moved = self.moved_commit()
        self.run_with_the_repository_changed_meanwhile(
            self.holding({"kind": "branch", "branch": "fresh"}),
            lambda: self.git("update-ref", "refs/heads/fresh", moved, where=self.main),
        )
        self.assertEqual(self.branches()["fresh"], moved)
        saw = self.fields()["execution"]
        self.assertEqual(saw["delivery_branch_reason"], "asked_branch_write_failed")


class AWriteThatFailsEverywhere(DeliveryCase):
    def make_the_request_id_branch_impossible(self):
        self.git("branch", "shuttle", where=self.main)

    def assert_failed_at_delivery(self):
        receipt = self.fields()
        ending = receipt["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("execution_failed", "delivery_failed", "delivery"),
        )
        saw = receipt["execution"]
        self.assertRegex(saw["fingerprint_after"], "^[0-9a-f]{40}$")
        self.assertEqual(
            self.git("rev-parse", "refs/shuttle/freeze/r-1", where=self.main),
            saw["fingerprint_after"],
        )
        self.assertEqual(saw["delivered"], "cannot tell")

    def test_a_moved_branch_and_a_request_id_branch_that_cannot_be_made(self):
        self.git("branch", "work", where=self.main)
        moved = self.moved_commit()

        def change():
            self.git("update-ref", "refs/heads/work", moved, where=self.main)
            self.make_the_request_id_branch_impossible()

        up, go = self.pipe("up"), self.pipe("go")
        doc = self.request(MAKES_A_FILE_AND_WAITS, {"kind": "branch", "branch": "work"}, [up, go])
        self.run_with_the_repository_changed_meanwhile(doc, change, 2)
        self.assertEqual(self.branches()["work"], moved)
        self.assert_failed_at_delivery()

    def test_a_time_limit_run_with_no_named_branch_whose_request_id_branch_cannot_be_made(self):
        up = self.pipe("up")
        doc = self.request(
            MAKES_A_FILE_SAYS_IT_IS_UP_AND_HANGS, {"kind": "repository"}, [up], limit=5
        )
        proc = self.start(doc)
        said = os.open(up, os.O_RDWR)
        try:
            select.select([said], [], [], 60)
        finally:
            os.close(said)
        self.make_the_request_id_branch_impossible()
        self.finish(proc, 2)
        self.assert_failed_at_delivery()


class ABranchThatBecameALinkAfterTheStart(DeliveryCase):
    def test_is_not_written_through_and_the_branch_it_leads_to_is_not_moved(self):
        self.git("branch", "side", where=self.main)
        self.git("branch", "work", where=self.main)
        up, go = self.pipe("up"), self.pipe("go")
        doc = self.request(MAKES_A_FILE_AND_WAITS, {"kind": "branch", "branch": "work"}, [up, go])

        def make_it_a_link():
            self.git("update-ref", "-d", "refs/heads/work", where=self.main)
            self.git("symbolic-ref", "refs/heads/work", "refs/heads/side", where=self.main)

        self.run_with_the_repository_changed_meanwhile(doc, make_it_a_link)
        self.assertEqual(self.branches()["side"], self.start_commit)
        self.assertEqual(
            self.git("symbolic-ref", "refs/heads/work", where=self.main), "refs/heads/side"
        )
        saw = self.fields()["execution"]
        self.assertEqual(
            (saw["delivery_branch"], saw["delivery_branch_reason"]),
            ("shuttle/r-1", "asked_branch_write_failed"),
        )


class TheWriteOperation(unittest.TestCase):
    """`shuttle.world.git.update_ref` on a real repository: the one write of delivery."""

    SECONDS: float | None = None

    def setUp(self):
        import tempfile

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = os.path.join(os.path.realpath(self._tmp.name), "repo")
        self.first = real_place.make_checkout(self.folder)
        real_place.write(self.folder, "more.txt", "more\n")
        self.second = real_place.commit_everything(self.folder, "second")
        self.environment = git_place.git_environment(os.environ.get("PATH"))

    def tip(self, branch):
        return real_place.git(
            self.folder, "rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False
        )

    def write(self, reference, new, old):
        world_git.update_ref(self.folder, self.environment, reference, new, old, self.SECONDS)

    def test_the_empty_old_value_makes_a_branch_that_is_not_there(self):
        self.write("refs/heads/fresh", self.first, "")
        self.assertEqual(self.tip("fresh"), self.first)

    def test_the_empty_old_value_refuses_a_branch_that_is_there(self):
        real_place.git(self.folder, "branch", "there", self.second)
        with self.assertRaises(OSError):
            self.write("refs/heads/there", self.first, "")
        self.assertEqual(self.tip("there"), self.second)

    def test_the_old_value_must_be_what_the_branch_is(self):
        real_place.git(self.folder, "branch", "there", self.first)
        with self.assertRaises(OSError):
            self.write("refs/heads/there", self.second, self.second)
        self.assertEqual(self.tip("there"), self.first)
        self.write("refs/heads/there", self.second, self.first)
        self.assertEqual(self.tip("there"), self.second)

    def test_a_branch_that_is_not_there_does_not_match_an_old_value(self):
        with self.assertRaises(OSError):
            self.write("refs/heads/fresh", self.second, self.first)
        self.assertEqual(self.tip("fresh"), "")

    def test_a_link_is_neither_written_through_nor_replaced(self):
        real_place.git(self.folder, "branch", "side", self.first)
        real_place.git(self.folder, "symbolic-ref", "refs/heads/alias", "refs/heads/side")
        with self.assertRaises(OSError):
            self.write("refs/heads/alias", self.second, self.first)
        self.assertEqual(self.tip("side"), self.first)
        self.assertEqual(
            real_place.git(self.folder, "symbolic-ref", "refs/heads/alias"), "refs/heads/side"
        )

    def test_a_reference_that_is_not_a_branch_or_a_value_that_is_not_a_commit_id_is_refused(self):
        for reference, new, old in (
            ("refs/tags/x", self.first, ""),
            ("refs/shuttle/x", self.first, ""),
            ("HEAD", self.first, ""),
            ("-x", self.first, ""),
            ("refs/heads/x", "HEAD", ""),
            ("refs/heads/x", "-d", ""),
            ("refs/heads/x", self.first, "HEAD"),
            ("refs/heads/x", self.first, "-d"),
        ):
            with self.subTest((reference, new, old)), self.assertRaises(ValueError):
                self.write(reference, new, old)
        self.assertEqual(self.tip("x"), "")

    def test_a_name_git_refuses_is_an_error_and_writes_nothing(self):
        for name in ("refs/heads/a..b", "refs/heads/x.lock", "refs/heads/" + "x" * 300):
            with self.subTest(name[:40]), self.assertRaises(OSError):
                self.write(name, self.first, "")


class TheWriteOperationGivenTime(TheWriteOperation):
    """The same cases with time given: a call that answers in time does what it did without."""

    SECONDS = 30.0

    def test_a_write_given_time_and_a_write_given_none_do_the_same_as_before(self):
        real_place.git(self.folder, "branch", "there", self.first)
        for seconds in (30.0, None):
            with self.subTest(seconds):
                world_git.update_ref(
                    self.folder,
                    self.environment,
                    "refs/heads/there",
                    self.second,
                    self.first,
                    seconds,
                )
                self.assertEqual(self.tip("there"), self.second)
                world_git.update_ref(
                    self.folder,
                    self.environment,
                    "refs/heads/there",
                    self.first,
                    self.second,
                    seconds,
                )
                self.assertEqual(self.tip("there"), self.first)
                self.assertEqual(
                    world_git.branch_tips(self.folder, self.environment, seconds),
                    world_git.branch_tips(self.folder, self.environment, None),
                )


# A `git` that records its own process id and its child's in a file, and waits. A script can tell
# which git it was asked to be by the third argument (`git -C <place> <subcommand> ...`).
WAITING_GIT = """#!/bin/sh
echo $$ >> "{pids}"
{before}
{ignore}
{hold}
sleep 20 &
echo $! >> "{pids}"
{after}
"""


class TheGitCallsWithALimit(unittest.TestCase):
    """The real operations given seconds, against a `git` that does not answer. The script's
    child waits 20 seconds, longer than any stop here takes, so a stop that misses it is seen."""

    LIMIT_SECONDS = 0.5

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = os.path.join(os.path.realpath(self._tmp.name), "bin")
        os.mkdir(self.folder)
        self.pids = os.path.join(os.path.realpath(self._tmp.name), "pids")
        self.addCleanup(self.end_what_is_left)
        self.environment = git_place.git_environment(self.folder + os.pathsep + os.environ["PATH"])
        self.first = "a" * 40

    def stand_in(self, before="", ignore="", hold="", after="wait"):
        path = os.path.join(self.folder, "git")
        with open(path, "w") as script:
            script.write(
                WAITING_GIT.format(
                    pids=self.pids, before=before, ignore=ignore, hold=hold, after=after
                )
            )
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def end_what_is_left(self):
        """A bound that does nothing leaves the script's processes; they are ended here by id."""
        if os.path.exists(self.pids):
            for process in self.recorded():
                with contextlib.suppress(ProcessLookupError):
                    os.kill(process, signal.SIGKILL)

    def recorded(self):
        with open(self.pids) as lines:
            return [int(line) for line in lines.read().split()]

    def assert_gone(self, processes):
        """Each process is gone when the call has returned: the call waits for the group to be
        gone, a process that ended included, so nothing is waited for here."""
        for process in processes:
            with self.assertRaises(ProcessLookupError, msg=f"process {process} is still there"):
                os.kill(process, 0)

    def update(self, seconds):
        world_git.update_ref(self.folder, self.environment, "refs/heads/x", self.first, "", seconds)

    def test_an_update_ref_that_passes_its_limit_raises_and_leaves_no_process(self):
        self.stand_in()
        with self.assertRaises(LimitPassed):
            self.update(self.LIMIT_SECONDS)
        self.assertEqual(len(self.recorded()), 2)
        self.assert_gone(self.recorded())

    def test_a_second_call_that_hangs_is_stopped_inside_the_one_deadline(self):
        self.stand_in(before='[ "$3" = symbolic-ref ] && exit 1')
        with self.assertRaises(LimitPassed):
            self.update(self.LIMIT_SECONDS)
        self.assert_gone(self.recorded())

    def test_a_second_call_is_given_what_the_first_left_and_not_the_whole_limit(self):
        """The first call takes 0.3 seconds and the second would end by itself in 0.4: inside the
        0.5 of the whole it is stopped, inside 0.5 of its own it would have ended and written."""
        done = os.path.join(os.path.dirname(self.pids), "second-call-ended")
        self.stand_in(
            before='if [ "$3" = symbolic-ref ]; then sleep 0.3; exit 1; fi; '
            f'sleep 0.4; echo ended > "{done}"; exit 0'
        )
        with self.assertRaises(LimitPassed):
            self.update(self.LIMIT_SECONDS)
        self.assertFalse(os.path.exists(done))

    def test_a_git_that_ignores_the_stop_signal_is_killed_after_the_grace(self):
        self.stand_in(ignore="trap '' TERM")
        with self.assertRaises(LimitPassed):
            self.update(self.LIMIT_SECONDS)
        self.assertEqual(len(self.recorded()), 2)
        self.assert_gone(self.recorded())

    def test_a_git_that_ends_while_a_child_keeps_its_output_open_is_stopped_too(self):
        self.stand_in(after="exit 0")
        with self.assertRaises(LimitPassed):
            self.update(self.LIMIT_SECONDS)
        self.assert_gone(self.recorded())

    def test_a_listing_that_passes_its_limit_raises_and_leaves_no_process(self):
        self.stand_in()
        with self.assertRaises(LimitPassed):
            world_git.branch_tips(self.folder, self.environment, self.LIMIT_SECONDS)
        self.assert_gone(self.recorded())


if __name__ == "__main__":
    unittest.main()
