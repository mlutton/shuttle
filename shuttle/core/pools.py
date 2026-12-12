"""The limit on runs at once, and the caller's ticket label, as pure decisions.

A pool is the runs whose executor is of one kind. The limits file says how many runs of each pool
may go at once; each such run holds a lock on one slot file of its pool for as long as its
process lives, and the count of a pool is its locked slots. Nothing but the lock says a slot is
held: not its content, which only says when its holder started, so that a refused caller can be
told how long to wait. The shell (`shuttle.shell.pool_slot`) gathers the facts; the time and the
fresh id the wait needs are handed in as values.

Every refusal made here is one line that says what was not done, why, and what would fix it.
"""

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any, NamedTuple

from shuttle.core import fixed
from shuttle.core.drivers import interface
from shuttle.core.refusals import Found
from shuttle.core.shapes import LimitsFacts

FORMAT_VERSION = 1
MOST_LIMITS_BYTES = 65536
MUTEX_SECONDS = 5.0
# A refused caller is never told to come back sooner than this, however overdue the runs are.
SHORTEST_WAIT_SECONDS = 30
MOST_RUNS_AT_ONCE = 64
_RANGES = {
    "runs_at_once": (0, MOST_RUNS_AT_ONCE),
    "typical_run_seconds": (1, 86400),
    "retry_spread_seconds": (0, 3600),
}
# The one key a pool may leave out: without it the pool is not paced (`shuttle.core.quota`).
_OPTIONAL_RANGES = {"pace_margin_percent": (0, 100)}
_START = re.compile(rb"[0-9]{1,12}\n")


class Limit(NamedTuple):
    runs_at_once: int
    typical_run_seconds: int
    retry_spread_seconds: int
    pace_margin_percent: int | None = None


def _refused(reason: str, problem: str) -> Found:
    return {"reason": reason, "step": "pool", "problem": problem}


def usable_ticket(value: object) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= fixed.TICKET_LENGTH
        and all(c in fixed.TICKET_CHARACTERS for c in value)
    )


# ------------------------------------------------------------------ the limits file


def _each_key_once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    made = dict(pairs)
    if len(made) != len(pairs):
        raise ValueError("a key is given twice")
    return made


def _has_exactly(value: object, keys: Iterable[str]) -> bool:
    return isinstance(value, dict) and set(value) == set(keys)


def _has_figures(figures: object) -> bool:
    """Whether a pool's figures hold every required key, no key but the optional ones, and each
    value a whole number (`True` is not one) in its range."""
    if not isinstance(figures, dict):
        return False
    ranges = {**_RANGES, **_OPTIONAL_RANGES}
    if not set(_RANGES) <= set(figures) <= set(ranges):
        return False
    return all(
        type(figures[name]) is int and ranges[name][0] <= figures[name] <= ranges[name][1]
        for name in figures
    )


def _limits_of(read: object) -> dict[str, Limit] | None:
    """The limit of each pool, or None when what the file holds is not the format."""
    if not isinstance(read, dict) or not _has_exactly(read, ("format_version", "pools")):
        return None
    version, pools = read["format_version"], read["pools"]
    if type(version) is not int or version != FORMAT_VERSION:
        return None
    if not _has_exactly(pools, interface.POOLS):
        return None
    limits = {}
    for pool, figures in pools.items():
        if not _has_figures(figures):
            return None
        limits[pool] = Limit(**figures)
    return limits


def _fault_of(facts: LimitsFacts) -> str | None:
    """Why what is at the limits path may not be read as the limits, or None."""
    if facts["kind"] == "unreadable":
        return "could not be opened or read"
    if facts["kind"] != "file":
        return "is not a regular file"
    if facts["owner"] != 0:
        return "is not owned by root"
    if facts["mode"] & 0o022:
        return "may be written by its group or by others"
    if facts["data"] is None or len(facts["data"]) > MOST_LIMITS_BYTES:
        return f"is over {MOST_LIMITS_BYTES} bytes"
    return None


def judge_limits(facts: LimitsFacts, pool: str, path: str) -> tuple[Limit | None, Found | None]:
    """(the pool's limit, the refusal for a file that cannot be used). Both are None when nothing
    is at the path: then there is no limit."""
    if facts["kind"] == "missing":
        return None, None
    fault = _fault_of(facts)
    limits = None
    if fault is None:
        try:
            read = json.loads(
                (facts["data"] or b"").decode("utf-8"), object_pairs_hook=_each_key_once
            )
        except Exception:  # whatever the reader raises, deep nesting included
            fault = "is not UTF-8 JSON with each key given once"
        else:
            limits = _limits_of(read)
            if limits is None:
                fault = "does not hold the limits format"
    if limits is None:
        return None, _refused(
            "limits_not_usable",
            f"nothing was started: the limit on runs at once could not be established, because the "
            f"limits file {path!r} {fault}; its owner must correct it (README, Pools) or remove it",
        )
    return limits[pool], None


