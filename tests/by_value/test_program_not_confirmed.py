"""By value: a call is started only when the file at the program's path is the one the check looked
at. On the simulated world each call start (the setup call, the instruction call, the closing call) refuses
a program that changed or could not be looked at again, with the record the table gives, and
makes and sends nothing of the refused call. The comparison alone is in test_program_held.py.
Nothing here starts a process.
"""

import importlib
import io
import os
import sys
import unittest

from shuttle.core import exit_codes
from shuttle.shell import check_form

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat
closing = importlib.import_module("by_value.test_closing_call")

TOOL = "/usr/bin/tool"
CODEX = "/usr/bin/" + closing.PROGRAM


class Refused(unittest.TestCase):
    """The program changes just before the call whose start is the `number`th look at it (the first
    look is the check's own)."""

    def run_it(self, world):
        code, _, err = scenes.run_in(world)
        self.assertEqual(err, "")
        outcome = scenes.outcome(world)
        self.assertEqual(code, exit_codes.of_receipt(outcome["receipt"]))
        return outcome["receipt"], flat(outcome["receipt"])

    def changed_at(self, world, number, path):
        world.on_call("files.identity", lambda: world.change_file_in_place(path), nth=number)

    def starts(self, world):
        return len([a for a, _ in world.started if "bwrap" in a])

    def names(self, world):
        return world.names_in("/records")

    def the_instruction_was_never_written(self, world):
        written = [args[0] for args, _ in world.calls("files.write_new")]
        self.assertEqual([n for n in written if n.endswith("instruction.txt")], [])

    # -------------------------------------------------- the setup call

    def asked_at_the_setup(self, how):
        world = closing.asked_thrice()
        how(world)
        return world

    def check_the_setup_refusal(self, world):
        receipt, got = self.run_it(world)
        self.assertEqual(self.starts(world), 0)
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["reason"], got["ending"]["failed_step"]),
            ("could_not_start", "program_not_confirmed", "setup_call"),
        )
        text = got["ending"]["reason_text"]
        self.assertIn(CODEX, text)
        self.assertIn("new request id", text)
        part = receipt["execution"]["setup_part"]["value"]
        self.assertEqual((part["asked"], part["reason"]), (False, "program_not_confirmed"))
        self.assertNotIn("inj-1.setup-work", self.names(world))  # no folder of its own
        for kept in ("setup_sent_kept", "instruction_sent_kept", "closing_sent_kept"):
            self.assertEqual(receipt["execution"][kept]["state"], "none", kept)
        self.assertEqual(world.calls("files.hold_folder"), [])  # nothing of the call was prepared
        self.the_instruction_was_never_written(world)
        self.assertEqual(receipt["execution"].get("program_identity", {}).get("state"), "value")
        return got

    def test_a_program_replaced_before_the_setup_call_is_not_started_and_nothing_of_it_is_made(
        self,
    ):
        world = self.asked_at_the_setup(lambda w: self.changed_at(w, 2, CODEX))
        got = self.check_the_setup_refusal(world)
        self.assertIn("is not the file the check looked at", got["ending"]["reason_text"])

    def test_a_look_that_raises_at_the_setup_calls_start_is_the_same_refusal(self):
        world = self.asked_at_the_setup(
            lambda w: w.will_raise("files.identity", OSError("injected"), nth=2)
        )
        got = self.check_the_setup_refusal(world)
        self.assertIn("could not be looked at", got["ending"]["reason_text"])

    def resolves_before_the_look_number(self, make, number):
        """Which call to `boundary.resolve` is the one made just before the `number`th look at the
        program's file, in a run of the world `make` gives."""
        world = make()
        scenes.run_in(world)
        resolves = looks = 0
        for operation, _, _ in world.log:
            resolves += operation == "boundary.resolve"
            looks += operation == "files.identity"
            if looks == number:
                return resolves
        raise AssertionError("the run made fewer looks")

    def test_whatever_the_look_raises_it_is_the_same_refusal_at_each_start(self):
        errors = (
            OSError("injected"),
            RuntimeError("injected"),
            RecursionError("injected"),
            MemoryError("injected"),
            KeyboardInterrupt(),
            SystemExit(3),
        )
        for error in errors:
            for number, step in ((2, "setup_call"), (3, "launch")):
                with self.subTest(error=type(error).__name__, number=number):
                    world = closing.asked_thrice()
                    world.will_raise("files.identity", error, nth=number)
                    _, got = self.run_it(world)
                    self.assertEqual(
                        (got["ending"]["reason"], got["ending"]["failed_step"]),
                        ("program_not_confirmed", step),
                    )
            with self.subTest(error=type(error).__name__, number=4):
                world = closing.asked_thrice()
                world.will_raise("files.identity", error, nth=4)
                receipt, got = self.run_it(world)
                self.assertEqual(got["ending"]["ending"], "ended_by_itself")
                part = receipt["execution"]["closing_part"]["value"]
                self.assertEqual(part["reason"], "program_not_confirmed")

    def test_a_resolve_that_raises_at_each_calls_start_is_the_same_refusal(self):
        for number, reason_step in ((2, "setup_call"), (3, "launch")):
            with self.subTest(number):
                nth = self.resolves_before_the_look_number(closing.asked_thrice, number)
                world = closing.asked_thrice()
                world.will_raise("boundary.resolve", OSError("injected"), nth=nth)
                _, got = self.run_it(world)
                self.assertEqual(
                    (
                        got["ending"]["ending"],
                        got["ending"]["reason"],
                        got["ending"]["failed_step"],
                    ),
                    ("could_not_start", "program_not_confirmed", reason_step),
                )
        nth = self.resolves_before_the_look_number(closing.asked_thrice, 4)
        world = closing.asked_thrice()
        world.will_raise("boundary.resolve", OSError("injected"), nth=nth)
        receipt, got = self.run_it(world)
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["asked"], False)

    def test_it_wins_over_a_setup_call_that_could_not_be_made(self):
        world = closing.asked_thrice()
        world.make_folder("/records/inj-1.setup-work")  # would be `setup_call_not_made`
        self.changed_at(world, 2, CODEX)
        _, got = self.run_it(world)
        self.assertEqual(got["ending"]["reason"], "program_not_confirmed")

    # -------------------------------------------------- the instruction call

    def check_the_instruction_refusal(self, world, setup_made):
        receipt, got = self.run_it(world)
        self.assertEqual(self.starts(world), 1 if setup_made else 0)
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["reason"], got["ending"]["failed_step"]),
            ("could_not_start", "program_not_confirmed", "launch"),
        )
        self.assertIn("new request id", got["ending"]["reason_text"])
        self.assertNotIn("inj-1.instruction-work", self.names(world))
        self.assertEqual(receipt["execution"]["instruction_sent_kept"]["state"], "none")
        self.the_instruction_was_never_written(world)
        part = receipt["execution"]["setup_part"]["value"]
        if setup_made:
            self.assertEqual((part["asked"], part["ended"]), (True, "by_itself"))
            # what the setup call left is kept, whatever became of the run
            for kept in ("setup_sent_kept", "setup_standard_output_kept"):
                self.assertEqual(receipt["execution"][kept]["state"], "value", kept)
        else:
            self.assertFalse(part["asked"])
        return got

    def test_a_program_replaced_before_the_command_drivers_one_call_is_not_started(self):
        world = scenes.scene()
        self.changed_at(world, 2, TOOL)
        self.check_the_instruction_refusal(world, setup_made=False)

    def test_a_look_that_raises_at_the_command_drivers_one_call_is_the_same_refusal(self):
        world = scenes.scene()
        world.will_raise("files.identity", OSError("injected"), nth=2)
        got = self.check_the_instruction_refusal(world, setup_made=False)
        self.assertIn("could not be looked at", got["ending"]["reason_text"])

    def test_a_program_replaced_before_the_instruction_call_after_a_setup_call_is_not_started(self):
        world = closing.asked_thrice()
        self.changed_at(world, 3, CODEX)
        self.check_the_instruction_refusal(world, setup_made=True)

    def test_a_look_that_raises_at_the_instruction_calls_start_after_a_setup_call_is_the_same(self):
        world = closing.asked_thrice()
        world.will_raise("files.identity", OSError("injected"), nth=3)
        self.check_the_instruction_refusal(world, setup_made=True)

    # -------------------------------------------------- the closing call

    def check_the_closing_refusal(self, world):
        receipt, got = self.run_it(world)
        self.assertEqual(self.starts(world), 2)
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")  # the instruction's, standing
        self.assertEqual(got["ending"]["reason"], "none")
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["asked"], part["reason"]), (False, "program_not_confirmed"))
        self.assertNotIn("inj-1.closing-work", self.names(world))
        self.assertEqual(receipt["execution"]["closing_sent_kept"]["state"], "none")
        self.assertEqual(receipt["execution"]["instruction_part"]["value"]["asked"], True)

    def test_a_program_replaced_before_the_closing_call_leaves_the_instructions_ending(self):
        world = closing.asked_thrice()
        self.changed_at(world, 4, CODEX)
        self.check_the_closing_refusal(world)

    def test_a_look_that_raises_at_the_closing_calls_start_is_the_same_refusal(self):
        world = closing.asked_thrice()
        world.will_raise("files.identity", OSError("injected"), nth=4)
        self.check_the_closing_refusal(world)

    def test_the_closing_calls_program_is_looked_at_only_when_the_call_would_otherwise_be_asked(
        self,
    ):
        world = closing.asked_thrice()
        scenes.run_in(world)
        self.assertEqual(
            world.counts.get("files.identity", 0), 4
        )  # the check's, and one at each call
        world = closing.asked_thrice(first={"times_out": True})  # the closing call is not asked
        scenes.run_in(world)
        self.assertEqual(world.counts.get("files.identity", 0), 3)
        world = scenes.scene()  # one call: the closing call is not part of the run
        scenes.run_in(world)
        self.assertEqual(world.counts.get("files.identity", 0), 2)

    # -------------------------------------------------- pinned: unchanged behaviour

    def test_unchanged_an_untouched_program_still_starts_all_three_calls(self):
        # Pins behaviour that was there: shown red under a named break (the comparison refusing
        # every start) in the pull request, not on the base.
        world = closing.asked_thrice()
        receipt, got = self.run_it(world)
        self.assertEqual(self.starts(world), 3)
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["asked"], True)
        self.assertEqual(receipt["execution"]["setup_part"]["value"]["asked"], True)


