"""By value, on the simulated world: what a step of a run leaves when it raises, and when each step
runs, seen through a whole run and nothing else. Every test here pins what the code did before:
the order of steps, the facts, the exit codes and the sentences are literals, so the tests hold
through any change to how the steps are written down, and none of them reads a table of steps or
a list of names to know what to expect (the run's own table is only the thing being run, with
one entry replaced or each entry wrapped to record that it ran).
"""

import importlib
import os
import sys
import unittest

from shuttle.shell import run

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
scenes = importlib.import_module("rehearsal.scene")
receipts = importlib.import_module("rehearsal.receipts")

CNS, EF = "could_not_start", "execution_failed"
OUTCOME = "/records/inj-1.outcome.json"
STEP_FAILED = "the step {} failed (RuntimeError); nothing more can be said"
UNREADABLE_SAYS = (
    "shuttle: the input document could not be checked (RuntimeError); nothing was done\n"
)
CLAIM_SAYS = (
    "shuttle: the request id could not be claimed; nothing was done; check the records_location\n"
)

# A program that stays until the run stops the boundary: the two steps that start and wait for it
# are reached only when there is one.
NEEDS_A_LIVE_PROCESS = ("launch_executor", "wait_for_the_end")

# step replaced by one that raises -> (exit code, standard output lines, standard error,
# (ending, reason, failed step), reason_text).
ROWS = {
    "read_and_validate_document": (1, ["none"], UNREADABLE_SAYS, None, None),
    "sweep_records": (
        0,
        ["inj-1", OUTCOME, "ended_by_itself"],
        "",
        ("ended_by_itself", "none", "none"),
        "none",
    ),
    "claim_request_id": (1, ["inj-1", CNS], CLAIM_SAYS, None, None),
    "run_input_checks_and_executor_driver_check": (
        2,
        ["inj-1", OUTCOME, CNS],
        "",
        (CNS, "execution_error", "executor_driver_check"),
        STEP_FAILED.format("run input checks and executor driver check"),
    ),
    "take_a_pool_slot": (
        2,
        ["inj-1", OUTCOME, CNS],
        "",
        (CNS, "execution_error", "pool"),
        STEP_FAILED.format("take a pool slot"),
    ),
    "run_gates": (
        2,
        ["inj-1", OUTCOME, CNS],
        "",
        (CNS, "gate_failed", "gates"),
        STEP_FAILED.format("run gates"),
    ),
    "set_up_run_area": (
        2,
        ["inj-1", OUTCOME, CNS],
        "",
        (CNS, "setup_failed", "setup"),
        STEP_FAILED.format("set up run area"),
    ),
    "take_opening_fingerprint": (
        2,
        ["inj-1", OUTCOME, CNS],
        "",
        (CNS, "freeze_failed", "opening_freeze"),
        STEP_FAILED.format("take opening fingerprint"),
    ),
    "ask_the_setup_call": (
        2,
        ["inj-1", OUTCOME, CNS],
        "",
        (CNS, "execution_error", "setup_call"),
        STEP_FAILED.format("ask the setup call"),
    ),
    "launch_executor": (
        2,
        ["inj-1", OUTCOME, CNS],
        "",
        (CNS, "launch_failed", "launch"),
        STEP_FAILED.format("launch executor"),
    ),
    "wait_for_the_end": (
        2,
        ["inj-1", OUTCOME, EF],
        "",
        (EF, "stop_not_confirmed", "stop_not_confirmed"),
        STEP_FAILED.format("wait for the end"),
    ),
    # The stop step has a sentence of its own: the scope was started and nothing showed it empty.
    "stop_everything_and_confirm_empty": (
        2,
        ["inj-1", OUTCOME, EF],
        "",
        (EF, "stop_not_confirmed", "stop_not_confirmed"),
        "the instruction call's boundary was not seen empty; the place is not to be trusted",
    ),
    "take_closing_freeze": (
        2,
        ["inj-1", OUTCOME, EF],
        "",
        (EF, "closing_freeze_failed", "closing_freeze"),
        STEP_FAILED.format("take closing freeze"),
    ),
    "deliver": (
        2,
        ["inj-1", OUTCOME, EF],
        "",
        (EF, "delivery_failed", "delivery"),
        STEP_FAILED.format("deliver"),
    ),
}

