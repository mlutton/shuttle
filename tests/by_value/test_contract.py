"""The published contract is what the code says, and what Shuttle writes fits it.

`contract/generate.py` makes the shapes, the exit-code table and the samples from Shuttle's code and
the stand-in's runs; the committed files must equal its output. The samples, and every outcome
record the tests of the receipt and the closing call assemble, must pass the published shapes, and
a document or record that breaks a shape must fail it, so a shape that went slack would be seen.
"""

import copy
import importlib
import json
import os
import sys
import unittest

import jsonschema
from shuttle.core import decisions as core
from shuttle.core import exit_codes, fixed, statement_shape
from shuttle.shell import check_form
from shuttle.world import identity

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONTRACT = os.path.join(ROOT, "contract")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, CONTRACT)
generate = importlib.import_module("generate")
scenes = importlib.import_module("rehearsal.scene")
test_receipt = importlib.import_module("by_value.test_receipt")
test_closing_call = importlib.import_module("by_value.test_closing_call")

REAL_HASH = "0123456789abcdef" * 4


def load(name):
    with open(os.path.join(CONTRACT, name), encoding="utf-8") as f:
        return json.load(f)


def read(name):
    with open(os.path.join(CONTRACT, name), encoding="utf-8") as f:
        return f.read()


def validator(name):
    schema = load(name)
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


def samples(folder):
    names = sorted(os.listdir(os.path.join(CONTRACT, "samples", folder)))
    return {name: load(f"samples/{folder}/{name}") for name in names}


class TheGeneratedFilesAreTheScriptsOutput(unittest.TestCase):
    def test_each_committed_file_equals_what_the_script_makes(self):
        for name, text in generate.files().items():
            with self.subTest(file=name):
                self.assertEqual(read(name), text, "run python3 contract/generate.py")

    def test_no_sample_is_left_that_the_script_does_not_make(self):
        wanted = set(generate.files())
        for folder, _, names in os.walk(os.path.join(CONTRACT, "samples")):
            for name in names:
                path = os.path.relpath(os.path.join(folder, name), CONTRACT)
                with self.subTest(file=path):
                    self.assertIn(path.replace(os.sep, "/"), wanted)

    def test_the_script_gives_the_same_files_twice(self):
        self.assertEqual(generate.files(), generate.files())

    def test_the_check_forms_exit_codes_in_the_table_are_the_ones_its_text_gives(self):
        text = " ".join(check_form.__doc__.split())
        self.assertEqual([c for c, _ in exit_codes.CHECK_TABLE], [0, 1])
        for _, meaning in exit_codes.CHECK_TABLE:
            self.assertIn(meaning, text)
        self.assertEqual(
            load("exit-codes.json")["check_form"],
            [{"code": c, "meaning": m} for c, m in exit_codes.CHECK_TABLE],
        )

    def test_a_record_id_the_real_world_makes_fits_the_headers_pattern(self):
        pattern = load("outcome.schema.json")["properties"]["header"]["properties"]["record_id"]
        for _ in range(20):
            jsonschema.validate(identity.new_id(), pattern)

    def test_the_shapes_name_the_versions_the_code_has(self):
        self.assertEqual(load("request.schema.json")["x-contract-version"], fixed.INPUT_VERSION)
        for name in ("outcome.schema.json", "request-record.schema.json"):
            self.assertEqual(load(name)["x-contract-version"], fixed.RECORD_VERSION)
        self.assertEqual(
            load("exit-codes.json")["codes"],
            [{"code": c, "meaning": m} for c, m in exit_codes.TABLE],
        )
        self.assertEqual(
            load("exit-codes.json")["x-contract-version"], exit_codes.EXIT_CODES_VERSION
        )


