"""By value: the sweep over records. The decision tables are the core's (`open_runs`); the rest runs
the sweep, as the sweep form and as the two sweeps of a run, on the simulated world, whose lock
files stand for a live Shuttle (one held elsewhere) and a killed one (a file nobody holds) and
whose log says which operation came before which.
"""

import importlib
import io
import json
import os
import sys
import unittest

from shuttle.core import fixed, open_runs, status
from shuttle.shell import cli, run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
simulated = importlib.import_module("rehearsal.simulated_world")
flat = importlib.import_module("rehearsal.receipts").flat
test_status_answer = importlib.import_module("by_value.test_status_answer")

RECORDS = scenes.RECORDS
LIVENESS = f"{RECORDS}/inj-1.liveness.json"
OUTCOME = f"{RECORDS}/inj-1.outcome.json"
SWEEP_LINE = "the sweep of the records folder did not finish"


def request_text(request_id, header_id=None, time=None):
    header = {**test_status_answer.HEADER, "request_id": header_id or request_id}
    if time is not None:
        header["time"] = time
    return json.dumps({"header": header, "input": "{}"})


def plant_a_dead_run(world, request_id, request=None):
    """A run killed after its request record: the record, and a liveness file nobody holds."""
    world.put_file(
        f"{RECORDS}/{request_id}.request.json",
        request_text(request_id) if request is None else request,
    )
    world.put_file(f"{RECORDS}/{request_id}.liveness.json", "")


def plant_a_live_run(world, request_id, time=None):
    world.put_file(f"{RECORDS}/{request_id}.request.json", request_text(request_id, time=time))
    world.put_lock_held_elsewhere(f"{RECORDS}/{request_id}.liveness.json")


def a_records_folder():
    world = simulated.SimulatedWorld()
    world.make_folder(RECORDS)
    return world


def sweep_form(world, folder=RECORDS):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(["sweep", folder], out, err, world.operations, world.means)
    return code, (json.loads(out.getvalue()) if out.getvalue() else None), err.getvalue()


def everything(world):
    return {name: bytes(data) for name, data in world.files.items()}


class TheCommandLine(unittest.TestCase):
    def test_the_form_is_one_records_folder_and_nothing_else(self):
        self.assertEqual(
            open_runs.parse_form(["/records"]), {"form": "sweep", "records_folder": "/records"}
        )
        for arguments in ([], ["/a", "/b"], ["--all"], ["--x", "/a"]):
            with self.subTest(arguments=arguments):
                parsed = open_runs.parse_form(arguments)
                self.assertEqual(list(parsed), ["refusal"])
                self.assertIn("sweep <records folder>", parsed["refusal"])


class WhichNamesAreOpenRequests(unittest.TestCase):
    def test_only_a_liveness_file_name_of_a_valid_id_is_open_and_the_ids_come_in_name_order(self):
        names = [
            "b.liveness.json",
            "a.request.json",
            "a.outcome.json",
            "a.stop.json",
            "a.liveness.json",
            "a b.liveness.json",
            ".liveness.json",
            "x" * 65 + ".liveness.json",
            "c.liveness.json.tmp-0000001",
            "z.liveness.json",
            "kept-file.txt",
            "a-1.liveness.json",
        ]
        self.assertEqual(open_runs.open_request_ids(names), ["a-1", "a", "b", "z"])

    def test_a_request_record_with_no_liveness_file_is_not_open(self):
        self.assertEqual(open_runs.open_request_ids(["only.request.json", "only.outcome.json"]), [])

    def test_an_id_of_the_longest_length_is_open(self):
        self.assertEqual(open_runs.open_request_ids(["x" * 64 + ".liveness.json"]), ["x" * 64])


class TheBounds(unittest.TestCase):
    def test_the_bounds_are_in_the_fixed_values(self):
        self.assertEqual((fixed.SWEEP_MOST_REQUESTS, fixed.SWEEP_SECONDS), (25, 2.0))

    def test_one_more_is_looked_at_while_under_both_bounds(self):
        for looked, spent, goes_on in (
            (0, 0.0, True),
            (24, 0.0, True),
            (25, 0.0, False),
            (3, 1.999, True),
            (3, 2.0, False),
            (3, 7.0, False),
        ):
            with self.subTest(looked=looked, spent=spent):
                self.assertEqual(open_runs.may_look_at_next(looked, 100.0, 100.0 + spent), goes_on)


