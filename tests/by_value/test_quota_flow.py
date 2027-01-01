import json
import unittest

from shuttle.core import quota

from by_value import test_executor_drivers as tool_runs
from by_value import test_pool_flow as pool_flow
from by_value.test_session_record import RECORD
from rehearsal import scene as scenes
from rehearsal.receipts import flat
from rehearsal.simulated_world import SLOTS_FOLDER, limits_text

POOL = tool_runs.PROGRAM
NAME = f"{POOL}.quota"
PATH = f"{SLOTS_FOLDER}/{NAME}"
WEEK_MINUTES = 10080
THREE_DAYS_SECONDS = 3 * 86400
GATE = {"name": "admit", "command": "tool", "arguments": [], "limit_seconds": 5}


def paced(margin=10, limit=1, **extra):
    world = pool_flow.pooled(**extra)
    world.put_limits(limits_text(runs_at_once=limit, pace_margin_percent=margin))
    return world


def reading(world, used=90, reached=False):
    return {
        "resets_at": world.operations.clock.epoch_seconds() + THREE_DAYS_SECONDS,
        "used_percent": used,
        "limit_reached": reached,
    }


def with_session(world, *, survives_stop=False):
    reported = reading(world)
    record = {
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "rate_limits": {
                "primary": {
                    "used_percent": reported["used_percent"],
                    "window_minutes": WEEK_MINUTES,
                    "resets_at": reported["resets_at"],
                },
                "rate_limit_reached_type": None,
            },
        },
    }
    world.on_call("processes.start", lambda: world.make_folder(RECORD.rpartition("/")[0]))
    world.program(
        POOL,
        output=tool_runs.saved("events-finished.jsonl"),
        writes={RECORD: json.dumps(record) + "\n"},
        survives_stop=survives_stop,
    )
    return reported


def refused_readings(world):
    return (
        ("quota_not_usable", "bad quota\n", "none"),
        ("quota_ahead_of_pace", json.dumps(reading(world)), 138240),
        ("quota_limit_reached", json.dumps(reading(world, reached=True)), THREE_DAYS_SECONDS),
    )


class ThePaceGate(unittest.TestCase):
    def test_each_quota_refusal_stops_the_run_before_a_slot_or_a_gate(self):
        for reason, text, wait in refused_readings(paced()):
            with self.subTest(reason=reason):
                world = paced(gates=[GATE])
                world.put_file(PATH, text)
                code, ending = pool_flow.ran(world)
                self.assertEqual(pool_flow.refused(ending), ("could_not_start", reason, "pool"))
                self.assertEqual(ending["retry_after_seconds"], wait)
                self.assertEqual(code, 2)
                self.assertEqual(world.started, [])
                self.assertEqual(world.calls("pools.try_slot"), [])
                self.assertEqual(world.calls("pools.write_slot"), [])
                self.assertEqual(world.locks_held, set())
                self.assertEqual(world.text_of(PATH), text)
                self.assertIn("a new request with a new id", ending["reason_text"])

    def test_the_check_reports_each_quota_refusal_and_its_wait_without_writing(self):
        for reason, text, wait in refused_readings(paced()):
            with self.subTest(reason=reason):
                world = paced()
                world.put_file(PATH, text)
                code, record, error = pool_flow.checked(world)
                self.assertEqual((code, error), (0, ""))
                ending = pool_flow.ending_of(self, record)
                self.assertEqual(pool_flow.refused(ending), ("could_not_start", reason, "pool"))
                self.assertEqual(ending["retry_after_seconds"], wait)
                self.assertNotIn("new id", ending["reason_text"])
                self.assertEqual(world.text_of(PATH), text)
                self.assertEqual(world.calls("pools.write_slot"), [])
                self.assertEqual(world.locks_held, set())

    def test_a_failing_read_refuses_as_unusable_before_counting_slots(self):
        world = paced()
        world.put_held_slot(f"{POOL}-1", "")
        world.put_file(PATH, json.dumps(reading(world, used=1)))
        world.will_raise("files.read_in_held", PermissionError(PATH))
        code, ending = pool_flow.ran(world)
        self.assertEqual(pool_flow.refused(ending), ("could_not_start", "quota_not_usable", "pool"))
        self.assertEqual(code, 2)
        self.assertEqual(
            [args for args, _ in world.calls("files.read_in_held")],
            [(SLOTS_FOLDER, NAME, quota.MOST_QUOTA_BYTES)],
        )
        self.assertEqual(world.calls("pools.try_slot"), [])

    def test_unchanged_a_limit_of_zero_and_an_unlistable_folder_come_first(self):
        closed, unlistable = paced(limit=0), paced()
        for world in (closed, unlistable):
            world.put_file(PATH, "bad quota\n")
        # the run's own sweep of its records folder lists first
        unlistable.will_raise("files.names_in_held", PermissionError(SLOTS_FOLDER), nth=2)
        for world, reason in ((closed, "pool_full"), (unlistable, "slots_not_usable")):
            with self.subTest(reason=reason):
                code, ending = pool_flow.ran(world)
                self.assertEqual(pool_flow.refused(ending), ("could_not_start", reason, "pool"))
                self.assertEqual(code, 2)
                self.assertEqual(world.calls("files.read_in_held"), [])
        self.assertEqual(closed.calls("files.hold_folder"), [])

    def test_unchanged_a_check_with_no_saved_reading_creates_no_quota_file(self):
        world = paced()
        self.assertEqual(pool_flow.checked(world), (0, None, ""))
        self.assertNotIn(PATH, world.files)
        self.assertEqual(world.calls("pools.write_slot"), [])

    def test_unchanged_without_a_margin_the_run_leaves_existing_quota_alone(self):
        world = paced(margin=None)
        with_session(world)
        world.put_file(PATH, "bad quota\n")
        code, _, error = scenes.run_in(world)
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(world.text_of(PATH), "bad quota\n")
        self.assertEqual(world.calls("files.read_in_held"), [])
        self.assertEqual([args[1] for args, _ in world.calls("pools.try_slot")], [f"{POOL}-1"])


