"""By value: a further driver is taken by the table tests and the test support as they stand.

A throwaway driver that refuses on the kind and the memory limit, with its fixture, is registered
while a test runs. Its name sorts before the others, so anything that picked a driver by order
would pick it. These pin test support, not Shuttle.
"""

import importlib
import os
import sys
import types
import unittest

from shuttle.core.drivers import interface, table

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
driver_fixtures = importlib.import_module("rehearsal.driver_fixtures")
facts_tests = importlib.import_module("by_value.test_driver_facts")

NAME = "aaa"
FIXTURE_MODULE = f"{driver_fixtures.__name__}.{NAME}"
CAP = facts_tests.CAP

TABLE_TESTS = tuple(
    f"by_value.{test}"
    for test in (
        "test_parts.TheDataAndTheDrivers"
        ".test_the_codex_driver_resumes_and_the_command_driver_does_not_unchanged",
        "test_parts.TheDataAndTheDrivers"
        ".test_each_driver_has_a_wording_exactly_when_it_resumes_unchanged",
        "test_parts.TheDataAndTheDrivers"
        ".test_a_driver_that_cannot_resume_has_nothing_to_ask_with_unchanged",
        "test_program_in_the_box.ForEveryDriver"
        ".test_each_driver_refuses_a_program_in_a_hidden_folder_and_accepts_a_shown_one",
        "test_program_in_the_box.ForEveryDriver"
        ".test_a_program_not_found_is_still_not_installed_for_each_driver",
        "test_field_tables.TheRequestTable"
        ".test_each_driver_setting_it_requires_is_refused_when_left_out",
    )
)


def run_by_name(names):
    result = unittest.TestResult()
    unittest.defaultTestLoader.loadTestsFromNames(names).run(result)
    return result


class AFurtherDriver(unittest.TestCase):
    def setUp(self):
        table.DRIVERS[NAME] = facts_tests.capped_driver(NAME)
        self.addCleanup(table.DRIVERS.pop, NAME)

    def give_it_a_fixture(self):
        fixture = types.ModuleType(FIXTURE_MODULE)
        fixture.__dict__.update(
            SETTINGS={"command": "tool", "arguments": []},
            DOCUMENT={"memory_limit_bytes": CAP},
        )
        sys.modules[FIXTURE_MODULE] = fixture
        self.addCleanup(sys.modules.pop, FIXTURE_MODULE, None)

    def test_the_table_tests_pass_with_it_in_the_table(self):
        self.give_it_a_fixture()
        result = run_by_name(TABLE_TESTS)
        self.assertEqual((result.failures, result.errors, result.skipped), ([], [], []))
        self.assertEqual(result.testsRun, len(TABLE_TESTS))

    def test_the_test_support_takes_it_and_keeps_its_tool_driver(self):
        self.give_it_a_fixture()
        self.assertEqual(driver_fixtures.TOOL_DRIVER, "codex")
        self.assertEqual(driver_fixtures.fields(NAME)["memory_limit_bytes"], CAP)
        self.assertEqual(tuple(driver_fixtures.pool_limits(1)["pools"]), interface.POOLS)
        self.assertEqual(
            driver_fixtures.fields("codex"),
            {
                "executor": {"name": "codex", "settings": {"model": "example-model"}},
                "network": "off",
                "changes_to_place": "allowed",
            },
        )

    def test_without_a_fixture_it_fails_by_the_name_of_the_missing_file(self):
        missing = f"tests/rehearsal/driver_fixtures/{NAME}.py"
        with self.assertRaises(AssertionError) as raised:
            driver_fixtures.of(NAME)
        self.assertIn(missing, str(raised.exception))
        # the table tests that need a fixture reach the further driver, and say which file
        failed = run_by_name(TABLE_TESTS).failures
        self.assertEqual(len(failed), 3)
        for _, text in failed:
            self.assertIn(missing, text)


if __name__ == "__main__":
    unittest.main()