class TheSamplesFitTheShapes(unittest.TestCase):
    def test_each_request_sample_passes_the_request_shape(self):
        check = validator("request.schema.json")
        found = samples("requests")
        for name, document in found.items():
            with self.subTest(sample=name):
                check.validate(document)
        self.assertEqual(
            sorted(found),
            [
                "delivered-to-a-branch.json",
                "delivered-to-the-request-id-branch.json",
                "plain.json",
                "statement_in_closing_call.json",
                "statement_in_notice.json",
            ],
        )

    def test_a_request_sample_names_a_destination_and_its_outcome_sample_delivers_there(self):
        document = samples("requests")["delivered-to-a-branch.json"]
        self.assertEqual(document["destination"], {"kind": "branch", "branch": "work"})
        saw = samples("outcomes")["delivered-to-a-branch.json"]["receipt"]["execution"]
        self.assertEqual(saw["delivery_branch"], {"state": "value", "value": "work"})
        self.assertEqual(saw["delivered"], saw["fingerprint_after"])

    def test_each_outcome_sample_passes_the_outcome_shape(self):
        check = validator("outcome.schema.json")
        for name, record in samples("outcomes").items():
            with self.subTest(sample=name):
                check.validate(record)

    def test_each_request_record_sample_passes_its_shape_and_holds_the_request_sample(self):
        check = validator("request-record.schema.json")
        requests = samples("requests")
        for name, record in samples("request-records").items():
            with self.subTest(sample=name):
                check.validate(record)
                self.assertEqual(json.loads(record["input"]), requests[name])

    def test_every_ending_the_code_writes_has_an_outcome_sample_and_a_refusal_is_one(self):
        endings = {r["receipt"]["ending"]["ending"]["value"] for r in samples("outcomes").values()}
        # Nothing writes this ending yet, so there is nothing to sample; the shape lists it.
        self.assertEqual(endings | {"asked_for_a_human"}, set(fixed.ENDINGS))
        self.assertIn("asked_for_a_human", load("outcome.schema.json")["x-reasons-by-ending"])
        refusal = samples("outcomes")["refused-unknown-field.json"]["receipt"]["ending"]
        self.assertEqual(refusal["ending"]["value"], "could_not_start")
        self.assertEqual(refusal["failed_step"]["value"], "input_check")

    def test_each_kind_has_a_request_sample(self):
        kinds = {d["kind"] for d in samples("requests").values()}
        self.assertEqual(kinds, set(load("request.schema.json")["properties"]["kind"]["enum"]))


class TheRecordsTheTestsAssembleFitTheOutcomeShape(unittest.TestCase):
    """Besides the samples: the outcome records built by `test_receipt.py` (a run, a refusal, a
    minimal receipt, a receipt with an anomaly) and by `test_closing_call.py` (a run of three calls
    on the Codex driver's stand-in, with its tokens, session and parts), and a receipt for each
    ending with each reason it may name."""

    check = validator("outcome.schema.json")

    def header(self, receipt):
        return {
            "header": {
                "record_id": "0" * 32,
                "record_type": "outcome",
                "time": "2026-01-01T00:00:00.000+00:00",
                "request_id": "r-1",
                "thread": "t",
                "round": 1,
                "parent_session": "none",
                "asked_by": "none",
                "ticket": "none",
                "kind": "plain",
                "executor_name": "command",
                "record_version": fixed.RECORD_VERSION,
            },
            "receipt": receipt,
        }

    def facts(self, **changes):
        return test_receipt.ran_facts(input_hash=REAL_HASH, **changes)

    def test_the_receipts_test_receipt_builds(self):
        built = {
            "a run": core.build_receipt(test_receipt.ENDED, self.facts()),
            "a refusal": core.build_receipt(
                test_receipt.REFUSED,
                self.facts(launched=False, executor_driver_observations=None, stand_ins={}),
            ),
            "minimal": core.minimal_receipt(test_receipt.ENDED),
            "an anomaly": core.build_receipt(
                test_receipt.ENDED,
                self.facts(
                    stand_ins={
                        **test_receipt.STAND_INS,
                        "anomalies": {
                            "anomalies": [{"kind": "box_not_seen_empty", "call": "instruction"}]
                        },
                    }
                ),
            ),
        }
        for what, receipt in built.items():
            with self.subTest(what):
                self.check.validate(self.header(receipt))

    def decisions(self):
        """Every ending with each reason it may name and each step the code accepts beside both."""
        triples = [
            {"ending": ending, "reason": reason, "failed_step": step}
            for ending, reasons in fixed.REASONS_BY_ENDING.items()
            for reason in reasons or (fixed.NONE,)
            for step in fixed.STEPS_FOR_REASON.get(reason, (fixed.NONE,))
        ]
        return [d for d in triples if not core.check_decision(d)]

    def test_a_receipt_for_each_ending_each_reason_and_each_step_it_may_name(self):
        for decision in self.decisions():
            with self.subTest(**decision):
                receipt = core.build_receipt(decision, self.facts())
                self.check.validate(self.header(receipt))

    def test_the_run_of_three_calls_on_the_codex_drivers_stand_in(self):
        world = test_closing_call.asked_thrice()
        code, _, err = scenes.run_in(world)
        self.assertEqual((code, err), (0, ""))
        record = scenes.outcome(world)
        self.assertEqual(record["receipt"]["execution"]["closing_part"]["value"]["asked"], True)
        self.check.validate(record)


class _EveryRecordItWritesFitsTheOutcomeShape:
    """The tests of the closing call and the setup call, run again with each outcome record they
    write held to the published shape. The records of these classes cover the setup call's own
    keys (`not_asked`, `checks`) and the closing call's, which a record of the default run does not
    carry."""

    check = validator("outcome.schema.json")

    def run_it(self, world):
        made = super().run_it(world)  # type: ignore[misc]
        self.check.validate(scenes.outcome(world))  # type: ignore[attr-defined]
        return made


