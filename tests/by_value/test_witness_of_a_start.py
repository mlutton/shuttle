"""By value, on the simulated world: a scope nothing showed to start reads as never started, where a
scope that was shown to start and then vanished reads as ended. It crosses the module (`Scopes`)
and the real steps with a scope that was never made, and with a scope seen to start in each way
the module knows (a start report, a read that found the unit active or loaded) and with a command run to its
end that returned, which shows nothing. A test whose name starts with `unchanged` pins what the sites did before.
"""

import dataclasses
import importlib
import os
import sys
import unittest

from shuttle.core import boundary, parts, place, scope_names
from shuttle.core.scope_runs import FreezeRun, GateRun
from shuttle.core.shapes import FreezeAnswer
from shuttle.shell import gates, run, scoped_run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
simulated = importlib.import_module("rehearsal.simulated_world")
scenes = importlib.import_module("rehearsal.scene")
tcc = importlib.import_module("by_value.test_closing_call")

REQUEST = "sw"
PART = "0123456789abcdef0123456789abcdef"


def a_freeze(**changes):
    return dataclasses.replace(FreezeRun(30, "/place", "a" * 40, "req-1", {}), **changes)


class AScope(unittest.TestCase):
    def setUp(self):
        self.world = simulated.SimulatedWorld()
        self.ops = self.world.operations
        self.scopes = scoped_run.Scopes(self.ops, REQUEST, PART)

    def launch(self, command="tool"):
        def launch(name):
            report = self.ops.processes.open_report()
            return self.ops.processes.start(boundary.scoped_argv(name, 5, [command]), {}, report)

        return launch

    def begun(self, kind="executor", position=None, program=None, **options):
        self.world.program("tool", **(program or {}))
        scope = self.scopes.begin(kind, position=position, **options)
        run = GateRun(5, ("tool",), {}) if kind == "gate" else self.launch()
        process = self.scopes.start(scope, run)
        return scope, process


