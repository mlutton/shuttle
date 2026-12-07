"""What the runs recorded in one folder used, in tokens: the decisions of `python3 -m shuttle usage`.

A pure table over what the shell hands in: names, the kind of each name as the world found it,
the bytes of each candidate, and the two bounds as text. Nothing here touches a file, the clock or
the environment.

What it totals are the completed outcomes in the folder, as their receipts say. A count the
receipt does not give as a number is never added as zero: each token field keeps a counter per
state, and the sum is only of the numbers (null when there is none). The framework's figure is
the setup and the closing call's added, so it is reported beside the three parts, never summed
with them, and the overall count is not reconciled with the parts.
"""

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from shuttle.core import fixed, tokens

# The record versions this reader knows the receipt of (`contract/lock.json`); the receipt fields
# it reads are the same in each. A record of another version is skipped and counted, never guessed.
KNOWN_VERSIONS = (12, 13)
# The most bytes read of one candidate; a larger file is malformed.
READ_LIMIT = 1 << 20
# The most a version number may be to be shown in the output; a larger one is malformed.
_MOST_VERSION = 10**6
_SUFFIX = ".outcome.json"
_MOST_ID = 64
# What a driver or a model may be called to be shown; anything else is reported as unknown.
_IDENTIFIER_CHARACTERS = frozenset(fixed.ID_CHARACTERS + ".")
UNKNOWN = "unknown"

_COUNTS = tokens.COUNTS  # tokens_in, tokens_out, tokens_cached
_GROUPS = (*tokens.PARTS, "framework")  # the receipt's field for each: "<group>_<count>"
_TIME = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})\.[0-9]{3}\+00:00"
)
# The states of a counter, in the order they are shown; a field's own states first.
_COUNTERS = ("value", "none", "cannot_tell", "not_built", "unusable")
_STATE_COUNTER = {
    fixed.NONE: "none",
    fixed.CANNOT_TELL: "cannot_tell",
    fixed.NOT_BUILT: "not_built",
}


# ----------------------------------------------------------------- the bounds


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _days_in(year: int, month: int) -> int:
    if month == 2:
        return 29 if _is_leap(year) else 28
    return 30 if month in (4, 6, 9, 11) else 31


def is_time(text: object) -> bool:
    """Whether the text is a time in the form Shuttle writes (`YYYY-MM-DDTHH:MM:SS.mmm+00:00`,
    UTC) and a real one. Such texts are as wide as each other, so they compare as text."""
    if not isinstance(text, str):
        return False
    found = _TIME.fullmatch(text)
    if found is None:
        return False
    year, month, day, hour, minute, second = (int(part) for part in found.groups())
    return (
        1 <= month <= 12
        and 1 <= day <= _days_in(year, month)
        and hour <= 23
        and minute <= 59
        and second <= 59
    )


def parse_bounds(start: str | None, end: str | None) -> dict[str, Any]:
    """The interval [start, end) of the run's end time, from the two bounds as given (None: not
    given). A bound that is not a real time of the form, or a start after the end, is refused with
    `{"refusal": <one line>}`; otherwise `{"window": {"from": ..., "to": ...}}`."""
    for flag, bound in (("--from", start), ("--to", end)):
        if bound is not None and not is_time(bound):
            return {
                "refusal": f"shuttle: usage: {flag} wants a UTC time written like "
                "2026-01-31T09:30:00.000+00:00"
            }
    if start is not None and end is not None and start > end:
        return {"refusal": "shuttle: usage: --from is after --to, so the interval holds nothing"}
    return {"window": {"from": start, "to": end}}


# ----------------------------------------------------------------- a candidate


def candidate_id(name: str) -> str | None:
    """The request id a folder's name stands for if it is a candidate (`<request-id>.outcome.json`,
    the id 1 to 64 characters of `fixed.ID_CHARACTERS`), else None. Other names (a request, a stop,
    a liveness file, a kept file, a temporary name) are not candidates and count as nothing."""
    if not name.endswith(_SUFFIX):
        return None
    request_id = name.removesuffix(_SUFFIX)
    if not 1 <= len(request_id) <= _MOST_ID:
        return None
    if any(char not in fixed.ID_CHARACTERS for char in request_id):
        return None
    return request_id


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for key, held in pairs:
        if key in found:
            raise ValueError("a key is given twice")
        found[key] = held
    return found


