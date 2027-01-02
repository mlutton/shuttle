"""Injection tables: make one thing fail, or a signal arrive, and see what the run records.

The run is on the simulated world (tests/rehearsal/), which can fail any operation at any call
and deliver a signal at any call: no real disk, process or time. Whatever happens after the
request id is claimed, an outcome record exists.

Where an operation is the way into a step (a step that looks at the environment, starts a
process, polls it, stops the boundary), the failure is made in the operation. Six of the steps
of a run are reached through the table (set-up, observing, delivery, tidying, tear-down,
and the write step itself raising outside its own guard; delivery is a real step, but it
touches the repository only for a request that names a destination), and the
gates step touches nothing when the document names no gate (a gate is reached through
`processes.start` in test_refusal_flow.py); no operation can be made to fail inside them, so those
points are reached by passing
`run_steps` a table with one step replaced. When a placeholder becomes a real step that uses the
operations, its row moves from STEP_TABLE_ONLY to an operation and the table is no longer needed.
"""

import importlib
import json
import os
import sys
import unittest

from shuttle.core import decisions as core
from shuttle.core import exit_codes
from shuttle.shell import run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat

AFTER_THE_CLAIM = [name for name, _ in run.STEPS][3:18]
CNS, EF = "could_not_start", "execution_failed"

# Step that raises -> (ending, reason, failed step), from the table of cases.
IF_IT_RAISES = {
    "run_input_checks_and_executor_driver_check": (CNS, "execution_error", "executor_driver_check"),
    "take_a_pool_slot": (CNS, "execution_error", "pool"),
    "run_gates": (CNS, "gate_failed", "gates"),
    "set_up_run_area": (CNS, "setup_failed", "setup"),
    "take_opening_fingerprint": (CNS, "freeze_failed", "opening_freeze"),
    "ask_the_setup_call": (CNS, "execution_error", "setup_call"),
    "launch_executor": (CNS, "launch_failed", "launch"),
    "wait_for_the_end": (EF, "stop_not_confirmed", "stop_not_confirmed"),
    "stop_everything_and_confirm_empty": (EF, "stop_not_confirmed", "stop_not_confirmed"),
    "observe": ("ended_by_itself", "none", "none"),
    "take_closing_freeze": (EF, "closing_freeze_failed", "closing_freeze"),
    "deliver": (EF, "delivery_failed", "delivery"),
    "ask_the_closing_call": ("ended_by_itself", "none", "none"),
    "look_at_tool_folders": ("ended_by_itself", "none", "none"),
    "move_kept_files": ("ended_by_itself", "none", "none"),
    "tear_down": ("ended_by_itself", "none", "none"),
}

# Signal fact set during a step -> ending.
IF_SIGNALLED = {name: (CNS, "stopped", "none") for name in AFTER_THE_CLAIM[:6]}
IF_SIGNALLED.update(
    {
        name: ("stopped_from_outside", "signal", "none")
        for name in ("launch_executor", "wait_for_the_end")
    }
)
IF_SIGNALLED.update({name: ("ended_by_itself", "none", "none") for name in AFTER_THE_CLAIM[8:]})

# The operation that is the way into a step, and which call of it (the input checks look at the
# place first; the fingerprint looks again): the failure (or the signal) is made there. A step
# not in this table is a placeholder: it is reached through the table.
WAY_IN = {
    "run_input_checks_and_executor_driver_check": ("processes.find_program", 1),
    "take_opening_fingerprint": ("git.look_at_place", 2),
    "launch_executor": ("processes.start", 1),
    "wait_for_the_end": ("processes.poll", 1),
    "stop_everything_and_confirm_empty": ("boundary.stop", 1),
    "take_closing_freeze": ("git.freeze", 1),
}
STEP_TABLE_ONLY = [name for name in AFTER_THE_CLAIM if name not in WAY_IN]
NEEDS_A_LIVE_PROCESS = ("launch_executor", "wait_for_the_end")


def boom(state):
    raise RuntimeError("injected")


def replaced(name, function):
    return [(n, function if n == name else f) for n, f in run.STEPS]


def a_scene(name=None):
    """A child that ends at once, except where a case needs a live process: there it stays
    until the run stops the boundary (as soon as it sees what it is waiting for)."""
    if name in NEEDS_A_LIVE_PROCESS:
        return scenes.scene(hangs=True)
    return scenes.scene()


def a_signalled_scene():
    """A child that runs until a signal reaches the run, which then stops the boundary."""
    world = scenes.scene(hangs=True)
    world.on_call("processes.poll", lambda: world.deliver("SIGINT"), nth=2)
    return world


# Three runs to fail in turn: a child that ends at once, one the boundary's timer ends, and one
# that runs until a signal reaches the run.
RUNS = {
    "ends at once": lambda: scenes.scene(),
    "ends at the limit": lambda: scenes.scene(scenes.document(limit=1), times_out=True),
    "ends by a signal": a_signalled_scene,
}


