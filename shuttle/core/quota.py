"""The pool's saved quota reading and pacing verdict, from facts the shell supplies."""

import json
import math
from collections.abc import Mapping
from typing import NamedTuple

from shuttle.core import decisions, fixed, pools
from shuttle.core.refusals import Found
from shuttle.core.shapes import ExecutorDriverGroup, JsonValue, Pair

MOST_QUOTA_BYTES = 256
_WINDOW_SLOP_SECONDS = 3600
_SECONDS_PER_MINUTE = 60
_USED = "; this request id is used, so a retry is a new request with a new id"


class Reading(NamedTuple):
    resets_at: int
    used_percent: int | float
    limit_reached: bool


_NO_READING = {
    "unpaced": "no weekly window is configured for the driver",
    "stop": "the stop was not confirmed",
    "window": "the driver did not report the expected weekly window",
    "level": "the driver did not report a usable quota level",
    "reset": "the driver did not report a usable reset time",
}


def pace_of(limit: pools.Limit, window_minutes: int | None) -> tuple[int, int] | None:
    """(margin, window in minutes) when the pool is paced: its limit names a margin and its driver
    declares a window; else None."""
    margin = limit.pace_margin_percent
    return None if margin is None or window_minutes is None else (margin, window_minutes)


def not_saved_line(pool: str, problem: str) -> str:
    """The one line on standard error when a paced run saves no reading."""
    return f"the quota reading for pool {pool} was not saved: {problem}\n"


def no_reading_problem(reason: str | None) -> str:
    """Why `from_driver` gave no reading, from the reason word it returned."""
    return _NO_READING.get(reason or "", "the driver gave no usable quota reading")


def save_failed_problem(error_name: str) -> str:
    return f"accessing the pool's quota failed ({error_name})"


def file_name(pool: str) -> str:
    return f"{pool}.quota"


def _each_key_once(entries: list[tuple[str, object]]) -> dict[str, object]:
    held = dict(entries)
    if len(held) != len(entries):
        raise ValueError("a key is given twice")
    return held


def _number(held: object) -> int | float | None:
    if isinstance(held, bool) or not isinstance(held, int | float):
        return None
    return held if isinstance(held, int) or math.isfinite(held) else None


def parse(data: bytes) -> Reading | None:
    """A reading only if the whole file fits the format, which leaves no room for extra fields."""
    if len(data) > MOST_QUOTA_BYTES:
        return None
    line = data.removesuffix(b"\n")
    if b"\n" in line or b"\r" in line:
        return None
    try:
        held = json.loads(line.decode("utf-8"), object_pairs_hook=_each_key_once)
    except (ValueError, RecursionError):
        return None
    if not isinstance(held, dict) or held.keys() != {"resets_at", "used_percent", "limit_reached"}:
        return None
    reset, used, reached = held["resets_at"], _number(held["used_percent"]), held["limit_reached"]
    if type(reset) is not int or used is None or not 0 <= used <= 100 or type(reached) is not bool:
        return None
    return Reading(reset, used, reached)


