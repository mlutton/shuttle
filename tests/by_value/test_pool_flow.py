"""Whole runs and checks on the simulated world with a limit on runs at once, and the ticket label.

The pooled request is the tool driver's; the command driver's is never limited. The limits file and
the slot folder are the simulated world's, at the fixed paths.
"""

import io
import json
import unittest

from shuttle.shell import check_form

from by_value import test_executor_drivers as tool_runs
from rehearsal import scene as scenes
from rehearsal.receipts import flat
from rehearsal.simulated_world import LIMITS_PATH, SLOTS_FOLDER, limits_text

POOL = tool_runs.PROGRAM
FIRST = f"{SLOTS_FOLDER}/{POOL}-1"
SECOND = f"{SLOTS_FOLDER}/{POOL}-2"


def pooled(limit=1, held=(), **extra):
    """A world whose request is in a pool with this limit, and these slots held elsewhere, each
    given as (number, seconds ago its holder started)."""
    world = tool_runs.world_for(
        "events-finished.jsonl", "last-message-statement.json", tool_runs.document(**extra)
    )
    world.put_limits(limits_text(limit))
    world.make_slot_folder()
    now = world.operations.clock.epoch_seconds()
    for number, ago in held:
        world.put_held_slot(f"{POOL}-{number}", f"{now - ago}\n")
    world.counts.clear()
    return world


def full():
    return pooled(held=((1, 200),))


def ran(world):
    code, _, _ = scenes.run_in(world)
    return code, flat(scenes.outcome(world)["receipt"])["ending"]


def checked(world):
    """(exit code, the record the check would write or None, standard error)."""
    out, err = io.StringIO(), io.StringIO()
    code = check_form.check(scenes.DOCUMENT, out, err, world.operations, world.scopes_for)
    records = [json.loads(line) for line in out.getvalue().splitlines() if line.startswith("{")]
    return code, records[0] if records else None, err.getvalue()


def ending_of(test, record):
    """The ending of a record the check wrote; a failure when it wrote none."""
    test.assertIsNotNone(record, "the check wrote no record: it refused nothing")
    return flat(record["receipt"])["ending"]


def refused(ending):
    return ending["ending"], ending["reason"], ending["failed_step"]


class AFullPool(unittest.TestCase):
    def test_a_run_over_the_limit_is_refused_with_the_seconds_to_wait(self):
        world = full()
        code, ending = ran(world)
        self.assertEqual(refused(ending), ("could_not_start", "pool_full", "pool"))
        self.assertEqual(ending.get("retry_after_seconds"), 1000)  # a typical 1200, 200 gone
        self.assertEqual(code, 2)
        self.assertIn("try again in 1000 seconds", ending["reason_text"])
        self.assertIn("a limit of 1", ending["reason_text"])
        self.assertIn("a new request with a new id", ending["reason_text"])
        self.assertEqual(world.started, [])
        self.assertNotIn(f"{SLOTS_FOLDER}/{POOL}.mutex", world.locks_held)

    def test_a_full_pool_starts_no_gate(self):
        gate = {"name": "quota", "command": "tool", "arguments": [], "limit_seconds": 5}
        world = pooled(held=((1, 200),), gates=[gate])
        _, ending = ran(world)
        self.assertEqual(refused(ending), ("could_not_start", "pool_full", "pool"))
        self.assertEqual(world.started, [])

    def test_a_limit_of_none_at_once_gives_no_wait_and_looks_at_no_slot_folder(self):
        world = tool_runs.world_for("events-finished.jsonl", "last-message-statement.json")
        world.put_limits(limits_text(0))
        _, ending = ran(world)
        self.assertEqual(refused(ending), ("could_not_start", "pool_full", "pool"))
        self.assertEqual(ending.get("retry_after_seconds"), "none")
        self.assertIn("allows 0 runs at once", ending["reason_text"])
        self.assertIsNone(world.counts.get("pools.slots_folder"))

    def test_the_check_says_the_same_without_the_used_id_and_makes_no_slot_file(self):
        world = pooled(held=((1, 200),))
        code, record, _ = checked(world)
        ending = ending_of(self, record)
        self.assertEqual(refused(ending), ("could_not_start", "pool_full", "pool"))
        self.assertEqual(ending.get("retry_after_seconds"), 1000)
        self.assertEqual(code, 0)  # a check that ran to its end, refusing or not
        self.assertNotIn("new id", ending["reason_text"])
        self.assertNotIn(SECOND, world.files)
        self.assertEqual(world.locks_held, set())

    def test_the_check_of_a_pool_with_room_keeps_no_slot(self):
        world = pooled()
        code, record, error = checked(world)
        self.assertEqual((code, record), (0, None), error)
        self.assertNotIn(FIRST, world.files)
        self.assertEqual(world.locks_held, set())


class APoolWithRoom(unittest.TestCase):
    def test_the_run_takes_the_lowest_free_slot_writes_its_start_and_keeps_it(self):
        world = pooled(limit=2, held=((1, 200),))
        _, ending = ran(world)
        self.assertEqual(ending["ending"], "ended_by_itself")
        self.assertEqual(ending.get("retry_after_seconds"), "none")
        self.assertRegex(world.text_of(SECOND), r"\A[0-9]{10}\n\Z")
        self.assertEqual(world.locks_held & {FIRST, SECOND}, {SECOND})
        self.assertNotIn(f"{SLOTS_FOLDER}/{POOL}.mutex", world.locks_held)

    def test_with_no_limits_file_nothing_is_limited(self):
        world = tool_runs.world_for("events-finished.jsonl", "last-message-statement.json")
        _, ending = ran(world)
        self.assertEqual(ending["ending"], "ended_by_itself")
        self.assertIsNone(world.counts.get("pools.slots_folder"))
        self.assertIsNone(world.counts.get("pools.try_slot"))

    def test_the_command_driver_is_never_limited(self):
        world = scenes.scene()
        world.put_limits("not a limits file")
        _, ending = ran(world)
        self.assertEqual(ending["ending"], "ended_by_itself")
        self.assertEqual([name for name in world.counts if name.startswith("pools.")], [])


