"""Runs the whole suite like `python -m unittest discover -s tests` and records the facts the
per-run report needs, as JSON. checks/stage_tests.py uses the same recorder and writer
for each discovery in the check. The records include test ids, outcomes and times, skip
reasons, fixture outcomes, wall time and the largest resident size reached (from
resource.getrusage, for this process and for the processes it started and waited for).

Usage: timed_tests.py <output.json>   (run from the project's root, by checks/report.py,
under coverage). Unittest's progress and summary go to <output.json>'s "text" field.
Exit codes: 0 the file was written, even if a test failed; 2 misuse. The runner reads
the clock so tests can be timed without reading it themselves.
"""

# These scripts read files and run tools; the ban on that is for the package, not for them.
# ruff: noqa: TID251

import io
import json
import os
import resource
import sys
import time
import unittest
from typing import Any, TextIO

# unittest stands in for a module it could not import, or that skipped itself, with a test
# of its own whose id ends in the module's name.
STAND_INS = ("unittest.loader._FailedTest.", "unittest.loader.ModuleSkipped.")


class RecordingResult(unittest.TextTestResult):
    """Notes how long each test took and how it ended (a failing sub-test fails its test)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.records: list[dict[str, Any]] = []
        self.fixtures: list[dict[str, str]] = []
        self._started: float | None = None
        self._outcome = "passed"
        self._reason = ""

    def startTest(self, test: unittest.TestCase) -> None:
        super().startTest(test)
        self._outcome, self._reason = "passed", ""
        self._started = time.perf_counter()

    def stopTest(self, test: unittest.TestCase) -> None:
        assert self._started is not None
        seconds = time.perf_counter() - self._started
        self._started = None
        super().stopTest(test)
        test_id = test.id()
        module = type(test).__module__
        for stand_in in STAND_INS:
            if test_id.startswith(stand_in):
                module = test_id.removeprefix(stand_in)
        self.records.append(
            {
                "id": test_id,
                "module": module,
                "seconds": seconds,
                "outcome": self._outcome,
                "reason": self._reason,
            }
        )

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:
        super().addSkip(test, reason)
        if self._started is None:
            self.fixtures.append({"id": test.id(), "outcome": "skipped", "reason": str(reason)})
        elif self._outcome == "passed":
            # A skip decorator passes on whatever it was given, which need not be text.
            self._outcome, self._reason = "skipped", str(reason)

    def addFailure(self, test: unittest.TestCase, err: Any) -> None:
        super().addFailure(test, err)
        self._outcome = "failed"

    def addError(self, test: unittest.TestCase, err: Any) -> None:
        super().addError(test, err)
        if self._started is None:
            self.fixtures.append({"id": test.id(), "outcome": "error", "reason": str(err[1])})
        else:
            self._outcome = "error"

    def addSubTest(self, test: unittest.TestCase, subtest: unittest.TestCase, err: Any) -> None:
        super().addSubTest(test, subtest, err)
        if err is not None and self._outcome != "error":
            self._outcome = "failed"

    def addUnexpectedSuccess(self, test: unittest.TestCase) -> None:
        super().addUnexpectedSuccess(test)
        self._outcome = "failed"


def write_records(stream: TextIO, result: RecordingResult, seconds: float, text: str = "") -> None:
    json.dump(
        {
            "tests": result.records,
            "fixtures": result.fixtures,
            "total_seconds": seconds,
            "was_successful": result.wasSuccessful(),
            "text": text,
            "platform": sys.platform,
            "maxrss_self": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "maxrss_children": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
        },
        stream,
    )


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: timed_tests.py <output.json>", file=sys.stderr)
        return 2
    sys.path.insert(0, os.getcwd())  # as `python -m unittest` does, so `shuttle` imports
    suite = unittest.defaultTestLoader.discover("tests")
    stream = io.StringIO()
    runner = unittest.TextTestRunner(stream=stream, resultclass=RecordingResult, verbosity=1)
    started = time.perf_counter()
    result = runner.run(suite)
    total = time.perf_counter() - started
    assert isinstance(result, RecordingResult)
    with open(argv[1], "w", encoding="utf-8") as f:
        write_records(f, result, total, stream.getvalue())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