RAN_BEFORE_THE_SETUP = [
    "read_and_validate_document",
    "sweep_records",
    "claim_request_id",
    "run_input_checks_and_executor_driver_check",
    "take_a_pool_slot",
    "run_gates",
]
RAN_TO_THE_LAUNCH = [
    *RAN_BEFORE_THE_SETUP,
    "set_up_run_area",
    "take_opening_fingerprint",
    "ask_the_setup_call",
    "launch_executor",
]


def boom(state):
    raise RuntimeError("injected")


def does_nothing(state):
    return None


def a_world(step=None):
    return scenes.scene(hangs=True) if step in NEEDS_A_LIVE_PROCESS else scenes.scene()


def run_recording(world, replacing=None, by=None):
    """(exit code, standard output lines, standard error, names of the steps that ran, in order)
    of the run on the world, the real steps wrapped to record that they ran, and, where asked,
    the step `replacing` made `by` that function."""
    ran = []

    def recording(name, function):
        def record(state):
            ran.append(name)
            function(state)

        return record

    steps = [(n, recording(n, by if n == replacing else f)) for n, f in run.STEPS]
    code, lines, err = scenes.run_in(world, steps)
    return code, lines, err, ran


def ending_of(world):
    return receipts.flat(scenes.outcome(world)["receipt"])["ending"]


class UnchangedARaisingStep(unittest.TestCase):
    def test_unchanged_each_step_that_raises_leaves_the_exit_code_output_ending_and_sentence_of_its_row(
        self,
    ):
        for name, (code, lines, err, ending, text) in ROWS.items():
            with self.subTest(name):
                world = a_world(name)
                got = scenes.run_in(world, [(n, boom if n == name else f) for n, f in run.STEPS])
                self.assertEqual(got, (code, lines, err))
                has_a_record = ending is not None
                self.assertEqual(
                    [n for n in world.names_in(scenes.RECORDS) if n.endswith(".outcome.json")],
                    ["inj-1.outcome.json"] if has_a_record else [],
                )
                if has_a_record:
                    seen = ending_of(world)
                    self.assertEqual((seen["ending"], seen["reason"], seen["failed_step"]), ending)
                    self.assertEqual(seen["reason_text"], text)

    def test_unchanged_the_stop_step_failing_after_the_box_was_seen_empty_leaves_the_sentence_of_a_step(
        self,
    ):
        # The row above has the stop step fail before it started anything. Here its third
        # timestamp raises, after the stop read the box settled: the box is not listed as unseen,
        # so the step's failure is told as any other step's is.
        world = scenes.scene()
        world.will_raise("clock.timestamp", RuntimeError("injected"), nth=3)
        self.assertEqual(scenes.run_in(world), (2, ["inj-1", OUTCOME, EF], ""))
        seen = ending_of(world)
        self.assertEqual(
            (seen["ending"], seen["reason"], seen["failed_step"]),
            (EF, "stop_not_confirmed", "stop_not_confirmed"),
        )
        self.assertEqual(
            seen["reason_text"], STEP_FAILED.format("stop everything and confirm empty")
        )


class UnchangedTheOrderOfTwoSteps(unittest.TestCase):
    def test_unchanged_the_run_looks_at_what_the_tool_left_before_it_takes_the_closing_freeze(self):
        world = scenes.scene()
        code, _, err = scenes.run_in(world)
        self.assertEqual((code, err), (0, ""))
        # `git.commits_beyond` is the observing step's look at the commits the tool made; the
        # freeze is `git.freeze`. Each is made once, by its own step, and nowhere else.
        operations = [operation for operation, _, _ in world.log]
        self.assertEqual(operations.count("git.commits_beyond"), 1)
        self.assertEqual(operations.count("git.freeze"), 1)
        self.assertLess(operations.index("git.commits_beyond"), operations.index("git.freeze"))


