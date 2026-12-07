"""The usage form's shell, over the simulated world: what it reads, what it refuses, what it
counts, and that it writes and starts nothing."""

import importlib
import io
import json
import os
import sys
import unittest

from shuttle.core import usage as core
from shuttle.shell import usage

TESTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TESTS)
simulated = importlib.import_module("rehearsal.simulated_world")
usage_records = importlib.import_module("by_value.usage_records")
record, V = usage_records.record, usage_records.V

FOLDER = "/records"
# Every operation that changes, starts or reaches something; the form calls none.
NOT_CALLED = (
    "files.write_new",
    "files.link",
    "files.copy",
    "files.copy_private",
    "files.remove",
    "files.make_private_folder",
    "files.make_folders",
    "files.copy_path",
    "files.make_writable",
    "files.remove_tree",
    "files.create_lock",
    "files.try_lock",
    "files.release_lock",
    "files.remove_in_held",
    "files.read",
    "files.read_lines",
    "files.list_names",
    "files.hash",
    "processes.start",
    "processes.find_program",
)


class TheUsageForm(unittest.TestCase):
    def setUp(self):
        self.world = simulated.SimulatedWorld()
        self.world.make_folder(FOLDER)

    def put(self, made, name=None, folder=FOLDER):
        name = name or f"{made['header']['request_id']}.outcome.json"
        self.world.put_file(f"{folder}/{name}", json.dumps(made))

    def run_form(self, folder=FOLDER, start=None, end=None):
        out, err = io.StringIO(), io.StringIO()
        code = usage.usage(folder, start, end, out, err, self.world.operations)
        return code, out.getvalue(), err.getvalue()

    def totals(self, **kwargs):
        code, out, err = self.run_form(**kwargs)
        self.assertEqual((code, err), (0, ""))
        return json.loads(out)

    def test_an_empty_folder_gives_zero_runs_and_exit_zero(self):
        out = self.totals()
        self.assertEqual(out["counts"]["candidates"], 0)
        self.assertEqual(out["overall"]["runs"], 0)

    def test_the_completed_outcomes_in_the_folder_are_totalled(self):
        self.put(record("a", tokens_in=V(5)))
        self.put(record("b", tokens_in=V(6)))
        out = self.totals()
        self.assertEqual(out["overall"]["runs"], 2)
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["sum"], 11)

    def test_names_that_are_not_candidates_count_as_nothing(self):
        self.put(record("a", tokens_in=V(5)))
        for name in (
            "run-1.request.json",  # a run in flight: a request with no outcome
            "run-2.request.json",
            "a.stop.json",
            "a.liveness.json",
            "a.outcome.json.tmp-123",
            "a.request.json.tmp-9",
            "notes.txt",
        ):
            self.world.put_file(f"{FOLDER}/{name}", "{}")
        out = self.totals()
        self.assertEqual(out["counts"]["candidates"], 1)
        self.assertEqual(out["overall"]["runs"], 1)

    def test_a_candidate_that_is_not_a_regular_file_is_malformed_and_never_followed(self):
        self.world.make_folder("/outside")
        self.put(record("target", tokens_in=V(5)), folder="/outside")
        self.world.put_link(f"{FOLDER}/linked.outcome.json", "/outside/target.outcome.json")
        self.world.put_a_name_that_leads_nowhere(f"{FOLDER}/dangling.outcome.json")
        self.world.put_pipe(f"{FOLDER}/pipe.outcome.json")
        self.world.make_folder(f"{FOLDER}/dir.outcome.json")
        out = self.totals()
        self.assertEqual(out["counts"]["candidates"], 4)
        self.assertEqual(out["counts"]["malformed"], 4)
        self.assertEqual(out["overall"]["runs"], 0)

    def test_a_malformed_and_an_unsupported_and_a_too_large_candidate_are_counted_apart(self):
        self.put(record("good", tokens_in=V(1)))
        self.put(record("old", version=3))
        self.world.put_file(f"{FOLDER}/junk.outcome.json", "not json")
        self.world.put_file(f"{FOLDER}/big.outcome.json", b" " * (core.READ_LIMIT + 1))
        self.put(record("other"), name="mismatch.outcome.json")
        out = self.totals()
        counts = out["counts"]
        self.assertEqual(
            (counts["candidates"], counts["accepted"], counts["unsupported_version"]), (5, 1, 1)
        )
        self.assertEqual(counts["malformed"], 3)
        self.assertEqual(out["unsupported_versions"], {"3": 1})

    def test_a_candidate_that_cannot_be_opened_or_vanishes_is_counted_as_disappeared(self):
        self.put(record("a", tokens_in=V(1)))
        self.put(record("b", tokens_in=V(2)))
        self.world.will_raise("files.read_in_held", PermissionError("no"), nth=1)
        out = self.totals()
        self.assertEqual(out["counts"]["disappeared"], 1)
        self.assertEqual(out["overall"]["runs"], 1)

    def test_the_interval_is_parsed_before_the_folder_is_touched(self):
        for start, end in (
            ("soon", None),
            (None, "2026"),
            (usage_records.LATE, usage_records.EARLY),
        ):
            with self.subTest((start, end)):
                code, out, err = self.run_form(start=start, end=end)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err.count("\n"), 1)
        self.assertEqual(self.world.calls("files.hold_walked_folder"), [])
        self.assertEqual(self.world.calls("files.names_in_held"), [])

    def test_the_bounds_choose_the_runs(self):
        self.put(record("early", ended=usage_records.EARLY, tokens_in=V(1)))
        self.put(record("late", ended=usage_records.LATE, tokens_in=V(2)))
        out = self.totals(start=usage_records.MIDDLE)
        self.assertEqual(out["overall"]["overall"]["tokens_in"]["sum"], 2)
        self.assertEqual(out["window"], {"from": usage_records.MIDDLE, "to": None})

    def test_a_folder_that_is_not_there_or_not_a_folder_or_through_a_link_is_a_command_error(self):
        self.world.put_file("/a-file", "x")
        self.world.make_folder("/real/inner")
        self.world.put_link("/linked", "/real")
        self.world.put_link("/real/inner-link", "/real/inner")
        for folder in ("/none", "/a-file", "/linked", "/linked/inner", "/real/inner-link"):
            with self.subTest(folder):
                code, out, err = self.run_form(folder=folder)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err.count("\n"), 1)
                self.assertNotIn(folder, err)

    def test_a_folder_that_is_not_an_absolute_path_without_dots_is_a_command_error(self):
        for folder in ("records", "./records", "/records/..", ""):
            with self.subTest(folder):
                code, out, err = self.run_form(folder=folder)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("absolute", err)

    def test_a_folder_that_cannot_be_listed_is_a_command_error_and_is_let_go(self):
        self.world.will_raise("files.names_in_held", PermissionError("no"))
        code, out, err = self.run_form()
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err.count("\n"), 1)
        self.assertEqual(self.world.held, set())

    def test_the_folder_is_let_go_after_a_run_and_nothing_is_written_or_started(self):
        self.put(record("a", tokens_in=V(1)))
        self.totals()
        self.assertEqual(self.world.held, set())
        for operation in NOT_CALLED:
            with self.subTest(operation):
                self.assertEqual(self.world.calls(operation), [])
        self.assertEqual(self.world.names_in(FOLDER), ["a.outcome.json"])
        self.assertEqual(len(self.world.calls("files.hold_walked_folder")), 1)

    def test_the_output_holds_no_path_and_no_request_id(self):
        self.put(record("secret-id", tokens_in=V(1)))
        _, out, _ = self.run_form()
        self.assertNotIn("secret-id", out)
        self.assertNotIn(FOLDER, out)
