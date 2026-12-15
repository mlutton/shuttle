"""The status form's decisions, and what `settle` does with a liveness file whose lock is free.

`python3 -m shuttle status <records folder> <request id>` says whether a run is `running`, `ended` or
`lost`. A run that was killed leaves its request record and a liveness file whose lock nothing
holds; the form then closes it with a late outcome record (`decisions.late_outcome_record`), which
is true and ends nothing. Nothing here touches a file, the clock or the environment: the shell
hands in what it saw and acts on the answer.
"""

import json
from collections.abc import Sequence
from typing import Any

from shuttle.core import stop

RUNNING = "running"
ENDED = "ended"
LOST = "lost"
REFUSED = "refused"
SETTLE = "settle"
LOOK_AGAIN = "look_again"

# What a look at the request record came to.
REQUEST_NONE = "none"  # nothing is at the name
REQUEST_OK = "ok"  # a regular file you own, read as a request record of that id
REQUEST_OTHER = "other"  # anything else there

# What a look at the outcome record came to.
OUTCOME_NONE = "none"
OUTCOME_LOST = "lost"  # ending `execution_failed`, reason `lost`
OUTCOME_ENDED = "ended"  # any other ending
OUTCOME_UNREADABLE = "unreadable"  # there, and not a record that can be read

# What a look at the liveness file came to.
LIVENESS_NONE = "none"
LIVENESS_FILE = "file"  # a regular file the user owns
LIVENESS_OTHER = "other"  # a link, a folder, a pipe, a file of another owner

# What taking the liveness file's lock came to.
LOCK_NOT_TRIED = "not_tried"
LOCK_HELD = "held"  # another process holds it
LOCK_TAKEN = "taken"  # nobody held it; this process holds it now
LOCK_VANISHED = "vanished"  # the file went between the look and the lock
LOCK_CANNOT = "cannot"  # any other failure

_USAGE_LINE = "shuttle: usage: python3 -m shuttle status <records folder> <request id>"


def parse_form(arguments: Sequence[str]) -> dict[str, str]:
    """The status form from the arguments after `status`: a records folder and a request id, and
    nothing else. The result holds `form`, `records_folder` and `request_id`, or a one-line
    `refusal`."""
    if len(arguments) != 2 or any(word.startswith("--") for word in arguments):
        return {"refusal": _USAGE_LINE}
    folder, request_id = arguments
    if stop.check_request_id(request_id) is not None:
        return {
            "refusal": "shuttle: status: the request id must be 1 to 64 characters of letters, "
            "digits, underscore and hyphen; nothing was written"
        }
    return {"form": "status", "records_folder": folder, "request_id": request_id}


def look_at_outcome(kind: str, owned: bool, data: bytes | None) -> str:
    """What the outcome record came to, from the world's look at its name (`kind`, `owned`, as
    `files.look_at` says) and, for a regular file, its bytes (None when over `stop.READ_LIMIT`).

    `OUTCOME_LOST` for a record whose ending is `execution_failed` with reason `lost`,
    `OUTCOME_ENDED` for a record with any other ending, `OUTCOME_UNREADABLE` for anything else
    that is there."""
    if kind == "missing":
        return OUTCOME_NONE
    if kind != "file" or not owned or data is None or len(data) > stop.READ_LIMIT:
        return OUTCOME_UNREADABLE
    try:
        record: Any = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return OUTCOME_UNREADABLE
    receipt = record.get("receipt") if isinstance(record, dict) else None
    group = receipt.get("ending") if isinstance(receipt, dict) else None
    if not isinstance(group, dict):
        return OUTCOME_UNREADABLE
    ending, reason = stop.pair_value(group, "ending"), stop.pair_value(group, "reason")
    if ending is None:  # the reason is `none` for a run that ended by itself
        return OUTCOME_UNREADABLE
    return OUTCOME_LOST if (ending, reason) == ("execution_failed", "lost") else OUTCOME_ENDED


def look_at_request(
    kind: str, owned: bool, data: bytes | None, request_id: str, header_of: Any
) -> str:
    """What the request record came to: `REQUEST_NONE` when nothing is at the name,
    `REQUEST_OK` when it is a regular file the user owns whose bytes are a request record of
    that id (`header_of` is `stop.header_from_request`), `REQUEST_OTHER` for anything else."""
    if kind == "missing":
        return REQUEST_NONE
    if kind != "file" or not owned or data is None:
        return REQUEST_OTHER
    return REQUEST_OK if header_of(data, request_id) is not None else REQUEST_OTHER


def status_answer(outcome: str, request: str, liveness: str, lock: str, looked_twice: bool) -> str:
    """The answer from what was seen, in the order the shell looks: the outcome record, the
    request record, the liveness file, the lock.

    `RUNNING`, `ENDED` and `LOST` are answers. `SETTLE` means the lock was taken: the run is gone,
    and the shell closes it (`settle_action`) and looks at the outcome record again. `LOOK_AGAIN`
    means the liveness file or its lock went after the first look: the shell looks at the outcome
    record once more (the other closer wrote it) and asks again with `looked_twice` true.
    `REFUSED` is any case where the fact cannot be established: a guard that cannot tell refuses."""
    if outcome == OUTCOME_LOST:
        return LOST
    if outcome == OUTCOME_ENDED:
        return ENDED
    if outcome == OUTCOME_UNREADABLE or request != REQUEST_OK or liveness == LIVENESS_OTHER:
        return REFUSED
    if liveness == LIVENESS_NONE or lock == LOCK_VANISHED:
        return REFUSED if looked_twice else LOOK_AGAIN
    if lock == LOCK_HELD:
        return RUNNING
    if lock == LOCK_TAKEN:
        return SETTLE
    return REFUSED


REMOVE = "remove_liveness"
CLOSE = "close_lost"
LEFT = "left"


def settle_action(request: str, outcome_there: bool) -> str:
    """What `settle` does with a liveness file whose lock it holds: remove the file when an outcome
    record is there or there is no request record (a run killed before its claim), write the late
    outcome record and then remove the file when there is a request record and no outcome, and
    leave a request record that is not this id's alone."""
    if outcome_there or request == REQUEST_NONE:
        return REMOVE
    if request == REQUEST_OK:
        return CLOSE
    return LEFT


def exit_code(answer: str) -> int:
    """Each answer exits 0; a refusal is the shell's own exit 1."""
    return 0 if answer in (RUNNING, ENDED, LOST) else 1
