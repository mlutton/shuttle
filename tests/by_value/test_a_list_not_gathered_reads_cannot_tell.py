"""By value, on the simulated world: when the step that moves the kept files raises before it has
gathered the receipt's anomalies, the list reads `cannot tell` (it could not be gathered), not
`none` (looked, nothing odd), though a box was not seen empty. It holds for the instruction call,
the closing call and the closing freeze. A test whose name starts with `unchanged` pins what the
code did before.
"""

import importlib
import io
import os
import sys
import unittest

from shuttle.shell import run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
tcc = importlib.import_module("by_value.test_closing_call")


def unreadable(world, op, nth):
    world.on_call(
        op, lambda: world.will_raise("boundary.show", OSError("no bus"), nth=None), nth=nth
    )
    return world


WORLDS = {
    "the closing freeze": lambda: unreadable(scenes.scene(), "git.freeze", 1),
    "the instruction call": lambda: unreadable(scenes.scene(), "processes.start", 1),
    "the closing call": lambda: unreadable(
        tcc.asked_thrice(None, None, None, tcc.document()), "processes.start", 3
    ),
}
# faults that land in the kept-files step before it has gathered the list, found by trying every
# position of the run: (operation, error, the position of that call)
FAULTS = {
    "the closing freeze": (("files.copy_private", KeyboardInterrupt, 1),),
    "the instruction call": (("files.copy_private", KeyboardInterrupt, 1),),
    "the closing call": (
        ("files.exists", RuntimeError, 7),
        ("files.exists", OSError, 7),
        ("files.copy_private", KeyboardInterrupt, 7),
        ("files.copy_private", SystemExit, 7),
        ("files.look_at", KeyboardInterrupt, 13),
    ),
}


def anomalies_after(world, steps=None):
    out, err = io.StringIO(), io.StringIO()
    state = {
        "document_path": scenes.DOCUMENT,
        "out": out,
        "err": err,
        "world": world.operations,
        "scopes_for": world.scopes_for,
        "facts": {},
        "stand_ins": {},
        "problems": {},
        "signal": None,
    }
    run._the_run(steps or run.STEPS, state)
    return state, scenes.outcome(world)["receipt"]["execution"]["anomalies"]


class TheKeptFilesStepFailingBeforeTheList(unittest.TestCase):
    def test_a_failed_step_reads_cannot_tell_for_every_site(self):
        def failing(state):
            raise RuntimeError("injected")

        steps = [(n, failing if n == "move_kept_files" else f) for n, f in run.STEPS]
        for label, make in WORLDS.items():
            with self.subTest(label):
                state, anomalies = anomalies_after(make(), steps)
                self.assertTrue(state["boxes_not_empty"])
                self.assertEqual(anomalies["state"], "cannot tell")

    def test_faults_in_its_file_operations_read_cannot_tell(self):
        for label, faults in FAULTS.items():
            for op, make_error, nth in faults:
                with self.subTest(label, op=op, error=make_error.__name__, nth=nth):
                    world = WORLDS[label]()
                    world.will_raise(op, make_error(), nth=nth)
                    state, anomalies = anomalies_after(world)
                    self.assertTrue(state["boxes_not_empty"])
                    self.assertEqual(anomalies["state"], "cannot tell")

    def test_unchanged_a_run_whose_step_did_not_fail_lists_the_box(self):
        for label, make in WORLDS.items():
            with self.subTest(label):
                _, anomalies = anomalies_after(make())
                self.assertEqual(anomalies["state"], "value")
                self.assertEqual(len(anomalies["value"]), 1)


if __name__ == "__main__":
    unittest.main()
