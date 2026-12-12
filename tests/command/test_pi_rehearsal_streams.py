"""Compare stdout kept by the rehearsal harness with the saved pi event streams."""

import importlib
import json
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TESTS))
pi_tool = importlib.import_module("rehearsal.pi_tool")
real_run = importlib.import_module("rehearsal.real_run")
the_boundary = importlib.import_module("rehearsal.the_boundary")
shapes = importlib.import_module("by_value.test_pi_stand_in_shapes")
FIXTURES = TESTS / "rehearsal" / "driver_fixtures"


def events(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


class SavedStreams(real_run.RealRun):
    def compare(self, case, program, reasons):
        the_boundary.require_memory_cap(self)
        models = Path(self.root) / "models.json"
        models.write_text("{}")
        doc = self.document_for_a_tool(kind="plain", driver=pi_tool.DRIVER)
        doc["executor"]["settings"]["models_file"] = str(models)
        code, lines, err = self.run_a_stand_in_tool(doc, program)
        self.assertEqual((code, err, lines[-1:]), (0, "", ["ended_by_itself"]))
        emitted = events(Path(self.records) / "r-1.standard-output.kept")
        saved = events(FIXTURES / f"pi-1.8.0-{case}.jsonl")
        errors = shapes.stream_errors(emitted, saved, reasons)
        self.assertEqual(errors, [], f"{case}: {errors}")

    def test_tool_call(self):
        self.compare("tool-call", pi_tool.SETTLED, {"toolUse", "stop"})

    def test_unreachable(self):
        self.compare("unreachable", pi_tool.FAILS_TO_REACH_THE_MODEL, {"error"})
