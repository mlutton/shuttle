"""The tables of fields in `shuttle.core.fixed` say what the code does.

These tests pin behaviour the code already had: they were written with the tables, to hold the
tables to the checks, not to change a check.

The contract's request and outcome shapes are generated from them, so a table that drifted from the
checks would publish a shape the code does not hold. Each row of the request table is tried against
the real check on the simulated world: a field left out, and a value of the wrong type for it. The
receipt table is held to what the code builds in `test_receipt.py` and, with the published shape, in
`test_contract.py`.
"""

import hashlib
import importlib
import io
import os
import sys
import unittest

from shuttle.core import fixed
from shuttle.core.drivers import table
from shuttle.shell import check_form

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
statements = importlib.import_module("rehearsal.statements")
driver_fixtures = importlib.import_module("rehearsal.driver_fixtures")

INSTRUCTION = "Do the task."
# A value of each type that the check takes.
GOOD = {
    "text": "x",
    "nonblank": "x",
    "id": "good-1",
    "integer": 1,
    "time": 30,
    "memory": 1 << 30,
    "hash": hashlib.sha256(INSTRUCTION.encode()).hexdigest(),
    "texts": [],
    "names": [],
    "references": [],
    "gates": [],
    "reach": {"visible": []},
    "destination": {"kind": "none"},
    "shape": statements.example_shape(),
}
# A value of the wrong type for each type.
BAD = {
    "text": 5,
    "nonblank": "",
    "id": "a.b",
    "ticket": "a b",
    "integer": "1",
    "time": 0,
    "memory": 0,
    "hash": 5,
    "kind": "no_such_kind",
    "texts": [5],
    "names": [5],
    "executor": 5,
    "references": 5,
    "gates": 5,
    "reach": 5,
    "destination": {"kind": "elsewhere"},
    "shape": 5,
}


def document(kind):
    doc = scenes.document(kind="plain")
    doc["kind"] = kind
    for name, (kind_of_value, _) in fixed.REQUEST_FIELDS.items():
        if name in doc:
            continue
        if isinstance(kind_of_value, tuple):
            doc[name] = kind_of_value[0] if name != "network" else "on"
        else:
            doc[name] = GOOD.get(kind_of_value, "x")
    doc["instruction"] = INSTRUCTION
    doc["statement_location"] = "/out/statement.json"
    if kind == "plain":
        del doc["statement_location"], doc["statement_shape"]
    return doc


def verdict(doc):
    world = scenes.scene(doc)
    out, err = io.StringIO(), io.StringIO()
    check_form.check(scenes.DOCUMENT, out, err, world.operations, world.scopes_for)
    lines = [line for line in out.getvalue().splitlines() if line.startswith("check:")]
    # A document too broken to form a header gets no verdict, only a line on standard error.
    return lines[0] if lines else "check: refused (unreadable)"


def wanted(requirement, kind):
    """Whether a document of the kind must carry a field with this requirement."""
    statement = kind != "plain"
    return requirement == "always" or (requirement.endswith("with_statement") and statement)


class TheRequestTable(unittest.TestCase):
    def test_the_documents_the_table_describes_pass_the_check(self):
        for kind in ("plain", "statement_in_notice", "statement_in_closing_call"):
            with self.subTest(kind):
                self.assertEqual(verdict(document(kind)), "check: no refusal found")

    def test_a_field_left_out_is_refused_exactly_when_the_table_says_it_is_needed(self):
        for kind in ("plain", "statement_in_notice"):
            for name, (_, requirement) in fixed.REQUEST_FIELDS.items():
                doc = document(kind)
                doc.pop(name, None)
                if name.startswith("instruction"):  # the instruction and its hash go together
                    doc.pop("instruction_hash" if name == "instruction" else "instruction", None)
                with self.subTest(kind=kind, field=name):
                    refused = verdict(doc).startswith("check: refused")
                    self.assertEqual(refused, wanted(requirement, kind))

    def test_a_field_of_the_wrong_type_is_refused(self):
        for name, (kind_of_value, _) in fixed.REQUEST_FIELDS.items():
            doc = document("statement_in_notice")
            doc[name] = "maybe" if isinstance(kind_of_value, tuple) else BAD[kind_of_value]
            with self.subTest(field=name):
                self.assertTrue(verdict(doc).startswith("check: refused"))

    def test_a_field_the_check_refuses_empty_is_typed_as_one_that_may_not_be_empty(self):
        for name in ("parent_session", "asked_by", "place"):
            doc = document("statement_in_notice")
            doc[name] = ""
            with self.subTest(field=name):
                self.assertTrue(verdict(doc).startswith("check: refused"))
                self.assertEqual(fixed.REQUEST_FIELDS[name][0], "nonblank")

    def test_a_field_only_a_statement_kind_takes_is_refused_in_another(self):
        for name in ("statement_location", "statement_shape"):
            with self.subTest(field=name):
                alone = document("statement_in_notice")
                doc = document("plain")
                doc[name] = alone[name]
                self.assertTrue(verdict(doc).startswith("check: refused"))

    def test_the_table_names_exactly_the_fields_the_check_knows(self):
        self.assertEqual(sorted(document("statement_in_notice")), sorted(fixed.REQUEST_FIELDS))

    def test_each_driver_names_its_settings_and_the_check_refuses_an_unknown_one(self):
        for name, driver in table.DRIVERS.items():
            with self.subTest(driver=name):
                self.assertTrue(driver.SETTINGS)
                refusal = driver.settings_refusal({"no_such_setting": 1})
                self.assertEqual(refusal and refusal[0], "unknown_setting")

    def test_each_driver_setting_it_requires_is_refused_when_left_out(self):
        for name, driver in table.DRIVERS.items():
            with self.subTest(driver=name):
                values = dict(driver_fixtures.of(name).SETTINGS)
                if "endpoint" in driver.SETTINGS:
                    values["endpoint"] = "server.example:8086"
                self.assertEqual(sorted(values), sorted(driver.SETTINGS))
                self.assertIsNone(driver.settings_refusal(values))
                refused = {
                    setting: driver.settings_refusal(
                        {s: v for s, v in values.items() if s != setting}
                    )
                    is not None
                    for setting in driver.SETTINGS
                }
                self.assertEqual(
                    refused,
                    {setting: required for setting, (_, required) in driver.SETTINGS.items()},
                )


class TheReceiptTable(unittest.TestCase):
    def test_the_groups_are_the_table_s_rows_in_order(self):
        self.assertEqual(
            fixed.RECEIPT_GROUPS, {g: tuple(f) for g, f in fixed.RECEIPT_FIELDS.items()}
        )

    def test_each_field_has_a_known_type_and_states_that_include_a_value(self):
        for group, fields in fixed.RECEIPT_FIELDS.items():
            for name, (kind, states) in fields.items():
                with self.subTest(group=group, field=name):
                    self.assertIn(kind, fixed.RECEIPT_VALUE_TYPES)
                    self.assertTrue(set(states) <= set(fixed.STATES))
                    self.assertIn(fixed.VALUE, states)
                    self.assertIn(fixed.NONE, states)


if __name__ == "__main__":
    unittest.main()