class WhatTheSweepDoesWithOneOpenRequest(unittest.TestCase):
    def test_the_table(self):
        file, other, none = status.LIVENESS_FILE, status.LIVENESS_OTHER, status.LIVENESS_NONE
        ok, nothing, odd = status.REQUEST_OK, status.REQUEST_NONE, status.REQUEST_OTHER
        for liveness, lock, request, outcome, expected in (
            (file, status.LOCK_HELD, ok, False, open_runs.IN_USE),
            (file, status.LOCK_HELD, odd, True, open_runs.IN_USE),
            (file, status.LOCK_TAKEN, ok, False, status.CLOSE),
            (file, status.LOCK_TAKEN, ok, True, status.REMOVE),
            (file, status.LOCK_TAKEN, nothing, False, status.REMOVE),
            (file, status.LOCK_TAKEN, nothing, True, status.REMOVE),
            (file, status.LOCK_TAKEN, odd, False, status.LEFT),
            (file, status.LOCK_TAKEN, odd, True, status.REMOVE),
            (file, status.LOCK_CANNOT, ok, False, status.LEFT),
            (file, status.LOCK_NOT_TRIED, ok, False, status.LEFT),
            (file, status.LOCK_VANISHED, ok, False, open_runs.IGNORE),
            (other, status.LOCK_NOT_TRIED, ok, False, open_runs.IGNORE),
            (other, status.LOCK_TAKEN, ok, False, open_runs.IGNORE),
            (none, status.LOCK_NOT_TRIED, ok, False, open_runs.IGNORE),
        ):
            with self.subTest(liveness=liveness, lock=lock, request=request, outcome=outcome):
                self.assertEqual(open_runs.sweep_action(liveness, lock, request, outcome), expected)

    def test_a_taken_lock_gives_what_the_status_form_gives(self):
        for request in (status.REQUEST_OK, status.REQUEST_NONE, status.REQUEST_OTHER):
            for outcome in (True, False):
                with self.subTest(request=request, outcome=outcome):
                    self.assertEqual(
                        open_runs.sweep_action(
                            status.LIVENESS_FILE, status.LOCK_TAKEN, request, outcome
                        ),
                        status.settle_action(request, outcome),
                    )


class WhatTheSweepReports(unittest.TestCase):
    def test_a_time_is_read_as_seconds_since_the_epoch(self):
        for text, seconds in (
            ("1970-01-01T00:00:00.000+00:00", 0),
            ("2026-01-01T00:00:00.000+00:00", 1767225600),
            ("2026-12-15T21:05:58.123+00:00", 1797368758),
            ("2024-02-29T23:59:59.999+00:00", 1709251199),
        ):
            with self.subTest(text=text):
                self.assertEqual(open_runs.epoch_seconds_of(text), seconds)
        for text in (
            "",
            "now",
            "2026-02-30T00:00:00.000+00:00",
            "2026-01-01T00:00:00+00:00",
            None,
            5,
        ):
            with self.subTest(text=text):
                self.assertIsNone(open_runs.epoch_seconds_of(text))

    def test_the_report_names_what_was_closed_what_is_held_and_the_oldest_age(self):
        epoch = 1767225600
        seen = [
            ("a", status.CLOSE, None),
            ("b", open_runs.IN_USE, "2026-01-01T00:00:00.000+00:00"),
            ("c", status.REMOVE, None),
            ("d", open_runs.IN_USE, "2025-12-31T23:59:30.000+00:00"),
            ("e", status.LEFT, None),
            ("f", open_runs.IGNORE, None),
            ("g", status.CLOSE, None),
        ]
        self.assertEqual(
            open_runs.report(seen, 5, epoch + 20),
            {"closed": ["a", "g"], "open": 2, "oldest_open_seconds": 50, "not_reached": 5},
        )

    def test_with_nothing_held_the_age_is_null_and_with_nothing_closed_the_list_is_empty(self):
        self.assertEqual(
            open_runs.report([], 0, 0),
            {"closed": [], "open": 0, "oldest_open_seconds": None, "not_reached": 0},
        )

    def test_a_held_run_whose_time_cannot_be_read_counts_but_has_no_age(self):
        report = open_runs.report([("a", open_runs.IN_USE, None)], 0, 1767225600)
        self.assertEqual((report["open"], report["oldest_open_seconds"]), (1, None))

    def test_an_age_is_never_below_zero(self):
        seen = [("a", open_runs.IN_USE, "2026-01-01T00:00:10.000+00:00")]
        self.assertEqual(open_runs.report(seen, 0, 1767225600)["oldest_open_seconds"], 0)

    def test_the_keys_come_in_the_order_the_form_prints_them(self):
        self.assertEqual(
            list(open_runs.report([], 0, 0)),
            ["closed", "open", "oldest_open_seconds", "not_reached"],
        )

    def test_what_the_error_names_that_leave_a_location_to_the_claim(self):
        for name in ("ValueError", "FileNotFoundError", "NotADirectoryError"):
            self.assertTrue(open_runs.not_a_folder(name), name)
        for name in ("PermissionError", "RuntimeError", "OSError", "FileExistsError"):
            self.assertFalse(open_runs.not_a_folder(name), name)


