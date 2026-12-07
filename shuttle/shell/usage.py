"""The usage form: python3 -m shuttle usage <records folder> [--from <time>] [--to <time>]

Totals the tokens of the completed runs recorded in one folder, from their outcome records. It is
read-only: it starts no executor, makes no network request and writes nothing, in the folder or
anywhere. It reads only the folder's top-level names, and of those only regular files named
`<request-id>.outcome.json`; the folder is walked one name at a time and a link at any name of its
path refuses it. What the decisions are is in `shuttle.core.usage`.

Exit codes:
  0  the totals, as JSON, on standard output
  1  nothing on standard output; one line on standard error says why (the usage is wrong, a bound
     is not a time, or the folder cannot be opened or listed)
"""

import json
from typing import TextIO

from shuttle.core import usage as core
from shuttle.core.shapes import Operations


def _refuse(err: TextIO, line: str) -> int:
    err.write(line + "\n")
    return 1


def _look_at_each(world: Operations, folder: str) -> list[dict[str, object]]:
    """Every candidate in the held folder, as `core.read_result` reads it. A candidate that cannot
    be opened or read is counted as one that disappeared."""
    results: list[dict[str, object]] = []
    for name in world.files.names_in_held(folder):
        request_id = core.candidate_id(name)
        if request_id is None:
            continue
        try:
            kind, data = world.files.read_in_held(folder, name, core.READ_LIMIT)
        except OSError:
            results.append({"kind": "disappeared"})
            continue
        results.append(core.read_result(request_id, kind, data))
    return results


def usage(
    folder: str,
    start: str | None,
    end: str | None,
    out: TextIO,
    err: TextIO,
    world: Operations,
) -> int:
    bounds = core.parse_bounds(start, end)  # before the folder is listed
    if "refusal" in bounds:
        return _refuse(err, bounds["refusal"])
    try:
        world.files.hold_walked_folder(folder)
    except ValueError:
        return _refuse(
            err,
            "shuttle: usage: the records folder must be an absolute path with no . or .. in it",
        )
    except OSError as error:
        return _refuse(
            err,
            "shuttle: usage: the records folder could not be opened "
            f"({type(error).__name__}); check that it is there, that you may read it and every "
            "folder above it, and that none of them is a link",
        )
    try:
        results = _look_at_each(world, folder)
    except OSError as error:
        return _refuse(
            err,
            f"shuttle: usage: the records folder could not be listed ({type(error).__name__}); "
            "check that you may read it",
        )
    finally:
        world.files.release_held(folder)
    out.write(json.dumps(core.report(results, bounds["window"]), indent=2) + "\n")
    return 0
