"""Child processes: the real set."""

import contextlib
import os
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from typing import BinaryIO

from shuttle.core.shapes import ProcessOperations

# The most of a report that is read: a child that fills it is not given more room.
_REPORT_LIMIT = 1 << 20

# The longest command line named in a record: the rest is cut.
_COMMAND_LIMIT = 200

# The children `start` made that may still be running, by process number and the time the kernel
# says that process began, so a number used again for another process is not taken for one.
_started: set[tuple[int, str]] = set()

# The read ends of the reports opened and not yet started with, by the number the child sees.
_opened: dict[int, tuple[int, int]] = {}
_relay_reports: dict[int, tuple[int, int]] = {}


class _Child(subprocess.Popen[bytes]):
    """A started child, with the read end of its report if it was given one."""

    report_from: int | None = None
    report_text: str | None = None
    relay_mark_from: int | None = None


def find_program(command: str, path: str | None = None) -> str | None:
    found = shutil.which(command, path=path)
    return None if found is None else os.path.abspath(found)


def open_report() -> int:
    read, write = os.pipe()
    _opened[write] = (read, write)
    return write


def open_relay_report() -> tuple[int, int, int]:
    mark = os.pipe()
    try:
        report = open_report()
    except BaseException:
        os.close(mark[0])
        os.close(mark[1])
        raise
    _relay_reports[report] = mark
    return report, mark[1], os.getpid()


def _make_new(name: str | None, made: list[str], opened: contextlib.ExitStack) -> BinaryIO | int:
    """A file made new for a child's output, closed with `opened`; the null device for no name.
    A name it made is put in `made`, so a start that fails can take it away again."""
    if name is None:
        return subprocess.DEVNULL
    stream = opened.enter_context(open(name, "xb"))  # noqa: SIM115
    made.append(name)
    return stream


def start(
    argv: Sequence[str],
    environment: Mapping[str, str],
    report: int | None = None,
    input_from: str | None = None,
    output_to: str | None = None,
    error_to: str | None = None,
) -> subprocess.Popen[bytes]:
    held = _opened.pop(report) if report is not None else None
    mark = _relay_reports.pop(report, None) if report is not None else None
    descriptors = tuple(pair[1] for pair in (held, mark) if pair is not None)
    made: list[str] = []
    try:
        with contextlib.ExitStack() as opened:
            given = opened.enter_context(open(input_from, "rb")) if input_from else None
            child = _Child(
                list(argv),
                env=dict(environment),
                stdin=given if given is not None else subprocess.DEVNULL,
                stdout=_make_new(output_to, made, opened),
                stderr=_make_new(error_to, made, opened),
                pass_fds=descriptors,
            )
    except BaseException:
        for pair in (held, mark):
            if pair is not None:
                os.close(pair[0])
        # Nothing started, so a file this call made is not left behind (one it did not make,
        # because the name was taken, was never opened here).
        for name in made:
            with contextlib.suppress(OSError):
                os.unlink(name)
        raise
    finally:
        for descriptor in descriptors:
            os.close(descriptor)  # only the child holds the write ends now
    if held:
        child.report_from = held[0]
    if mark:
        child.relay_mark_from = mark[0]
    with contextlib.suppress(OSError, ValueError, IndexError):
        # a child whose start time cannot be read is not noted, and would be listed if it still
        # ran at the end: the check errs towards saying more
        _started.add((child.pid, fields_of_stat(_read(child.pid, "stat").decode())[19]))
    return child


def fields_of_stat(text: str) -> list[str]:
    """The fields of the text of /proc/<number>/stat after the command name, the state first, the
    parent's number second, the start time (in clock ticks since boot) twentieth. The name sits in
    parentheses and may hold anything, so the last ")" ends it."""
    return text[text.rindex(")") + 2 :].split()


def is_unscoped_child(
    number: int, fields: Sequence[str], me: int, started: set[tuple[int, str]]
) -> bool:
    """Whether the process is a running child of process `me` that `start` did not make: its
    parent is `me`, it is not ended (a zombie, or one being removed, is not), and its number and
    start time are not among the ones `start` noted (the start time is what keeps a number used
    again for another process from being taken for the first)."""
    return (
        fields[1] == str(me) and fields[0] not in ("Z", "X") and (number, fields[19]) not in started
    )


def shown_command(raw: bytes) -> str:
    """A command line as one text: the arguments joined by a space, anything not printable shown
    as a space, cut at the limit."""
    text = raw.decode("utf-8", errors="replace").replace("\0", " ").strip()
    return "".join(c if c.isprintable() else " " for c in text)[:_COMMAND_LIMIT]


def _read(number: int, name: str, limit: int = -1) -> bytes:
    with open(f"/proc/{number}/{name}", "rb") as f:
        return f.read(limit)


def unscoped_children() -> list[str]:
    """The command line of each child of this process that `start` did not start and that has not
    ended (one that has ended but is not yet waited for is not listed). Only a look at the
    process table: it starts and stops nothing. OSError when the table cannot be read."""
    me = os.getpid()
    found: list[str] = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            fields = fields_of_stat(_read(int(name), "stat").decode("utf-8", errors="replace"))
            if is_unscoped_child(int(name), fields, me, _started):
                found.append(shown_command(_read(int(name), "cmdline", 4 * _COMMAND_LIMIT)))
        except (OSError, ValueError, IndexError):
            continue  # it ended while it was looked at, or is not ours to look at
    return found


def _drain(descriptor: int) -> bytes:
    """All that is in the pipe now, up to the limit; it never waits."""
    taken = bytearray()
    os.set_blocking(descriptor, False)
    while len(taken) < _REPORT_LIMIT:
        try:
            chunk = os.read(descriptor, 65536)
        except BlockingIOError:
            break  # nothing more is written yet
        if not chunk:
            break
        taken += chunk
    return bytes(taken)


def read_report(process: subprocess.Popen[bytes]) -> str:
    """What the child wrote to its report: all of it that is there, read once and kept."""
    if not isinstance(process, _Child) or process.report_from is None:
        return ""
    if process.report_text is None:
        taken = _drain(process.report_from)
        os.close(process.report_from)
        process.report_text = taken.decode("utf-8", errors="replace")
    return process.report_text


def read_relay_mark(process: subprocess.Popen[bytes]) -> str:
    if not isinstance(process, _Child) or process.relay_mark_from is None:
        return ""
    descriptor, process.relay_mark_from = process.relay_mark_from, None
    try:
        return _drain(descriptor).decode("utf-8", errors="replace")
    finally:
        os.close(descriptor)


def poll(process: subprocess.Popen[bytes]) -> int | None:
    return process.poll()


def wait(process: subprocess.Popen[bytes], seconds: float) -> int | None:
    try:
        return process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        return None


PROCESSES = ProcessOperations(
    find_program=find_program,
    poll=poll,
    wait=wait,
    open_report=open_report,
    open_relay_report=open_relay_report,
    read_relay_mark=read_relay_mark,
    read_report=read_report,
    unscoped_children=unscoped_children,
)
