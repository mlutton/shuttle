"""By value: the receipt's `tool_folders_changed`, from two looks and through a whole run on the
simulated world. The real looks are tests/boundary/test_tool_folders.py."""

import importlib
import os
import sys
import unittest

from shuttle.core import decisions, fixed, tool_folders

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat
phases = importlib.import_module("by_value.test_phase_limits")
tcc = importlib.import_module("by_value.test_closing_call")

FILE = ("file", "a")
NONE, UNKNOWN = ("none", None), ("cannot tell", None)
PLACE = scenes.PLACE


def look(entries=None, linked=None, whole=True):
    return {"whole": whole, "entries": entries or {}, "linked": linked or {}}


def value(first, second, stopped=True):
    got = tool_folders.changed(first, second, stopped)
    return got["state"], got["value"]


class TheValueFromTwoLooks(unittest.TestCase):
    def test_looks_that_agree_read_none(self):
        self.assertEqual(value(look({".codex/a": FILE}), look({".codex/a": FILE})), NONE)

    def test_each_kind_of_change_gives_the_name(self):
        before = {".codex/a": FILE}
        cases = {
            "added": {**before, ".codex/b": FILE},
            "removed": {},
            "bytes": {".codex/a": ("file", "b")},
            "executable bit": {".codex/a": ("file", "a x")},
            "type": {".codex/a": ("folder", "")},
            "link target": {".codex/a": ("link", "elsewhere")},
        }
        for label, after in cases.items():
            with self.subTest(label):
                self.assertEqual(value(look(before), look(after)), ("value", [".codex"]))

    def test_changes_under_two_names_give_both_sorted(self):
        after = look({".codex/a": FILE, ".agents": FILE})
        self.assertEqual(value(look(), after), ("value", [".agents", ".codex"]))

    def test_a_name_counts_at_any_depth_and_only_when_it_is_exact(self):
        self.assertEqual(value(look(), look({"sub/.agents/x": FILE})), ("value", [".agents"]))
        self.assertEqual(value(look(), look({".codexx": FILE, "a.codex": FILE})), NONE)

    def test_a_target_reached_by_a_link_counts_for_the_name_that_has_the_link(self):
        before = look({"skills/x": FILE}, {"skills/x": [".agents"]})
        after = look({"skills/x": ("file", "b")}, {"skills/x": [".agents"]})
        self.assertEqual(value(before, after), ("value", [".agents"]))

    def test_with_no_first_look_the_value_is_none(self):
        self.assertEqual(value(None, None), NONE)
        self.assertEqual(value(None, None, stopped=False), NONE)

    def test_a_first_look_with_no_second_cannot_tell(self):
        self.assertEqual(value(look(), None), UNKNOWN)

    def test_a_look_that_is_not_whole_cannot_tell_even_when_another_entry_differs(self):
        changed = look({".codex/a": FILE})
        self.assertEqual(value(look(whole=False), changed), UNKNOWN)
        self.assertEqual(value(changed, look(whole=False)), UNKNOWN)

    def test_something_not_seen_to_stop_cannot_tell(self):
        self.assertEqual(value(look(), look(), stopped=False), UNKNOWN)


class WhetherWhatCouldWriteThePlaceStopped(unittest.TestCase):
    def test_after_the_stop_step_it_is_what_the_stop_step_saw(self):
        self.assertTrue(tool_folders.stopped({"stop": "confirmed"}, ()))
        for facts in ({"stop": "not_confirmed"}, {"stop": "confirmed", "wait": "error"}):
            with self.subTest(facts=facts):
                self.assertFalse(tool_folders.stopped(facts, ()))

    def test_before_the_stop_step_it_is_that_no_box_was_listed(self):
        self.assertTrue(tool_folders.stopped({}, []))
        self.assertFalse(tool_folders.stopped({}, ["setup"]))


class WhatIsDoneAboutALink(unittest.TestCase):
    def verdict(self, end, complete=True, there=True):
        return tool_folders.link_target("/p/place", end, complete, there)

    def test_a_target_inside_the_place_is_looked_at_under_its_path_below_it(self):
        self.assertEqual(self.verdict("/p/place/skills/x"), ("look", "skills/x"))
        self.assertEqual(self.verdict("/p/place"), ("look", ""))

    def test_a_target_outside_missing_or_in_the_top_git_folder_is_passed(self):
        for end, there in (
            ("/p/other", True),
            ("/p/placex", True),
            ("/p/place/absent", False),
            ("/p/place/.git/x", True),
        ):
            with self.subTest(end=end):
                self.assertEqual(self.verdict(end, there=there), ("pass", ""))

    def test_a_link_that_could_not_be_followed_is_unknown(self):
        self.assertEqual(self.verdict("/p/place/a", complete=False), ("unknown", ""))


def put_in_a_tool_folder(world, name=".codex"):
    def put():
        world.make_folder(f"{PLACE}/{name}")

    return put


def run(world):
    code = scenes.run_in(world)
    return code, flat(scenes.outcome(world)["receipt"])


def field(receipt):
    return receipt["execution"]["tool_folders_changed"]


def without_the_field(receipt):
    execution = {k: v for k, v in receipt["execution"].items() if k != "tool_folders_changed"}
    return {**receipt, "execution": execution}


