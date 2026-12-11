"""By value: a driver's check is told the request's kind and its memory limit.

A throwaway driver, in the table only while a test runs, refuses on the two: it is the command
driver with a check that first wants the kind `plain` and then a memory cap. It reads the facts
with `.get`, so a fact that was not given is a refusal the test sees, not an error.
"""

import importlib
import io
import json
import os
import sys
import types
import unittest

from shuttle.core.drivers import command, table
from shuttle.shell import check_form

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat

CAP = 64 * 1024 * 1024


def capped_driver(name):
    """The command driver under `name`, refusing any kind but `plain` and then a missing cap."""
    driver = types.ModuleType(name)
    driver.__dict__.update({k: v for k, v in vars(command).items() if not k.startswith("__")})

    def check(settings, facts):
        if facts.get("kind") != "plain":
            return "unknown_setting", "this driver takes the kind plain only"
        if facts.get("memory_limit_bytes") is None:
            return "missing_setting", "memory_limit_bytes is not in the document"
        return command.check(settings, facts)

    driver.__dict__.update(NAME=name, check=check)
    return driver


class TheCheckIsToldTheKindAndTheCap(unittest.TestCase):
    def setUp(self):
        table.DRIVERS["capped"] = capped_driver("capped")
        self.addCleanup(table.DRIVERS.pop, "capped")

    def scene(self, kind="plain", **extra):
        executor = {"name": "capped", "settings": {"command": "tool", "arguments": []}}
        if kind != "plain":
            extra["statement_location"] = "/out/statement.json"
        world = scenes.scene(scenes.document(kind=kind, executor=executor, **extra))
        world.make_folder("/out")
        return world

    def check(self, world):
        out, err = io.StringIO(), io.StringIO()
        check_form.check(scenes.DOCUMENT, out, err, world.operations, world.scopes_for)
        return out.getvalue()

    def refusal(self, text):
        record = next(line for line in text.splitlines() if line.startswith("{"))
        ending = flat(json.loads(record)["receipt"])["ending"]
        return ending["reason"], ending["failed_step"]

    def test_a_plain_request_with_a_cap_is_not_refused(self):
        text = self.check(self.scene(memory_limit_bytes=CAP))
        self.assertNotIn("check: refused", text)
        self.assertIn("check: no refusal found", text)

    def test_a_plain_request_without_a_cap_is_a_missing_setting(self):
        text = self.check(self.scene())
        self.assertIn("missing_setting", text)
        self.assertEqual(self.refusal(text), ("missing_setting", "executor_driver_check"))

    def test_another_kind_with_a_cap_is_an_unknown_setting(self):
        text = self.check(self.scene("statement_in_notice", memory_limit_bytes=CAP))
        self.assertEqual(self.refusal(text), ("unknown_setting", "executor_driver_check"))

    def test_a_run_without_a_cap_cannot_start_and_starts_nothing(self):
        world = self.scene()
        scenes.run_in(world)
        ending = flat(scenes.outcome(world)["receipt"])["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("could_not_start", "missing_setting", "executor_driver_check"),
        )
        self.assertEqual(world.started, [])


if __name__ == "__main__":
    unittest.main()