def what_a_failed_call_left_behind(world, code, operation):
    """What is wrong after a run in which one call failed, as a list; empty when nothing is.

    A temporary name is left only where removing it was the call that failed: the record is in
    place by then, and the run says so on standard error."""
    names = world.names_in(scenes.RECORDS)
    wrong = []
    if operation != "files.remove" and any(".tmp-" in name for name in names):
        wrong.append("a temporary is left")
    outcomes = [n for n in names if n.endswith(".outcome.json")]
    if code in (0, 2) and not outcomes:
        wrong.append("an exit code that says a record was written, and no outcome record")
    if outcomes and code != exit_codes.of_receipt(scenes.outcome(world)["receipt"]):
        wrong.append("an outcome record is in place and the exit code is not the one it decides")
    if outcomes and core.check_receipt(scenes.outcome(world)["receipt"]):
        wrong.append("an outcome record that fails the receipt check")
    if outcomes and "inj-1.request.json" not in names:
        wrong.append("an outcome record with no request record")
    # Where the stop itself is what failed, the child is still there, and the record says so.
    if operation != "boundary.stop" and not world.every_child_has_ended():
        wrong.append("a child is still running")
    return wrong


def every_call():
    """(run, operation, number of the call, calls of it in the run) for each call each run makes."""
    found = []
    for run_name, make in RUNS.items():
        baseline = make()
        scenes.run_in(baseline)
        found += [
            (run_name, operation, number, calls)
            for operation, calls in sorted(baseline.counts.items())
            for number in range(1, calls + 1)
        ]
    return found


def run_with_a_failure(run_name, operation, number):
    """What is wrong after the run in which this call raised; a list, empty when nothing is."""
    world = RUNS[run_name]()
    world.will_raise(operation, RuntimeError("injected"), nth=number)
    try:
        code, _, _ = scenes.run_in(world)
    except RuntimeError:
        return ["the error escaped the run"]
    return what_a_failed_call_left_behind(world, code, operation)


class EveryOperationFailingInTurn(unittest.TestCase):
    def test_a_failure_in_any_call_of_any_operation_leaves_a_whole_trace_and_no_child_running(self):
        for run_name, operation, number, _ in every_call():
            with self.subTest(run=run_name, operation=operation, call=number):
                self.assertEqual(run_with_a_failure(run_name, operation, number), [])

    def test_the_runs_make_enough_calls_for_the_sweep_to_mean_something(self):
        for run_name, make in RUNS.items():
            world = make()
            scenes.run_in(world)
            self.assertGreater(sum(world.counts.values()), 25, run_name)
            self.assertGreaterEqual(len(world.counts), 14, run_name)


