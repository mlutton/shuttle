"""The usage form, run as the real command over real folders: the reader's boundary (links,
pipes, folders and size), what it prints and that it changes nothing."""

import importlib
import json
import os
import resource
import subprocess
import sys
import tempfile
import unittest

TESTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TESTS)
usage_records = importlib.import_module("by_value.usage_records")
caller_environment = importlib.import_module("rehearsal.caller_environment").caller_environment
record, V = usage_records.record, usage_records.V

REPO = os.path.dirname(TESTS)


def _limits():
    """The command's own limits: no file it writes may pass 200 MB and its memory stays under
    3 GB (room for the interpreter and a 1 MiB candidate; the command has no reason to need more).
    Never above the caller's hard limit."""
    for which, most in ((resource.RLIMIT_FSIZE, 200_000_000), (resource.RLIMIT_AS, 3_000_000_000)):
        _, hard = resource.getrlimit(which)
        soft = most if hard == resource.RLIM_INFINITY else min(most, hard)
        resource.setrlimit(which, (soft, hard))


class TheUsageCommand(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.caller_home = os.path.join(self.root, "caller-home")
        os.mkdir(self.caller_home)
        self.records = os.path.join(self.root, "records")
        os.mkdir(self.records)

    def put(self, made, name=None, folder=None):
        folder = folder or self.records
        name = name or f"{made['header']['request_id']}.outcome.json"
        with open(os.path.join(folder, name), "w") as f:
            json.dump(made, f)

    def run_command(self, *arguments):
        return subprocess.run(
            [sys.executable, "-m", "shuttle", "usage", *arguments],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=60,
            preexec_fn=_limits,
            env=caller_environment(os.environ, self.caller_home, self.root),
        )

    def totals(self, *arguments):
        done = self.run_command(self.records, *arguments)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return json.loads(done.stdout)

    def listing(self, folder):
        return sorted(
            (name, os.lstat(os.path.join(folder, name)).st_mtime_ns) for name in os.listdir(folder)
        )

    def test_the_totals_of_the_completed_runs_in_a_folder(self):
        self.put(record("a", tokens_in=V(5), setup_tokens_in=V(1)))
        self.put(record("b", tokens_in=V(6), model="gpt-y"))
        out = self.totals()
        self.assertEqual(out["overall"]["runs"], 2)
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["sum"], 11)
        self.assertEqual([b["model"] for b in out["by_driver_model"]], ["gpt-x", "gpt-y"])

    def test_a_record_of_an_older_or_newer_version_is_skipped_and_counted_with_its_number(self):
        self.put(record("good", tokens_in=V(5)))
        self.put(record("old", version=11, tokens_in=V(100)))
        self.put(record("older", version=11, tokens_in=V(100)))
        self.put(record("new", version=21, tokens_in=V(100)))
        out = self.totals()
        self.assertEqual(out["counts"]["unsupported_version"], 3)
        self.assertEqual(out["unsupported_versions"], {"11": 2, "21": 1})
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["sum"], 5)

    def test_a_record_of_the_version_written_now_is_counted_with_one_of_the_version_before(self):
        self.put(record("now", version=17, tokens_in=V(7)))
        self.put(record("before", version=16, tokens_in=V(5)))
        out = self.totals()
        self.assertEqual(out["unsupported_versions"], {})
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["sum"], 12)

    def test_a_candidate_that_is_not_json_is_malformed(self):
        with open(os.path.join(self.records, "junk.outcome.json"), "w") as f:
            f.write("{not json")
        self.assertEqual(self.totals()["counts"]["malformed"], 1)

    def test_it_changes_nothing_in_the_folder(self):
        self.put(record("a", tokens_in=V(5)))
        self.put(record("in-flight"), name="in-flight.request.json")
        before = self.listing(self.records)
        self.totals()
        self.assertEqual(self.listing(self.records), before)

    def test_a_request_with_no_outcome_a_temporary_name_and_other_files_are_not_counted(self):
        self.put(record("a", tokens_in=V(5)))
        for name in ("x.request.json", "x.stop.json", "a.outcome.json.tmp-1", "readme"):
            self.put(record("x"), name=name)
        out = self.totals()
        self.assertEqual(out["counts"]["candidates"], 1)

    def test_a_link_pipe_folder_or_oversize_file_named_as_a_candidate_is_malformed(self):
        outside = os.path.join(self.root, "outside")
        os.mkdir(outside)
        self.put(record("target", tokens_in=V(5)), folder=outside)
        os.symlink(
            os.path.join(outside, "target.outcome.json"),
            os.path.join(self.records, "linked.outcome.json"),
        )
        os.symlink("nowhere", os.path.join(self.records, "dangling.outcome.json"))
        os.mkfifo(os.path.join(self.records, "pipe.outcome.json"))
        os.mkdir(os.path.join(self.records, "dir.outcome.json"))
        with open(os.path.join(self.records, "big.outcome.json"), "wb") as f:
            f.write(b" " * ((1 << 20) + 1))
        out = self.totals()
        self.assertEqual(out["counts"]["candidates"], 5)
        self.assertEqual(out["counts"]["malformed"], 5)
        self.assertEqual(out["overall"]["runs"], 0)

    def test_a_file_that_fails_to_open_is_counted_and_does_not_end_the_command(self):
        self.put(record("a", tokens_in=V(5)))
        self.put(record("b", tokens_in=V(6)))
        locked = os.path.join(self.records, "b.outcome.json")
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o600)
        if os.access(locked, os.R_OK):
            self.skipTest("this user reads a file with no permission (root)")
        out = self.totals()
        self.assertEqual(out["counts"]["disappeared"], 1)
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["sum"], 5)

    def test_a_link_as_the_folder_or_above_it_is_refused_with_one_line_and_no_output(self):
        link = os.path.join(self.root, "link")
        os.symlink(self.records, link)
        os.mkdir(os.path.join(self.records, "inner"))
        for folder in (link, os.path.join(link, "inner")):
            with self.subTest(folder):
                done = self.run_command(folder)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertEqual(done.stderr.count("\n"), 1)
                self.assertNotIn(folder, done.stderr)

    def test_a_folder_that_is_not_there_or_is_a_file_or_is_relative_is_refused(self):
        a_file = os.path.join(self.root, "file")
        open(a_file, "w").close()
        for folder in (os.path.join(self.root, "none"), a_file, "records", self.records + "/.."):
            with self.subTest(folder):
                done = self.run_command(folder)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertEqual(done.stderr.count("\n"), 1)

    def test_a_folder_that_cannot_be_read_is_a_command_error(self):
        os.chmod(self.records, 0)
        self.addCleanup(os.chmod, self.records, 0o700)
        if os.access(self.records, os.R_OK):
            self.skipTest("this user reads a folder with no permission (root)")
        done = self.run_command(self.records)
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertEqual(done.stderr.count("\n"), 1)

    def test_a_bound_that_is_not_a_time_is_refused_before_the_folder_is_read(self):
        missing = os.path.join(self.root, "none")
        done = self.run_command(missing, "--from", "yesterday")
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("--from", done.stderr)  # the bound's refusal, not the missing folder's

    def test_the_bounds_choose_the_runs_by_when_they_ended(self):
        self.put(record("early", ended=usage_records.EARLY, tokens_in=V(1)))
        self.put(record("late", ended=usage_records.LATE, tokens_in=V(2)))
        out = self.totals("--from", usage_records.EARLY, "--to", usage_records.LATE)
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["sum"], 1)
        self.assertEqual(out["counts"]["outside_window"], 1)

    def test_a_wrong_command_line_is_one_line_of_usage(self):
        for argv in ([], ["/a", "/b"], ["/a", "--from"]):
            with self.subTest(argv):
                done = self.run_command(*argv)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertEqual(done.stderr.count("\n"), 1)
                self.assertIn("usage", done.stderr)