class TheSweepFormOnARecordsFolder(unittest.TestCase):
    def test_a_dead_run_is_closed_with_a_late_record_and_its_file_is_removed(self):
        world = a_records_folder()
        plant_a_dead_run(world, "inj-1")
        plant_a_dead_run(world, "inj-2")
        code, report, err = sweep_form(world)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            report,
            {
                "closed": ["inj-1", "inj-2"],
                "open": 0,
                "oldest_open_seconds": None,
                "not_reached": 0,
            },
        )
        for request_id in ("inj-1", "inj-2"):
            record = json.loads(world.text_of(f"{RECORDS}/{request_id}.outcome.json"))
            ending = flat(record["receipt"])["ending"]
            self.assertEqual((ending["ending"], ending["reason"]), ("execution_failed", "lost"))
            self.assertNotIn(f"{RECORDS}/{request_id}.liveness.json", world.files)
        self.assertEqual(world.locks_held, set())

    def test_a_second_sweep_closes_nothing_and_changes_nothing(self):
        world = a_records_folder()
        plant_a_dead_run(world, "inj-1")
        sweep_form(world)
        before = everything(world)
        code, report, err = sweep_form(world)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(report["closed"], [])
        self.assertEqual(everything(world), before)

    def test_a_live_run_is_open_and_untouched_and_its_age_is_from_its_request_time(self):
        world = a_records_folder()
        plant_a_live_run(world, "inj-1")
        world.t = 12.7
        before = everything(world)
        code, report, _ = sweep_form(world)
        self.assertEqual(code, 0)
        self.assertEqual(
            report, {"closed": [], "open": 1, "oldest_open_seconds": 12, "not_reached": 0}
        )
        self.assertEqual(everything(world), before)

    def test_a_dead_run_with_its_outcome_beside_loses_its_file_and_is_not_closed(self):
        world = a_records_folder()
        plant_a_dead_run(world, "inj-1")
        outcome = test_status_answer.outcome_bytes("ended_by_itself", "ended")
        world.put_file(OUTCOME, outcome)
        _, report, _ = sweep_form(world)
        self.assertEqual(report["closed"], [])
        self.assertNotIn(LIVENESS, world.files)
        self.assertEqual(bytes(world.files[OUTCOME]), outcome)

    def test_a_dead_run_with_no_request_record_loses_its_file_and_writes_nothing(self):
        world = a_records_folder()
        world.put_file(LIVENESS, "")
        _, report, _ = sweep_form(world)
        self.assertEqual(report["closed"], [])
        self.assertEqual(world.names_in(RECORDS), [])

    def test_a_request_record_that_is_not_the_runs_own_is_left_and_never_closed(self):
        world = a_records_folder()
        plant_a_dead_run(world, "inj-1", request=request_text("inj-1", header_id="inj-9"))
        plant_a_dead_run(world, "inj-2", request="not json at all")
        plant_a_dead_run(world, "inj-3", request="{}")
        before = everything(world)
        code, report, err = sweep_form(world)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(report["closed"], [])
        self.assertEqual(everything(world), before)

    def test_a_liveness_name_that_is_not_a_regular_file_is_ignored(self):
        world = a_records_folder()
        world.put_file(f"{RECORDS}/inj-1.request.json", request_text("inj-1"))
        world.put_link(LIVENESS, "/somewhere")
        world.put_pipe(f"{RECORDS}/inj-2.liveness.json")
        world.put_file(f"{RECORDS}/inj-2.request.json", request_text("inj-2"))
        before = everything(world)
        code, report, _ = sweep_form(world)
        self.assertEqual((code, report["closed"], report["open"]), (0, [], 0))
        self.assertEqual(everything(world), before)
        self.assertEqual(world.links, {LIVENESS: "/somewhere"})

    def test_a_request_record_with_no_liveness_file_is_not_open(self):
        world = a_records_folder()
        world.put_file(f"{RECORDS}/inj-1.request.json", request_text("inj-1"))
        before = everything(world)
        _, report, _ = sweep_form(world)
        self.assertEqual(
            report, {"closed": [], "open": 0, "oldest_open_seconds": None, "not_reached": 0}
        )
        self.assertEqual(everything(world), before)

    def test_a_lock_that_cannot_be_tried_leaves_the_run_for_the_next_call(self):
        world = a_records_folder()
        plant_a_dead_run(world, "inj-1")
        world.will_raise("files.try_lock", PermissionError(LIVENESS))
        before = everything(world)
        code, report, _ = sweep_form(world)
        self.assertEqual((code, report["closed"]), (0, []))
        self.assertEqual(everything(world), before)
        self.assertEqual(sweep_form(world)[1]["closed"], ["inj-1"])

    def test_a_run_whose_file_went_before_its_lock_is_ignored(self):
        world = a_records_folder()
        plant_a_dead_run(world, "inj-1")
        world.will_raise("files.try_lock", FileNotFoundError(LIVENESS))
        code, report, _ = sweep_form(world)
        self.assertEqual((code, report["closed"]), (0, []))

    def test_an_outcome_record_that_appears_first_stands(self):
        world = a_records_folder()
        plant_a_dead_run(world, "inj-1")
        first = test_status_answer.outcome_bytes("ended_by_itself", "ended")
        world.on_call("clock.timestamp", lambda: world.put_file(OUTCOME, first))
        code, report, _ = sweep_form(world)
        self.assertEqual(code, 0)
        self.assertEqual(bytes(world.files[OUTCOME]), first)
        self.assertNotIn(LIVENESS, world.files)

    def test_the_sweep_removes_nothing_but_liveness_files(self):
        world = a_records_folder()
        plant_a_dead_run(world, "inj-1")
        world.put_file(f"{RECORDS}/inj-5.request.json", request_text("inj-5"))
        world.put_file(
            f"{RECORDS}/inj-5.outcome.json",
            test_status_answer.outcome_bytes("ended_by_itself", "ended"),
        )
        world.put_file(f"{RECORDS}/inj-5.stop.json", "{}")
        world.put_file(f"{RECORDS}/notes.txt", "mine")
        before = everything(world)
        sweep_form(world)
        gone = set(before) - set(world.files)
        self.assertEqual(gone, {LIVENESS})
        for name in set(before) - {LIVENESS}:
            self.assertEqual(bytes(world.files[name]), before[name], name)

    def test_thirty_open_requests_are_taken_in_name_order_twenty_five_at_a_time(self):
        world = a_records_folder()
        names = [f"r-{number:02d}" for number in range(30)]
        for request_id in reversed(names):
            plant_a_dead_run(world, request_id)
        _, first, _ = sweep_form(world)
        self.assertEqual((first["closed"], first["not_reached"]), (names[:25], 5))
        _, second, _ = sweep_form(world)
        self.assertEqual((second["closed"], second["not_reached"]), (names[25:], 0))

    def test_a_clock_that_passes_two_seconds_after_the_third_stops_there(self):
        world = a_records_folder()
        for request_id in ("a", "b", "c", "d", "e"):
            plant_a_dead_run(world, request_id)
        # the third request's lock is the sixth call: the clock moves 2 seconds as it is let go
        world.on_call("files.release_lock", lambda: setattr(world, "t", world.t + 2.0), nth=3)
        _, report, _ = sweep_form(world)
        self.assertEqual((report["closed"], report["not_reached"]), (["a", "b", "c"], 2))
        self.assertEqual(sweep_form(world)[1]["closed"], ["d", "e"])

    def test_the_time_is_a_value_the_sweep_does_not_wait_for(self):
        world = a_records_folder()
        plant_a_dead_run(world, "inj-1")
        sweep_form(world)
        self.assertEqual(world.calls("clock.sleep"), [])

    def test_a_folder_that_cannot_be_opened_is_refused_with_one_line_and_nothing_on_stdout(self):
        world = a_records_folder()
        world.put_link("/link", RECORDS)
        for folder in ("relative", "/absent", "/link", f"{RECORDS}/../records"):
            with self.subTest(folder=folder):
                code, report, err = sweep_form(world, folder)
                self.assertEqual((code, report), (1, None))
                self.assertRegex(err, r"^shuttle: sweep: ")
                self.assertEqual(len(err.splitlines()), 1)

    def test_a_look_that_fails_part_way_is_refused_and_what_was_closed_stays_closed(self):
        world = a_records_folder()
        plant_a_dead_run(world, "a")
        plant_a_dead_run(world, "b")
        world.will_raise("files.look_at", PermissionError(RECORDS), nth=5)
        code, report, err = sweep_form(world)
        self.assertEqual((code, report), (1, None))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn("a look at the folder failed", err)
        self.assertEqual(world.locks_held, set())
        self.assertEqual(world.calls("files.release_held") != [], True)


