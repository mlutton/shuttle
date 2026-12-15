"""The stop form, run as the real command: over a records folder made by hand (what it writes,
what it refuses, what it answers and exits with), and against one real run of the stand-in tool,
which ends as a signal ends it.
"""

import importlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

TESTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TESTS)
flat = importlib.import_module("rehearsal.receipts").flat
caller_environment = importlib.import_module("rehearsal.caller_environment").caller_environment
seam = importlib.import_module("command.test_command")

REPO = os.path.dirname(TESTS)
SAMPLE = os.path.join(REPO, "contract", "samples", "request-records", "plain.json")


class TheStopCommandOverARecordsFolder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.caller_home = os.path.join(self.root, "caller-home")
        os.mkdir(self.caller_home)
        self.records = os.path.join(self.root, "records")
        os.mkdir(self.records)
        shutil.copy(SAMPLE, os.path.join(self.records, "inj-1.request.json"))

    def stop(self, *arguments):
        return subprocess.run(
            [sys.executable, "-B", "-m", "shuttle", "stop", *arguments],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=60,
            env=caller_environment(os.environ, self.caller_home, self.root),
        )

    def listing(self):
        return sorted(os.listdir(self.records))

    def read(self, name):
        with open(os.path.join(self.records, name), "rb") as f:
            return f.read()

    def test_a_stop_with_no_wait_writes_the_record_and_says_not_acknowledged(self):
        request = self.read("inj-1.request.json")
        done = self.stop(self.records, "inj-1", "quota concern", "--wait", "0")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (3, "not_acknowledged\n", ""))
        self.assertEqual(self.listing(), ["inj-1.request.json", "inj-1.stop.json"])
        written = json.loads(self.read("inj-1.stop.json"))
        self.assertEqual(written["reason"], "quota concern")
        self.assertEqual(written["header"]["record_type"], "stop")
        self.assertEqual(written["header"]["request_id"], "inj-1")
        self.assertEqual(
            written["header"]["record_version"], json.loads(request)["header"]["record_version"]
        )
        self.assertEqual(self.read("inj-1.request.json"), request)

    def test_a_second_stop_leaves_the_first_record_byte_for_byte(self):
        done = self.stop(self.records, "inj-1", "quota concern", "--wait", "0")
        self.assertEqual((done.returncode, done.stdout), (3, "not_acknowledged\n"))
        first = self.read("inj-1.stop.json")
        done = self.stop(self.records, "inj-1", "another reason", "--wait", "0")
        self.assertEqual((done.returncode, done.stdout), (3, "not_acknowledged\n"))
        self.assertEqual(self.read("inj-1.stop.json"), first)

    def test_an_outcome_record_already_there_answers_already_ended_and_writes_nothing(self):
        with open(os.path.join(self.records, "inj-1.outcome.json"), "w") as f:
            f.write("{}")
        done = self.stop(self.records, "inj-1", "late", "--wait", "0")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (2, "already_ended\n", ""))
        self.assertEqual(self.listing(), ["inj-1.outcome.json", "inj-1.request.json"])

    def test_each_refusal_exits_one_with_one_line_and_leaves_the_folder_as_it_was(self):
        os.symlink(self.records, os.path.join(self.root, "linked"))
        os.mkfifo(os.path.join(self.records, "fifo.request.json"))
        os.symlink(
            os.path.join(self.records, "inj-1.request.json"),
            os.path.join(self.records, "lnk.request.json"),
        )
        os.mkdir(os.path.join(self.records, "dir.request.json"))
        before = self.listing()
        for label, arguments in (
            ("no request record", (self.records, "absent", "r")),
            ("a pipe for the request record", (self.records, "fifo", "r")),
            ("a link for the request record", (self.records, "lnk", "r")),
            ("a folder for the request record", (self.records, "dir", "r")),
            ("a bad id", (self.records, "a.b", "r")),
            ("a long id", (self.records, "x" * 65, "r")),
            ("an empty reason", (self.records, "inj-1", "")),
            ("a long reason", (self.records, "inj-1", "x" * 501)),
            ("a control character", (self.records, "inj-1", "a\nb")),
            ("a relative folder", ("records", "inj-1", "r")),
            ("a link in the path", (os.path.join(self.root, "linked"), "inj-1", "r")),
            ("a folder that is not there", (os.path.join(self.root, "none"), "inj-1", "r")),
            ("a wait under zero", (self.records, "inj-1", "r", "--wait", "-1")),
            ("a wait over the most", (self.records, "inj-1", "r", "--wait", "3601")),
            ("a wait with a leading zero", (self.records, "inj-1", "r", "--wait", "05")),
            ("a wait twice", (self.records, "inj-1", "r", "--wait", "1", "--wait", "1")),
            ("a reason that is a flag", (self.records, "inj-1", "--why")),
            ("too few words", (self.records, "inj-1")),
        ):
            with self.subTest(label):
                done = self.stop(*arguments)
                self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)
                self.assertEqual(len(done.stderr.splitlines()), 1, done.stderr)
                # the stop form's own refusal, not the base's "not built yet" line
                self.assertRegex(done.stderr, r"^shuttle: (stop|usage): ")
                self.assertEqual(self.listing(), before)

    def test_unchanged_the_usage_form_totals_ignore_stop_and_liveness_names(self):
        """Pins the usage form's behaviour, which does not change: stop and liveness names
        beside an outcome record add nothing to its totals."""
        shutil.copy(
            SAMPLE.replace("request-records", "outcomes").replace(
                "plain.json", "plain-ended-by-itself.json"
            ),
            os.path.join(self.records, "inj-1.outcome.json"),
        )

        def totals():
            done = subprocess.run(
                [sys.executable, "-B", "-m", "shuttle", "usage", self.records],
                cwd=REPO,
                capture_output=True,
                text=True,
                timeout=60,
                env=caller_environment(os.environ, self.caller_home, self.root),
            )
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            return json.loads(done.stdout)

        plain = totals()
        for name in ("inj-1.stop.json", "inj-1.liveness.json", ".stop.json", "other.stop.json"):
            with open(os.path.join(self.records, name), "w") as f:
                f.write("{}")
        self.assertEqual(totals(), plain)