class AScopeNothingShowedToStartReadsAsNeverStarted(AScope):
    def test_a_gate_whose_scope_was_never_made(self):
        scope, process = self.begun(
            "gate",
            0,
            program={"scope_never_made": True, "exit_code": 1},
            start_reported=boundary.gate_started,
        )
        self.ops.processes.wait(process, 0)
        ended = self.scopes.finish(scope)
        self.assertEqual(
            (ended.seen_to_start, ended.why, ended.empty, ended.start_reported),
            (False, boundary.NEVER_STARTED, True, False),
        )

    def test_an_instruction_scope_that_was_never_made(self):
        scope, process = self.begun(
            program={"scope_never_made": True, "exit_code": 1},
            start_reported=boundary.executor_started,
        )
        self.ops.processes.wait(process, 0)
        ended = self.scopes.finish(scope)
        self.assertEqual(
            (ended.seen_to_start, ended.why, ended.empty), (False, boundary.NEVER_STARTED, True)
        )

    def test_a_capped_scope_that_was_never_made_is_read_to_its_bound_and_then_never_started(self):
        scope, process = self.begun(
            capped=True,
            program={"scope_never_made": True, "exit_code": 1},
            start_reported=boundary.executor_started,
        )
        self.ops.processes.wait(process, 0)
        ended = self.scopes.finish(scope)
        self.assertEqual((ended.seen_to_start, ended.why), (False, boundary.NEVER_STARTED))

    def test_a_scope_that_started_and_then_vanished_reads_as_ended(self):
        scope, process = self.begun(
            program={"exit_code": 0}, start_reported=boundary.executor_started
        )
        self.ops.processes.wait(process, 0)
        ended = self.scopes.finish(scope)
        self.assertEqual(
            (ended.seen_to_start, ended.why, ended.empty), (True, boundary.ENDED, True)
        )

    def test_a_unit_seen_active_at_a_read_is_a_witness_though_the_report_says_nothing(self):
        scope, process = self.begun(
            capped=True,
            program={"fails_to_start": True, "exit_code": 1},
            start_reported=boundary.executor_started,
        )
        self.ops.processes.wait(process, 0)
        ended = self.scopes.finish(scope)
        self.assertEqual(
            (ended.start_reported, ended.seen_to_start, ended.why), (False, True, boundary.ENDED)
        )

    def test_a_scope_ended_by_its_limit_is_never_read_as_never_started(self):
        scope, process = self.begun(
            program={"times_out": True}, start_reported=boundary.executor_started
        )
        self.ops.processes.wait(process, 0)
        ended = self.scopes.finish(scope)
        self.assertEqual((ended.seen_to_start, ended.why), (True, boundary.TIMED_OUT))

    def test_a_start_that_raised_leaves_a_scope_nothing_showed(self):
        scope = self.scopes.begin("executor", start_reported=boundary.executor_started)
        with self.assertRaises(FileNotFoundError):
            self.scopes.start(scope, self.launch("no-such-tool"))
        ended = self.scopes.finish(scope)
        self.assertEqual((ended.seen_to_start, ended.why), (False, boundary.NEVER_STARTED))

    def test_a_scope_with_no_way_to_tell_is_not_told_it_never_started(self):
        scope, process = self.begun(program={"scope_never_made": True, "exit_code": 1})
        self.ops.processes.wait(process, 0)
        ended = self.scopes.finish(scope)
        self.assertEqual((ended.seen_to_start, ended.why), (None, boundary.ENDED))

    def test_a_report_that_could_not_be_read_is_not_an_absence(self):
        scope, process = self.begun(
            program={"scope_never_made": True, "exit_code": 1},
            start_reported=boundary.executor_started,
        )
        self.ops.processes.wait(process, 0)
        self.world.will_raise("processes.read_report", OSError("injected"), nth=None)
        ended = self.scopes.finish(scope)
        self.assertEqual((ended.seen_to_start, ended.why), (None, boundary.ENDED))
        self.assertIsInstance(ended.report_error, OSError)

    def test_a_command_run_to_its_end_that_returned_cannot_tell_and_one_that_raised_never_started(
        self,
    ):
        scope = self.scopes.begin("freeze")
        self.scopes.start(scope, a_freeze())
        ended = self.scopes.finish(scope)
        self.assertEqual((ended.seen_to_start, ended.why), (None, boundary.ENDED))
        self.setUp()
        scope = self.scopes.begin("freeze")
        with self.assertRaises(ValueError):  # the command could not be built: nothing was started
            self.scopes.start(scope, a_freeze(opening="not a commit"))
        ended = self.scopes.finish(scope)
        self.assertEqual((ended.seen_to_start, ended.why), (False, boundary.NEVER_STARTED))

    def test_the_read_after_the_stop_that_found_the_unit_loaded_is_a_witness(self):
        # the report says nothing and nothing was read before the stop; the unit the stop left
        # failed is loaded, which shows it existed (a scope that ended and was collected would not)
        scope, process = self.begun(
            program={"fails_to_start": True, "exit_code": 1},
            start_reported=boundary.executor_started,
        )
        unit = boundary.unit_of(scope_names.scope_name("executor", REQUEST, PART))
        failed = {"LoadState": "loaded", "ActiveState": "failed", "Result": "exit-code"}
        self.world.on_call("boundary.stop", lambda: self.world.units.update({unit: failed}), nth=1)
        self.ops.processes.wait(process, 0)
        ended = self.scopes.finish(scope)
        self.assertEqual(
            (ended.start_reported, ended.seen_to_start, ended.why), (False, True, boundary.ENDED)
        )

    def test_an_oserror_in_a_settle_read_ends_the_reads_quietly_and_the_stop_goes_on(self):
        scope, process = self.begun(capped=True, program={"exit_code": 0})
        self.ops.processes.wait(process, 0)
        self.world.will_raise("boundary.show", OSError("no bus"), nth=2)
        ended = self.scopes.finish(scope)  # raises nothing
        self.assertEqual(len(self.world.calls("boundary.stop")), 1)
        self.assertEqual(
            len(self.world.calls("boundary.show")), 3
        )  # read, failed read, after the stop
        self.assertEqual((ended.empty, ended.why), (True, boundary.ENDED))

    def test_a_scope_finished_with_nothing_started_has_nothing_showing_a_start(self):
        scope = self.scopes.begin("executor", start_reported=boundary.executor_started)
        self.assertEqual(self.scopes.finish(scope).why, boundary.NEVER_STARTED)


