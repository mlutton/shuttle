"""The sweep form: python3 -m shuttle sweep <records folder>

Closes the runs a killed Shuttle left open in one records folder, as the run form does before and
after a run (`shuttle.shell.sweep_records`), and prints what it did as one JSON document:
`closed` (the request ids it closed, in order), `open` (how many open requests have their lock
held), `oldest_open_seconds` (the age of the oldest of those, or null) and `not_reached` (the open
requests past the bounds, left for the next call).

Exit codes:
  0  the document, on standard output
  1  nothing on standard output; one line on standard error says why (the command line is wrong,
     the folder cannot be opened, or a look at it failed part way: runs it closed stay closed)
"""

import json
from typing import TextIO

from shuttle.core.shapes import Operations
from shuttle.shell import sweep_records


def _refuse(err: TextIO, line: str) -> int:
    err.write(line + "\n")
    return 1


def sweep_form(folder: str, out: TextIO, err: TextIO, world: Operations) -> int:
    try:
        world.files.hold_walked_folder(folder)
    except ValueError:
        return _refuse(
            err,
            "shuttle: sweep: the records folder must be an absolute path with no . or .. in it",
        )
    except OSError as error:
        return _refuse(
            err,
            "shuttle: sweep: the records folder could not be opened "
            f"({type(error).__name__}); check that it is there, that you may read it and every "
            "folder above it, and that none of them is a link",
        )
    try:
        report = sweep_records.sweep(world, folder)
    except OSError as error:
        return _refuse(
            err,
            f"shuttle: sweep: a look at the folder failed ({type(error).__name__}); some runs "
            "may have been closed: look at the folder",
        )
    finally:
        world.files.release_held(folder)
    out.write(json.dumps(report, indent=2) + "\n")
    return 0