class ThroughAWholeRun(unittest.TestCase):
    def changing(self):
        world = scenes.scene()
        world.on_call("processes.start", put_in_a_tool_folder(world), nth=1)
        return world

    def test_a_run_whose_executor_changes_a_tool_folder_lists_it(self):
        _, receipt = run(self.changing())
        self.assertEqual(field(receipt), [".codex"])

    def test_a_run_refused_before_the_first_look_reads_none(self):
        world = scenes.scene(scenes.document(made_up_field=1))
        _, receipt = run(world)
        self.assertEqual(field(receipt), fixed.NONE)
        self.assertEqual(world.calls("files.look_tool_folders"), [])

    def test_a_look_that_raises_changes_no_ending_or_exit_code(self):
        plain_code, plain = run(scenes.scene())
        self.assertEqual(field(plain), fixed.NONE)
        for nth in (1, 2):
            with self.subTest(look=nth):
                world = self.changing()
                world.will_raise("files.look_tool_folders", RuntimeError("injected"), nth=nth)
                code, receipt = run(world)
                self.assertEqual(field(receipt), fixed.CANNOT_TELL)
                self.assertEqual(
                    (code, receipt["ending"]["ending"]), (plain_code, plain["ending"]["ending"])
                )

    def test_a_second_look_past_its_time_limit_changes_no_other_field(self):
        plain_code, plain = run(scenes.scene())
        world = scenes.scene()
        world.will_pass_limit(nth=phases.SECOND_LOOK)
        code, receipt = run(world)
        self.assertEqual(field(receipt), fixed.CANNOT_TELL)
        self.assertEqual(code, plain_code)
        self.assertEqual(without_the_field(receipt), without_the_field(plain))

    def test_a_run_of_three_calls_ending_at_the_setup_call_lists_the_change(self):
        world = tcc.asked_thrice(setup={"extra_writes": {f"{PLACE}/.codex/made": "x\n"}})
        _, receipt = run(world)
        self.assertEqual(receipt["ending"]["failed_step"], "setup_call")
        self.assertEqual(field(receipt), [".codex"])

    def test_a_setup_change_is_listed_when_the_instruction_launch_is_refused(self):
        world = tcc.asked_thrice()
        found = run(tcc.asked_thrice())[1]["execution"]["program_found_at"]

        def change():
            world.make_folder(f"{PLACE}/.agents")
            world.change_file_in_place(found)

        world.on_call("processes.start", change, nth=1)
        _, receipt = run(world)
        self.assertEqual(receipt["ending"]["reason"], "program_not_confirmed")
        self.assertEqual(field(receipt), [".agents"])

    def test_a_run_stopped_after_the_first_look_and_before_any_call_takes_the_second(self):
        world = scenes.scene()
        world.on_call("files.look_tool_folders", lambda: world.deliver("SIGTERM"), nth=1)
        _, receipt = run(world)
        self.assertEqual(receipt["ending"]["reason"], "stopped")
        self.assertEqual(world.started, [])
        self.assertEqual(len(world.calls("files.look_tool_folders")), 2)
        self.assertEqual(field(receipt), fixed.NONE)

    def test_an_instruction_start_that_raises_with_its_box_not_seen_empty_cannot_tell(self):
        for label, make, nth in (("one call", scenes.scene, 1), ("three", tcc.asked_thrice, 2)):
            with self.subTest(label):
                world = make()

                def lose_the_scope(world=world):
                    world.will_raise("boundary.show", OSError("injected"), nth=None)

                world.on_call("processes.start", lose_the_scope, nth=nth)
                world.will_raise("processes.start", OSError("injected"), nth=nth)
                _, receipt = run(world)
                self.assertEqual(receipt["ending"]["failed_step"], "launch")
                self.assertEqual(field(receipt), fixed.CANNOT_TELL)
                self.assertIs(receipt["ending"]["everything_stopped"], False)

    def test_an_instruction_start_that_raises_with_its_box_seen_empty_lists_no_box(self):
        world = scenes.scene()
        world.will_raise("processes.start", OSError("injected"), nth=1)
        _, receipt = run(world)
        self.assertEqual(receipt["ending"]["failed_step"], "launch")
        self.assertEqual(field(receipt), fixed.NONE)
        self.assertEqual(receipt["execution"]["anomalies"], fixed.NONE)

    def test_the_record_written_for_a_run_that_was_killed_cannot_tell(self):
        header = {"record_id": "r", "request_id": "req-1"}
        late = decisions.late_outcome_record(header, "id", "2026-01-01T00:00:00.000+00:00")
        held = late["receipt"]["execution"]["tool_folders_changed"]
        self.assertEqual((held["state"], held["value"]), UNKNOWN)


class TheBoundsOfALook(unittest.TestCase):
    def test_they_are_as_documented(self):
        self.assertEqual(
            (
                fixed.TOOL_FOLDERS_LIMIT_SECONDS,
                fixed.TOOL_FOLDERS_MOST_ENTRIES,
                fixed.TOOL_FOLDERS_MOST_BYTES,
            ),
            (30, 10000, 67108864),
        )

    def test_a_run_hands_them_to_the_look(self):
        world = scenes.scene()
        scenes.run_in(world)
        for args, _ in world.calls("files.look_tool_folders"):
            self.assertEqual(
                args[2:4],
                (fixed.TOOL_FOLDERS_MOST_ENTRIES, fixed.TOOL_FOLDERS_MOST_BYTES),
            )


if __name__ == "__main__":
    unittest.main()
