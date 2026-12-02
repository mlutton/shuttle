"""By value: a box that was not seen empty is said in one sentence, made in one place
(`boundary.not_seen_empty_line`) and used by every site that runs a scope. It was written three
ways (the calls' bookkeeping, the instruction call's stop step, the setup call's verdict).
"""

import importlib
import io
import os
import sys
import unittest

from shuttle.core import boundary, setup
from shuttle.shell import run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
tcc = importlib.import_module("by_value.test_closing_call")

# the nth start of the tool whose scope cannot be read from then on: the setup call is the first
# start of a run of three calls, the instruction the second and the closing call the third
FIRST_START = {"setup": 1, "instruction": 1, "closing": 3}


def not_seen_empty_from(world, nth):
    world.on_call(
        "processes.start",
        lambda: world.will_raise("boundary.show", OSError("no bus"), nth=None),
        nth=nth,
    )
    return world


def world_of(site):
    if site == "instruction":
        return not_seen_empty_from(scenes.scene(), 1)
    return not_seen_empty_from(
        tcc.asked_thrice(None, None, None, tcc.document()), FIRST_START[site]
    )


def state_after(world):
    state = {
        "document_path": scenes.DOCUMENT,
        "out": io.StringIO(),
        "err": io.StringIO(),
        "world": world.operations,
        "scopes_for": world.scopes_for,
        "facts": {},
        "stand_ins": {},
        "problems": {},
        "signal": None,
    }
    run._the_run(run.STEPS, state)
    return state


class TheSentence(unittest.TestCase):
    def test_it_names_the_box_and_says_the_place_is_not_to_be_trusted(self):
        for site, words in (
            ("setup", "the setup call's boundary"),
            ("instruction", "the instruction call's boundary"),
            ("closing", "the closing call's boundary"),
        ):
            with self.subTest(site):
                line = boundary.not_seen_empty_line(site)
                self.assertIn(words, line)
                self.assertIn("not seen empty", line)
                self.assertIn("the place is not to be trusted", line)

    def test_a_cause_is_said_in_the_same_place_in_the_sentence(self):
        plain = boundary.not_seen_empty_line("closing")
        with_cause = boundary.not_seen_empty_line("closing", "RuntimeError")
        self.assertEqual(
            with_cause,
            plain.replace(
                " was not seen empty;",
                " was not seen empty (RuntimeError was raised while it was stopped or looked at);",
            ),
        )

    def test_a_site_it_does_not_know_is_refused(self):
        with self.assertRaises(KeyError):
            boundary.not_seen_empty_line("nowhere")


class EverySiteGivesIt(unittest.TestCase):
    def test_a_call_whose_box_was_not_seen_empty_gives_it(self):
        for site in ("setup", "instruction", "closing"):
            with self.subTest(site):
                state = state_after(world_of(site))
                self.assertEqual(
                    state["problems"]["stop_not_confirmed"], boundary.not_seen_empty_line(site)
                )

    def test_the_setup_verdict_gives_it(self):
        reason, line = setup.verdict({"empty": False})
        self.assertEqual(reason, "stop_not_confirmed")
        self.assertEqual(line, boundary.not_seen_empty_line("setup"))


if __name__ == "__main__":
    unittest.main()