class WhatTheRecordSaysOfTheIdentity(unittest.TestCase):
    def pair_of(self, world):
        scenes.run_in(world)
        execution = scenes.outcome(world)["receipt"]["execution"]
        return execution.get("program_identity", {"state": "absent", "value": None})

    def test_a_program_found_and_looked_at_has_the_identity_as_a_value(self):
        pair = self.pair_of(scenes.scene())
        self.assertEqual(pair["state"], "value")
        self.assertIsInstance(pair["value"], str)

    def test_a_program_not_found_has_none(self):
        world = scenes.scene(scenes.document(command="missing-tool"))
        self.assertEqual(self.pair_of(world), {"state": "none", "value": None})

    def test_a_program_found_whose_file_cannot_be_looked_at_is_cannot_tell_and_is_never_started(
        self,
    ):
        world = scenes.scene()
        world.make_identity_unreadable(TOOL)
        self.assertEqual(self.pair_of(world), {"state": "cannot tell", "value": None})
        got = flat(scenes.outcome(world)["receipt"])
        self.assertEqual(got["ending"]["reason"], "program_not_confirmed")
        self.assertEqual(world.started, [])

    def test_a_look_that_raised_is_cannot_tell(self):
        world = scenes.scene()
        world.will_raise("files.identity", OSError("injected"), nth=1)
        self.assertEqual(self.pair_of(world), {"state": "cannot tell", "value": None})

    def test_a_refused_record_carries_the_identity_the_check_looked_at(self):
        world = scenes.scene(scenes.document(place="/missing-place"))
        scenes.run_in(world)
        receipt = scenes.outcome(world)["receipt"]
        self.assertEqual(receipt["ending"]["reason"]["value"], "place_missing")
        self.assertEqual(receipt["execution"].get("program_identity", {}).get("state"), "value")

    def test_the_check_form_makes_the_same_look(self):
        world = scenes.scene()
        check_form.check(
            scenes.DOCUMENT, io.StringIO(), io.StringIO(), world.operations, world.scopes_for
        )
        self.assertEqual(world.counts.get("files.identity", 0), 1)  # read once, at the check's look
        self.assertEqual(world.started, [])


if __name__ == "__main__":
    unittest.main()
