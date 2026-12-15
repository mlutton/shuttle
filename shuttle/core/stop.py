"""The stop form's decisions, and the stop record a run looks for.

`python3 -m shuttle stop` puts a stop record beside a request record and waits for the run's
outcome record to say the run took notice. Nothing here touches a file, the clock or the
environment: the shell hands in what it saw and the times it read, and acts on the answer.

A stop record asks for what a signal asks for and kills nothing itself. The run decides when it
sees one, through `cause`.
"""

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from shuttle.core import fixed
from shuttle.core.shapes import RecordHeader, StopRecord

MOST_REASON = 500
MOST_ID = 64
DEFAULT_WAIT_SECONDS = 60
MOST_WAIT_SECONDS = 3600
POLL_SECONDS = 0.2
# The most bytes read of an outcome record; a larger file is not read as a record.
READ_LIMIT = 1 << 20

STOPPED = "stopped"
ALREADY_ENDED = "already_ended"
NOT_ACKNOWLEDGED = "not_acknowledged"
EXIT_CODES = {STOPPED: 0, ALREADY_ENDED: 2, NOT_ACKNOWLEDGED: 3}

# What a look at the outcome record came to.
NO_OUTCOME = "none"
TOOK_NOTICE = "took_notice"
ENDED_OTHERWISE = "ended_otherwise"

_WAIT = re.compile(r"(0|[1-9][0-9]*)")
_USAGE_LINE = (
    "shuttle: usage: python3 -m shuttle stop <records folder> <request id> <reason> "
    "[--wait <seconds>]"
)
_HEADER_FIELDS = (
    "record_id",
    "record_type",
    "time",
    "request_id",
    "thread",
    "round",
    "parent_session",
    "asked_by",
    "ticket",
    "kind",
    "executor_name",
    "record_version",
)


# ------------------------------------------------------------------ the command line


def check_request_id(request_id: str) -> str | None:
    """The refusal for a request id that is not 1 to 64 characters of `fixed.ID_CHARACTERS`."""
    if 1 <= len(request_id) <= MOST_ID and all(c in fixed.ID_CHARACTERS for c in request_id):
        return None
    return (
        "shuttle: stop: the request id must be 1 to 64 characters of letters, digits, "
        "underscore and hyphen; nothing was written"
    )


def check_reason(reason: str) -> str | None:
    """The refusal for a reason that is empty, over `MOST_REASON` characters or holds a control
    character."""
    if reason and len(reason) <= MOST_REASON and not any(_is_control(c) for c in reason):
        return None
    return (
        f"shuttle: stop: the reason must be 1 to {MOST_REASON} characters with no control "
        "character; nothing was written"
    )


def _is_control(character: str) -> bool:
    # the C0 and C1 controls, and a lone surrogate (what an argument that was not valid text
    # becomes): none of them belongs in a reason that is written to a record and read back
    return character < " " or "\x7f" <= character <= "\x9f" or "\ud800" <= character <= "\udfff"


def parse_wait(text: str) -> int | None:
    """Seconds from the text of `--wait`: decimal digits only, no sign, space or leading zero (`0`
    itself is allowed), at most `MOST_WAIT_SECONDS`. None for any other text."""
    if _WAIT.fullmatch(text) is None:
        return None
    seconds = int(text)
    return seconds if seconds <= MOST_WAIT_SECONDS else None


def parse_form(arguments: Sequence[str]) -> dict[str, str]:
    """The stop form from the arguments after `stop`: a records folder, a request id and a reason,
    and `--wait <seconds>` at most once, in any order. Any other word that starts with `--` is
    refused, a reason too. The result holds `records_folder`, `request_id`, `reason` and
    `wait_seconds` (as text), or a one-line `refusal`."""
    words: list[str] = []
    wait: str | None = None
    at = 0
    while at < len(arguments):
        word = arguments[at]
        if word == "--wait":
            if wait is not None or at + 1 >= len(arguments):
                return {"refusal": _USAGE_LINE}
            wait = arguments[at + 1]
            at += 2
            continue
        if word.startswith("--"):
            return {"refusal": _USAGE_LINE}
        words.append(word)
        at += 1
    if len(words) != 3:
        return {"refusal": _USAGE_LINE}
    seconds = DEFAULT_WAIT_SECONDS if wait is None else parse_wait(wait)
    if seconds is None:
        return {
            "refusal": "shuttle: stop: --wait must be whole seconds from 0 to "
            f"{MOST_WAIT_SECONDS}, digits only; nothing was written"
        }
    folder, request_id, reason = words
    refusal = check_request_id(request_id) or check_reason(reason)
    if refusal:
        return {"refusal": refusal}
    return {
        "form": "stop",
        "records_folder": folder,
        "request_id": request_id,
        "reason": reason,
        "wait_seconds": str(seconds),
    }


