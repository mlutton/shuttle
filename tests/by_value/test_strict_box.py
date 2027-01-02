"""By value: a strict box, from the input document to the receipt.

The real runs are tests/boundary/test_strict_box.py.
"""

import importlib
import io
import json
import os
import sys
import unittest

from shuttle.core import boundary, fixed, refusals
from shuttle.core import decisions as core
from shuttle.core.drivers import table
from shuttle.shell import check_form, launch_executor, the_driver

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat
driver_fixtures = importlib.import_module("rehearsal.driver_fixtures")
box_calls = importlib.import_module("by_value.box_calls")
tcc = importlib.import_module("by_value.test_closing_call")

CNS = "could_not_start"
OPTIONS = ("--unshare-user", "--disable-userns", "--assert-userns-disabled")
GOOD = {
    "format_version": fixed.INPUT_VERSION,
    "request_id": "req-1",
    "records_location": "/some/records",
    "thread": "t-1",
    "round": 2,
    "kind": "plain",
    "time_limit_seconds": 30,
    "executor": {"name": "command", "settings": {"command": "python3", "arguments": []}},
}
STRICT = {**box_calls.REACH, "strict_box": True}


def receipt_of(world):
    return flat(scenes.outcome(world)["receipt"])


def ending_of(world):
    ending = receipt_of(world)["ending"]
    return ending["ending"], ending["reason"], ending["failed_step"]


def line_of(record_text):
    """The reason line of the record the check form printed."""
    return json.loads(record_text)["receipt"]["ending"]["reason_text"]["value"]


def checked(world):
    out, err = io.StringIO(), io.StringIO()
    code = check_form.check(scenes.DOCUMENT, out, err, world.operations, world.scopes_for)
    return code, out.getvalue().splitlines(), err.getvalue()


def launched_argv(world):
    return [argv for argv, _ in world.started if "bwrap" in argv]


class TheDocumentNamesABox(unittest.TestCase):
    def test_both_words_are_accepted(self):
        for box in ("strict", "ordinary"):
            with self.subTest(box):
                self.assertIsNone(core.validate_document({**GOOD, "box": box})["refusal"])

    def test_any_other_value_is_an_unknown_setting(self):
        for value in ("maybe", True, "", ["strict"], None, "Strict"):
            with self.subTest(value=value):
                got = core.validate_document({**GOOD, "box": value})
                self.assertEqual(
                    got["refusal"], {"reason": "unknown_setting", "step": "input_check"}
                )

    def test_an_older_version_that_names_it_is_an_unknown_field(self):
        for version in range(fixed.OLDEST_INPUT_VERSION, 8):
            with self.subTest(version):
                old = {**GOOD, "format_version": version}
                got = core.validate_document({**old, "box": "strict"})
                self.assertEqual(got["refusal"], {"reason": "unknown_field", "step": "input_check"})
                self.assertIsNone(core.validate_document(old)["refusal"])  # unchanged behaviour

    def test_the_request_schema_is_at_version_eight_and_lists_the_words(self):
        path = os.path.join(os.path.dirname(__file__), "..", "..", "contract")
        with open(os.path.join(path, "request.schema.json"), encoding="utf-8") as f:
            schema = json.load(f)
        self.assertEqual(schema["x-contract-version"], 8)
        self.assertEqual(schema["properties"]["box"], {"enum": ["ordinary", "strict"]})


