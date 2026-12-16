"""By value: gathering the anomalies list when a look fails, and the guard around it. A stub world
that answers `look_at` from a table; the run on the simulated world for the guard."""

import importlib
import os
import sys
import unittest
from types import SimpleNamespace

from shuttle.shell import anomalies, run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat

AREA = "/area"


def world_with(looks):
    def look_at(path):
        found = looks[path]
        if isinstance(found, Exception):
            raise found
        return (found, None)

    return SimpleNamespace(files=SimpleNamespace(look_at=look_at))


class LookingAtOnePath(unittest.TestCase):
    def test_walking_stops_at_a_link_and_does_not_look_below_it(self):
        world = world_with({AREA: "folder", f"{AREA}/out": "link"})  # below it would raise
        self.assertEqual(
            anomalies._looks(world, AREA, f"{AREA}/out/events.jsonl"),
            (["folder", "link"], "other", False),
        )

    def test_a_look_that_fails_is_a_look_that_was_not_made_and_not_a_link(self):
        for error in (PermissionError(), NotADirectoryError()):
            with self.subTest(error=type(error).__name__):
                world = world_with({AREA: "folder", f"{AREA}/out": error})
                looks, last, failed = anomalies._looks(world, AREA, f"{AREA}/out/events.jsonl")
                self.assertNotIn("link", [*looks, last])
                self.assertTrue(failed)

    def test_a_name_that_cannot_be_looked_at_after_real_folders_is_unlooked(self):
        world = world_with({AREA: "folder", f"{AREA}/x": PermissionError()})
        self.assertEqual(anomalies._looks(world, AREA, f"{AREA}/x"), (["folder"], "unlooked", True))


class TheStatementPathIsReadOnceTheInstructionWasSent(unittest.TestCase):
    """The gate is the run's own value of whether the instruction call was started, never the
    launch state: the two differ for a stop from outside during the setup call (launch reads
    "stopped_before", no instruction was sent) and for a launch that failed (no call was
    started), so a gate on the launch state reads or skips the path in one of these rows wrongly."""

    def paths(self, launch, sent):
        state = {
            "raw": {"statement_location": "/elsewhere/statement.json"},
            "facts": {"launch": launch},
            "instruction_files": {},  # a run of three calls: its files are not in the area
            "instruction_files_in_area": False,
        }
        if sent is not None:
            state["instruction_sent"] = sent
        return anomalies._read_paths(state, AREA)

    def test_the_path_is_read_only_when_the_instruction_was_sent_whatever_the_launch_says(self):
        statement = [f"{AREA}/shuttle-statement.json"]
        rows = [
            ("ok", True, statement),
            ("program_not_started", True, statement),  # the box was started: the call was sent
            ("stopped_before", None, []),  # a stop from outside during the setup call
            ("stopped_before", False, []),
            ("failed", None, []),  # the launch failed before the call was started
        ]
        for launch, sent, expected in rows:
            with self.subTest(launch=launch, instruction_sent=sent):
                self.assertEqual(self.paths(launch, sent), expected)

    def test_a_stop_during_the_setup_call_does_not_read_the_path_even_when_launch_looks_like_one_that_went_on(
        self,
    ):
        # what a gate on the launch state would take for a run that went on: nothing else says no
        self.assertEqual(self.paths("ok", False), [])


class TheGuardAroundGathering(unittest.TestCase):
    def looks_made_by_the_end_of_the_step_that_gathers(self):
        """How many looks at a name the run has made when the step that moves the kept files
        ends: the gathering is the last thing it does, so the last of them is the gathering's."""
        world, made, ended = scenes.scene(), [], []
        world.on_call("files.look_at", lambda: made.append(1), nth=None)

        def counted(state):
            run.move_kept_files.step(state)
            ended.append(len(made))

        steps = [(n, counted if n == "move_kept_files" else f) for n, f in run.STEPS]
        scenes.run_in(world, steps)
        return ended[0]

    def test_a_gathering_that_raises_reads_cannot_tell_and_changes_nothing_else(self):
        plain = scenes.scene()
        scenes.run_in(plain)
        world = scenes.scene()
        world.will_raise(
            "files.look_at",
            RuntimeError("injected"),
            nth=self.looks_made_by_the_end_of_the_step_that_gathers(),
        )
        code, _, err = scenes.run_in(world)
        self.assertEqual(code, 0, err)
        got = scenes.outcome(world)["receipt"]
        self.assertEqual(got["execution"]["anomalies"], {"state": "cannot tell", "value": None})
        base = scenes.outcome(plain)["receipt"]
        self.assertEqual(flat(got)["ending"]["ending"], flat(base)["ending"]["ending"])
        self.assertEqual(got["executor"], base["executor"])


class AStopThatCouldNotSeeTheBoxEmpty(unittest.TestCase):
    def test_is_listed_when_the_stop_step_itself_raised(self):
        def boom(state):
            raise RuntimeError("injected")

        steps = [(n, boom if n == "stop_everything_and_confirm_empty" else f) for n, f in run.STEPS]
        world = scenes.scene()
        code, _, err = scenes.run_in(world, steps)
        self.assertEqual(code, 2, err)
        held = scenes.outcome(world)["receipt"]["execution"]["anomalies"]
        self.assertEqual(held["value"], [{"kind": "box_not_seen_empty", "call": "instruction"}])


class TheLengthStopsFact(unittest.TestCase):
    def gathered(self, **state):
        base = {"world": SimpleNamespace(), "run_area": None}
        return anomalies.gather({**base, **state}, False)["anomalies"]

    def test_the_count_the_run_kept_is_carried_into_the_entry(self):
        self.assertEqual(
            self.gathered(length_stops=2), [{"kind": "reply_stopped_at_length", "count": 2}]
        )
        self.assertEqual(self.gathered(length_stops=0), [])
        self.assertEqual(self.gathered(), [])


class TheCommandDriver(unittest.TestCase):
    def test_names_no_session(self):
        from shuttle.core.drivers import command

        saved = {"events": None, "last_message": None, "session_record": None}
        got = command.observe({}, saved)["session_ids"]
        self.assertEqual(got, {"named": 0, "differ": False, "unshaped": False})
