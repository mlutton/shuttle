"""By value: a call is started only when the file at the program's path is the one the check looked
at. The comparison alone (`shuttle.core.program_held`) answers each row of its table; on the
simulated world each call start (the setup call, the instruction call, the closing call) refuses
a program that changed or could not be looked at again, with the record the table gives, and
makes and sends nothing of the refused call. Nothing here starts a process.
"""

import importlib
import io
import os
import sys
import unittest

from shuttle.core import exit_codes, program_held
from shuttle.shell import check_form

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat
closing = importlib.import_module("by_value.test_closing_call")

HELD = {
    "returned": True,
    "found_at": "/usr/bin/tool",
    "resolves_to": "/opt/tool/bin/tool",
    "identity": "1:2:100755:30:1000:2000",
}


def now(leads_to="/opt/tool/bin/tool", identity="1:2:100755:30:1000:2000", held=None):
    return program_held.refusal(HELD if held is None else held, leads_to, identity)


class TheComparison(unittest.TestCase):
    def test_the_same_path_and_the_same_identity_start(self):
        self.assertIsNone(now())

    def test_a_link_retargeted_and_put_back_is_the_same_path_and_starts(self):
        # the comparison sees only where the found path leads now: put back, it is the same
        self.assertIsNone(now(leads_to=HELD["resolves_to"]))

    def test_each_difference_of_the_identity_is_refused_as_differing(self):
        for what, identity in {
            "another file renamed over it": "1:3:100755:30:1000:2000",
            "rewritten in place": "1:2:100755:31:1001:2001",
            "rewritten and its modification time put back": "1:2:100755:30:1000:2001",
            "the mode changed": "1:2:100644:30:1000:2000",
            "a hard link added or removed (the change time moves)": "1:2:100755:30:1000:2002",
            "on another device": "9:2:100755:30:1000:2000",
        }.items():
            with self.subTest(what):
                self.assertEqual(now(identity=identity), program_held.DIFFERS)

    def test_the_found_path_leading_to_another_path_is_refused_whatever_the_file(self):
        for what, leads_to in {
            "a link retargeted": "/opt/other/tool",
            "a folder on the path replaced by a link": "/srv/tool/bin/tool",
        }.items():
            with self.subTest(what):
                self.assertEqual(now(leads_to=leads_to), program_held.DIFFERS)
        # the same file reached by another path is still another path
        self.assertEqual(now(leads_to="/opt/tool/bin/alias"), program_held.DIFFERS)

    def test_what_cannot_be_read_now_is_refused_as_unknown(self):
        for what, arguments in {
            "gone or a link that leads nowhere": {"identity": None},
            "the path cannot be resolved": {"leads_to": None, "identity": None},
            "only the path is unread": {"leads_to": None},
        }.items():
            with self.subTest(what):
                self.assertEqual(now(**arguments), program_held.UNKNOWN)

    def test_what_was_not_read_at_the_look_is_refused_whether_or_not_it_can_be_read_now(self):
        for what, changes in {
            "the identity not read at the look": {"identity": None},
            "the path not read at the look": {"resolves_to": None},
            "nothing found at the look": {"found_at": None},
            "the look did not return": {"returned": False},
        }.items():
            held = {**HELD, **changes}
            with self.subTest(what, now="readable"):
                self.assertEqual(now(held=held), program_held.UNKNOWN)
            with self.subTest(what, now="unreadable"):
                self.assertEqual(now(held=held, leads_to=None, identity=None), program_held.UNKNOWN)

    def test_two_unread_identities_are_not_the_same(self):
        held = {**HELD, "identity": None}
        self.assertEqual(now(held=held, identity=None), program_held.UNKNOWN)

    def test_no_look_at_all_is_refused(self):
        self.assertEqual(program_held.refusal(None, "/x", "y"), program_held.UNKNOWN)

    def test_the_line_names_the_program_says_which_and_asks_for_a_new_request_id(self):
        for why, words in (
            (program_held.DIFFERS, "is not the file the check looked at"),
            (program_held.UNKNOWN, "could not be looked at"),
        ):
            text = program_held.line("/usr/bin/tool", why)
            with self.subTest(why):
                self.assertIn("/usr/bin/tool", text)
                self.assertIn(words, text)
                self.assertIn("new request id", text)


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
        self.assertEqual(receipt["execution"]["program_identity"]["state"], "value")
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

    def test_the_closing_calls_program_is_not_looked_at_when_nothing_else_would_ask_it(self):
        world = closing.asked_thrice()
        scenes.run_in(world)
        self.assertEqual(world.counts["files.identity"], 4)  # the check's, and one at each call
        world = scenes.scene()  # one call: asked nothing more after the instruction
        scenes.run_in(world)
        self.assertEqual(world.counts["files.identity"], 2)

    # -------------------------------------------------- pinned: unchanged behaviour

    def test_an_untouched_program_starts_all_three_calls(self):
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
        return execution["program_identity"]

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
        self.assertEqual(receipt["execution"]["program_identity"]["state"], "value")

    def test_the_check_form_makes_the_same_look(self):
        world = scenes.scene()
        check_form.check(
            scenes.DOCUMENT, io.StringIO(), io.StringIO(), world.operations, world.scopes_for
        )
        self.assertEqual(world.counts["files.identity"], 1)  # read once, at the check's look
        self.assertEqual(world.started, [])


if __name__ == "__main__":
    unittest.main()
