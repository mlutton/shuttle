"""The caller mapping gives process tests the same defaults under different launchers."""

import importlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
caller_environment = importlib.import_module("rehearsal.caller_environment").caller_environment

TEST_HOME = "/test/caller-home"
TEST_TEMPORARY = "/test/run-areas"
RUNTIME = {
    "PATH": "/usr/bin:/bin",
    "XDG_RUNTIME_DIR": "/runtime",
    "DBUS_SESSION_BUS_ADDRESS": "unix:path=/runtime/bus",
    "COVERAGE_PROCESS_CONFIG": "/test/coverage.toml",
}


class TheCallerEnvironment(unittest.TestCase):
    def assert_launcher_isolation(self, build_environment):
        clean = build_environment(RUNTIME, TEST_HOME, TEST_TEMPORARY)
        with_launcher_settings = build_environment(
            {
                **RUNTIME,
                "HOME": "/launcher/home",
                "TMPDIR": "/launcher/tmp",
                "CODEX_HOME": "/launcher/codex",
                "PI_CODING_AGENT_DIR": "/launcher/pi",
                "OTHER_LAUNCHER_SETTING": "ignored",
            },
            TEST_HOME,
            TEST_TEMPORARY,
        )
        self.assertEqual(with_launcher_settings, clean)
        self.assertEqual(clean, {**RUNTIME, "HOME": TEST_HOME, "TMPDIR": TEST_TEMPORARY})

    def test_launcher_account_settings_do_not_change_the_caller_environment(self):
        self.assert_launcher_isolation(caller_environment)

    def test_the_stand_in_precedes_the_launcher_path(self):
        prefixed = caller_environment(RUNTIME, TEST_HOME, TEST_TEMPORARY, "/stand-in")
        self.assertEqual(prefixed["PATH"], "/stand-in:/usr/bin:/bin")
        self.assertEqual(
            caller_environment({}, TEST_HOME, TEST_TEMPORARY, "/stand-in"),
            {"PATH": "/stand-in", "HOME": TEST_HOME, "TMPDIR": TEST_TEMPORARY},
        )

    def test_explicit_fixture_settings_take_precedence(self):
        fixture = {
            "HOME": "/test/login-home",
            "TMPDIR": "/test/other-run-areas",
            "CODEX_HOME": "/test/login-home/codex",
            "FIXTURE_SETTING": "value",
        }
        actual = caller_environment(RUNTIME, TEST_HOME, TEST_TEMPORARY, "/stand-in", fixture)
        self.assertEqual(actual, {**RUNTIME, "PATH": "/stand-in:/usr/bin:/bin", **fixture})
