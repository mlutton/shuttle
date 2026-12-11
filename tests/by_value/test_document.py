"""By value: validating the input document."""

import copy
import unittest
from unittest import mock

from shuttle.core import decisions as core
from shuttle.core import fixed
from shuttle.core.drivers import command, table

GOOD = {
    "format_version": 3,
    "request_id": "req-1",
    "records_location": "/some/records",
    "thread": "t-1",
    "round": 2,
    "kind": "plain",
    "time_limit_seconds": 30,
    "executor": {
        "name": "command",
        "settings": {"command": "python3", "arguments": ["script.py"]},
    },
}


def with_change(**top):
    doc = copy.deepcopy(GOOD)
    doc.update(top)
    return doc


def without(key):
    doc = copy.deepcopy(GOOD)
    del doc[key]
    return doc


class ValidateDocument(unittest.TestCase):
    def test_a_good_document_has_a_header_source_and_no_refusal(self):
        got = core.validate_document(GOOD)
        self.assertIsNone(got["refusal"])
        self.assertEqual(
            got["header_source"],
            {
                "request_id": "req-1",
                "records_location": "/some/records",
                "executor_name": "command",
                "thread": "t-1",
                "round": 2,
                "kind": "plain",
                "parent_session": "none",
                "asked_by": "none",
                "ticket": "none",
            },
        )

    def test_optional_header_fields_are_carried_when_given(self):
        got = core.validate_document(with_change(parent_session="p-9", asked_by="someone"))
        self.assertIsNone(got["refusal"])
        self.assertEqual(got["header_source"]["parent_session"], "p-9")
        self.assertEqual(got["header_source"]["asked_by"], "someone")

    def test_small_and_large_usable_time_limits_are_accepted(self):
        for limit in (0.001, 1, 30.5, 86400, 10**8):
            with self.subTest(limit):
                self.assertIsNone(
                    core.validate_document(with_change(time_limit_seconds=limit))["refusal"]
                )

    def test_a_good_document_may_give_the_two_standard_settings(self):
        for network, changes in (("on", "allowed"), ("off", "not")):
            doc = with_change(network=network, changes_to_place=changes)
            self.assertIsNone(core.validate_document(doc)["refusal"])

    def test_a_good_document_may_name_environment_variables(self):
        self.assertIsNone(core.validate_document(with_change(environment=["A_B", "C"]))["refusal"])

    def test_refusals_that_still_form_a_header(self):
        bad_settings = copy.deepcopy(GOOD)
        bad_settings["executor"]["settings"]["extra"] = 1
        no_args = copy.deepcopy(GOOD)
        del no_args["executor"]["settings"]["arguments"]
        other_executor = copy.deepcopy(GOOD)
        other_executor["executor"]["name"] = "claude"
        cases = [
            ("unknown field", with_change(surprise=1), "unknown_field"),
            ("other version", with_change(format_version=1), "unknown_format_version"),
            ("no version", without("format_version"), "unknown_format_version"),
            ("no executor", without("executor"), "missing_setting"),
            ("other executor", other_executor, "unknown_executor"),
            ("unknown setting", bad_settings, "unknown_setting"),
            ("missing setting", no_args, "missing_setting"),
            ("network neither on nor off", with_change(network="maybe"), "unknown_setting"),
            ("changes neither allowed nor not", with_change(changes_to_place=1), "unknown_setting"),
            ("version true", with_change(format_version=True), "unknown_format_version"),
            ("version 1.0", with_change(format_version=1.0), "unknown_format_version"),
            ("version text", with_change(format_version="1"), "unknown_format_version"),
            ("no time limit", without("time_limit_seconds"), "no_time_limit"),
            ("zero time limit", with_change(time_limit_seconds=0), "no_time_limit"),
            ("negative time limit", with_change(time_limit_seconds=-5), "no_time_limit"),
            ("time limit true", with_change(time_limit_seconds=True), "no_time_limit"),
            ("time limit text", with_change(time_limit_seconds="30"), "no_time_limit"),
            ("time limit a huge integer", with_change(time_limit_seconds=10**400), "no_time_limit"),
            ("time limit infinity", with_change(time_limit_seconds=float("inf")), "no_time_limit"),
            (
                "time limit not a number",
                with_change(time_limit_seconds=float("nan")),
                "no_time_limit",
            ),
            (
                "time limit the clock cannot use",
                with_change(time_limit_seconds=1e30),
                "no_time_limit",
            ),
            ("environment not a list", with_change(environment="PATH"), "missing_setting"),
            ("environment name not text", with_change(environment=[1]), "missing_setting"),
            (
                "environment name with an equals sign",
                with_change(environment=["A=b"]),
                "missing_setting",
            ),
        ]
        for name, doc, reason in cases:
            with self.subTest(name):
                got = core.validate_document(doc)
                self.assertEqual(got["refusal"], {"reason": reason, "step": "input_check"})
                self.assertEqual(got["header_source"]["request_id"], "req-1")
                self.assertTrue(got["problem"])

    def test_documents_too_broken_to_form_a_header_have_no_header_source(self):
        cases = [
            ("not an object", ["a"]),
            ("no request id", without("request_id")),
            ("request id not text", with_change(request_id=7)),
            ("request id with a slash", with_change(request_id="../x")),
            ("empty request id", with_change(request_id="")),
            ("no records location", without("records_location")),
            ("no thread", without("thread")),
            ("no round", without("round")),
            ("round is a boolean", with_change(round=True)),
            ("round is text", with_change(round="2")),
            ("no kind", without("kind")),
            ("parent session not text", with_change(parent_session=3)),
            ("asked by not text", with_change(asked_by=["x"])),
        ]
        for name, doc in cases:
            with self.subTest(name):
                got = core.validate_document(doc)
                self.assertIsNone(got["header_source"])
                self.assertTrue(got["problem"])

    def test_validation_leaves_the_document_unchanged(self):
        doc = with_change(surprise=1)
        before = copy.deepcopy(doc)
        core.validate_document(doc)
        self.assertEqual(doc, before)


