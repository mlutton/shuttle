"""By value, on the simulated world: at the end of a run Shuttle lists its own process's children,
and one that the scope module did not start is recorded in the anomalies list, named by its
command line. The run's result and exit code are what they were. An ordinary run has no such
entry. Which facts make the entry is in `tests/by_value/test_anomalies.py`.
"""

import importlib
import os
import sys
import unittest

from shuttle.core import fixed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")

KIND = "child_not_started_by_the_scope_module"
STRAY = ["sleep", "30"]


def a_run(before=None):
    world = scenes.scene(scenes.document())
    if before is not None:
        before(world)
    scenes.run_in(world)
    return world, scenes.outcome(world)["receipt"]


def starts_a_stray(world):
    world.on_call("processes.start", lambda: world.start_outside_the_scope(STRAY), nth=1)


class AChildTheScopeModuleDidNotStart(unittest.TestCase):
    def test_a_run_that_starts_one_records_one_entry_naming_its_command_line(self):
        _, receipt = a_run(starts_a_stray)
        self.assertEqual(
            receipt["execution"]["anomalies"]["value"],
            [{"kind": KIND, "command": " ".join(STRAY)}],
        )

    def test_the_runs_result_is_the_same_as_without_it(self):
        _, without = a_run()
        _, with_one = a_run(starts_a_stray)
        for name in ("ending", "statement"):
            self.assertEqual(with_one.get(name), without.get(name))
        self.assertEqual(
            [k for k in with_one["execution"] if k != "anomalies"],
            [k for k in without["execution"] if k != "anomalies"],
        )

    def test_an_ordinary_run_records_none_of_this_kind(self):
        _, receipt = a_run()
        value = receipt["execution"]["anomalies"]["value"] or []
        self.assertEqual([e for e in value if e["kind"] == KIND], [])

    def test_a_process_table_that_cannot_be_read_names_no_child_and_changes_nothing(self):
        _, without = a_run()

        def cannot_list(world):
            world.will_raise("processes.unscoped_children", OSError("no table"))

        _, receipt = a_run(cannot_list)
        self.assertEqual(receipt["execution"]["anomalies"], without["execution"]["anomalies"])
        self.assertEqual(receipt.get("ending"), without.get("ending"))

    def test_a_listing_that_raises_anything_leaves_the_other_kinds_as_they_were(self):
        def unreadable_then_stray_listing_raises(world):
            world.on_call(
                "processes.start",
                lambda: world.will_raise("boundary.show", OSError("no bus"), nth=None),
                nth=1,
            )
            world.will_raise("processes.unscoped_children", RuntimeError("injected"))

        def only_unreadable(world):
            world.on_call(
                "processes.start",
                lambda: world.will_raise("boundary.show", OSError("no bus"), nth=None),
                nth=1,
            )

        _, expected = a_run(only_unreadable)
        _, receipt = a_run(unreadable_then_stray_listing_raises)
        self.assertTrue(expected["execution"]["anomalies"]["value"])  # the other kinds are there
        self.assertEqual(receipt["execution"]["anomalies"], expected["execution"]["anomalies"])

    def test_the_entries_are_capped_like_any_other_kind(self):
        def many(world):
            for number in range(fixed.ANOMALY_LIMIT + 3):
                world.on_call(
                    "processes.start",
                    lambda n=number: world.start_outside_the_scope(["sleep", str(n)]),
                    nth=1,
                )

        _, receipt = a_run(many)
        value = receipt["execution"]["anomalies"]["value"]
        self.assertEqual(len(value), fixed.ANOMALY_LIMIT + 1)
        self.assertEqual(
            value[-1], {"kind": "entries_left_out", "count": fixed.ANOMALY_LIMIT + 3, "of": KIND}
        )


if __name__ == "__main__":
    unittest.main()