class TheStopCommandAgainstARealRun(unittest.TestCase):
    setUp = seam.CommandSeam.setUp
    document = seam.CommandSeam.document
    environment = seam.CommandSeam.environment
    read = seam.CommandSeam.read
    spawn = seam.CommandSeam.spawn
    sleeping_document = seam.CommandSeam.sleeping_document
    scope_is_gone = seam.CommandSeam.scope_is_gone

    def end_the_run(self, proc):
        """Whatever the test found, the sleeping run does not outlast it."""
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=30)

    def test_a_stop_record_of_another_id_does_not_end_the_run(self):
        doc, ready = self.sleeping_document()
        proc = self.spawn(doc)
        with open(ready) as f:
            f.read()  # blocks until the script is running
        self.addCleanup(self.end_the_run, proc)
        for name in ("req.stop.json", "req-10.stop.json", "req-1x.stop.json", "REQ-1.stop.json"):
            with open(os.path.join(self.records, name), "w") as f:
                f.write("{}")
        # a run that took one of these for its own stop would end within a few polls (0.05 s each)
        with self.assertRaises(subprocess.TimeoutExpired):
            proc.wait(timeout=1)
        self.assertFalse(os.path.exists(os.path.join(self.records, "req-1.outcome.json")))
        # the run is still there: its own stop is the one that ends it, and the form says so
        done = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "shuttle",
                "stop",
                self.records,
                "req-1",
                "own",
                "--wait",
                "30",
            ],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=60,
            env=self.environment(),
        )
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "stopped\n", ""))
        proc.communicate(timeout=30)
        ending = flat(self.read("req-1.outcome.json")["receipt"])["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"]), ("stopped_from_outside", "stop_record")
        )

    def test_a_stop_from_a_second_process_ends_the_run_as_stopped_from_outside_with_the_record(
        self,
    ):
        """The twin of the real-process signal test in test_command.py; the other places a run
        sees a stop are by value in test_stop_record.py."""
        doc, ready = self.sleeping_document()
        proc = self.spawn(doc)
        self.addCleanup(self.end_the_run, proc)
        with open(ready) as f:
            f.read()  # blocks until the script is running
        done = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "shuttle",
                "stop",
                self.records,
                "req-1",
                "enough",
                "--wait",
                "30",
            ],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=60,
            env=self.environment(),
        )
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "stopped\n", ""))
        stdout, stderr = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 2, stderr)
        self.assertEqual(stdout.splitlines()[-1], "stopped_from_outside")
        ending = flat(self.read("req-1.outcome.json")["receipt"])["ending"]
        self.assertEqual(
            (
                ending["ending"],
                ending["reason"],
                ending["failed_step"],
                ending["everything_stopped"],
            ),
            ("stopped_from_outside", "stop_record", "none", True),
        )
        self.assertTrue(self.scope_is_gone())


if __name__ == "__main__":
    unittest.main()