class Injection(unittest.TestCase):
    def ending_of(self, world):
        ending = flat(scenes.outcome(world)["receipt"])["ending"]
        return ending["ending"], ending["reason"], ending["failed_step"]

    def assert_outcome(self, world, expected):
        self.assertTrue(
            world.files.get(f"{scenes.RECORDS}/inj-1.outcome.json") is not None,
            f"no outcome record; files: {world.names_in(scenes.RECORDS)}",
        )
        self.assertEqual(self.ending_of(world), expected)
        self.assertEqual(core.check_receipt(scenes.outcome(world)["receipt"]), [])

    def test_a_step_after_the_claim_that_raises_still_gives_an_outcome_record_and_the_ending_the_table_says(
        self,
    ):
        for name in AFTER_THE_CLAIM:
            with self.subTest(name):
                world = a_scene(name)
                steps = None
                if name in WAY_IN:
                    operation, call = WAY_IN[name]
                    world.will_raise(operation, RuntimeError("injected"), nth=call)
                else:
                    steps = replaced(name, boom)
                code, lines, err = scenes.run_in(world, steps)
                ending = IF_IT_RAISES[name][0]
                self.assertEqual(
                    code,
                    exit_codes.of_receipt(scenes.outcome(world)["receipt"])
                    if ending == "ended_by_itself"
                    else 2,
                    err,
                )
                self.assert_outcome(world, IF_IT_RAISES[name])
                self.assertEqual(lines[-1], IF_IT_RAISES[name][0])

    def test_a_stop_that_cannot_be_made_is_recorded_as_stop_not_confirmed_and_nothing_is_frozen(
        self,
    ):
        world = a_signalled_scene()
        world.will_raise("boundary.stop", OSError("injected"))
        world.will_raise("boundary.show", OSError("injected"))
        code, lines, err = scenes.run_in(world)
        self.assertEqual(code, 2, err)
        self.assertEqual(self.ending_of(world), (EF, "stop_not_confirmed", "stop_not_confirmed"))
        self.assertFalse(world.every_child_has_ended())

    def test_the_last_step_itself_raising_still_gives_an_outcome_record(self):
        world = scenes.scene()
        code, lines, err = scenes.run_in(world, replaced("write_outcome_record", boom))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.ending_of(world)[0], "ended_by_itself")
        self.assertEqual(lines[-1], "ended_by_itself")

    def test_a_signal_arriving_during_any_step_after_the_claim_still_gives_an_outcome_record(self):
        for name in AFTER_THE_CLAIM:
            with self.subTest(name):
                world = a_scene(name)
                steps = None
                if name in WAY_IN:
                    operation, call = WAY_IN[name]
                    world.on_call(operation, lambda world=world: world.deliver("SIGINT"), nth=call)
                else:
                    real = dict(run.STEPS)[name]

                    def signalled(state, real=real):
                        state["signal"] = state["signal"] or "SIGINT"
                        real(state)

                    steps = replaced(name, signalled)
                code, lines, err = scenes.run_in(world, steps)
                ending = IF_SIGNALLED[name][0]
                self.assertEqual(
                    code,
                    exit_codes.of_receipt(scenes.outcome(world)["receipt"])
                    if ending == "ended_by_itself"
                    else 2,
                    err,
                )
                self.assertEqual(self.ending_of(world), IF_SIGNALLED[name])

    def test_building_the_receipt_failing_writes_a_minimal_receipt_with_the_same_ending(self):
        world = scenes.scene()
        world.will_raise("identity.host_name", RuntimeError("injected"))
        code, lines, err = scenes.run_in(world)
        self.assertEqual(code, 2, err)
        receipt = flat(scenes.outcome(world)["receipt"])
        self.assertEqual(receipt["ending"]["ending"], "ended_by_itself")
        self.assertEqual(receipt["execution"]["exit_code"], "cannot tell")
        self.assertEqual(lines[-1], "ended_by_itself")

    def test_writing_the_record_failing_prints_the_receipt_then_the_ending_and_exits_non_zero(self):
        world = scenes.scene()
        world.will_raise(
            "files.link", RuntimeError("injected"), nth=2
        )  # the outcome; the first was the claim
        code, lines, err = scenes.run_in(world)
        self.assertNotEqual(code, 0)
        self.assertEqual(lines[0], "inj-1")
        self.assertEqual(lines[-1], "ended_by_itself")
        self.assertEqual(
            flat(json.loads("\n".join(lines[1:-1])))["ending"]["ending"],
            "ended_by_itself",
        )
        self.assertIn("not written", err)
        self.assertEqual(
            world.names_in(scenes.RECORDS),
            [
                "inj-1.liveness.json",
                "inj-1.request.json",
                "inj-1.standard-error.kept",
                "inj-1.standard-output.kept",
            ],
        )

    def test_an_error_in_the_claim_step_prints_the_refusal_then_could_not_start_and_writes_nothing(
        self,
    ):
        world = scenes.scene()
        world.will_raise("files.write_new", RuntimeError("injected"))
        code, lines, err = scenes.run_in(world)
        self.assertNotEqual(code, 0)
        self.assertEqual(lines, ["inj-1", CNS])
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertEqual(world.names_in(scenes.RECORDS), [])

    def test_a_name_that_leads_nowhere_in_the_outcome_records_place_refuses_the_id_and_nothing_starts(
        self,
    ):
        # a dangling link is "there": the id is used, so the executor must not run under it
        world = scenes.scene()
        world.put_a_name_that_leads_nowhere(f"{scenes.RECORDS}/inj-1.outcome.json")
        code, lines, err = scenes.run_in(world)
        self.assertNotEqual(code, 0)
        self.assertEqual(lines, ["inj-1", CNS])
        self.assertIn("already used", err)
        self.assertEqual(world.started, [])
        self.assertEqual(world.names_in(scenes.RECORDS), [])

    def test_a_document_that_cannot_be_built_into_a_request_record_spends_no_id_and_writes_nothing(
        self,
    ):
        # By value: the input is kept as the text the caller gave, which can always be built into
        # a record, so the step that claims the id is given something that cannot be (a loop)
        # in the text's place.
        real = dict(run.STEPS)["claim_request_id"]

        def with_a_loop(state):
            loop = []
            loop.append(loop)
            state["input_text"] = loop
            real(state)

        world = scenes.scene()
        code, lines, err = scenes.run_in(world, replaced("claim_request_id", with_a_loop))
        self.assertNotEqual(code, 0)
        self.assertEqual(lines, ["inj-1", CNS])
        self.assertIn("NOT spent", err)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertEqual(world.names_in(scenes.RECORDS), [])
        code, lines, err = scenes.run_in(world)  # the id is free: the same document now runs
        self.assertEqual((code, lines[-1]), (0, "ended_by_itself"))

    def test_no_message_says_the_run_ended_without_a_conclusion(self):
        with open(run.__file__) as f:
            self.assertNotIn("without a conclusion", f.read())


if __name__ == "__main__":
    unittest.main()