class WhatTheSitesRecordForAScopeThatWasNeverMade(unittest.TestCase):
    def test_unchanged_a_gate_that_was_never_made_is_failed(self):
        world = simulated.SimulatedWorld()
        world.program("gate", scope_never_made=True, exit_code=0)
        ops = world.operations
        scopes = scoped_run.Scopes(ops, REQUEST, PART)
        gate = {"name": "g", "command": "gate", "arguments": [], "limit_seconds": 5}
        self.assertEqual(gates.ask_gate(ops, scopes, gate, {}, 0, lambda: None), "failed")

    def test_unchanged_an_instruction_whose_scope_was_never_made_is_a_failed_launch(self):
        records = []
        for program in ({"fails_to_start": True}, {"scope_never_made": True}):
            world = scenes.scene(**program, exit_code=1)
            scenes.run_in(world)
            records.append(scenes.outcome(world)["receipt"])
        for receipt in records:
            self.assertEqual(receipt["ending"]["reason"]["value"], "launch_failed")
        self.assertEqual(records[0]["execution"], records[1]["execution"])

    def test_a_setup_call_whose_scope_was_never_made_did_not_end_by_itself(self):
        world = tcc.asked_thrice(setup={"scope_never_made": True})
        scenes.run_in(world)
        part = scenes.outcome(world)["receipt"]["execution"]["setup_part"]["value"]
        self.assertEqual(part["ended"], "failed")

    def test_a_closing_call_whose_scope_was_never_made_did_not_end_by_itself(self):
        world = tcc.asked_thrice(closing={"scope_never_made": True})
        scenes.run_in(world)
        part = scenes.outcome(world)["receipt"]["execution"]["closing_part"]["value"]
        self.assertEqual(part["ended"], "failed")

    def test_unchanged_a_setup_call_that_started_and_ended_by_itself_is_by_itself(self):
        world = tcc.asked_thrice()
        scenes.run_in(world)
        part = scenes.outcome(world)["receipt"]["execution"]["setup_part"]["value"]
        self.assertEqual(part["ended"], "by_itself")

    def test_a_call_that_hit_its_limit_or_a_signal_still_reads_so_never_started_or_not(self):
        for cause, expected in (
            ("time_limit", "limit_passed"),
            ("memory_limit", "limit_passed"),
            ("signal", "stopped"),
            ("stop_record", "stopped"),
            ("error", "failed"),
        ):
            for started in (True, False):
                with self.subTest(cause=cause, started=started):
                    self.assertEqual(parts.how_a_call_ended(cause, 0, started), expected)
        self.assertEqual(parts.how_a_call_ended("exited", 0, True), "by_itself")
        self.assertEqual(parts.how_a_call_ended("exited", 0, False), "failed")
        self.assertEqual(parts.how_a_call_ended("exited", 0), "by_itself")

    def test_unchanged_a_freeze_whose_command_could_not_be_started_is_said_to_be_that(self):
        world = scenes.scene()
        world.will_raise("git.freeze", FileNotFoundError("systemd-run"), nth=None)
        state = {}
        scenes.run_in(world, steps=self.watching(state))
        self.assertIn("its command could not be started", state["problems"]["closing_freeze"])

    def watching(self, state):
        def keep(real):
            def step(held):
                state.update(held)
                real(held)
                state["problems"] = held["problems"]

            return step

        return [(n, keep(f) if n == "take_closing_freeze" else f) for n, f in run.STEPS]

    def test_a_freeze_result_for_a_scope_never_started_says_that(self):
        answer = place.closing_result(FreezeAnswer(1, b""), boundary.NEVER_STARTED, 0.0)
        self.assertFalse(answer["ok"])
        self.assertIn("its scope was never started", answer["problem"])
        for why in (boundary.ENDED, boundary.CANNOT_TELL):
            self.assertNotIn(
                "never started", place.closing_result(FreezeAnswer(1, b""), why, 0.0)["problem"]
            )


if __name__ == "__main__":
    unittest.main()
