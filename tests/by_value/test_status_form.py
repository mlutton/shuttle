"""By value: the liveness file and the status form on the simulated world. The world's lock files
stand for a live Shuttle (one held elsewhere) and a killed one (a file nobody holds), and its log
says which operation came before which.
"""

import importlib
import io
import json
import os
import sys
import unittest

from shuttle.shell import cli, run, usage

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
simulated = importlib.import_module("rehearsal.simulated_world")
flat = importlib.import_module("rehearsal.receipts").flat
test_status_answer = importlib.import_module("by_value.test_status_answer")

RECORDS = scenes.RECORDS
REQUEST = f"{RECORDS}/inj-1.request.json"
OUTCOME = f"{RECORDS}/inj-1.outcome.json"
LIVENESS = f"{RECORDS}/inj-1.liveness.json"
REQUEST_TEXT = json.dumps({"header": test_status_answer.HEADER, "input": "{}"})


def an_outcome(ending="ended_by_itself", reason="ended"):
    return test_status_answer.outcome_bytes(ending, reason)


def world_with_a_request():
    world = simulated.SimulatedWorld()
    world.make_folder(RECORDS)
    world.put_file(REQUEST, REQUEST_TEXT)
    return world


def status_of(world, folder=RECORDS, request_id="inj-1"):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(["status", folder, request_id], out, err, world.operations, world.means)
    return code, out.getvalue(), err.getvalue()


def _the_path(operation, arguments):
    """The name an operation of the log acted on: a link's new name, else its first argument."""
    if not arguments:
        return None
    return arguments[-1] if operation == "files.link" else arguments[0]


def everything(world):
    return {name: bytes(data) for name, data in world.files.items()}


class TheLivenessFileOfARun(unittest.TestCase):
    def test_it_is_made_and_locked_before_the_request_record_is_linked(self):
        world = scenes.scene()
        scenes.run_in(world)
        names = [(op, _the_path(op, args)) for op, args, _ in world.log]
        made = names.index(("files.create_lock", LIVENESS))
        claimed = names.index(("files.link", REQUEST))
        self.assertLess(made, claimed)

    def test_it_is_let_go_and_removed_after_the_outcome_record_is_linked(self):
        world = scenes.scene()
        scenes.run_in(world)
        names = [(op, _the_path(op, args)) for op, args, _ in world.log]
        written = names.index(("files.link", OUTCOME))
        released = [at for at, (op, _) in enumerate(names) if op == "files.release_lock"]
        self.assertEqual(len(released), 2)  # the run area's lock and the liveness file
        self.assertEqual(
            [args for op, args, _ in world.log if op == "files.release_lock"][-1], (LIVENESS, True)
        )
        self.assertLess(written, released[-1])
        self.assertNotIn(LIVENESS, world.files)
        self.assertEqual(world.locks_held, set())

    def test_it_is_there_with_its_lock_held_while_the_run_is_in_flight(self):
        world = scenes.scene()
        seen = []
        world.on_call(
            "processes.start", lambda: seen.append((LIVENESS in world.files, set(world.locks_held)))
        )
        scenes.run_in(world)
        ((there, held),) = seen
        self.assertTrue(there)
        self.assertIn(LIVENESS, held)

    def test_a_conclusion_the_clean_up_writes_is_linked_before_the_file_is_removed(self):
        """The last step did not run, so the clean-up writes the outcome record: removing the file
        first would let a status close the run as lost, and the run's own write would lose."""
        world = scenes.scene()
        steps = [step for step in run.STEPS if step[0] != "write_outcome_record"]
        scenes.run_in(world, steps)
        names = [(op, _the_path(op, args)) for op, args, _ in world.log]
        written = names.index(("files.link", OUTCOME))
        released = [
            at
            for at, (op, args) in enumerate((op, args) for op, args, _ in world.log)
            if op == "files.release_lock" and args == (LIVENESS, True)
        ]
        self.assertEqual(len(released), 1)
        self.assertLess(written, released[0])
        self.assertIn(OUTCOME, world.files)
        self.assertNotIn(LIVENESS, world.files)

    def test_a_records_location_through_the_place_is_refused_before_any_liveness_file_or_sweep(
        self,
    ):
        world = scenes.scene(scenes.document(records_location="/place/rl"))
        world.put_link("/place/rl", "/records")
        code, _, err = scenes.run_in(world)
        self.assertEqual(code, 1)
        self.assertIn("goes through the place", err)
        for operation in (
            "files.create_lock",
            "files.release_lock",
            "files.link",
            "files.write_new",
            "files.list_names",
        ):
            self.assertEqual(world.calls(operation), [], operation)
        self.assertEqual(world.names_in("/records"), [])

    def test_a_write_that_failed_leaves_it_with_a_free_lock_and_the_request_unclosed(self):
        world = scenes.scene()
        world.will_raise("files.link", OSError("injected"), nth=2)  # the outcome record's link
        code, _, _ = scenes.run_in(world)
        self.assertEqual(code, 1)
        self.assertIn(LIVENESS, world.files)
        self.assertNotIn(LIVENESS, world.locks_held)
        self.assertIn(REQUEST, world.files)
        self.assertNotIn(OUTCOME, world.files)

    def test_a_run_refused_for_a_used_id_removes_only_what_it_made(self):
        world = scenes.scene()
        scenes.run_in(world)
        before = everything(world)
        code, _, err = scenes.run_in(world)
        self.assertEqual(code, 1)
        self.assertIn("inj-1", err)
        self.assertEqual(everything(world), before)
        self.assertEqual(world.locks_held, set())

    def test_a_second_run_of_a_live_one_is_refused_and_leaves_the_first_ones_file(self):
        world = scenes.scene()
        world.put_file(REQUEST, REQUEST_TEXT)
        world.put_lock_held_elsewhere(LIVENESS)
        before = everything(world)
        code, _, _ = scenes.run_in(world)
        self.assertEqual(code, 1)
        self.assertEqual(everything(world), before)
        self.assertIn(LIVENESS, world.locked_elsewhere)

    def test_a_file_left_by_a_killed_run_with_no_request_record_is_settled_and_replaced(self):
        world = scenes.scene()
        world.put_file(LIVENESS, "")  # killed between the file and the claim
        code, out, err = scenes.run_in(world)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out[-1], "ended_by_itself")
        self.assertNotIn(LIVENESS, world.files)

    def test_a_file_left_beside_an_outcome_record_is_removed_and_the_id_is_used(self):
        world = scenes.scene()
        world.put_file(OUTCOME, an_outcome())
        world.put_file(LIVENESS, "")
        before = bytes(world.files[OUTCOME])
        code, _, _ = scenes.run_in(world)
        self.assertEqual(code, 1)
        self.assertNotIn(LIVENESS, world.files)
        self.assertEqual(bytes(world.files[OUTCOME]), before)

    def test_a_killed_runs_file_beside_its_request_closes_it_lost_and_the_id_is_used(self):
        world = scenes.scene()
        world.put_file(REQUEST, REQUEST_TEXT)
        world.put_file(LIVENESS, "")
        code, _, _ = scenes.run_in(world)
        self.assertEqual(code, 1)
        ending = flat(json.loads(world.text_of(OUTCOME))["receipt"])["ending"]
        self.assertEqual((ending["ending"], ending["reason"]), ("execution_failed", "lost"))
        self.assertNotIn(LIVENESS, world.files)


