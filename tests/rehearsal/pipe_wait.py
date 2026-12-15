"""A test's wait on a named pipe, with one budget for the whole wait.

A script a test starts says it is up by writing to a pipe, and the test blocks until it has:
`open` blocks until a writer opens the pipe, and `read` until every writer has closed it. With
no writer a test would block for ever, so the blocking is done by a reader process this file
starts, and the test's own process enforces one budget across every open and read of that
reader, ends it and collects it when the budget is spent, and fails with the pipe's name and the
budget (`PipeStalled`). Budgets are seconds, passed in as values; `WAIT_SECONDS` is the default.

`decide` is the pure decision of a reader's loop: what a finished read, or an expired wait, means
for the byte count the caller asked for. The reader process, the pidfd and the select are the
shell around it. The bytes a pipe carries are data: nothing here parses, runs or passes them on as
a command or a file name.

Run as a script (`pipe_wait.py <path of the pipe> <bytes wanted>`), this file is that reader: it
reads the pipe as `read_loop` says, and writes what it read to standard output. Exit codes: 0 it
read what was asked for; 2 the arguments are not a path and a number; 1 the pipe could not be
opened (Python's own exit for an uncaught error).
"""

import os
import select
import subprocess
import sys

WAIT_SECONDS = 30

COMPLETE = "complete"
MORE = "more"
FAILED = "failed"

READY = "ready"
EXITED = "exited"


class PipeStalled(AssertionError):
    """A wait on a pipe used up its budget: the test that waited has failed."""


def decide(result: str, got: int, wanted: int) -> str:
    """What a read of the pipe means. `result` is "read" (a read of it came back) or "expired"
    (the budget was spent); `got` is the number of bytes read so far and `wanted` the number the
    caller asked for (0 asks for one read to the writers' close). The answer is COMPLETE, MORE
    (read again) or FAILED."""
    if result != "read":
        return FAILED
    return MORE if got < wanted else COMPLETE


def stalled_text(pipe: str, budget: float, what: str) -> str:
    """The failure of a wait that used up its budget: the pipe's name, what it waited for, the
    budget."""
    return f"the pipe {pipe!r} {what} within {budget:g} seconds"


def collect(path: str, wanted: int, budget: float) -> bytes:
    """The bytes the pipe at `path` carries until `wanted` have come (one read to the writers'
    close when `wanted` is 0), from a reader process that is ended when `budget` seconds are
    spent."""
    reader = subprocess.Popen(
        [sys.executable, "-B", "-I", os.path.abspath(__file__), path, str(wanted)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        out, err = reader.communicate(timeout=budget)
    except subprocess.TimeoutExpired:
        reader.kill()
        reader.communicate()  # reaps it, and what it held on the pipe is let go
        what = "had no writer, or none that closed it" if wanted == 0 else "gave too few bytes"
        raise PipeStalled(stalled_text(os.path.basename(path), budget, what)) from None
    if reader.returncode != 0:
        raise AssertionError(
            f"the reader of the pipe {os.path.basename(path)!r} ended with code "
            f"{reader.returncode}: {err.decode(errors='replace')!r}"
        )
    return out


def read_until_closed(path: str, budget: float = WAIT_SECONDS) -> bytes:
    """Block until a writer has opened the pipe at `path` and every writer has closed it, and
    return what came through."""
    return collect(path, 0, budget)


def read_count(path: str, count: int, budget: float = WAIT_SECONDS) -> bytes:
    """Block until `count` bytes have come through the pipe at `path`, from as many writers as
    it takes (each opens the pipe, writes and closes it), and return them. Needs `count` above 0.
    The pipe stays open for reading the whole time, so a writer that opens it just after another
    closed it is not lost."""
    if count < 1:
        raise ValueError("count is the number of bytes to wait for, and at least 1")
    return collect(path, count, budget)


def ready_or_exited(path: str, pid: int, budget: float = WAIT_SECONDS) -> str:
    """Block until the pipe at `path` can be read (a writer has written or closed it) or the
    process `pid` has ended, whichever comes first, and say which: READY, or EXITED when the
    process ended with nothing to read. Both at once is READY. When neither happens in `budget`
    seconds the wait fails (`PipeStalled`), which an exit does not."""
    said = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    ended = os.pidfd_open(pid)
    try:
        ready, _, _ = select.select([said, ended], [], [], budget)
    finally:
        os.close(said)
        os.close(ended)
    if said in ready:
        return READY
    if ended in ready:
        return EXITED
    raise PipeStalled(
        stalled_text(os.path.basename(path), budget, "was not written and its process did not end")
    )


def read_loop(path: str, wanted: int) -> bytes:
    """The reader's work. With nothing wanted by count it opens the pipe (waiting for a writer)
    and reads to the writers' close. With a count it opens the pipe for reading and writing, so
    that a byte written between two writers is never lost to a pipe with no reader, and reads
    until `decide` says the count has come."""
    if wanted == 0:
        with open(path, "rb") as pipe:
            return pipe.read()
    got = b""
    descriptor = os.open(path, os.O_RDWR)
    try:
        while decide("read", len(got), wanted) == MORE:
            got += os.read(descriptor, wanted - len(got))
    finally:
        os.close(descriptor)
    return got


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not argv[1].isascii() or not argv[1].isdigit():
        print("usage: pipe_wait.py <path of the pipe> <bytes wanted>", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(read_loop(argv[0], int(argv[1])))
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
