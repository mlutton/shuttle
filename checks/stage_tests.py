"""Runs `python -m unittest <arguments>` for a timed stage of ./checks/all.sh and keeps a record of
the test that is running, so a stage that its time budget ends can say which test it was in.

Usage: stage_tests.py <descriptor> unittest <arguments of unittest>   (run from the project's
root, as `python -m unittest` is; all.sh gives each concurrent discovery in the real stage its
own descriptor and marker). Tests start with Python's default SIGINT handler and the system's
default SIGQUIT disposition, including when the shell starts a discovery in the background.

The descriptor is a number: a file that all.sh made, open for reading and writing on that
descriptor. While a test runs the file holds one line, the test's id with its control characters
shown as escapes; before a test starts and after it ends the file is empty. The line is written
and flushed in one step when the test starts and removed when it ends, so a process that is
killed in between holds the whole line of the test it was in or nothing, and all.sh names a
test only from a whole line. The file is emptied when this script starts, so a record left by an
earlier discovery never outlives it. all.sh owns the marker and reads it after the stage.
When SHUTTLE_CHECK_RECORDS is set, a completed discovery also writes its timing and outcomes
to that path. The variable is removed before loading tests. A write failure leaves the
unittest verdict in force.

Exit codes: those of `python -m unittest` (0 every test passed, 1 a test failed or errored,
5 no test ran); 2 the arguments or the descriptor cannot be used (one line on standard error says
which).
"""

# These scripts read files and run tools; the ban on that is for the package, not for them.
# ruff: noqa: TID251

import functools
import os
import signal
import sys
import time
import unittest
from collections.abc import Callable
from typing import Any, TextIO

from names import escape_name
from timed_tests import RecordingResult, write_records

USAGE = "usage: stage_tests.py <descriptor> unittest <arguments of unittest>"


def record_for(test_id: str) -> str:
    return escape_name(test_id) + "\n"


def publish(stream: TextIO, test_id: str) -> None:
    """Flushed before returning, so a kill right after leaves the whole line, never part of it."""
    stream.seek(0)
    stream.truncate()
    stream.write(record_for(test_id))
    stream.flush()


def clear(stream: TextIO) -> None:
    stream.seek(0)
    stream.truncate()
    stream.flush()


class MarkerResult(unittest.TextTestResult):
    def __init__(self, stream: Any, descriptions: bool, verbosity: int, marker: TextIO) -> None:
        super().__init__(stream, descriptions, verbosity)
        self.marker = marker

    def startTest(self, test: unittest.TestCase) -> None:
        super().startTest(test)
        publish(self.marker, test.id())

    def stopTest(self, test: unittest.TestCase) -> None:
        clear(self.marker)
        super().stopTest(test)


class RecordedMarkerResult(MarkerResult, RecordingResult):
    pass


def runner_class(
    marker: TextIO, record: Callable[[RecordingResult], None] | None = None
) -> type[unittest.TextTestRunner]:
    """The runner `python -m unittest` makes, whose result keeps `marker`. It is a class, not an
    instance, because unittest.main gives its warnings, verbosity and other settings only to a
    class it makes the runner from."""

    class MarkerRunner(unittest.TextTestRunner):
        def __init__(self, **settings: Any) -> None:
            result = MarkerResult if record is None else RecordedMarkerResult
            settings["resultclass"] = functools.partial(result, marker=marker)
            super().__init__(**settings)

        def run(self, test: Any) -> unittest.TextTestResult:
            if record is None:
                return super().run(test)
            result = super().run(test)
            assert isinstance(result, RecordingResult)
            record(result)
            return result

    return MarkerRunner


def parse(argv: list[str]) -> tuple[int, list[str]] | None:
    """Descriptors 0 to 2 are the standard streams, which the marker must never be, so they are refused."""
    if len(argv) < 2 or argv[1] != "unittest" or not argv[0].isascii() or not argv[0].isdigit():
        return None
    descriptor = int(argv[0])
    return (descriptor, argv[2:]) if descriptor > 2 else None


def open_marker(descriptor: int) -> TextIO | None:
    """The marker on this descriptor, emptied and kept from every program the tests start, or
    None when the descriptor is not open for reading and writing on a file that can be emptied."""
    try:
        os.set_inheritable(descriptor, False)
        marker = os.fdopen(descriptor, "r+", encoding="utf-8", errors="strict", closefd=False)
        clear(marker)
    except (OSError, ValueError):
        return None
    return marker


def main(argv: list[str]) -> int:
    destination = os.environ.pop("SHUTTLE_CHECK_RECORDS", "")
    parsed = parse(argv)
    if parsed is None:
        print(USAGE, file=sys.stderr)
        return 2
    descriptor, arguments = parsed
    marker = open_marker(descriptor)
    if marker is None:
        print(
            f"stage_tests.py: descriptor {descriptor} is not open on a file that can be emptied; "
            "it is the marker all.sh opens for the stage, so run this script through all.sh",
            file=sys.stderr,
        )
        return 2
    # `python -m unittest` puts the working folder first; a script puts its own folder there.
    sys.path[0] = os.getcwd()
    # Background shell jobs inherit ignored SIGINT and SIGQUIT.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGQUIT, signal.SIG_DFL)

    # A discovery's wall time includes loading its tests.
    started = time.perf_counter() if destination else 0.0

    def record(result: RecordingResult) -> None:
        seconds = time.perf_counter() - started
        try:
            with open(destination, "w", encoding="utf-8") as stream:
                write_records(stream, result, seconds)
        # Anything raised here would end the run and replace the suite's verdict.
        except Exception as error:
            print(
                f"stage_tests.py: could not write test records: {escape_name(str(error))}",
                file=sys.stderr,
            )

    # unittest.main ends the run by exiting, with the code `python -m unittest` ends with.
    try:
        unittest.main(
            module=None,
            argv=["python -m unittest", *arguments],
            testRunner=runner_class(marker, record if destination else None),
        )
    except SystemExit as ended:
        return ended.code if isinstance(ended.code, int) else 1
    return 1  # not tested: unittest.main always exits


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