def at_input_check(reason):
    return {"reason": reason, "step": "input_check"}


def naming(name, version=2):
    """A document of `version` whose executor has this name."""
    doc = with_change(format_version=version)
    doc["executor"]["name"] = name
    return doc


class OlderInputVersions(unittest.TestCase):
    def test_a_version_from_the_oldest_to_the_current_one_is_accepted_and_no_other(self):
        for version in (2, fixed.INPUT_VERSION):
            with self.subTest(version):
                got = core.validate_document(with_change(format_version=version))
                self.assertIsNone(got["refusal"], got["problem"])
        for version in (1, fixed.INPUT_VERSION + 1, True, 2.0, "2", None):
            with self.subTest(version):
                got = core.validate_document(with_change(format_version=version))
                self.assertEqual(got["refusal"], at_input_check("unknown_format_version"))
                self.assertIn(f"from 2 to {fixed.INPUT_VERSION}", got["problem"])

    def test_a_field_added_after_the_documents_version_is_unknown_to_it(self):
        got = core.validate_document(with_change(format_version=2, ticket="x"))
        self.assertEqual(got["refusal"], at_input_check("unknown_field"))
        self.assertIn("ticket", got["problem"])
        self.assertIn("3", got["problem"])
        got = core.validate_document(with_change(format_version=3, ticket="x"))
        self.assertIsNone(got["refusal"], got["problem"])

    def test_an_older_document_is_otherwise_judged_by_the_current_checks(self):
        not_an_object = with_change(format_version=2, executor="command")
        no_name = with_change(format_version=2)
        del no_name["executor"]["name"]
        cases = [
            ("unknown field", with_change(format_version=2, surprise=1), "unknown_field"),
            ("no time limit", with_change(format_version=2, time_limit_seconds=0), "no_time_limit"),
            ("executor not an object", not_an_object, "missing_setting"),
            ("executor name missing", no_name, "unknown_executor"),
            ("executor name a list", naming([]), "unknown_executor"),
            ("executor name an object", naming({}), "unknown_executor"),
            ("executor name a number", naming(1), "unknown_executor"),
            ("executor name not known", naming("claude"), "unknown_executor"),
        ]
        for label, doc, reason in cases:
            with self.subTest(label):
                self.assertEqual(core.validate_document(doc)["refusal"], at_input_check(reason))

    def test_a_driver_added_after_the_documents_version_is_unknown_to_it(self):
        """A later version stood in for: one more driver, added in input version 4."""
        with (
            mock.patch.object(fixed, "INPUT_VERSION", 4),
            mock.patch.object(fixed, "EXECUTOR_ADDED_IN", {"throwaway": 4}, create=True),
            mock.patch.dict(table.DRIVERS, {"throwaway": command}),
        ):
            for version in (2, 3):
                with self.subTest(version):
                    got = core.validate_document(naming("command", version))
                    self.assertIsNone(got["refusal"], got["problem"])
                    got = core.validate_document(naming("throwaway", version))
                    self.assertEqual(got["refusal"], at_input_check("unknown_executor"))
                    self.assertIn("throwaway", got["problem"])
                    self.assertIn("4", got["problem"])
            got = core.validate_document(naming("throwaway", 4))
            self.assertIsNone(got["refusal"], got["problem"])


class ParseCommandLine(unittest.TestCase):
    def test_check_with_one_path(self):
        self.assertEqual(
            core.parse_command_line(["check", "doc.json"]),
            {"form": "check", "document_path": "doc.json"},
        )

    def test_run_with_one_path(self):
        self.assertEqual(
            core.parse_command_line(["run", "doc.json"]),
            {"form": "run", "document_path": "doc.json"},
        )

    def test_other_forms_are_refused_in_one_line(self):
        for form in ("stop", "status"):
            with self.subTest(form):
                got = core.parse_command_line([form, "x"])
                self.assertEqual(got["refusal"].count("\n"), 0)
                self.assertIn(form, got["refusal"])

    def test_anything_else_is_refused(self):
        for argv in ([], ["run"], ["run", "a", "b"], ["frob", "x"]):
            with self.subTest(argv):
                self.assertIn("refusal", core.parse_command_line(argv))


class TwoVersionNumbers(unittest.TestCase):
    """The input document and the records carry their own version, each checked on its own."""

    def test_the_two_numbers_are_not_the_same_number(self):
        self.assertNotEqual(fixed.INPUT_VERSION, fixed.RECORD_VERSION)

    def test_a_document_is_checked_against_the_input_version(self):
        self.assertEqual(GOOD["format_version"], fixed.INPUT_VERSION)
        self.assertIsNone(core.validate_document(GOOD)["refusal"])

    def test_a_document_that_names_the_records_version_is_refused(self):
        checked = core.validate_document(with_change(format_version=fixed.RECORD_VERSION))
        self.assertEqual(checked["refusal"]["reason"], "unknown_format_version")

    def test_a_header_carries_the_records_version_and_not_the_inputs(self):
        source = core.validate_document(GOOD)["header_source"]
        header = core.build_header("outcome", source, "rec-1", "2026-01-01T00:00:00Z")
        self.assertEqual(header["record_version"], fixed.RECORD_VERSION)
        self.assertNotIn("format_version", header)
        self.assertNotEqual(header["record_version"], GOOD["format_version"])


if __name__ == "__main__":
    unittest.main()