def _no_constant(_: str) -> Any:
    raise ValueError("not a JSON number")


def _decoded(data: bytes) -> object:
    """The JSON of the bytes: UTF-8, whole, no key twice, no NaN or infinity. Raises ValueError (a
    decoding error is one) or RecursionError for anything else."""
    return json.loads(
        data.decode("utf-8"),
        object_pairs_hook=_no_duplicate_keys,
        parse_constant=_no_constant,
    )


def _text_or_none(held: object, allowed: frozenset[str], most: int) -> str | None:
    if isinstance(held, str) and 1 <= len(held) <= most and all(c in allowed for c in held):
        return held
    return None


def _known_name(pair: object) -> str:
    """A driver's or a model's name from its pair: the text when it is a value of the allowed
    characters and at most 64 of them, else `unknown`. The model's text comes from the executor's
    own session file, so it is never shown unchecked."""
    if not isinstance(pair, dict) or pair.get("state") != fixed.VALUE:
        return UNKNOWN
    return _text_or_none(pair.get("value"), _IDENTIFIER_CHARACTERS, 64) or UNKNOWN


def _field(pair: object) -> tuple[str, int | float | None]:
    """A token field's state for the counters and its number when it has one. A pair that is not
    a state and a value, a state that is not on the list, and a value `tokens.usable` rejects are
    `unusable`."""
    if not isinstance(pair, dict) or set(pair) != {"state", "value"}:
        return "unusable", None
    state = pair["state"]
    if state == fixed.VALUE:
        number = tokens.usable({"state": fixed.VALUE, "value": pair["value"]})
        return ("unusable", None) if number is None else ("value", number)
    if isinstance(state, str) and state in _STATE_COUNTER:
        return _STATE_COUNTER[state], None
    return "unusable", None


def _ended_at(execution: Mapping[str, Any]) -> str | None:
    """When the run ended, if the receipt gives a time we can place: a value pair holding text of
    the form; any other reading is no time."""
    pair = execution["ended_at"]
    if isinstance(pair, dict) and pair.get("state") == fixed.VALUE and is_time(pair.get("value")):
        return str(pair["value"])
    return None


def _projection(receipt: object) -> dict[str, Any] | None:
    """What the counts need of a receipt, or None when a group or a field is missing."""
    if not isinstance(receipt, dict):
        return None
    overall, execution = receipt.get("executor_driver"), receipt.get("execution")
    if not isinstance(overall, dict) or not isinstance(execution, dict):
        return None
    # Each group of counts, with the receipt group it is read from and the field's name there.
    sources: dict[str, tuple[dict[str, Any], dict[str, str]]] = {
        "overall": (overall, {count: count for count in _COUNTS}),
        **{
            group: (execution, {count: f"{group}_{count}" for count in _COUNTS})
            for group in _GROUPS
        },
    }
    wanted = [(source, key) for source, names in sources.values() for key in names.values()]
    wanted += [(overall, "executor_driver_name"), (overall, "model"), (execution, "ended_at")]
    if any(key not in source for source, key in wanted):
        return None
    return {
        "driver": _known_name(overall["executor_driver_name"]),
        "model": _known_name(overall["model"]),
        "ended_at": _ended_at(execution),
        "fields": {
            group: {count: _field(source[key]) for count, key in names.items()}
            for group, (source, names) in sources.items()
        },
    }


def read_result(request_id: str, kind: str, data: bytes | None) -> dict[str, Any]:
    """What one candidate came to, from the world's look at it (`kind`: `file`, `missing`,
    `too_big` or `other`; `data`: the bytes of a `file`). One of:
      {"kind": "disappeared"}: it was listed and then not there (the shell also gives this for a
        name it could not open);
      {"kind": "malformed"}: it is not a regular file, is over `READ_LIMIT`, does not decode as
        one whole JSON document, is not an outcome, names another request id than its own name
        does, or lacks a field the counts need;
      {"kind": "unsupported_version", "version": n}: an outcome of a version not in
        `KNOWN_VERSIONS`;
      {"kind": "accepted", ...the projection...}.
    Total: it never raises."""
    if kind == "missing":
        return {"kind": "disappeared"}
    if kind != "file" or data is None:
        return {"kind": "malformed"}
    try:
        return _read(request_id, data)
    except (ValueError, RecursionError, KeyError, TypeError):
        return {"kind": "malformed"}


