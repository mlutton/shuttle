"""The limit on runs at once, by value: the rows of the table in docs/pools.md, and the wait.

L rows are the limits file, S rows the slots. Every refusal is one line that says what fixes it.
"""

import json
import os
import unittest

from shuttle.core import boundary, pools
from shuttle.core.drivers import interface
from shuttle.world import pools as world_pools

from by_value import test_box
from rehearsal.simulated_world import limits_text

POOL = interface.POOLS[1]  # a pool is a name here
PATH = "/the/limits.json"
FOLDER = "/the/slots"
NOW = 1_000_000
ONE = pools.Limit(1, 1200, 0)


def file(data=None, owner=0, mode=0o644, kind="file"):
    if data is None and kind == "file":
        data = limits_text(3, 100, 7)
    if isinstance(data, str):
        data = data.encode()
    return {"kind": kind, "owner": owner, "mode": mode, "data": data}


def changed(change):
    document = json.loads(limits_text())
    change(document)
    return json.dumps(document)


def figures(document):
    return document["pools"][POOL]


class Refusals(unittest.TestCase):
    def assertRefuses(self, refusal, reason, fix):
        self.assertIsNotNone(refusal)
        self.assertEqual((refusal["reason"], refusal["step"]), (reason, "pool"))
        self.assertEqual(refusal["problem"].splitlines(), [refusal["problem"]])
        self.assertTrue(refusal["problem"].startswith("nothing was started: "))
        self.assertIn(fix, refusal["problem"])

    def assertLimitsRefused(self, facts):
        limit, refusal = pools.judge_limits(facts, POOL, PATH)
        self.assertIsNone(limit)
        self.assertRefuses(refusal, "limits_not_usable", "its owner must correct it")
        self.assertIn(PATH, refusal["problem"])


class TheLimitsFile(Refusals):
    def test_a_good_file_gives_the_limit_of_the_pool_asked_about(self):
        self.assertEqual(pools.judge_limits(file(), POOL, PATH), (pools.Limit(3, 100, 7), None))

    def test_the_ends_of_each_range_are_taken(self):
        for text in (limits_text(0, 1, 0), limits_text(64, 86400, 3600)):
            with self.subTest(text):
                self.assertIsNone(pools.judge_limits(file(text), POOL, PATH)[1])

    def test_a_pool_may_name_a_margin_and_without_one_it_has_none(self):
        self.assertIsNone(pools.judge_limits(file(), POOL, PATH)[0].pace_margin_percent)
        for margin in (0, 10, 100):
            with self.subTest(margin):
                text = changed(lambda d, m=margin: figures(d).update(pace_margin_percent=m))
                limit, refusal = pools.judge_limits(file(text), POOL, PATH)
                self.assertIsNone(refusal)
                self.assertEqual(limit.pace_margin_percent, margin)

    def test_l2_nothing_at_the_path_is_no_limit(self):
        facts = file(kind="missing", owner=-1, mode=0)
        self.assertEqual(pools.judge_limits(facts, POOL, PATH), (None, None))

    def test_l3_a_file_that_cannot_be_looked_at_or_read(self):
        self.assertLimitsRefused(file(kind="unreadable", owner=-1, mode=0))

    def test_l4_anything_that_is_not_a_regular_file(self):
        self.assertLimitsRefused(file(kind="not_regular", owner=-1, mode=0))

    def test_l5_an_owner_that_is_not_root(self):
        self.assertLimitsRefused(file(owner=1000))

    def test_l6_group_or_others_may_write_it(self):
        for mode in (0o664, 0o646, 0o666):
            with self.subTest(oct(mode)):
                self.assertLimitsRefused(file(mode=mode))

    def test_l7_too_big_not_utf8_not_json_a_key_twice_or_not_an_object(self):
        good = limits_text()
        for label, data in (
            ("too big to have been read", None),
            ("one byte over", good + " " * (pools.MOST_LIMITS_BYTES + 1 - len(good))),
            ("not UTF-8", b"\xff" + good.encode()),
            ("a byte order mark", b"\xef\xbb\xbf" + good.encode()),
            ("not JSON", "{"),
            ("empty", ""),
            ("nested too deep", "[" * 60000),
            ("a key twice", good[:-1] + ', "format_version": 1}'),
            ("a list", "[]"),
            ("a number", "1"),
        ):
            with self.subTest(label):
                facts = {"kind": "file", "owner": 0, "mode": 0o644, "data": None}
                if data is not None:
                    facts["data"] = data.encode() if isinstance(data, str) else data
                self.assertLimitsRefused(facts)

    def test_l7_the_most_bytes_are_taken(self):
        good = limits_text()
        padded = good + " " * (pools.MOST_LIMITS_BYTES - len(good))
        self.assertIsNone(pools.judge_limits(file(padded), POOL, PATH)[1])

    def test_l8_a_version_key_pool_or_value_that_is_not_the_format(self):
        for label, change in (
            ("version 2", lambda d: d.update(format_version=2)),
            ("version true", lambda d: d.update(format_version=True)),
            ("version 1.0", lambda d: d.update(format_version=1.0)),
            ("no version", lambda d: d.pop("format_version")),
            ("no pools", lambda d: d.pop("pools")),
            ("a key more", lambda d: d.update(more=1)),
            ("pools not an object", lambda d: d.update(pools=[])),
            ("a pool missing", lambda d: d["pools"].pop(POOL)),
            ("a pool more", lambda d: d["pools"].update(other=figures(d))),
            ("a pool not an object", lambda d: d["pools"].update({POOL: 1})),
            ("a figure missing", lambda d: figures(d).pop("runs_at_once")),
            ("a figure more", lambda d: figures(d).update(more=1)),
            ("a boolean", lambda d: figures(d).update(runs_at_once=True)),
            ("1.0", lambda d: figures(d).update(runs_at_once=1.0)),
            ("NaN", lambda d: figures(d).update(runs_at_once=float("nan"))),
            ("text", lambda d: figures(d).update(runs_at_once="1")),
            ("runs below", lambda d: figures(d).update(runs_at_once=-1)),
            ("runs above", lambda d: figures(d).update(runs_at_once=65)),
            ("seconds below", lambda d: figures(d).update(typical_run_seconds=0)),
            ("seconds above", lambda d: figures(d).update(typical_run_seconds=86401)),
            ("spread below", lambda d: figures(d).update(retry_spread_seconds=-1)),
            ("spread above", lambda d: figures(d).update(retry_spread_seconds=3601)),
            ("a margin below", lambda d: figures(d).update(pace_margin_percent=-1)),
            ("a margin above", lambda d: figures(d).update(pace_margin_percent=101)),
            ("a margin true", lambda d: figures(d).update(pace_margin_percent=True)),
            ("a margin 1.5", lambda d: figures(d).update(pace_margin_percent=1.5)),
            ("a margin as text", lambda d: figures(d).update(pace_margin_percent="10")),
            ("a margin null", lambda d: figures(d).update(pace_margin_percent=None)),
        ):
            with self.subTest(label):
                self.assertLimitsRefused(file(changed(change)))