class SavingTheReading(unittest.TestCase):
    def assert_saved(self, world, expected):
        self.assertIn(NAME, world.names_in(SLOTS_FOLDER))
        self.assertEqual(json.loads(world.text_of(PATH)), expected)
        self.assertEqual(world.locks_held, {pool_flow.FIRST})
        self.assertNotIn(SLOTS_FOLDER, world.held)

    def test_a_run_saves_the_weekly_reading_its_session_record_reports(self):
        world = paced()
        expected = with_session(world)
        code, _, error = scenes.run_in(world)
        self.assertEqual((code, error), (0, ""))
        group = flat(scenes.outcome(world)["receipt"])["executor_driver"]
        self.assertEqual(group["quota_window_minutes"], WEEK_MINUTES)
        self.assertEqual(group["quota_level"], expected["used_percent"])
        self.assertEqual(group["vendor_limit_reset"], expected["resets_at"])
        self.assert_saved(world, {"readings": [expected]})
        self.assertEqual(world.calls("files.read_in_held"), [])

    def test_a_new_reading_in_the_same_window_keeps_the_saved_floor(self):
        world = paced(margin=100)
        expected = with_session(world)
        old = dict(expected, used_percent=95, resets_at=expected["resets_at"] - 60)
        world.put_file(PATH, json.dumps(old))
        code, _, error = scenes.run_in(world)
        self.assertEqual((code, error), (0, ""))
        self.assert_saved(world, {"readings": [dict(expected, used_percent=95)]})

    def test_an_earlier_reading_with_a_higher_figure_stays_beside_the_new_one(self):
        world = paced(margin=100)
        expected = with_session(world)
        old = dict(expected, used_percent=95, resets_at=expected["resets_at"] - 172800)
        world.put_file(PATH, json.dumps(old))
        code, _, error = scenes.run_in(world)
        self.assertEqual((code, error), (0, ""))
        self.assert_saved(world, {"readings": [old, expected]})

    def test_every_saved_reading_that_is_not_covered_stays(self):
        world = paced(margin=100)
        expected = with_session(world)
        earlier = dict(expected, used_percent=95, resets_at=expected["resets_at"] - 172800)
        later = dict(expected, used_percent=1, resets_at=expected["resets_at"] + 86400)
        world.put_file(PATH, json.dumps({"readings": [earlier, later]}))
        code, _, error = scenes.run_in(world)
        self.assertEqual((code, error), (0, ""))
        self.assert_saved(world, {"readings": [earlier, expected, later]})

    def test_a_failed_save_reports_one_line_and_keeps_the_ending_and_exit(self):
        world, successful = paced(), paced()
        with_session(world)
        with_session(successful)
        scenes.run_in(successful)
        world.will_raise("pools.write_slot", PermissionError("/home/example/private"), nth=2)
        code, _, error = scenes.run_in(world)
        self.assertEqual(code, 0)
        self.assertEqual(scenes.outcome(world)["receipt"], scenes.outcome(successful)["receipt"])
        self.assertEqual(len(error.splitlines()), 1)
        self.assertIn(f"quota reading for pool {POOL} was not saved", error)
        self.assertIn("PermissionError", error)
        self.assertNotIn("/home/", error)
        self.assertEqual(world.locks_held, {pool_flow.FIRST})
        self.assertNotIn(SLOTS_FOLDER, world.held)

    def test_a_run_without_a_weekly_reading_reports_one_line_and_keeps_the_ending_and_exit(self):
        world = paced()
        code, _, error = scenes.run_in(world)
        self.assertEqual(code, 0)
        self.assertEqual(
            flat(scenes.outcome(world)["receipt"])["ending"]["ending"], "ended_by_itself"
        )
        self.assertEqual(len(error.splitlines()), 1)
        self.assertIn(f"quota reading for pool {POOL} was not saved", error)
        self.assertIn("window", error)
        self.assertNotIn(PATH, world.files)

    def test_a_run_whose_stop_is_not_confirmed_reports_why_it_saved_nothing(self):
        world = paced()
        with_session(world, survives_stop=True)
        code, _, error = scenes.run_in(world)
        ending = flat(scenes.outcome(world)["receipt"])["ending"]
        self.assertEqual((code, ending["reason"]), (2, "stop_not_confirmed"))
        self.assertNotIn(PATH, world.files)
        self.assertEqual(len(error.splitlines()), 1)
        self.assertIn("stop was not confirmed", error)