def unusable_limits(world):
    world.put_limits(owner=1000)


def no_slot_folder(world):
    world.folders.discard(SLOTS_FOLDER)


def mutex_held(world):
    world.put_held_slot(f"{POOL}.mutex")


def slot_that_is_a_folder(world):
    world.make_folder(FIRST)


def slot_that_cannot_be_written(world):
    world.will_raise("pools.write_slot", OSError("no space"))


class WhatCannotBeUsedRefuses(unittest.TestCase):
    TABLE = (
        (unusable_limits, "limits_not_usable", "is not owned by root"),
        (no_slot_folder, "slots_not_usable", "could not be listed"),
        (mutex_held, "slots_not_usable", "was not had within 5 seconds"),
        (slot_that_is_a_folder, "slots_not_usable", "IsADirectoryError"),
        (slot_that_cannot_be_written, "slots_not_usable", "OSError"),
    )

    def test_each_ends_could_not_start_at_the_pool_step_with_no_wait(self):
        for break_it, reason, says in self.TABLE:
            with self.subTest(break_it.__name__):
                world = pooled()
                break_it(world)
                code, ending = ran(world)
                self.assertEqual(refused(ending), ("could_not_start", reason, "pool"))
                self.assertEqual(ending.get("retry_after_seconds"), "none")
                self.assertEqual(code, 2)
                self.assertIn(says, ending["reason_text"])
                self.assertEqual(world.started, [])
                self.assertEqual(world.locks_held & {FIRST}, set())  # a lock taken is let go

    def test_the_check_refuses_for_the_same_reasons(self):
        for break_it, reason, _ in self.TABLE[:-1]:  # the check writes no slot
            with self.subTest(break_it.__name__):
                world = pooled()
                break_it(world)
                code, record, _ = checked(world)
                ending = ending_of(self, record)
                self.assertEqual(refused(ending), ("could_not_start", reason, "pool"))
                self.assertEqual(code, 0)

    def test_the_limits_path_is_named_in_the_refusal(self):
        world = pooled()
        world.put_limits("{")
        _, ending = ran(world)
        self.assertIn(LIMITS_PATH, ending["reason_text"])


class SomethingElseInTheStep(unittest.TestCase):
    def test_a_signal_during_the_step_stops_the_run_before_anything_starts(self):
        world = pooled()
        world.on_call("pools.take_mutex", lambda: world.deliver("SIGINT"))
        _, ending = ran(world)
        self.assertEqual(
            (ending["ending"], ending["reason"]), ("could_not_start", "stopped"), ending
        )
        self.assertEqual(world.started, [])

    def test_any_other_error_is_an_execution_error_of_the_pool_step(self):
        for operation in ("pools.read_limits", "pools.try_slot", "clock.epoch_seconds"):
            with self.subTest(operation):
                world = pooled()
                world.will_raise(operation, RuntimeError("injected"))
                _, ending = ran(world)
                self.assertEqual(refused(ending), ("could_not_start", "execution_error", "pool"))
                self.assertEqual(world.started, [])

    def test_the_check_ends_with_one_line_and_exit_1_whatever_the_look_raises(self):
        for error in (RuntimeError, KeyboardInterrupt, SystemExit, GeneratorExit):
            with self.subTest(error.__name__):
                world = pooled()
                world.will_raise("pools.read_limits", error("injected"))
                code, record, said = checked(world)
                self.assertEqual((code, record), (1, None))
                self.assertEqual(len(said.splitlines()), 1, said)
                self.assertIn(f"could not be completed ({error.__name__})", said)


class TheTicketLabel(unittest.TestCase):
    def headers(self, world):
        request = json.loads(world.text_of(f"{scenes.RECORDS}/{scenes.REQUEST_ID}.request.json"))
        return request["header"].get("ticket"), scenes.outcome(world)["header"].get("ticket")

    def test_it_is_in_both_records_and_none_when_the_request_has_none(self):
        for extra, kept in (({"ticket": "a/b_c-d.e#1:2"}, "a/b_c-d.e#1:2"), ({}, "none")):
            with self.subTest(kept):
                world = scenes.scene(scenes.document(**extra))
                ran(world)
                self.assertEqual(self.headers(world), (kept, kept))

    def test_128_characters_are_taken(self):
        world = scenes.scene(scenes.document(ticket="t" * 128))
        ran(world)
        self.assertEqual(self.headers(world), ("t" * 128,) * 2)

    def test_anything_else_is_refused_with_no_record(self):
        for bad in ("t" * 129, "", "a b", "café", "a\n", 12):
            with self.subTest(repr(bad)):
                world = scenes.scene(scenes.document(ticket=bad))
                code, lines, error = scenes.run_in(world)
                self.assertEqual(code, 1)
                self.assertIn("ticket is not", "".join(lines) + error)
                self.assertEqual(
                    [name for name in world.files if name.startswith(scenes.RECORDS)], []
                )

    def test_the_executor_is_not_told_it(self):
        world = pooled(ticket="LABEL-7")
        seen = []
        world.on_call("processes.start", lambda: seen.append(True))
        _, ending = ran(world)
        self.assertEqual(ending["ending"], "ended_by_itself")
        self.assertTrue(seen)
        self.assertNotIn("LABEL-7", repr(world.started))


if __name__ == "__main__":
    unittest.main()