# ------------------------------------------------------------------ the stop record


def header_from_request(data: bytes | None, request_id: str) -> RecordHeader | None:
    """The request record's header, when the bytes are a request record of that id with every
    header field; None for anything else, so a stop is never written beside a record that cannot
    be read."""
    if data is None:
        return None
    try:
        record: Any = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    header = record.get("header") if isinstance(record, dict) else None
    if not isinstance(header, dict) or set(header) != set(_HEADER_FIELDS):
        return None
    if header["record_type"] != "request" or header["request_id"] != request_id:
        return None
    found: RecordHeader = {**header}  # type: ignore[typeddict-item]
    return found


def stop_record(request_header: RecordHeader, record_id: str, time: str, reason: str) -> StopRecord:
    """The stop record: the request record's header with its own type, a new id and the time (the
    record version stays the request's), and the reason."""
    return {
        "header": {**request_header, "record_type": "stop", "record_id": record_id, "time": time},
        "reason": reason,
    }


# ------------------------------------------------------------------ the answer


def _pair_value(receipt: Mapping[str, Any], field: str) -> object:
    held = receipt.get(field)
    if isinstance(held, dict) and held.get("state") == fixed.VALUE:
        return held.get("value")
    return None


def look_at_outcome(kind: str, owned: bool, data: bytes | None) -> str:
    """What the outcome record came to, from the world's look at its name (`kind`, `owned`, as
    `files.look_at` says) and, for a regular file, its bytes (None when over `READ_LIMIT`).

    `NO_OUTCOME` when nothing is at the name. `TOOK_NOTICE` when the record's ending is
    `stopped_from_outside` with reason `stop_record`, or `could_not_start` with reason `stopped`.
    `ENDED_OTHERWISE` for any other ending, and for anything there that cannot be read as a
    record: the run ended before it saw the stop.
    """
    if kind == "missing":
        return NO_OUTCOME
    if kind != "file" or not owned or data is None or len(data) > READ_LIMIT:
        return ENDED_OTHERWISE
    try:
        record: Any = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return ENDED_OTHERWISE
    receipt = record.get("receipt") if isinstance(record, dict) else None
    if not isinstance(receipt, dict):
        return ENDED_OTHERWISE
    group = receipt.get("ending")
    if not isinstance(group, dict):
        return ENDED_OTHERWISE
    ending, reason = _pair_value(group, "ending"), _pair_value(group, "reason")
    if (ending, reason) in (
        ("stopped_from_outside", "stop_record"),
        ("could_not_start", "stopped"),
    ):
        return TOOK_NOTICE
    return ENDED_OTHERWISE


def answer_at_call(look: str) -> str | None:
    """The answer when an outcome record is there before anything is written: `already_ended`,
    whatever it holds. None when there is none, and the stop record is written."""
    return None if look == NO_OUTCOME else ALREADY_ENDED


def answer_while_waiting(look: str, elapsed_seconds: float, wait_seconds: int) -> str | None:
    """The answer after one look at the outcome record, or None to sleep `POLL_SECONDS` and look
    again. A record that took notice is `stopped`; any other record is `already_ended`; none by the
    bound is `not_acknowledged`. The elapsed time is the steady clock's, read by the shell."""
    if look == TOOK_NOTICE:
        return STOPPED
    if look == ENDED_OTHERWISE:
        return ALREADY_ENDED
    if elapsed_seconds >= wait_seconds:
        return NOT_ACKNOWLEDGED
    return None


# ------------------------------------------------------------------ the run's side


def must_look(latched: str | None, signal_name: str | None, id_claim: object) -> bool:
    """Whether the run looks for a stop record now: only when no cause is known yet and the
    request id is claimed, so no look is made at a path before the claim's refusal, and none
    before a header exists."""
    return latched is None and not signal_name and id_claim == "ok"


def cause(latched: str | None, signal_name: str | None, stop_record_seen: bool) -> str | None:
    """Why the run is to stop, the first cause seen: `signal` or `stop_record`, or None. A cause
    once known stays, so a stop record taken away by hand later changes nothing."""
    if latched is not None:
        return latched
    if signal_name:
        return "signal"
    if stop_record_seen:
        return "stop_record"
    return None
