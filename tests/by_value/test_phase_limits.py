"""By value: a phase of a run that passes its limit cannot stop the outcome record.

Observing, moving the kept files and the tear-down are each bounded. The simulated world makes
the nth call to `limits.within` report "limit passed" (`will_pass_limit`) and keeps the function
until the test releases it, so no test waits. A phase that passes its limit reads as any step
that fails does ("cannot tell"), changes no ending, and writes nothing once the run has
concluded, however late it finishes.
"""

import copy
import importlib
import os
import sys
import unittest

from shuttle.core import decisions as core
from shuttle.core import fixed
from shuttle.core.shapes import LimitPassed
from shuttle.shell import bounded, run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat

# The call of `limits.within` each phase makes, counted from the start of a run that ends at once.
FIRST_LOOK, OBSERVING, SECOND_LOOK, KEPT_FILES, TEAR_DOWN = 1, 2, 3, 4, 5
LIMIT_OF = {
    FIRST_LOOK: fixed.TOOL_FOLDERS_LIMIT_SECONDS,
    OBSERVING: fixed.OBSERVE_LIMIT_SECONDS,
    SECOND_LOOK: fixed.TOOL_FOLDERS_LIMIT_SECONDS,
    KEPT_FILES: fixed.KEPT_FILES_LIMIT_SECONDS,
    TEAR_DOWN: fixed.TEAR_DOWN_LIMIT_SECONDS,
}


def boom(state):
    raise RuntimeError("injected")


def a_state(world):
    return {
        "document_path": scenes.DOCUMENT,
        "out": None,
        "err": None,
        "world": world.operations,
        "scopes_for": world.scopes_for,
        "facts": {},
        "stand_ins": {},
        "problems": {},
        "signal": None,
    }


def the_run(world, steps=None):
    """(exit code, the receipt as plain values, the state the run ended with)."""
    import io

    state = a_state(world)
    state["out"], state["err"] = io.StringIO(), io.StringIO()
    code = run._the_run(steps or run.STEPS, state)
    return code, flat(scenes.outcome(world)["receipt"]), state


def ending_of(receipt):
    ending = receipt["ending"]
    return ending["ending"], ending["reason"], ending["failed_step"]


class EachPhaseThatPassesItsLimit(unittest.TestCase):
    def after_a_pass(self, call):
        plain = scenes.scene()
        plain_code, plain_receipt, _ = the_run(plain)
        world = scenes.scene()
        world.will_pass_limit(nth=call)
        code, receipt, state = the_run(world)
        self.assertEqual(
            [args[0] for op, args, _ in world.log if op == "limits.within"],
            list(LIMIT_OF.values()),
        )
        self.assertEqual(code, plain_code)
        self.assertEqual(ending_of(receipt), ending_of(plain_receipt))
        self.assertEqual(core.check_receipt(scenes.outcome(world)["receipt"]), [])
        return plain_receipt, receipt

    def test_observing_that_passes_its_limit_reads_cannot_tell_and_changes_no_ending(self):
        _, receipt = self.after_a_pass(OBSERVING)
        self.assertEqual(receipt["executor_driver"]["executor_driver_name"], fixed.CANNOT_TELL)

    def test_moving_kept_files_that_passes_its_limit_reads_cannot_tell_and_changes_no_ending(self):
        _, receipt = self.after_a_pass(KEPT_FILES)
        self.assertEqual(receipt["execution"]["anomalies"], fixed.CANNOT_TELL)

    def test_tear_down_that_passes_its_limit_names_the_limit_and_changes_no_ending(self):
        plain, receipt = self.after_a_pass(TEAR_DOWN)
        self.assertEqual(plain["execution"]["teardown_failure"], fixed.NONE)
        self.assertIn(
            f"{fixed.TEAR_DOWN_LIMIT_SECONDS:g} seconds", receipt["execution"]["teardown_failure"]
        )

    def test_the_tear_down_the_clean_up_falls_back_on_is_bounded_too(self):
        # the tear-down step does nothing and the step that writes the record fails, so the
        # clean-up removes the area and then concludes
        skipped = {"tear_down": lambda state: None, "write_outcome_record": boom}
        steps = [(n, skipped.get(n, f)) for n, f in run.STEPS]
        world = scenes.scene()
        world.will_pass_limit(nth=TEAR_DOWN)
        _, receipt, _ = the_run(world, steps)
        self.assertIn(
            f"{fixed.TEAR_DOWN_LIMIT_SECONDS:g} seconds", receipt["execution"]["teardown_failure"]
        )
        self.assertEqual(core.check_receipt(scenes.outcome(world)["receipt"]), [])