class TheRunSweepsOnceBeforeItsClaimAndOnceAfterItsOutcome(unittest.TestCase):
    def test_the_table_holds_the_sweep_step_just_before_the_claim(self):
        names = [name for name, _ in run.STEPS]
        self.assertEqual(names.index("sweep_records") + 1, names.index("claim_request_id"))
        self.assertEqual(names[0], "read_and_validate_document")

    def sweeps(self, world):
        """The positions in the log of each look at the records folder's names."""
        return [at for at, (op, _, _) in enumerate(world.log) if op == "files.names_in_held"]

    def at(self, world, operation, *arguments):
        return next(
            at
            for at, (op, args, _) in enumerate(world.log)
            if op == operation and args[: len(arguments)] == arguments
        )

    def test_one_sweep_before_the_liveness_file_is_made_and_one_after_it_is_removed(self):
        world = scenes.scene()
        scenes.run_in(world)
        first, second = self.sweeps(world)
        made = self.at(world, "files.create_lock", LIVENESS)
        outcome = self.at(world, "files.link", f"{OUTCOME}.tmp-0000002")
        let_go = self.at(world, "files.release_lock", LIVENESS)
        self.assertLess(first, made)
        self.assertLess(let_go, second)
        self.assertLess(outcome, second)

    def test_nothing_of_the_sweep_is_between_the_files_creation_and_the_outcome_records_link(self):
        world = scenes.scene()
        scenes.run_in(world)
        made = self.at(world, "files.create_lock", LIVENESS)
        outcome = self.at(world, "files.link", f"{OUTCOME}.tmp-0000002")
        for at in range(made, outcome + 1):
            self.assertNotIn(
                world.log[at][0],
                ("files.names_in_held", "files.hold_walked_folder", "files.release_held"),
                world.log[at],
            )

    def test_a_stale_file_of_the_same_id_is_cleared_by_the_sweep_before_the_claim(self):
        world = scenes.scene()
        world.put_file(LIVENESS, "")  # a run of this id killed before its claim
        code, _, err = scenes.run_in(world)
        self.assertEqual(code, 0, err)
        self.assertEqual(
            [args for args, _ in world.calls("files.release_lock")][0], (LIVENESS, True)
        )
        # the run's own file was made once the sweep had removed the stale one
        self.assertEqual(len(world.calls("files.create_lock")), 2)

    def test_a_run_that_wrote_no_outcome_record_does_not_sweep_after(self):
        world = scenes.scene()
        steps = [step for step in run.STEPS if step[0] != "write_outcome_record"]
        world.will_raise("files.link", OSError("injected"), nth=2)  # the outcome record's link
        scenes.run_in(world, steps)
        self.assertNotIn(OUTCOME, world.files)
        self.assertEqual(len(self.sweeps(world)), 1)

    def test_a_records_location_through_the_place_is_not_swept(self):
        world = scenes.scene(scenes.document(records_location="/place/rl"))
        world.put_link("/place/rl", "/records")
        code, _, _ = scenes.run_in(world)
        self.assertEqual(code, 1)
        for operation in ("files.names_in_held", "files.hold_walked_folder", "files.release_held"):
            self.assertEqual(world.calls(operation), [], operation)

    def test_a_records_location_that_is_not_there_is_left_to_the_claim_without_a_word(self):
        world = scenes.scene(scenes.document(records_location="/absent"))
        code, _, err = scenes.run_in(world)
        self.assertEqual(code, 1)
        self.assertNotIn(SWEEP_LINE, err)
        self.assertEqual(len(err.splitlines()), 1)

    def test_a_dead_run_of_another_id_is_closed_by_the_sweep_before_the_claim(self):
        world = scenes.scene()
        plant_a_dead_run(world, "other")
        scenes.run_in(world)
        self.assertIn(f"{RECORDS}/other.outcome.json", world.files)
        self.assertNotIn(f"{RECORDS}/other.liveness.json", world.files)

    def test_a_live_run_of_another_id_is_left_alone_and_does_not_change_the_ending(self):
        world = scenes.scene()
        plant_a_live_run(world, "other")
        code, _, err = scenes.run_in(world)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"{RECORDS}/other.liveness.json", world.files)
        self.assertNotIn(f"{RECORDS}/other.outcome.json", world.files)


