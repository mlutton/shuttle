"""The status form, run as the real command: over a records folder made by hand (what it answers,
writes and refuses), and against real runs of the stand-in tool: its liveness file, a run killed
without a chance to write anything, and two closers at once.
"""

import fcntl
import importlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

from shuttle.core import boundary, scope_names

TESTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TESTS)
flat = importlib.import_module("rehearsal.receipts").flat
caller_environment = importlib.import_module("rehearsal.caller_environment").caller_environment
seam = importlib.import_module("command.test_command")

REPO = os.path.dirname(TESTS)
SAMPLES = os.path.join(REPO, "contract", "samples")
REQUEST_SAMPLE = os.path.join(SAMPLES, "request-records", "plain.json")
OUTCOME_SAMPLE = os.path.join(SAMPLES, "outcomes", "plain-ended-by-itself.json")


def the_command(environment, *arguments):
    return subprocess.run(
        [sys.executable, "-B", "-m", "shuttle", *arguments],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=60,
        env=environment,
    )


class TheStatusCommandOverARecordsFolder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.caller_home = os.path.join(self.root, "caller-home")
        os.mkdir(self.caller_home)
        self.temporary = os.path.join(self.root, "temporary")
        os.mkdir(self.temporary)
        self.records = os.path.join(self.root, "records")
        os.mkdir(self.records)
        shutil.copy(REQUEST_SAMPLE, os.path.join(self.records, "inj-1.request.json"))

    def environment(self):
        return caller_environment(os.environ, self.caller_home, self.temporary)

    def status(self, *arguments):
        return the_command(self.environment(), "status", *arguments)

    def path(self, name):
        return os.path.join(self.records, name)

    def read(self, name):
        with open(self.path(name), "rb") as f:
            return f.read()

    def listing(self):
        return sorted(os.listdir(self.records))

    def test_a_run_with_an_outcome_record_is_ended(self):
        shutil.copy(OUTCOME_SAMPLE, self.path("inj-1.outcome.json"))
        before = self.listing()
        done = self.status(self.records, "inj-1")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "ended\n", ""))
        self.assertEqual(self.listing(), before)

    def test_a_killed_runs_file_is_closed_lost_once_and_a_second_call_changes_nothing(self):
        request = self.read("inj-1.request.json")
        with open(self.path("inj-1.liveness.json"), "wb"):
            pass  # nobody holds its lock
        done = self.status(self.records, "inj-1")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "lost\n", ""))
        self.assertEqual(self.listing(), ["inj-1.outcome.json", "inj-1.request.json"])
        self.assertEqual(self.read("inj-1.request.json"), request)
        record = json.loads(self.read("inj-1.outcome.json"))
        ending = flat(record["receipt"])["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("execution_failed", "lost", "cannot tell"),
        )
        first = self.read("inj-1.outcome.json")
        again = self.status(self.records, "inj-1")
        self.assertEqual((again.returncode, again.stdout, again.stderr), (0, "lost\n", ""))
        self.assertEqual(self.read("inj-1.outcome.json"), first)

    def test_a_held_lock_is_running_and_nothing_is_written(self):
        with open(self.path("inj-1.liveness.json"), "wb") as live:
            fcntl.flock(live, fcntl.LOCK_EX)
            done = self.status(self.records, "inj-1")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "running\n", ""))
        self.assertEqual(self.listing(), ["inj-1.liveness.json", "inj-1.request.json"])

    def test_unchanged_it_removes_nothing_in_the_temporary_folder(self):
        """Pins behaviour that does not change: the status form is no sweep of run areas."""
        with open(self.path("inj-1.liveness.json"), "wb"):
            pass
        area = os.path.join(self.temporary, "shuttle-stale-area")
        os.mkdir(area)
        with open(area + ".lock", "wb"):
            pass
        before = sorted(os.listdir(self.temporary))
        self.status(self.records, "inj-1")
        self.assertEqual(sorted(os.listdir(self.temporary)), before)
        self.assertTrue(os.path.isdir(area))

    def test_the_usage_form_counts_the_late_record_as_a_completed_run(self):
        with open(self.path("inj-1.liveness.json"), "wb"):
            pass
        self.status(self.records, "inj-1")
        done = the_command(self.environment(), "usage", self.records)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        totals = json.loads(done.stdout)
        counts = totals["counts"]
        self.assertEqual((counts["accepted"], counts["malformed"]), (1, 0))
        self.assertEqual(totals["overall"]["overall"]["tokens_in"]["cannot_tell"], 1)

    def test_each_refusal_is_one_line_and_writes_nothing(self):
        os.symlink("/", self.path("inj-2.liveness.json"))
        shutil.copy(REQUEST_SAMPLE, self.path("inj-2.request.json"))
        for arguments in (
            (self.records, "inj-9"),  # no request record
            (self.records, "inj-1"),  # a request record and no liveness file
            (self.records, "inj-2"),  # the liveness file is a link
            (self.records, "a.b"),
            ("relative", "inj-1"),
            (self.records,),
            (self.records, "inj-1", "extra"),
        ):
            with self.subTest(arguments=arguments):
                before = self.listing()
                done = self.status(*arguments)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertRegex(done.stderr, r"^shuttle: (status|usage): ")
                self.assertEqual(len(done.stderr.splitlines()), 1, done.stderr)
                self.assertEqual(self.listing(), before)

    def test_two_closers_at_once_leave_one_record_and_neither_refuses(self):
        with open(self.path("inj-1.liveness.json"), "wb"):
            pass
        procs = [
            subprocess.Popen(
                [sys.executable, "-B", "-m", "shuttle", "status", self.records, "inj-1"],
                cwd=REPO,
                env=self.environment(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for _ in range(2)
        ]
        for proc in procs:
            out, err = proc.communicate(timeout=60)
            self.assertEqual((proc.returncode, err), (0, ""))
            # the one that finds the lock held by the other cannot tell it from a live run
            self.assertIn(out, ("lost\n", "running\n"))
        self.assertEqual(self.listing(), ["inj-1.outcome.json", "inj-1.request.json"])
        third = self.status(self.records, "inj-1")
        self.assertEqual((third.returncode, third.stdout), (0, "lost\n"))


class TheStatusCommandAgainstARealRun(unittest.TestCase):
    setUp = seam.CommandSeam.setUp
    document = seam.CommandSeam.document
    environment = seam.CommandSeam.environment
    read = seam.CommandSeam.read
    spawn = seam.CommandSeam.spawn
    sleeping_document = seam.CommandSeam.sleeping_document
    scope_is_gone = seam.CommandSeam.scope_is_gone
    run_command = seam.CommandSeam.run_command

    def liveness(self):
        return os.path.join(self.records, "req-1.liveness.json")

    def locked_elsewhere(self):
        """Whether another process holds the liveness file's lock: a try for it fails."""
        with open(self.liveness(), "rb") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
        return False

    def status(self):
        return the_command(self.environment(), "status", self.records, "req-1")

    def end_the_scope(self, request_id="req-1"):
        """A run killed without warning leaves its executor's scope; the test ends it."""
        with open(os.path.join(self.records, f"{request_id}.request.json")) as f:
            part = boundary.run_part_of(json.load(f))
        unit = boundary.unit_of(scope_names.scope_name("executor", request_id, part))
        subprocess.run(["systemctl", "--user", "stop", unit], capture_output=True, check=False)

    def end_the_run(self, proc):
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=30)

    def test_the_file_is_there_and_locked_during_a_run_and_gone_after_each_ending(self):
        doc, ready = self.sleeping_document()
        proc = self.spawn(doc)
        self.addCleanup(self.end_the_run, proc)
        with open(ready) as f:
            f.read()  # blocks until the script is running
        self.assertTrue(os.path.exists(self.liveness()))
        self.assertTrue(self.locked_elsewhere())
        done = self.status()
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "running\n", ""))
        # a second run of the same id is refused and leaves the first one's file and lock alone
        second, _ = self.run_command(self.document(), name="second.json")
        self.assertEqual(second.returncode, 1)
        self.assertTrue(self.locked_elsewhere())
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=30)
        self.assertFalse(os.path.exists(self.liveness()))  # ended: stopped from outside
        again = self.status()
        self.assertEqual((again.returncode, again.stdout), (0, "ended\n"))

    def test_a_run_that_ends_by_itself_leaves_no_liveness_file(self):
        done, _ = self.run_command(self.document())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(os.path.exists(self.liveness()))
        self.assertEqual(self.status().stdout, "ended\n")

    def test_a_run_killed_without_warning_reads_lost_and_is_closed_once(self):
        doc, ready = self.sleeping_document()
        proc = self.spawn(doc)
        self.addCleanup(self.end_the_run, proc)
        with open(ready) as f:
            f.read()  # blocks until the script is running
        self.addCleanup(self.end_the_scope)
        proc.kill()
        proc.communicate(timeout=30)
        done = self.status()
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "lost\n", ""))
        ending = flat(self.read("req-1.outcome.json")["receipt"])["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("execution_failed", "lost", "cannot tell"),
        )
        self.assertFalse(os.path.exists(self.liveness()))
        with open(os.path.join(self.records, "req-1.outcome.json"), "rb") as f:
            first = f.read()
        again = self.status()
        self.assertEqual((again.returncode, again.stdout), (0, "lost\n"))
        with open(os.path.join(self.records, "req-1.outcome.json"), "rb") as f:
            self.assertEqual(f.read(), first)
        # the id is used now, as for any run with an outcome record
        third, _ = self.run_command(self.document(), name="third.json")
        self.assertEqual(third.returncode, 1)


if __name__ == "__main__":
    unittest.main()