class AFinishAfterTheLimit(unittest.TestCase):
    def test_a_phase_that_finishes_after_its_limit_changes_nothing_the_run_wrote(self):
        for call in LIMIT_OF:
            with self.subTest(call=call):
                world = scenes.scene()
                world.will_pass_limit(nth=call)
                _, _, state = the_run(world)
                record = world.text_of(f"{scenes.RECORDS}/{scenes.REQUEST_ID}.outcome.json")
                printed = (state["out"].getvalue(), state["err"].getvalue())
                files = dict(world.files)
                kept = {k: copy.deepcopy(state[k]) for k in ("facts", "stand_ins", "problems")}
                self.assertTrue(world.abandoned)
                calls = list(world.log)
                world.release_abandoned()
                self.assertEqual(world.log, calls)  # no operation of the world was reached
                self.assertEqual(
                    world.text_of(f"{scenes.RECORDS}/{scenes.REQUEST_ID}.outcome.json"), record
                )
                self.assertEqual((state["out"].getvalue(), state["err"].getvalue()), printed)
                self.assertEqual(dict(world.files), files)
                self.assertEqual({k: state[k] for k in kept}, kept)


class TheBoundItself(unittest.TestCase):
    def test_what_a_phase_does_within_its_limit_is_folded_into_the_state_and_an_error_goes_up(self):
        world = scenes.scene()

        def adds(state):
            state["facts"]["seen"] = "yes"
            state["extra"] = [1]

        state = a_state(world)
        facts = state["facts"]
        bounded.step("observe", adds)(state)
        self.assertEqual((state["facts"], state["extra"]), ({"seen": "yes"}, [1]))
        self.assertIs(state["facts"], facts)

        def fails(state):
            state["facts"]["partly"] = "done"
            raise RuntimeError("injected")

        with self.assertRaises(RuntimeError):
            bounded.step("observe", fails)(state)
        self.assertEqual(state["facts"]["partly"], "done")

    def test_a_phase_that_passes_its_limit_raises_for_the_guard_and_leaves_the_state_alone(self):
        world = scenes.scene()
        world.will_pass_limit(nth=1)
        state = a_state(world)

        def adds(state):
            state["facts"]["late"] = "yes"

        with self.assertRaises(LimitPassed):
            bounded.step("observe", adds)(state)
        self.assertEqual(state["facts"], {})
        world.release_abandoned()
        self.assertEqual(state["facts"], {})

    def test_a_signal_that_arrives_while_a_phase_runs_is_not_undone_when_it_finishes(self):
        state = a_state(scenes.scene())

        def a_signal_arrives(copy):
            state["signal"] = "SIGTERM"  # the handler writes into the run's own state
            copy["facts"]["seen"] = "yes"

        bounded.step("observe", a_signal_arrives)(state)
        self.assertEqual((state["signal"], state["facts"]), ("SIGTERM", {"seen": "yes"}))

    def test_a_phase_that_finishes_late_prints_nothing_and_changes_nothing_by_the_way(self):
        import io

        world = scenes.scene()
        world.will_pass_limit(nth=1)
        state = a_state(world)
        state["out"], state["err"] = io.StringIO(), io.StringIO()
        state["boxes_not_empty"] = []

        def late(copy):
            copy["out"].write("late\n")
            copy["err"].write("late\n")
            copy["boxes_not_empty"].append("instruction")
            copy["facts"]["late"] = "yes"

        with self.assertRaises(LimitPassed):
            bounded.step("observe", late)(state)
        world.release_abandoned()
        self.assertEqual(
            (
                state["out"].getvalue(),
                state["err"].getvalue(),
                state["boxes_not_empty"],
                state["facts"],
            ),
            ("", "", [], {}),
        )

    def test_what_a_phase_shares_between_two_parts_of_the_state_stays_shared_in_its_copy(self):
        state = a_state(scenes.scene())
        shared = {"n": 1}
        state["one"], state["two"] = shared, shared

        def changes_it(copy):
            copy["one"]["n"] = 2
            copy["seen_by_two"] = copy["two"]["n"]

        bounded.step("observe", changes_it)(state)
        self.assertEqual((state["one"]["n"], state["seen_by_two"]), (2, 2))

    def test_an_interrupt_or_exit_inside_a_phase_comes_out_of_the_bound_unchanged(self):
        for error in (KeyboardInterrupt(), SystemExit(2)):
            with self.subTest(error=repr(error)):

                def raises(state, error=error):
                    raise error

                state = a_state(scenes.scene())
                with self.assertRaises(type(error)) as raised:
                    bounded.step("move_kept_files", raises)(state)
                self.assertIs(raised.exception, error)
                steps = [
                    (n, bounded.step(n, raises) if n == "move_kept_files" else f)
                    for n, f in run.STEPS
                ]
                world = scenes.scene()
                _, receipt, _ = the_run(world, steps)
                self.assertEqual(core.check_receipt(scenes.outcome(world)["receipt"]), [])
                self.assertEqual(receipt["execution"]["anomalies"], fixed.CANNOT_TELL)

    def test_every_phase_has_a_limit_in_seconds_and_no_other_phase_has_one(self):
        for phase, seconds in (
            ("observe", fixed.OBSERVE_LIMIT_SECONDS),
            ("tool_folders", fixed.TOOL_FOLDERS_LIMIT_SECONDS),
            ("move_kept_files", fixed.KEPT_FILES_LIMIT_SECONDS),
            ("tear_down", fixed.TEAR_DOWN_LIMIT_SECONDS),
        ):
            self.assertEqual(core.phase_limit_seconds(phase), seconds)
        with self.assertRaises(KeyError):
            core.phase_limit_seconds("wait_for_the_end")


if __name__ == "__main__":
    unittest.main()