def render(reading: Reading) -> bytes:
    """The one line a quota file holds, refused when it would pass the size the reader accepts."""
    fields = {
        "resets_at": reading.resets_at,
        "used_percent": reading.used_percent,
        "limit_reached": reading.limit_reached,
    }
    data = json.dumps(fields, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"
    if len(data) > MOST_QUOTA_BYTES:
        raise ValueError("the quota reading is too large")
    return data


def _value_of(pair: Pair) -> JsonValue:
    return pair["value"] if pair["state"] == fixed.VALUE else None


def _latest_reset(now: int, window_seconds: int) -> int:
    return now + window_seconds + _WINDOW_SLOP_SECONDS


def from_driver(
    group: ExecutorDriverGroup,
    facts: Mapping[str, object],
    margin: int | None,
    window_minutes: int | None,
    now: int,
) -> tuple[Reading | None, str | None]:
    """The reading to save, or the first condition that kept the run from yielding one."""
    if margin is None or window_minutes is None:
        return None, "unpaced"
    if not decisions.stop_is_confirmed(facts):
        return None, "stop"
    window = _value_of(group["quota_window_minutes"])
    if type(window) is not int or window != window_minutes:
        return None, "window"
    used = _number(_value_of(group["quota_level"]))
    if used is None or used < 0:
        return None, "level"
    reset = _number(_value_of(group["vendor_limit_reset"]))
    resets_at = int(reset) if reset is not None else now
    if not now < resets_at <= _latest_reset(now, window_minutes * _SECONDS_PER_MINUTE):
        return None, "reset"
    reached = _value_of(group["vendor_limit_reached"]) is True
    return Reading(resets_at, used if used < 100 else 100, reached), None


def merge(saved: Reading | None, new: Reading, now: int, window_minutes: int) -> Reading:
    """An unexpired usable reading remains a floor for the quota figure in its window."""
    latest = _latest_reset(now, window_minutes * _SECONDS_PER_MINUTE)
    if saved is None or not now < saved.resets_at <= latest:
        return new
    difference = new.resets_at - saved.resets_at
    if -_WINDOW_SLOP_SECONDS <= difference <= _WINDOW_SLOP_SECONDS:
        return Reading(
            max(saved.resets_at, new.resets_at),
            max(saved.used_percent, new.used_percent),
            saved.limit_reached or new.limit_reached,
        )
    return new if difference > 0 else saved


def _refusal(reason: str, line: str, id_used: bool) -> Found:
    return {"reason": reason, "step": "pool", "problem": line + _USED if id_used else line}


def _wait(seconds: int | float, limit: pools.Limit, fresh_id: str) -> int:
    whole = int(seconds)
    spread = int(fresh_id, 16) % (limit.retry_spread_seconds + 1)
    return max(pools.SHORTEST_WAIT_SECONDS, whole + (whole < seconds)) + spread


def verdict(
    pool: str,
    limit: pools.Limit,
    window_minutes: int | None,
    *,
    kind: str,
    data: bytes | None,
    now: int,
    fresh_id: str,
    folder: str,
    id_used: bool,
) -> tuple[Found | None, int | None]:
    """The refusal and retry time before counting slots, or two Nones when the pool may proceed.

    The shell gives the kind and bytes from its look at the quota file, with "unreadable" for a
    failed read. Only a missing file or a regular file with zero bytes counts as no reading.
    """
    margin = limit.pace_margin_percent
    if margin is None or window_minutes is None:
        return None, None
    if kind == "missing" or (kind == "file" and data == b""):
        return None, None
    window = window_minutes * _SECONDS_PER_MINUTE
    reading = parse(data) if kind == "file" and data is not None else None
    if reading is None or reading.resets_at > _latest_reset(now, window):
        path = f"{folder.rstrip('/')}/{file_name(pool)}"
        line = (
            f"nothing was started: the quota for pool {pool} could not be established from "
            f"{path!r}; its owner must remove the file"
        )
        return _refusal("quota_not_usable", line, id_used), None
    until_reset = reading.resets_at - now
    if until_reset <= 0:
        return None, None
    since_start = window - until_reset
    elapsed = max(0, since_start) / window * 100
    used = reading.used_percent
    allowed = elapsed + margin if elapsed + margin < 100 else 100
    figures = f"pool {pool} has used {used}% of its weekly quota and its pace allows {allowed:.1f}%"
    if reading.limit_reached or used == 100:
        wait = _wait(until_reset, limit, fresh_id)
        line = (
            f"nothing was started: {figures}, and its limit is reached; "
            f"try again in {wait} seconds, when the quota resets"
        )
        return _refusal("quota_limit_reached", line, id_used), wait
    if used - elapsed > margin:
        catch_up = (used - margin) * window / 100 - since_start
        wait = _wait(catch_up if catch_up < until_reset else until_reset, limit, fresh_id)
        line = f"nothing was started: {figures}; try again in {wait} seconds, when the pace allows more"
        return _refusal("quota_ahead_of_pace", line, id_used), wait
    return None, None