class EachOperationOfTheSweepFailingInTurn(unittest.TestCase):
    """The sweep never changes the run's ending, its record or its exit code: a failure is one line
    on standard error and nothing more. The world holds a dead run to close, one to leave and a
    live one, so every operation of the sweep is used, in both places."""

    def a_world(self):
        world = scenes.scene()
        plant_a_dead_run(world, "dead")
        plant_a_dead_run(world, "left", request="not json")
        plant_a_live_run(world, "live")
        return world

    def the_record(self, world):
        ending = flat(scenes.outcome(world)["receipt"])["ending"]
        return {name: value for name, value in ending.items() if name != "receipt_id"}

    def sweep_windows(self, world):
        """The (operation, nth call to it) of each operation inside a sweep, by the log of a run."""
        counts, found, inside = {}, [], False
        for op, _, _ in world.log:
            counts[op] = counts.get(op, 0) + 1
            if op == "files.hold_walked_folder":
                inside = True
            if inside:
                found.append((op, counts[op]))
            if op == "files.release_held":
                inside = False
        return found

    def test_the_ending_the_record_and_the_exit_code_stay_and_one_line_says_so(self):
        baseline = self.a_world()
        code, lines, err = scenes.run_in(baseline)
        self.assertEqual(err, "")
        windows = self.sweep_windows(baseline)
        self.assertGreater(len(windows), 20)
        for operation, nth in windows:
            with self.subTest(operation=operation, nth=nth):
                world = self.a_world()
                world.will_raise(operation, RuntimeError("injected"), nth=nth)
                got, got_lines, got_err = scenes.run_in(world)
                self.assertEqual((got, got_lines), (code, lines))
                self.assertEqual(self.the_record(world), self.the_record(baseline))
                said = got_err.splitlines()
                self.assertTrue(all(SWEEP_LINE in line for line in said), got_err)
                self.assertEqual(len(said), self.lines_expected(operation, nth), got_err)
                # a lock whose release was the failing operation is the one still held
                self.assertLessEqual(len(world.locks_held), operation == "files.release_lock")

    def lines_expected(self, operation, nth):
        if operation == "files.remove":
            return 0  # the record write's own clean-up of its temporary name is allowed to fail
        if (operation, nth) == ("files.release_held", 1):
            return (
                2  # a folder that could not be let go stays held, so the second sweep says so too
            )
        return 1


if __name__ == "__main__":
    unittest.main()