# ------------------------------------------------------------------ the slots


def mutex_name(pool: str) -> str:
    return f"{pool}.mutex"


def slot_name(pool: str, number: int) -> str:
    return f"{pool}-{number}"


def slot_numbers(pool: str, names: Iterable[str]) -> list[int]:
    """The numbers of the pool's slots among the names in the slot folder, in order; every other
    name is ignored, `<pool>-01` among them."""
    there = set(names)
    return [n for n in range(1, MOST_RUNS_AT_ONCE + 1) if slot_name(pool, n) in there]


def slot_content(now: int) -> bytes:
    return f"{now}\n".encode("ascii")


def started_at(content: bytes | None, now: int) -> int:
    """When a held slot's holder started: what the slot says, and now when it says nothing usable
    or a time still to come."""
    if content is None or not _START.fullmatch(content):
        return now
    start = int(content)
    return start if start <= now else now


def held_slots(looks: Mapping[int, tuple[bool, bytes | None]], now: int) -> dict[int, int]:
    """Each held slot's number to its holder's start, from what was seen of every slot of the pool:
    (whether its lock is taken, its content or None when that was not read). Only the lock says a
    slot is held, so a free slot is left out whatever it holds."""
    return {n: started_at(content, now) for n, (locked, content) in looks.items() if locked}


def number_to_take(held: Mapping[int, int], limit: Limit) -> int | None:
    """The lowest number not held, or None when the pool is full. `held` is each locked slot's
    number to its holder's start; slots above the limit count too, so lowering a limit while runs
    are going lets no further one start."""
    if len(held) >= limit.runs_at_once:
        return None
    return next(n for n in range(1, limit.runs_at_once + 1) if n not in held)


def wait_seconds(held: Mapping[int, int], limit: Limit, now: int, fresh_id: str) -> int:
    """How long a refused caller of a full pool with a limit of 1 or more should wait: until
    enough of the runs have gone a typical run's length for one more to fit, and a spread taken
    from `fresh_id` so that callers refused together do not all come back together."""
    left = sorted(start + limit.typical_run_seconds - now for start in held.values())
    spread = int(fresh_id, 16) % (limit.retry_spread_seconds + 1)
    return max(SHORTEST_WAIT_SECONDS, left[len(held) - limit.runs_at_once]) + spread


# ------------------------------------------------------------------ the refusals

_USED = "; this request id is used, so a retry is a new request with a new id"


def full(pool: str, limit: Limit, held: int, wait: int | None, path: str, id_used: bool) -> Found:
    """`wait` is None only for a limit of 0. `id_used` is whether the request id was claimed."""
    if wait is None:
        line = (
            f"nothing was started: pool {pool} allows 0 runs at once, so none can start until the "
            f"owner of {path!r} raises its runs_at_once"
        )
    else:
        line = (
            f"nothing was started: pool {pool} is full, with {held} runs going and a limit of "
            f"{limit.runs_at_once}; try again in {wait} seconds"
        )
    return _refused("pool_full", line + _USED if id_used else line)


def _count_unknown(pool: str, why: str, fix: str) -> Found:
    return _refused(
        "slots_not_usable",
        f"nothing was started: how many runs of pool {pool} are going could not be established, "
        f"because {why}; {fix}",
    )


def folder_unusable(pool: str, folder: str, error: str) -> Found:
    return _count_unknown(
        pool,
        f"the slot folder {folder!r} could not be listed ({error})",
        "the owner must make it a folder the user running Shuttle can read and write (README, Pools)",
    )


def file_unusable(pool: str, folder: str, name: str, error: str) -> Found:
    return _count_unknown(
        pool,
        f"the file {name!r} in {folder!r} could not be opened, made, locked or written ({error})",
        "make that name a regular file the user running Shuttle can read and write, or remove it "
        "when no run is going",
    )


def mutex_not_had(pool: str, folder: str, name: str) -> Found:
    return _count_unknown(
        pool,
        f"the lock {name!r} in {folder!r} was not had within {MUTEX_SECONDS:g} seconds",
        "try again, and if it repeats find the process that holds it",
    )