class TheStrictBoxIsTheOrdinaryOnePlusThreeOptions(unittest.TestCase):
    def test_the_box_arguments(self):
        ordinary = boundary.box_arguments(box_calls.REACH)
        self.assertEqual(boundary.box_arguments(STRICT), [*OPTIONS, *ordinary])
        self.assertFalse(set(OPTIONS) & set(ordinary))

    def test_reach_of_keeps_the_choice_when_it_makes_the_place_read_only(self):
        for strict in (True, False):
            with self.subTest(strict=strict):
                state = {"reach": {**box_calls.REACH, "strict_box": strict}}
                reach = launch_executor.reach_of(state, False)
                self.assertEqual((reach["strict_box"], reach["place_writable"]), (strict, False))

    def test_the_instruction_calls_command_carries_the_options_only_for_a_strict_run(self):
        runs = {}
        for name, extra in (
            ("unnamed", {}),
            ("ordinary", {"box": "ordinary"}),
            ("strict", {"box": "strict"}),
        ):
            world = scenes.scene(scenes.document(**extra))
            scenes.run_in(world)
            (argv,) = launched_argv(world)
            runs[name] = argv[argv.index("bwrap") :]
        # each run has its own report descriptor and area, so no two commands are equal in full
        self.assertEqual(len(runs["unnamed"]), len(runs["ordinary"]))
        self.assertFalse(set(OPTIONS) & set(runs["unnamed"]))
        self.assertFalse(set(OPTIONS) & set(runs["ordinary"]))
        self.assertEqual([p for p in runs["strict"] if p in OPTIONS], list(OPTIONS))
        self.assertEqual(len(runs["strict"]), len(runs["unnamed"]) + len(OPTIONS))

    def test_a_gate_and_the_freeze_scope_have_no_box_unchanged(self):
        for argv in (boundary.gate_argv("g", 1, ["x"], 3), boundary.scoped_argv("f", 1, ["x"])):
            self.assertFalse(set(OPTIONS) & set(argv))


class AMachineThatCannotMakeOneIsRefused(unittest.TestCase):
    def test_what_the_trial_must_end_with(self):
        for status, held in ((0, True), (1, False), (127, False), (-9, False), (None, False)):
            with self.subTest(status=status):
                self.assertEqual(boundary.strict_box_held(status), held)

    def test_the_trial_is_the_three_options_the_bind_and_true(self):
        self.assertEqual(boundary.STRICT_BOX_TRIAL[:3], OPTIONS)
        self.assertEqual(
            boundary.STRICT_BOX_TRIAL[3:],
            ("--die-with-parent", "--ro-bind", "/", "/", "--", "true"),
        )

    def test_the_check_by_value(self):
        for asked, can, expected in (
            (False, False, None),
            (False, True, None),
            (True, True, None),
            (True, False, "strict_box_unavailable"),
        ):
            with self.subTest(asked=asked, machine_can_lock=can):
                got = refusals.check_strict_box(asked, can)
                self.assertEqual(got and got["reason"], expected)
                self.assertEqual(got and got["step"], "input_check" if expected else None)
        self.assertIn("strict_box_unavailable", fixed.REASONS_BY_ENDING[CNS])

    def test_the_run_and_the_check_refuse_before_anything_is_launched(self):
        for how in ("refused", "silent"):  # a status that is not 0, and no answer
            with self.subTest(how):
                world = scenes.scene(scenes.document(box="strict"))
                world.strict_box = how
                code, lines, err = scenes.run_in(world)
                self.assertEqual((code, err, lines[-1]), (2, "", CNS))
                self.assertEqual(ending_of(world), (CNS, "strict_box_unavailable", "input_check"))
                self.assertEqual(world.started, [])
                line = receipt_of(world)["ending"]["reason_text"]
                other = scenes.scene(scenes.document(box="strict", request_id="c-1"))
                other.strict_box = how
                code, shown, err = checked(other)
                self.assertEqual((code, err), (0, ""))
                self.assertIn("check: refused: strict_box_unavailable", shown)
                self.assertEqual(line_of(shown[1]), line)
                self.assertEqual(other.started, [])

    def test_a_document_that_asks_for_no_strict_box_starts_no_trial(self):
        for extra in ({}, {"box": "ordinary"}):
            with self.subTest(extra=extra):
                world = scenes.scene(scenes.document(**extra))
                world.strict_box = "refused"
                scenes.run_in(world)
                self.assertEqual(ending_of(world), ("ended_by_itself", "none", "none"))
                self.assertEqual(world.calls("boundary.try_strict_box"), [])

    def test_a_machine_that_can_is_asked_once_with_the_trial_arguments(self):
        world = scenes.scene(scenes.document(box="strict"))
        scenes.run_in(world)
        self.assertEqual(
            [arguments for arguments, _ in world.calls("boundary.try_strict_box")],
            [(boundary.STRICT_BOX_TRIAL,)],
        )


