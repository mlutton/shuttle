"""The pool's saved quota readings and pacing verdict, from facts the shell supplies."""

import json
import math
from collections.abc import Mapping
from typing import NamedTuple

from shuttle.core import decisions, fixed, pools
from shuttle.core.refusals import Found
from shuttle.core.shapes import ExecutorDriverGroup, JsonValue, Pair

MOST_QUOTA_BYTES = 16384
_MOST_ONE_READING_BYTES = 256
_ENTRY_KEYS = {"resets_at", "used_percent", "limit_reached"}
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
    return f"the quota reading for pool {pool} was not saved: {problem}\n"


def no_reading_problem(reason: str | None) -> str:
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


def _reading(held: object) -> Reading | None:
    if not isinstance(held, dict) or held.keys() != _ENTRY_KEYS:
        return None
    reset, used, reached = held["resets_at"], _number(held["used_percent"]), held["limit_reached"]
    if type(reset) is not int or used is None or not 0 <= used <= 100 or type(reached) is not bool:
        return None
    return Reading(reset, used, reached)


def parse(data: bytes) -> tuple[Reading, ...] | None:
    """The readings only if the whole file fits a format, which leaves no room for extra fields.

    A line holding one reading by itself is accepted too, so a file already on a host stays usable.
    """
    if len(data) > MOST_QUOTA_BYTES:
        return None
    line = data.removesuffix(b"\n")
    if b"\n" in line or b"\r" in line:
        return None
    try:
        held = json.loads(line.decode("utf-8"), object_pairs_hook=_each_key_once)
    except (ValueError, RecursionError):
        return None
    if isinstance(held, dict) and held.keys() == {"readings"}:
        entries = held["readings"]
    elif len(data) <= _MOST_ONE_READING_BYTES:
        entries = [held]
    else:
        return None
    if not isinstance(entries, list) or not entries:
        return None
    readings = tuple(reading for reading in map(_reading, entries) if reading is not None)
    return readings if len(readings) == len(entries) else None


def _by_reset(reading: Reading) -> int:
    return reading.resets_at


def render(readings: tuple[Reading, ...]) -> bytes:
    """The one line a quota file holds, refused when empty or over the size the reader accepts."""
    if not readings:
        raise ValueError("there is no quota reading")
    entries = [
        {
            "resets_at": reading.resets_at,
            "used_percent": reading.used_percent,
            "limit_reached": reading.limit_reached,
        }
        for reading in sorted(readings, key=_by_reset)
    ]
    line = json.dumps({"readings": entries}, separators=(",", ":"), allow_nan=False)
    data = line.encode("ascii") + b"\n"
    if len(data) > MOST_QUOTA_BYTES:
        raise ValueError("the quota readings are too large")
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


def _covers(one: Reading, other: Reading) -> bool:
    return (
        one.resets_at >= other.resets_at
        and one.used_percent >= other.used_percent
        and one.limit_reached >= other.limit_reached
    )


def merge(
    saved: tuple[Reading, ...] | None, new: Reading, now: int, window_minutes: int
) -> tuple[Reading, ...]:
    """The readings to keep: from a usable set, a saved reading leaves only at its reset or where
    another is at least as strict."""
    latest = _latest_reset(now, window_minutes * _SECONDS_PER_MINUTE)
    if saved is None or any(reading.resets_at > latest for reading in saved):
        return (new,)
    unexpired = [reading for reading in saved if reading.resets_at > now]
    joined: list[Reading] = []
    for reading in sorted([*unexpired, new], key=_by_reset):
        if joined and reading.resets_at - joined[-1].resets_at <= _WINDOW_SLOP_SECONDS:
            before = joined.pop()
            reading = Reading(
                reading.resets_at,
                max(before.used_percent, reading.used_percent),
                before.limit_reached or reading.limit_reached,
            )
        joined.append(reading)
    return tuple(
        reading
        for reading in joined
        if not any(other is not reading and _covers(other, reading) for other in joined)
    )


def _refusal(reason: str, line: str, id_used: bool) -> Found:
    return {"reason": reason, "step": "pool", "problem": line + _USED if id_used else line}


def _wait(seconds: int | float, limit: pools.Limit, fresh_id: str) -> int:
    whole = int(seconds)
    spread = int(fresh_id, 16) % (limit.retry_spread_seconds + 1)
    return max(pools.SHORTEST_WAIT_SECONDS, whole + (whole < seconds)) + spread


class _Held(NamedTuple):
    """One reading's reason to refuse, before the shortest wait and the spread."""

    seconds: int | float
    at_limit: bool
    figures: str


def _judged(pool: str, margin: int, window: int, reading: Reading, now: int) -> _Held | None:
    until_reset = reading.resets_at - now
    if until_reset <= 0:
        return None
    since_start = window - until_reset
    elapsed = max(0, since_start) / window * 100
    used = reading.used_percent
    allowed = elapsed + margin if elapsed + margin < 100 else 100
    figures = f"pool {pool} has used {used}% of its weekly quota and its pace allows {allowed:.1f}%"
    if reading.limit_reached or used == 100:
        return _Held(until_reset, True, figures)
    if used - elapsed > margin:
        catch_up = (used - margin) * window / 100 - since_start
        return _Held(catch_up if catch_up < until_reset else until_reset, False, figures)
    return None


def _longest(held: _Held) -> tuple[int | float, bool]:
    return held.seconds, held.at_limit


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
    readings = parse(data) if kind == "file" and data is not None else None
    if readings is None or any(
        reading.resets_at > _latest_reset(now, window) for reading in readings
    ):
        path = f"{folder.rstrip('/')}/{file_name(pool)}"
        line = (
            f"nothing was started: the quota for pool {pool} could not be established from "
            f"{path!r}; its owner must remove the file"
        )
        return _refusal("quota_not_usable", line, id_used), None
    judged = (_judged(pool, margin, window, reading, now) for reading in readings)
    refusing = [held for held in judged if held is not None]
    if not refusing:
        return None, None
    worst = max(refusing, key=_longest)
    wait = _wait(worst.seconds, limit, fresh_id)
    if worst.at_limit:
        line = (
            f"nothing was started: {worst.figures}, and its limit is reached; "
            f"try again in {wait} seconds, when the quota resets"
        )
        return _refusal("quota_limit_reached", line, id_used), wait
    line = (
        f"nothing was started: {worst.figures}; "
        f"try again in {wait} seconds, when the pace allows more"
    )
    return _refusal("quota_ahead_of_pace", line, id_used), wait