class WithTheClosingCall(_EveryRecordItWritesFitsTheOutcomeShape, test_closing_call.TheClosingCall):
    pass


class WithTheClosingCallNotMade(
    _EveryRecordItWritesFitsTheOutcomeShape, test_closing_call.WhenTheClosingCallIsNotMade
):
    pass


class WithTheClosingCallGoingWrong(
    _EveryRecordItWritesFitsTheOutcomeShape, test_closing_call.WhenTheClosingCallGoesWrong
):
    pass


class WithTheSetupCallEndingTheRun(
    _EveryRecordItWritesFitsTheOutcomeShape, test_closing_call.WhenTheSetupCallEndsTheRun
):
    pass


class TheShapesRefuseWhatBreaksThem(unittest.TestCase):
    def test_a_request_with_a_field_left_out_a_stray_field_or_a_wrong_kind_is_refused(self):
        check = validator("request.schema.json")
        good = samples("requests")["statement_in_notice.json"]
        broken = [good | {"no_such_field": 1}, good | {"kind": "no_such_kind"}]
        for name in ("place", "instruction", "statement_location", "time_limit_seconds"):
            broken.append({k: v for k, v in good.items() if k != name})
        plain = samples("requests")["plain.json"]
        broken.append(plain | {"statement_location": "/out/s.json"})
        for document in broken:
            with self.subTest(document=sorted(document)):
                self.assertFalse(check.is_valid(document))

    def test_the_request_schema_takes_the_three_destination_forms_and_no_other(self):
        check = validator("request.schema.json")
        plain = samples("requests")["plain.json"]
        for destination in (
            {"kind": "none"},
            {"kind": "repository"},
            {"kind": "branch", "branch": "work"},
        ):
            with self.subTest(destination):
                self.assertTrue(check.is_valid(plain | {"destination": destination}))
        for destination in (
            {"kind": "elsewhere"},
            {"kind": "branch"},
            {"kind": "none", "also": 1},
            {"kind": "repository", "branch": "work"},
            {"branch": "work"},
            "work",
        ):
            with self.subTest(destination):
                self.assertFalse(check.is_valid(plain | {"destination": destination}))
        self.assertTrue(check.is_valid(plain), "a document without a destination is valid")

    def test_the_request_schema_takes_each_shape_the_code_lets_through_and_not_the_shapes_it_names(
        self,
    ):
        shapes = importlib.import_module("by_value.test_statement_shape")
        check = validator("request.schema.json")
        good = samples("requests")["statement_in_notice.json"]
        for label, shape in shapes.ACCEPTED.items():
            with self.subTest(label):
                self.assertTrue(check.is_valid(good | {"statement_shape": shape}))
        # what the schema can say; the rest (names used twice, depth, size) is checked at the run
        for label in (
            "an unknown field kind",
            "a field without a name",
            "a word field with an empty list",
            "a number as a word",
            "a boolean in a description",
            "a member the kind does not take",
            "items with a name",
            "too many words",
            "a name with a space",
        ):
            with self.subTest(label):
                shape, reason = shapes.REJECTED[label]
                self.assertIsNotNone(statement_shape.check(shape))
                self.assertFalse(check.is_valid(good | {"statement_shape": shape}), reason)
        without = {k: v for k, v in good.items() if k != "statement_shape"}
        self.assertFalse(check.is_valid(without))

    def test_an_outcome_with_a_field_left_out_a_stray_field_or_a_wrong_state_is_refused(self):
        check = validator("outcome.schema.json")
        good = samples("outcomes")["plain-ended-by-itself.json"]
        broken = []
        for group, name in (
            ("ending", "ending"),
            ("execution", "host"),
            ("executor", "statement_shape_hash"),
        ):
            left_out = copy.deepcopy(good)
            del left_out["receipt"][group][name]
            broken.append(left_out)
        stray = copy.deepcopy(good)
        stray["receipt"]["execution"]["extra"] = {"state": "none", "value": None}
        broken.append(stray)
        value_with_a_state = copy.deepcopy(good)
        value_with_a_state["receipt"]["execution"]["host"] = {"state": "none", "value": "x"}
        broken.append(value_with_a_state)
        wrong_ending = copy.deepcopy(good)
        wrong_ending["receipt"]["ending"]["ending"] = {"state": "value", "value": "no_such_ending"}
        broken.append(wrong_ending)
        wrong_version = copy.deepcopy(good)
        wrong_version["header"]["record_version"] = fixed.RECORD_VERSION + 1
        broken.append(wrong_version)
        for index, record in enumerate(broken):
            with self.subTest(case=index):
                self.assertFalse(check.is_valid(record))


if __name__ == "__main__":
    unittest.main()