class TheSlots(Refusals):
    def test_s1_a_slot_folder_that_cannot_be_listed(self):
        refusal = pools.folder_unusable(POOL, FOLDER, "FileNotFoundError")
        self.assertRefuses(refusal, "slots_not_usable", "the owner must make it a folder")

    def test_s2_a_name_that_cannot_be_opened_or_made(self):
        refusal = pools.file_unusable(POOL, FOLDER, f"{POOL}-1", "NotARegularFile")
        self.assertRefuses(refusal, "slots_not_usable", "make that name a regular file")

    def test_s3_a_mutex_not_had(self):
        refusal = pools.mutex_not_had(POOL, FOLDER, pools.mutex_name(POOL))
        self.assertRefuses(refusal, "slots_not_usable", "find the process that holds it")

    def test_s4_the_chosen_slot_cannot_be_locked_or_written(self):
        refusal = pools.file_unusable(POOL, FOLDER, f"{POOL}-1", "OSError")
        self.assertRefuses(refusal, "slots_not_usable", "remove it when no run is going")

    def test_s5_every_other_name_is_ignored(self):
        mine = [f"{POOL}-64", f"{POOL}-2", f"{POOL}-1"]
        others = [
            f"{POOL}-0",
            f"{POOL}-01",
            f"{POOL}-03",
            f"{POOL}-65",
            f"{POOL}.mutex",
            f"{POOL}-1.old",
        ]
        others += [f"{interface.POOLS[2]}-3", f"x{POOL}-3", f"{POOL}-", f"{POOL}-٣", "notes"]
        self.assertEqual(pools.slot_numbers(POOL, mine + others), [1, 2, 64])

    def test_s6_a_slot_whose_lock_is_free_is_free_whatever_it_holds(self):
        looks = {1: (False, b"5\n"), 2: (False, b"junk"), 3: (False, None)}
        self.assertEqual(pools.held_slots(looks, NOW), {})

    def test_s7_a_slot_whose_lock_is_taken_is_held(self):
        self.assertEqual(pools.held_slots({3: (True, b"999000\n")}, NOW), {3: 999000})

    def test_s8_a_held_slot_with_no_usable_start_counts_from_now(self):
        for content in (None, b"", b"12", b"12\n\n", b"-1\n", b"1.0\n", b" 1\n", b"1" * 13 + b"\n"):
            with self.subTest(content):
                self.assertEqual(pools.held_slots({1: (True, content)}, NOW), {1: NOW})
        later = pools.slot_content(NOW + 1)
        self.assertEqual(pools.held_slots({1: (True, later)}, NOW), {1: NOW})

    def test_s9_below_the_limit_the_lowest_number_not_held_is_taken(self):
        three = pools.Limit(3, 1200, 0)
        for held, number in (({}, 1), ({1: NOW}, 2), ({2: NOW}, 1), ({1: NOW, 3: NOW}, 2)):
            with self.subTest(held):
                self.assertEqual(pools.number_to_take(held, three), number)

    def test_s10_at_the_limit_or_over_it_the_pool_is_full(self):
        two = pools.Limit(2, 1200, 0)
        for held in ({1: NOW, 2: NOW}, {7: NOW, 9: NOW}, {1: NOW, 2: NOW, 3: NOW}):
            with self.subTest(held):
                self.assertIsNone(pools.number_to_take(held, two))
        refusal = pools.full(POOL, two, 2, 90, PATH, True)
        self.assertRefuses(refusal, "pool_full", "try again in 90 seconds")
        self.assertIn("with 2 runs going and a limit of 2", refusal["problem"])
        self.assertIn("a new request with a new id", refusal["problem"])
        unclaimed = pools.full(POOL, two, 2, 90, PATH, False)
        self.assertNotIn("new id", unclaimed["problem"])

    def test_s11_a_limit_of_none_gives_no_wait(self):
        none = pools.Limit(0, 1200, 300)
        self.assertIsNone(pools.number_to_take({}, none))
        refusal = pools.full(POOL, none, 0, None, PATH, False)
        self.assertRefuses(refusal, "pool_full", "raises its runs_at_once")
        self.assertNotIn("seconds", refusal["problem"])


