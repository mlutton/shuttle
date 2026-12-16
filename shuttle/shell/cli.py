"""The command line: python3 -m shuttle run <input document>
       python3 -m shuttle check <input document>
       python3 -m shuttle usage <records folder> [--from <time>] [--to <time>]
       python3 -m shuttle stop <records folder> <request id> <reason> [--wait <seconds>]
       python3 -m shuttle status <records folder> <request id>
       python3 -m shuttle sweep <records folder>

Exit codes of the run form (the check form's are in shuttle/shell/check_form.py, the usage form's in
shuttle/shell/usage.py, the stop form's in shuttle/shell/stop_form.py, the status form's in
shuttle/shell/status_form.py, the sweep form's in shuttle/shell/sweep_form.py):
  0  a record was written, the ending is ended_by_itself and the executor's exit is 0
  1  no record was written; one line on standard error says why
  2  a record was written, but the ending is not ended_by_itself or the executor's exit is not 0
The code is decided from the written receipt alone, by `shuttle.core.exit_codes`.

This is the one place the real operations are wired in: `entry` hands `main` to the world,
which gives it the process's arguments and streams, the real set of operations and the means of
starting a scope; `main` hands the means to the scope module and to nothing else.
"""

from collections.abc import Sequence
from typing import TextIO

from shuttle.core import decisions
from shuttle.core.shapes import Operations, ScopeMeans
from shuttle.shell import check_form, run, scoped_run, status_form, stop_form, sweep_form, usage


def main(
    argv: Sequence[str], out: TextIO, err: TextIO, world: Operations, means: ScopeMeans
) -> int:
    scopes_for = scoped_run.scopes_for(world, means)
    parsed = decisions.parse_command_line(argv)
    if "refusal" in parsed:
        err.write(parsed["refusal"] + "\n")
        return 1
    if parsed["form"] == "usage":
        return usage.usage(
            parsed["records_folder"], parsed.get("from"), parsed.get("to"), out, err, world
        )
    if parsed["form"] == "stop":
        return stop_form.stop_form(
            parsed["records_folder"],
            parsed["request_id"],
            parsed["reason"],
            int(parsed["wait_seconds"]),
            out,
            err,
            world,
        )
    if parsed["form"] == "status":
        return status_form.status_form(
            parsed["records_folder"], parsed["request_id"], out, err, world
        )
    if parsed["form"] == "sweep":
        return sweep_form.sweep_form(parsed["records_folder"], out, err, world)
    if parsed["form"] == "check":
        return check_form.check(parsed["document_path"], out, err, world, scopes_for)
    return run.run(parsed["document_path"], out, err, world, scopes_for)


def entry() -> None:
    """What `python3 -m shuttle` runs: the command line, with the process's own edge."""
    # Imported here, not at the top, so that no module of the shell holds the world's entry (and
    # with it the means) as an attribute for another module to read.
    from shuttle.world import real

    real.start(main)
