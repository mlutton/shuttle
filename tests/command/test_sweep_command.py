"""The sweep form and the run's own sweeps, run as the real command: over a records folder made by
hand (what it closes, leaves and prints), against real runs of the stand-in tool (a dead run closed
by a run, a live run counted and left alone), and with two sweeps at once.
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


def request_text(request_id, header_id=None):
    with open(REQUEST_SAMPLE) as f:
        record = json.load(f)
    record["header"]["request_id"] = header_id or request_id
    return json.dumps(record)


class TheSweepFormOverARecordsFolder(unittest.TestCase):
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

    def environment(self):
        return caller_environment(os.environ, self.caller_home, self.temporary)

    def sweep(self, *arguments):
        return the_command(self.environment(), "sweep", *arguments)

    def path(self, name):
        return os.path.join(self.records, name)

    def read(self, name):
        with open(self.path(name), "rb") as f:
            return f.read()

    def listing(self):
        return sorted(os.listdir(self.records))

    def plant_a_dead_run(self, request_id, request=None):
        with open(self.path(f"{request_id}.request.json"), "w") as f:
            f.write(request_text(request_id) if request is None else request)
        with open(self.path(f"{request_id}.liveness.json"), "wb"):
            pass  # nobody holds its lock

    def test_two_dead_runs_are_closed_in_name_order_and_a_second_sweep_changes_nothing(self):
        self.plant_a_dead_run("inj-2")
        self.plant_a_dead_run("inj-1")
        done = self.sweep(self.records)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(
            json.loads(done.stdout),
            {
                "closed": ["inj-1", "inj-2"],
                "open": 0,
                "oldest_open_seconds": None,
                "not_reached": 0,
            },
        )
        self.assertEqual(
            self.listing(),
            [
                "inj-1.outcome.json",
                "inj-1.request.json",
                "inj-2.outcome.json",
                "inj-2.request.json",
            ],
        )
        for request_id in ("inj-1", "inj-2"):
            ending = flat(json.loads(self.read(f"{request_id}.outcome.json"))["receipt"])["ending"]
            self.assertEqual(
                (ending["ending"], ending["reason"], ending["failed_step"]),
                ("execution_failed", "lost", "cannot tell"),
            )
        before = {name: self.read(name) for name in self.listing()}
        again = self.sweep(self.records)
        self.assertEqual((again.returncode, again.stderr), (0, ""))
        self.assertEqual(json.loads(again.stdout)["closed"], [])
        self.assertEqual({name: self.read(name) for name in self.listing()}, before)

    def test_the_output_is_one_json_document_with_the_four_keys_in_order(self):
        done = self.sweep(self.records)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(
            list(json.loads(done.stdout)), ["closed", "open", "oldest_open_seconds", "not_reached"]
        )
        self.assertEqual(json.loads(done.stdout)["closed"], [])

    def test_a_run_with_its_outcome_beside_loses_its_file_and_nothing_is_written(self):
        self.plant_a_dead_run("inj-1")
        shutil.copy(OUTCOME_SAMPLE, self.path("inj-1.outcome.json"))
        outcome = self.read("inj-1.outcome.json")
        done = self.sweep(self.records)
        self.assertEqual((done.returncode, json.loads(done.stdout)["closed"]), (0, []))
        self.assertEqual(self.listing(), ["inj-1.outcome.json", "inj-1.request.json"])
        self.assertEqual(self.read("inj-1.outcome.json"), outcome)

    def test_a_request_record_that_is_not_the_runs_own_is_left_and_never_closed(self):
        self.plant_a_dead_run("inj-1", request=request_text("inj-1", header_id="inj-9"))
        self.plant_a_dead_run("inj-2", request="not json")
        before = {name: self.read(name) for name in self.listing()}
        done = self.sweep(self.records)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(json.loads(done.stdout)["closed"], [])
        self.assertEqual({name: self.read(name) for name in self.listing()}, before)

    def test_what_is_not_a_liveness_file_is_untouched_and_a_finished_run_is_byte_for_byte(self):
        self.plant_a_dead_run("inj-1")
        shutil.copy(REQUEST_SAMPLE, self.path("inj-5.request.json"))
        shutil.copy(OUTCOME_SAMPLE, self.path("inj-5.outcome.json"))
        for name, text in (("inj-5.stop.json", "{}"), ("notes.txt", "mine")):
            with open(self.path(name), "w") as f:
                f.write(text)
        os.symlink("/", self.path("inj-7.liveness.json"))
        before = {name: self.read(name) for name in self.listing() if not name.startswith("inj-7")}
        done = self.sweep(self.records)
        self.assertEqual((done.returncode, json.loads(done.stdout)["closed"]), (0, ["inj-1"]))
        for name, data in before.items():
            if name not in ("inj-1.liveness.json",):
                self.assertEqual(self.read(name), data, name)
        self.assertFalse(os.path.exists(self.path("inj-1.liveness.json")))
        self.assertTrue(os.path.islink(self.path("inj-7.liveness.json")))

    def test_unchanged_it_removes_nothing_in_the_temporary_folder(self):
        """This sweep is not the run-area sweep: it leaves the temporary folder alone."""
        self.plant_a_dead_run("inj-1")
        area = os.path.join(self.temporary, "shuttle-stale-area")
        os.mkdir(area)
        with open(area + ".lock", "wb"):
            pass
        before = sorted(os.listdir(self.temporary))
        self.sweep(self.records)
        self.assertEqual(sorted(os.listdir(self.temporary)), before)
        self.assertTrue(os.path.isdir(area))

    def test_two_sweeps_at_once_leave_one_record_per_run_and_never_both_close_one(self):
        ids = [f"inj-{number:02d}" for number in range(20)]
        for request_id in ids:
            self.plant_a_dead_run(request_id)
        procs = [
            subprocess.Popen(
                [sys.executable, "-B", "-m", "shuttle", "sweep", self.records],
                cwd=REPO,
                env=self.environment(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for _ in range(2)
        ]
        closed = []
        for proc in procs:
            out, err = proc.communicate(timeout=60)
            self.assertEqual((proc.returncode, err), (0, ""))
            closed.append(json.loads(out)["closed"])
        self.assertEqual(set(closed[0]) & set(closed[1]), set())
        names = self.listing()
        for request_id in ids:
            self.assertEqual(
                [name for name in names if name.startswith(request_id)],
                [f"{request_id}.outcome.json", f"{request_id}.request.json"],
            )

    def test_thirty_dead_runs_are_closed_twenty_five_and_then_five(self):
        ids = [f"inj-{number:02d}" for number in range(30)]
        for request_id in ids:
            self.plant_a_dead_run(request_id)
        first = json.loads(self.sweep(self.records).stdout)
        self.assertEqual((first["closed"], first["not_reached"]), (ids[:25], 5))
        second = json.loads(self.sweep(self.records).stdout)
        self.assertEqual((second["closed"], second["not_reached"]), (ids[25:], 0))

    def test_each_refusal_is_one_line_and_writes_nothing(self):
        self.plant_a_dead_run("inj-1")
        link = os.path.join(self.root, "records-link")
        os.symlink(self.records, link)
        usage = r"^shuttle: usage: .*sweep <records folder>$"
        for arguments, line in (
            ((), usage),
            ((self.records, self.records), usage),
            (("--all",), usage),
            (("relative",), r"^shuttle: sweep: "),
            ((os.path.join(self.root, "absent"),), r"^shuttle: sweep: "),
            ((link,), r"^shuttle: sweep: "),
            ((self.path("inj-1.request.json"),), r"^shuttle: sweep: "),
        ):
            with self.subTest(arguments=arguments):
                before = self.listing()
                done = self.sweep(*arguments)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertRegex(done.stderr, line)
                self.assertEqual(len(done.stderr.splitlines()), 1, done.stderr)
                self.assertEqual(self.listing(), before)


class TheSweepsOfARealRun(unittest.TestCase):
    setUp = seam.CommandSeam.setUp
    document = seam.CommandSeam.document
    environment = seam.CommandSeam.environment
    read = seam.CommandSeam.read
    spawn = seam.CommandSeam.spawn
    sleeping_document = seam.CommandSeam.sleeping_document
    run_command = seam.CommandSeam.run_command

    def path(self, name):
        return os.path.join(self.records, name)

    def bytes_of(self, name):
        with open(self.path(name), "rb") as f:
            return f.read()

    def end_the_run(self, proc):
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=30)

    def test_a_run_closes_a_dead_run_and_touches_nothing_else(self):
        with open(self.path("dead.request.json"), "w") as f:
            f.write(request_text("dead"))
        with open(self.path("dead.liveness.json"), "wb"):
            pass
        shutil.copy(REQUEST_SAMPLE, self.path("done.request.json"))
        shutil.copy(OUTCOME_SAMPLE, self.path("done.outcome.json"))
        with open(self.path("done.stop.json"), "w") as f:
            f.write("{}")
        with open(self.path("notes.txt"), "w") as f:
            f.write("mine")
        os.symlink("/", self.path("odd.liveness.json"))
        kept = {
            name: self.bytes_of(name)
            for name in (
                "dead.request.json",
                "done.request.json",
                "done.outcome.json",
                "done.stop.json",
                "notes.txt",
            )
        }
        temporary = sorted(os.listdir(self.temporary))
        done, _ = self.run_command(self.document())
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        ending = flat(self.read("dead.outcome.json")["receipt"])["ending"]
        self.assertEqual((ending["ending"], ending["reason"]), ("execution_failed", "lost"))
        self.assertFalse(os.path.exists(self.path("dead.liveness.json")))
        for name, data in kept.items():
            self.assertEqual(self.bytes_of(name), data, name)
        self.assertTrue(os.path.islink(self.path("odd.liveness.json")))
        self.assertEqual(sorted(os.listdir(self.temporary)), temporary)
        flat_ending = flat(self.read("req-1.outcome.json")["receipt"])["ending"]
        self.assertEqual(flat_ending["ending"], "ended_by_itself")

    def test_unchanged_a_run_clears_a_stale_file_of_its_own_id_and_goes_on(self):
        with open(self.path("req-1.liveness.json"), "wb"):
            pass  # a run of this id killed before it claimed
        done, _ = self.run_command(self.document())
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertFalse(os.path.exists(self.path("req-1.liveness.json")))

    def test_only_a_run_whose_lock_is_held_is_open_and_nothing_is_closed_beside_it(self):
        doc, ready = self.sleeping_document()
        proc = self.spawn(doc)
        self.addCleanup(self.end_the_run, proc)
        with open(ready) as f:
            f.read()  # blocks until the script is running
        done = the_command(self.environment(), "sweep", self.records)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        report = json.loads(done.stdout)
        self.assertEqual((report["closed"], report["open"], report["not_reached"]), ([], 1, 0))
        self.assertGreaterEqual(report["oldest_open_seconds"], 0)
        self.assertLess(report["oldest_open_seconds"], 60)
        self.assertTrue(os.path.exists(self.path("req-1.liveness.json")))
        self.assertFalse(os.path.exists(self.path("req-1.outcome.json")))

    def test_unchanged_a_run_does_not_close_a_run_that_is_alive(self):
        doc, ready = self.sleeping_document()
        proc = self.spawn(doc)
        self.addCleanup(self.end_the_run, proc)
        with open(ready) as f:
            f.read()
        quick = os.path.join(self.support, "quick.py")
        with open(quick, "w") as f:
            f.write(seam.ENDS_BY_ITSELF)
        second = self.document(request_id="req-2")
        second["executor"]["settings"]["arguments"] = [quick, self.witness, "0"]
        other, _ = self.run_command(second, name="other.json")
        self.assertEqual((other.returncode, other.stderr), (0, ""))
        self.assertTrue(os.path.exists(self.path("req-1.liveness.json")))
        self.assertFalse(os.path.exists(self.path("req-1.outcome.json")))


if __name__ == "__main__":
    unittest.main()