class UnchangedWhichStepsRunAfterALaunchFact(unittest.TestCase):
    def test_unchanged_a_program_that_could_not_be_executed_runs_the_stop_and_the_kept_files(self):
        world = scenes.scene(cannot_exec=True)
        code, lines, err, ran = run_recording(world)
        self.assertEqual((code, lines, err), (2, ["inj-1", OUTCOME, CNS], ""))
        self.assertEqual(
            ran,
            [
                *RAN_TO_THE_LAUNCH,
                "wait_for_the_end",
                "stop_everything_and_confirm_empty",
                "look_at_tool_folders",
                "move_kept_files",
                "tear_down",
                "write_outcome_record",
            ],
        )
        self.assertEqual(ending_of(world)["reason"], "program_not_started")

    def test_unchanged_a_program_that_changed_since_it_was_looked_at_stops_the_run_at_the_launch(
        self,
    ):
        world = scenes.scene()
        # the second look at the program's file is the launch's own (the first is the check's)
        world.on_call("files.identity", lambda: world.change_file_in_place("/usr/bin/tool"), nth=2)
        code, lines, err, ran = run_recording(world)
        self.assertEqual((code, lines, err), (2, ["inj-1", OUTCOME, CNS], ""))
        self.assertEqual(
            ran,
            [*RAN_TO_THE_LAUNCH, "look_at_tool_folders", "tear_down", "write_outcome_record"],
        )
        self.assertEqual(ending_of(world)["reason"], "program_not_confirmed")


class UnchangedWhenAStepRuns(unittest.TestCase):
    def test_unchanged_a_run_whose_document_gave_no_header_runs_nothing_but_the_last_step(self):
        # a read step that leaves neither a header nor the fact that the document was unreadable
        world = scenes.scene()
        code, lines, err, ran = run_recording(
            world, replacing="read_and_validate_document", by=does_nothing
        )
        self.assertEqual(ran, ["read_and_validate_document", "write_outcome_record"])
        self.assertEqual((code, lines), (1, ["none"]))
        self.assertEqual(
            err,
            "shuttle: the input document could not be read far enough to start; "
            "nothing was done; fix it and run again\n",
        )

    def test_unchanged_a_set_up_that_failed_runs_no_step_before_the_tear_down(self):
        world = scenes.scene()
        code, _, _, ran = run_recording(world, replacing="set_up_run_area", by=boom)
        self.assertEqual(code, 2)
        self.assertEqual(
            ran,
            [*RAN_BEFORE_THE_SETUP, "set_up_run_area", "tear_down", "write_outcome_record"],
        )

    def test_unchanged_an_opening_fingerprint_that_failed_runs_no_step_before_the_tear_down(self):
        world = scenes.scene()
        code, _, _, ran = run_recording(world, replacing="take_opening_fingerprint", by=boom)
        self.assertEqual(code, 2)
        self.assertEqual(
            ran,
            [
                *RAN_BEFORE_THE_SETUP,
                "set_up_run_area",
                "take_opening_fingerprint",
                "tear_down",
                "write_outcome_record",
            ],
        )

    def test_unchanged_a_wait_that_failed_takes_no_closing_freeze_and_delivers_nothing(self):
        world = scenes.scene(hangs=True)
        code, _, _, ran = run_recording(world, replacing="wait_for_the_end", by=boom)
        self.assertEqual(code, 2)
        self.assertEqual(
            ran,
            [
                *RAN_TO_THE_LAUNCH,
                "wait_for_the_end",
                "stop_everything_and_confirm_empty",
                "observe",
                "ask_the_closing_call",
                "look_at_tool_folders",
                "move_kept_files",
                "tear_down",
                "write_outcome_record",
            ],
        )

    def test_unchanged_a_closing_freeze_that_failed_delivers_nothing(self):
        world = scenes.scene()
        code, _, _, ran = run_recording(world, replacing="take_closing_freeze", by=boom)
        self.assertEqual(code, 2)
        self.assertEqual(
            ran,
            [
                *RAN_TO_THE_LAUNCH,
                "wait_for_the_end",
                "stop_everything_and_confirm_empty",
                "observe",
                "take_closing_freeze",
                "ask_the_closing_call",
                "look_at_tool_folders",
                "move_kept_files",
                "tear_down",
                "write_outcome_record",
            ],
        )


if __name__ == "__main__":
    unittest.main()
