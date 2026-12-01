"""By value, on the simulated world: a gate whose box was not seen empty is listed among the boxes
not seen empty, and says so in its reason, whether the stop answered (and the look showed the scope
not settled) or raised. It stays a failed gate: the run is refused as it was. A test whose name
starts with `unchanged` pins what a gate did before.
"""

import importlib
import io
import os
import sys
import unittest

from shuttle.core import boundary
from shuttle.shell import check_form, gates, scoped_run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
simulated = importlib.import_module("rehearsal.simulated_world")
receipts = importlib.import_module("rehearsal.receipts")

GATE = {"name": "quota", "command": "gate", "arguments": [], "limit_seconds": 5}
LISTED = [{"kind": "box_not_seen_empty", "call": "gate"}]
RAISED = {
    "RuntimeError": lambda: RuntimeError("injected"),
    "KeyboardInterrupt": KeyboardInterrupt,
    "SystemExit": lambda: SystemExit(2),
}


def unreadable(world):
    """The scope of the first start can no longer be read: the gate ran and nothing shows its box
    empty."""
    world.on_call(
        "processes.start",
        lambda: world.will_raise("boundary.show", OSError("no bus"), nth=None),
        nth=1,
    )
    return world


def a_run(program=None, gates_listed=(GATE,), before=None):
    world = scenes.scene(scenes.document(gates=list(gates_listed)))
    if program is not None:
        world.program(GATE["command"], **program)
    if before is not None:
        before(world)
    scenes.run_in(world)
    return world, scenes.outcome(world)["receipt"]


class AGateNotSeenEmpty(unittest.TestCase):
    def test_unchanged_it_is_still_a_failed_gate_and_the_run_is_refused(self):
        _, receipt = a_run({"exit_code": 0}, before=unreadable)
        ending = receipts.flat(receipt)["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("could_not_start", "gate_failed", "gates"),
        )

    def test_the_receipt_lists_it(self):
        _, receipt = a_run({"exit_code": 0}, before=unreadable)
        self.assertEqual(receipt["execution"]["anomalies"]["value"], LISTED)

    def test_its_reason_says_it_in_the_one_sentence(self):
        _, receipt = a_run({"exit_code": 0}, before=unreadable)
        text = receipts.flat(receipt)["ending"]["reason_text"]
        self.assertIn("gate 'quota' answered failed", text)
        self.assertIn(boundary.not_seen_empty_line("gate"), text)

    def test_a_gate_whose_start_raised_and_whose_scope_could_not_be_read_is_listed(self):
        def before(world):
            world.will_raise("boundary.show", OSError("no bus"), nth=None)

        _, receipt = a_run(None, before=before)  # the gate's command is not there
        self.assertEqual(receipt["execution"]["anomalies"]["value"], LISTED)

    def test_the_gates_after_it_are_not_asked(self):
        second = {**GATE, "name": "second", "command": "gate2"}
        world, receipt = a_run({"exit_code": 0}, gates_listed=(GATE, second), before=unreadable)
        self.assertEqual(world.counts.get("processes.start"), 1)
        self.assertEqual(receipt["execution"]["anomalies"]["value"], LISTED)

    def test_the_check_form_refuses_it_with_the_sentence(self):
        world = scenes.scene(scenes.document(gates=[GATE]))
        world.program("gate", exit_code=0)
        unreadable(world)
        out = io.StringIO()
        code = check_form.check(
            scenes.DOCUMENT, out, io.StringIO(), world.operations, world.scopes_for
        )
        self.assertEqual(code, 0)
        self.assertIn(boundary.not_seen_empty_line("gate"), out.getvalue())


class AGateSeenEmpty(unittest.TestCase):
    def test_unchanged_a_gate_that_said_yes_is_not_listed(self):
        world, receipt = a_run({"exit_code": 0})
        self.assertEqual(receipt["execution"]["anomalies"]["state"], "none")

    def test_unchanged_a_gate_that_said_no_is_not_listed(self):
        _, receipt = a_run({"exit_code": 1})
        self.assertNotIn("box_not_seen_empty", str(receipt["execution"]["anomalies"]))


class AskingOneGate(unittest.TestCase):
    def ask(self, before):
        world = simulated.SimulatedWorld()
        world.program("gate")
        before(world)
        scopes = scoped_run.Scopes(world.operations, world.means, "g-req", "g-part")
        told = []
        try:
            answer = gates.ask_gate(world.operations, scopes, GATE, {}, 0, lambda: told.append(1))
        except BaseException as error:
            return error, told
        return answer, told

    def test_a_gate_whose_wait_and_stop_both_raised_tells_its_site_and_an_error_goes_on(self):
        for name, make in RAISED.items():
            with self.subTest(name):
                got, told = self.ask(self.both_raise(make))
                # the first error goes on, unless the stop itself raised an interrupt or an exit
                first = KeyboardInterrupt if isinstance(make(), Exception) else type(make())
                self.assertIsInstance(got, first)
                self.assertEqual(told, [1])

    @staticmethod
    def both_raise(make):
        def before(world):
            world.will_raise("processes.wait", KeyboardInterrupt(), nth=1)
            world.will_raise("boundary.stop", make(), nth=1)

        return before

    def test_unchanged_a_gate_whose_wait_raised_and_whose_stop_found_it_empty_tells_nothing(self):
        def before(world):
            world.will_raise("processes.wait", RuntimeError("injected"), nth=1)

        got, told = self.ask(before)
        self.assertIsInstance(got, RuntimeError)
        self.assertEqual(told, [])

    def test_a_gate_whose_scope_was_not_seen_empty_tells_its_site_once(self):
        def before(world):
            world.will_raise("boundary.show", OSError("no bus"), nth=None)

        got, told = self.ask(before)
        self.assertEqual(got, "failed")
        self.assertEqual(told, [1])

    def test_unchanged_a_gate_seen_empty_tells_nothing(self):
        got, told = self.ask(lambda world: None)
        self.assertEqual(got, "yes")
        self.assertEqual(told, [])


if __name__ == "__main__":
    unittest.main()