class TheDriversThatTakeOne(unittest.TestCase):
    def test_which_drivers_take_a_strict_box(self):
        self.assertEqual(
            {name: driver.TAKES_STRICT_BOX for name, driver in table.DRIVERS.items()},
            {"command": True, "codex": True, "pi": False, "claude": False},
        )

    def refusal_from(self, name, box, form):
        extra = {} if box is None else {"box": box}
        world = scenes.scene(scenes.document(**driver_fixtures.fields(name), **extra))
        if form == "run":
            scenes.run_in(world)
            return ending_of(world), receipt_of(world)["ending"]["reason_text"]
        _, shown, _ = checked(world)
        return shown[-2], shown

    def test_the_others_refuse_a_strict_box_from_the_run_and_the_check(self):
        for name in ("pi", "claude"):
            with self.subTest(name):
                ending, line = self.refusal_from(name, "strict", "run")
                self.assertEqual(ending, (CNS, "unknown_setting", "executor_driver_check"))
                self.assertIn(f"not supported by the {name} executor driver", line)
                verdict, shown = self.refusal_from(name, "strict", "check")
                self.assertEqual(verdict, "check: refused: unknown_setting")
                self.assertEqual(line_of(shown[1]), line)

    def test_ordinary_is_taken_as_no_box_is(self):
        for name in table.DRIVERS:
            with self.subTest(name):
                self.assertEqual(
                    self.refusal_from(name, "ordinary", "run")[0],
                    self.refusal_from(name, None, "run")[0],
                )

    def test_the_command_driver_accepts_both(self):
        for box in ("strict", "ordinary"):
            with self.subTest(box):
                ending, _ = self.refusal_from("command", box, "run")
                self.assertEqual(ending[1:], ("none", "none"))

    def test_the_lines_of_the_new_refusals_never_advise_another_box(self):
        lines = [refusals.check_strict_box(True, False)["problem"]]
        lines += [
            self.refusal_from(name, "strict", "run")[1] for name in ("codex", "pi", "claude")
        ]  # codex: network off
        for line in lines:
            with self.subTest(line=line):
                for advice in ("ordinary", "leave", "out of the document", "without"):
                    self.assertNotIn(advice, line)


class TheReceiptSaysWhichBoxRan(unittest.TestCase):
    def test_one_case_for_each_row_of_the_table(self):
        none, unknown = ("none", None), ("cannot tell", None)
        for row, (launch, started, child, strict), expected in (
            ("no instruction call was made", (None, False, None, True), none),
            ("its start raised", ("ok", False, None, True), none),
            ("stopped before the launch", ("stopped_before", False, None, True), none),
            ("launch failed", ("failed", True, True, True), none),
            ("program not started", ("program_not_started", True, True, True), none),
            ("program not confirmed", ("program_not_confirmed", True, True, True), none),
            ("report not read", ("ok", True, None, True), unknown),
            ("no child reported", ("ok", True, False, True), unknown),
            ("child reported, strict", ("ok", True, True, True), ("value", "strict")),
            ("child reported, ordinary", ("ok", True, True, False), ("value", "ordinary")),
        ):
            with self.subTest(row):
                got = core.box_that_ran(launch, started, child, strict)
                self.assertEqual((got["state"], got["value"]), expected)

    def test_a_run_closed_later_as_lost_and_a_minimal_receipt_cannot_tell(self):
        header = {"record_id": "r", "request_id": "req-1"}
        late = core.late_outcome_record(header, "id", "2026-01-01T00:00:00.000+00:00")
        minimal = core.minimal_receipt(
            {"ending": "ended_by_itself", "reason": "none", "failed_step": "none"}
        )
        for receipt in (late["receipt"], minimal):
            self.assertEqual(receipt["execution"]["box"]["state"], "cannot tell")

    def test_a_run_says_the_box_it_asked_for(self):
        for extra, box in (
            ({}, "ordinary"),
            ({"box": "ordinary"}, "ordinary"),
            ({"box": "strict"}, "strict"),
        ):
            with self.subTest(extra=extra):
                world = scenes.scene(scenes.document(**extra))
                scenes.run_in(world)
                self.assertEqual(receipt_of(world)["execution"]["box"], box)

    def test_a_run_whose_program_was_never_reported_running_says_none_and_names_the_lock(self):
        world = scenes.scene(scenes.document(box="strict"), cannot_exec=True)
        scenes.run_in(world)
        self.assertEqual(ending_of(world), (CNS, "program_not_started", "launch"))
        saw = receipt_of(world)
        self.assertEqual(saw["execution"]["box"], "none")
        self.assertEqual(
            saw["ending"]["reason_text"], boundary.program_not_started_line("/usr/bin/tool", True)
        )