class TheWait(unittest.TestCase):
    def test_runs_all_overdue_give_thirty_seconds_and_the_spread(self):
        limit = pools.Limit(1, 100, 10)
        self.assertEqual(pools.wait_seconds({1: NOW - 500}, limit, NOW, "04"), 34)

    def test_more_held_than_the_limit_waits_for_enough_of_them_to_end(self):
        held = {1: NOW - 900, 2: NOW - 600, 3: NOW - 300, 4: NOW}  # 100, 400, 700, 1000 left
        for runs_at_once, seconds in ((4, 100), (3, 400), (2, 700), (1, 1000)):
            with self.subTest(runs_at_once):
                limit = pools.Limit(runs_at_once, 1000, 0)
                self.assertEqual(pools.wait_seconds(held, limit, NOW, "ff"), seconds)

    def test_no_spread_means_no_randomness(self):
        waits = {pools.wait_seconds({1: NOW}, ONE, NOW, fresh) for fresh in ("0", "1", "f" * 32)}
        self.assertEqual(waits, {1200})

    def test_the_spread_goes_from_nothing_to_itself(self):
        limit = pools.Limit(1, 1200, 10)
        waits = {pools.wait_seconds({1: NOW}, limit, NOW, f"{n:x}") for n in range(40)}
        self.assertEqual((min(waits), max(waits), len(waits)), (1200, 1210, 11))


class TheFixedPaths(unittest.TestCase):
    def paths(self):
        return world_pools.POOLS.limits_path(), world_pools.POOLS.slots_folder()

    def test_no_variable_of_the_caller_moves_either_path(self):
        before = self.paths()
        for name in ("HOME", "TMPDIR", "XDG_RUNTIME_DIR"):
            old = os.environ.get(name)
            os.environ[name] = "/elsewhere"
            self.addCleanup(
                lambda n=name, o=old: os.environ.pop(n) if o is None else os.environ.update({n: o})
            )
        self.assertEqual(self.paths(), before)
        self.assertEqual(before, ("/etc/shuttle/limits.json", "/var/lib/shuttle/slots"))

    def test_the_box_shows_the_limits_file_read_only_and_neither_path_writable(self):
        arguments = boundary.box_arguments(test_box.REACH)
        at = arguments.index("/etc")
        self.assertEqual(arguments[at - 1 : at + 2], ["--ro-bind", "/etc", "/etc"])
        above_slots = {"/", "/var", "/var/lib", "/var/lib/shuttle"}
        self.assertEqual(
            [a for a in arguments if a in above_slots or a.startswith("/var/lib/shuttle/")], []
        )


if __name__ == "__main__":
    unittest.main()