def _read(request_id: str, data: bytes) -> dict[str, Any]:
    if len(data) > READ_LIMIT:
        return {"kind": "malformed"}
    record = _decoded(data)
    if not isinstance(record, dict):
        return {"kind": "malformed"}
    header = record.get("header")
    if not isinstance(header, dict) or header.get("record_type") != "outcome":
        return {"kind": "malformed"}
    version = header.get("record_version")
    if (
        isinstance(version, bool)
        or not isinstance(version, int)
        or not 0 <= version <= _MOST_VERSION
    ):
        return {"kind": "malformed"}
    if version not in KNOWN_VERSIONS:
        return {"kind": "unsupported_version", "version": version}
    if header.get("request_id") != request_id:
        return {"kind": "malformed"}
    projection = _projection(record.get("receipt"))
    if projection is None:
        return {"kind": "malformed"}
    return {"kind": "accepted", **projection}


# ----------------------------------------------------------------- the totals


def _placed(result: Mapping[str, Any], window: Mapping[str, str | None]) -> str:
    """`inside`, `outside` or `unplaceable` for an accepted result, by its end time and the
    window's half-open interval [from, to). With no bound given every result is inside."""
    start, end = window["from"], window["to"]
    if start is None and end is None:
        return "inside"
    ended = result["ended_at"]
    if ended is None:
        return "unplaceable"
    if (start is not None and ended < start) or (end is not None and ended >= end):
        return "outside"
    return "inside"


def _counter(states: Sequence[tuple[str, int | float | None]]) -> dict[str, Any]:
    """The counters of one token field over runs: how many of each state, and the sum of the
    numbers (null with none: a run with no number is never counted as zero)."""
    counted = {name: 0 for name in _COUNTERS}
    numbers: list[int | float] = []
    for state, number in states:
        counted[state] += 1
        if number is not None:
            numbers.append(number)
    return {**counted, "sum": sum(numbers) if numbers else None}


def _bucket(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The totals of the runs in one bucket: the overall counts, each call part and the framework,
    kept apart."""
    return {
        "runs": len(runs),
        **{
            group: {
                count: _counter([run["fields"][group][count] for run in runs]) for count in _COUNTS
            }
            for group in ("overall", *_GROUPS)
        },
    }


def report(
    results: Sequence[Mapping[str, Any]], window: Mapping[str, str | None]
) -> dict[str, Any]:
    """The whole output, from every candidate's result (`read_result`) and the window
    (`parse_bounds`). Numbers, counters and identifiers only: no path, no instruction text and no
    raw record value."""
    kinds = [result["kind"] for result in results]
    accepted = [result for result in results if result["kind"] == "accepted"]
    placed = [(result, _placed(result, window)) for result in accepted]
    inside = [result for result, where in placed if where == "inside"]
    versions: dict[str, int] = {}
    for result in results:
        if result["kind"] == "unsupported_version":
            versions[str(result["version"])] = versions.get(str(result["version"]), 0) + 1
    pairs = sorted({(run["driver"], run["model"]) for run in inside})
    return {
        "window": dict(window),
        "counts": {
            "candidates": len(results),
            "accepted": len(accepted),
            "unsupported_version": kinds.count("unsupported_version"),
            "malformed": kinds.count("malformed"),
            "disappeared": kinds.count("disappeared"),
            "unplaceable": sum(1 for _, where in placed if where == "unplaceable"),
            "outside_window": sum(1 for _, where in placed if where == "outside"),
        },
        "unsupported_versions": dict(sorted(versions.items(), key=lambda item: int(item[0]))),
        "overall": _bucket(inside),
        "by_driver_model": [
            {
                "driver": driver,
                "model": model,
                **_bucket(
                    [run for run in inside if (run["driver"], run["model"]) == (driver, model)]
                ),
            }
            for driver, model in pairs
        ],
    }
