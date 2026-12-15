"""The sweep over records: which open requests it looks at, what it does with each, and what it
reports.

An open request is a name `<request id>.liveness.json` in the records folder (a request record
with no liveness file is not open: an older Shuttle wrote it). The sweep looks at each in name
order, within the bounds in `fixed`, and does with a liveness file whose lock it can take what the
status form does (`status.settle_action`). Nothing here touches a file, the clock or the
environment: the shell hands in what it saw and the times, and acts on the answers.
"""

import re
from collections.abc import Sequence
from typing import Any

from shuttle.core import fixed, status, usage

IN_USE = "in_use"  # the lock is held: a run is alive
IGNORE = "ignore"  # not a file the sweep may take a lock on, or gone

_SUFFIX = ".liveness.json"
_MOST_ID = 64
_NOT_A_FOLDER = ("ValueError", "FileNotFoundError", "NotADirectoryError")
_USAGE_LINE = "shuttle: usage: python3 -m shuttle sweep <records folder>"
_TIME = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})\.[0-9]{3}\+00:00"
)


def parse_form(arguments: Sequence[str]) -> dict[str, str]:
    """The sweep form from the arguments after `sweep`: one records folder and nothing else. The
    result holds `form` and `records_folder`, or a one-line `refusal`."""
    if len(arguments) != 1 or arguments[0].startswith("--"):
        return {"refusal": _USAGE_LINE}
    return {"form": "sweep", "records_folder": arguments[0]}


def not_a_folder(error_name: str) -> bool:
    """Whether an error from taking the records folder (its class name) says the location is not a
    folder that can be used: a path that is not an absolute walkable one, a name that is not
    there, or a name that is not a folder. The run's claim refuses such a location with its own
    reason, so the sweep before it says nothing of it."""
    return error_name in _NOT_A_FOLDER


def open_request_ids(names: Sequence[str]) -> list[str]:
    """The request ids of the open requests among the folder's names, in name order. Other names
    (a request, an outcome, a stop, a kept file, a temporary name) are not open requests."""
    found = []
    for name in sorted(names):
        request_id = name.removesuffix(_SUFFIX)
        well_formed = 1 <= len(request_id) <= _MOST_ID and all(
            char in fixed.ID_CHARACTERS for char in request_id
        )
        if name.endswith(_SUFFIX) and well_formed:
            found.append(request_id)
    return found


def may_look_at_next(looked: int, started: float, now: float) -> bool:
    """Whether the sweep looks at one more request, after `looked` of them: fewer than the most
    it looks at in a call, and less than its seconds spent on the steady clock since `started`.
    The check is between requests, so it is never inside one."""
    return looked < fixed.SWEEP_MOST_REQUESTS and now - started < fixed.SWEEP_SECONDS


def sweep_action(liveness: str, lock: str, request: str, outcome_there: bool) -> str:
    """What the sweep does with one open request, from what it saw: `status.LIVENESS_*` for the
    file, `status.LOCK_*` for taking its lock, and, when the lock was taken, `status.REQUEST_*`
    for the request record and whether an outcome record is there.

    `IGNORE` for a name that is not a regular file the user owns, or whose file or lock went
    between the look and the lock; `IN_USE` when another process holds the lock; `status.LEFT` when
    the lock cannot be tried; otherwise `status.settle_action`: remove the file, close the run as
    lost, or leave a request record that is not this id's alone."""
    if liveness != status.LIVENESS_FILE:
        return IGNORE
    if lock == status.LOCK_HELD:
        return IN_USE
    if lock == status.LOCK_VANISHED:
        return IGNORE
    if lock != status.LOCK_TAKEN:
        return status.LEFT
    return status.settle_action(request, outcome_there)


def _days_since_epoch(year: int, month: int, day: int) -> int:
    year -= month <= 2
    era = year // 400
    in_era = year - era * 400
    day_of_year = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
    in_days = in_era * 365 + in_era // 4 - in_era // 100 + day_of_year
    return era * 146097 + in_days - 719468


def epoch_seconds_of(text: object) -> int | None:
    """Whole seconds since the Unix epoch of a time written the way Shuttle writes one
    (`YYYY-MM-DDTHH:MM:SS.mmm+00:00`), None for anything else."""
    found = _TIME.fullmatch(text) if isinstance(text, str) and usage.is_time(text) else None
    if found is None:
        return None
    year, month, day, hour, minute, second = (int(part) for part in found.groups())
    return _days_since_epoch(year, month, day) * 86400 + hour * 3600 + minute * 60 + second


def report(
    seen: Sequence[tuple[str, str, str | None]], not_reached: int, epoch_now: int
) -> dict[str, Any]:
    """What the sweep prints: the ids it closed, in the order it looked, how many open requests had
    their lock held, the age in whole seconds of the oldest of those (from the request record's
    header time against `epoch_now`; None when there is none or no time can be read), and how many
    open requests it did not reach. `seen` holds, for each request looked at, its id, the action
    taken and the request record's header time (None when not read)."""
    closed = [request_id for request_id, action, _ in seen if action == status.CLOSE]
    held = [time for _, action, time in seen if action == IN_USE]
    ages = []
    for time in held:
        started = epoch_seconds_of(time)
        if started is not None:
            ages.append(max(0, epoch_now - started))
    return {
        "closed": closed,
        "open": len(held),
        "oldest_open_seconds": max(ages) if ages else None,
        "not_reached": not_reached,
    }
