"""The real-run harness takes a further driver: a document for it, and no login made for one that
has none.

A throwaway driver and its fixture are registered in this process only, so these call the
harness's own methods and start no command: a command the harness starts would not see them.
"""

import importlib
import os
import sys
import types

from shuttle.core.drivers import command, table

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_run = importlib.import_module("rehearsal.real_run")
driver_fixtures = importlib.import_module("rehearsal.driver_fixtures")

NAME = "aaa"
FIXTURE_MODULE = f"{driver_fixtures.__name__}.{NAME}"


class TheHarnessTakesAFurtherDriver(real_run.RealRun):
    def setUp(self):
        super().setUp()
        driver = types.ModuleType(NAME)
        driver.__dict__.update({k: v for k, v in vars(command).items() if not k.startswith("__")})
        driver.__dict__.update(NAME=NAME)
        table.DRIVERS[NAME] = driver
        self.addCleanup(table.DRIVERS.pop, NAME)
        fixture = types.ModuleType(FIXTURE_MODULE)
        fixture.__dict__.update(
            SETTINGS={"command": "tool", "arguments": []},
            DOCUMENT={"memory_limit_bytes": 64 * 1024 * 1024},
        )
        sys.modules[FIXTURE_MODULE] = fixture
        self.addCleanup(sys.modules.pop, FIXTURE_MODULE, None)

    def test_a_document_for_it_carries_its_fixtures_fields(self):
        doc = self.document_for_a_tool(kind="plain", driver=NAME)
        expected = driver_fixtures.fields(NAME)
        self.assertEqual({name: doc.get(name) for name in expected}, expected)

    def test_a_driver_with_no_login_gets_nothing_written(self):
        home = os.path.join(self.root, "home")
        self.assertIsNone(self.make_the_callers_tool_home(NAME, home))
        self.assertFalse(os.path.exists(home))