def run_of_three_calls(box, setup=None, **extra):
    """A run on the tool driver with a setup, an instruction and a closing call, in the simulated
    world, asking for `box` (None: the document names none)."""
    named = {} if box is None else {"box": box}
    doc = tcc.document(network="on", **named, **extra)
    world = tcc.asked_thrice(setup=setup, doc=doc)
    scenes.run_in(world)
    return world


class TheToolDriverInAStrictBox(unittest.TestCase):
    def test_the_launch_context_says_what_the_box_is_built_from(self):
        for strict in (True, False):
            with self.subTest(strict=strict):
                state = {
                    "raw": {"network": "on", "changes_to_place": "allowed"},
                    "program_look": {"found_at": "/usr/bin/tool"},
                    "reach": {"place": "/place", "strict_box": strict},
                    "run_area": "/area",
                }
                self.assertIs(the_driver.launch_context(state)["strict_box"], strict)

    def test_each_of_the_three_calls_of_a_strict_run_is_boxed_strict_with_the_sandbox_off(self):
        for box, strict in (("strict", True), ("ordinary", False), (None, False)):
            with self.subTest(box=box):
                calls = launched_argv(run_of_three_calls(box))
                self.assertEqual(len(calls), 3)
                for argv in calls:
                    wanted = list(OPTIONS) if strict else []
                    self.assertEqual([p for p in argv if p in OPTIONS], wanted)
                    self.assertEqual("danger-full-access" in argv, strict)

    def test_a_setup_command_that_did_not_run_ends_a_strict_run_before_the_instruction(self):
        world = run_of_three_calls("strict", setup={"skip_command": True})
        self.assertEqual(ending_of(world), (CNS, "readiness_run_command_failed", "setup_call"))
        self.assertEqual(receipt_of(world)["execution"]["box"], "none")

    def test_network_off_in_a_strict_box_is_refused_by_the_run_and_the_check(self):
        name = driver_fixtures.TOOL_DRIVER
        case = TheDriversThatTakeOne()
        ending, line = case.refusal_from(name, "strict", "run")
        self.assertEqual(ending, (CNS, "unknown_setting", "executor_driver_check"))
        verdict, shown = case.refusal_from(name, "strict", "check")
        self.assertEqual(verdict, "check: refused: unknown_setting")
        self.assertEqual(line_of(shown[1]), line)


class TheLaunchLinesNameTheLockForAStrictRun(unittest.TestCase):
    def test_the_lines(self):
        self.assertIn("the box could not be locked", boundary.program_not_started_line("t", True))
        self.assertNotIn("locked", boundary.program_not_started_line("t"))
        self.assertIn("the box could not be locked", boundary.relay_launch_failed_line(True))
        self.assertEqual(boundary.relay_launch_failed_line(False), boundary.RELAY_LAUNCH_FAILED)


if __name__ == "__main__":
    unittest.main()