class TheStatusFormAnswers(unittest.TestCase):
    def test_a_live_run_is_running_and_nothing_is_written(self):
        world = world_with_a_request()
        world.put_lock_held_elsewhere(LIVENESS)
        before = everything(world)
        self.assertEqual(status_of(world), (0, "running\n", ""))
        self.assertEqual(everything(world), before)
        self.assertEqual(world.locks_held, set())

    def test_a_run_that_ended_reads_ended_whatever_else_is_beside_it(self):
        for ending, reason in (
            ("ended_by_itself", "ended"),
            ("time_limit", "time_limit"),
            ("stopped_from_outside", "stop_record"),
            ("execution_failed", "delivery_failed"),
        ):
            with self.subTest(ending=ending):
                world = world_with_a_request()
                world.put_file(OUTCOME, an_outcome(ending, reason))
                self.assertEqual(status_of(world), (0, "ended\n", ""))

    def test_a_killed_run_is_closed_lost_and_a_second_call_changes_nothing(self):
        world = world_with_a_request()
        world.put_file(LIVENESS, "")
        self.assertEqual(status_of(world), (0, "lost\n", ""))
        record = json.loads(world.text_of(OUTCOME))
        ending = flat(record["receipt"])["ending"]
        self.assertEqual((ending["ending"], ending["reason"]), ("execution_failed", "lost"))
        self.assertNotIn(LIVENESS, world.files)
        self.assertEqual(world.locks_held, set())
        after_first = everything(world)
        self.assertEqual(status_of(world), (0, "lost\n", ""))
        self.assertEqual(everything(world), after_first)

    def test_a_record_that_appears_between_the_decision_and_the_write_stands(self):
        world = world_with_a_request()
        world.put_file(LIVENESS, "")
        real = an_outcome("ended_by_itself", "ended")
        world.on_call("files.link", lambda: world.put_file(OUTCOME, real))
        self.assertEqual(status_of(world), (0, "ended\n", ""))
        self.assertEqual(bytes(world.files[OUTCOME]), real)
        self.assertNotIn(LIVENESS, world.files)
        self.assertEqual([n for n in world.files if ".tmp-" in n], [])

    def test_the_other_closer_wins_a_file_that_vanished_after_the_first_look(self):
        world = world_with_a_request()
        world.put_file(LIVENESS, "")
        late = an_outcome("execution_failed", "lost")

        def the_other_closer():
            world.put_file(OUTCOME, late)
            del world.files[LIVENESS]

        world.on_call("files.try_lock", the_other_closer)
        self.assertEqual(status_of(world), (0, "lost\n", ""))
        self.assertEqual(bytes(world.files[OUTCOME]), late)

    def test_a_file_that_vanished_and_no_record_is_a_refusal(self):
        world = world_with_a_request()
        world.put_file(LIVENESS, "")
        world.on_call("files.try_lock", lambda: world.files.pop(LIVENESS))
        code, out, err = status_of(world)
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertEqual(sorted(world.files), [REQUEST])  # nothing was written

    def test_each_case_that_cannot_be_established_is_one_line_and_writes_nothing(self):
        def other_outcome(world):
            world.put_file(OUTCOME, "not json")

        def foreign_request(world):
            world.put_file(
                REQUEST,
                json.dumps(
                    {"header": {**test_status_answer.HEADER, "request_id": "inj-2"}, "input": ""}
                ),
            )
            world.put_lock_held_elsewhere(LIVENESS)

        def no_request(world):
            del world.files[REQUEST]
            world.put_lock_held_elsewhere(LIVENESS)

        def no_liveness(world):
            pass

        def a_link(world):
            world.put_link(LIVENESS, "/elsewhere")

        def a_folder(world):
            world.make_folder(LIVENESS)

        def a_pipe(world):
            world.put_pipe(LIVENESS)

        def a_lock_that_cannot_be_tried(world):
            world.put_file(LIVENESS, "")
            world.will_raise("files.try_lock", PermissionError("injected"))

        cases = [
            other_outcome,
            foreign_request,
            no_request,
            no_liveness,
            a_link,
            a_folder,
            a_pipe,
            a_lock_that_cannot_be_tried,
        ]
        for case in cases:
            with self.subTest(case=case.__name__):
                world = world_with_a_request()
                case(world)
                before = everything(world)
                code, out, err = status_of(world)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertEqual(everything(world), before)
                self.assertEqual(world.locks_held, set())

    def test_a_relative_folder_an_unopenable_one_and_a_bad_id_are_refusals(self):
        world = world_with_a_request()
        for arguments in (("relative/dir", "inj-1"), ("/no/such", "inj-1"), (RECORDS, "a.b")):
            with self.subTest(arguments=arguments):
                out, err = io.StringIO(), io.StringIO()
                code = cli.main(["status", *arguments], out, err, world.operations, world.means)
                self.assertEqual((code, out.getvalue()), (1, ""))
                self.assertEqual(len(err.getvalue().splitlines()), 1)

    def test_it_touches_nothing_outside_the_records_folder(self):
        world = world_with_a_request()
        world.put_file(LIVENESS, "")
        world.make_folder("/tmp")
        world.put_file("/tmp/shuttle-area-x.lock", "")
        world.make_folder("/tmp/shuttle-area-x")
        before = {n: d for n, d in everything(world).items() if n.startswith("/tmp")}
        folders = set(world.folders)
        status_of(world)
        self.assertEqual(
            {n: d for n, d in everything(world).items() if n.startswith("/tmp")}, before
        )
        self.assertEqual(world.folders, folders)
        for operation in ("files.list_names", "files.temporary_folder", "boundary.list_units"):
            self.assertEqual(world.calls(operation), [], operation)


class TheUsageFormCountsALateRecord(unittest.TestCase):
    def test_a_late_record_is_a_completed_outcome_with_cannot_tell_tokens(self):
        world = world_with_a_request()
        world.put_file(LIVENESS, "")
        status_of(world)
        out, err = io.StringIO(), io.StringIO()
        usage.usage(RECORDS, None, None, out, err, world.operations)
        totals = json.loads(out.getvalue())
        self.assertEqual(err.getvalue(), "")
        counts = totals["counts"]
        self.assertEqual((counts["candidates"], counts["accepted"], counts["malformed"]), (1, 1, 0))
        self.assertEqual(totals["overall"]["runs"], 1)
        self.assertEqual(totals["overall"]["overall"]["tokens_in"]["cannot_tell"], 1)


if __name__ == "__main__":
    unittest.main()
