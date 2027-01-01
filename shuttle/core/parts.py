"""The parts of a run: how the statement is asked for, whether a closing call is made, and what
each part's record says. Pure tables over plain facts; the shell gathers the facts.

A run of a kind that takes a setup call and a closing call, on a driver that can resume a session,
makes three calls in one session: a setup call (the rules of the run and its readiness checks), the
instruction (the caller's text alone), then (after the place is frozen) a closing call whose reply
is the statement. A kind that takes only a closing call makes the last two, and any other run makes
one call, as before. The closing call is skipped only when the session cannot be asked; an
instruction that failed by itself does not skip it.
"""

from collections.abc import Mapping, Sequence

from shuttle.core import fixed
from shuttle.core.shapes import SessionIdFacts

CLOSING_CALL = "closing_call"
SINGLE_CALL = "single_call"


def how_the_statement_is_asked(
    expects_statement: bool, takes_closing_call: bool, driver_resumes: bool
) -> str:
    """ "closing_call", "single_call", or "" (none) for a kind that expects no statement."""
    if not expects_statement:
        return ""
    return CLOSING_CALL if takes_closing_call and driver_resumes else SINGLE_CALL


# What the instruction's wait ended on, to why the closing call is not made.
_NOT_ASKED_AFTER_WAIT = {
    "stop_record": "stopped",
    "signal": "stopped",
    "time_limit": "limit_passed",
    "memory_limit": "limit_passed",
}


def closing_decision(facts: Mapping[str, object]) -> tuple[bool, str | None]:
    """(whether the closing call is made, why not). The first row that applies wins.

    Facts: takes_closing_call and driver_resumes (booleans); wait, the instruction's wait
    ("exited", "time_limit", "memory_limit", "stop_record", "signal", "error"); stop and
    closing_freeze ("confirmed"/"ok" when seen so); stop_signal_seen; vendor_limit_reached (True,
    False or None when the tool did not say); session_id (text or None, from the instruction
    call's own output); program_confirmed (True when the file the call would start is the one the
    check looked at, `shuttle.core.program_held`). A fact that is missing does not hold.
    """
    if not facts.get("takes_closing_call"):
        return False, "kind_without_closing_call"
    if not facts.get("driver_resumes"):
        return False, "driver_cannot_resume"
    wait = facts.get("wait")
    if facts.get("stop_signal_seen") or wait in ("stop_record", "signal"):
        return False, "stopped"
    if isinstance(wait, str) and wait in _NOT_ASKED_AFTER_WAIT:
        return False, _NOT_ASKED_AFTER_WAIT[wait]
    if wait != "exited" or facts.get("stop") != "confirmed" or facts.get("closing_freeze") != "ok":
        return False, "place_not_frozen"
    if facts.get("vendor_limit_reached") is True:
        return False, "vendor_limit_reached"
    session = facts.get("session_id")
    if not isinstance(session, str) or not session:
        return False, "no_session_id"
    if facts.get("program_confirmed") is not True:
        return False, "program_not_confirmed"
    return True, None


def setup_decision(checks: Sequence[str] | None, driver_resumes: bool) -> tuple[bool, str | None]:
    """(whether the run opens with a setup call, why not). `checks` are the readiness checks the
    kind's data names (None or none: the kind has no setup call). The setup call is the first call
    of a session the instruction and the closing call resume, so a driver that cannot resume has
    none."""
    if not checks:
        return False, "kind_without_setup_call"
    if not driver_resumes:
        return False, "driver_cannot_resume"
    return True, None


def merged_session_ids(
    setup: SessionIdFacts, instruction: SessionIdFacts, setup_id: str, instruction_id: object
) -> SessionIdFacts:
    """What the two calls' event streams said about the session id, for the anomalies list: the
    lines that named one, summed, and whether any two named different ids (the setup call's id
    and the one the instruction call's stream names count too) or one was not shaped like the
    tool's ids. The instruction call resumes the setup call's session, so its stream naming
    another id is itself odd."""
    other = isinstance(instruction_id, str) and instruction_id != setup_id
    return {
        "named": setup["named"] + instruction["named"],
        "differ": setup["differ"] or instruction["differ"] or other,
        "unshaped": setup["unshaped"] or instruction["unshaped"],
    }


def how_a_call_ended(
    cause: str | None,
    exit_code: int | None,
    started: bool = True,
    end_read: bool = True,
    empty: bool = True,
) -> str:
    """How one call ended, from what the wait and the scope said and the tool's exit code. An exit
    that is not 0 is a failure of the call, never of the run's ending. A call whose scope was
    never seen to start (`started` false) did not end by itself, whatever its tool's exit code:
    only its limit or a signal still read as they were seen. "cannot tell" where the end was not
    read."""
    if not empty:
        return fixed.CANNOT_TELL
    if cause in ("time_limit", "memory_limit"):
        return "limit_passed"
    if cause in ("stop_record", "signal"):
        return "stopped"
    if cause != "exited" or not end_read:
        return fixed.CANNOT_TELL
    if exit_code == 0 and started:
        return "by_itself"
    return "failed"


# What the closing call's own folder holds besides what the driver names (shuttle.shell.closing_call
# makes it, in the records folder, and nothing else ever writes there): the text it is sent, and the
# reply read from its event stream, kept as the bytes the statement is judged from.
SENT_NAME = "sent.txt"
# A second copy of that text, made from the run's own bytes and never handed to the call (it holds
# the other file open as its standard input, and a process can reopen what it holds): it is the one
# kept as the record of what was sent.
SENT_RECORD_NAME = "sent-record.txt"
REPLY_NAME = "reply.json"


def sent_path(folder: str) -> str:
    return f"{folder}/{SENT_NAME}"


def reply_path(folder: str) -> str:
    return f"{folder}/{REPLY_NAME}"


def closing_answer(reply: str | None, statement_state: str | None) -> str:
    """The closing part's answer state. `reply` is what the driver found in the call's event
    stream: "replied", "none" or "unreadable" (a line cut for its length or not whole where the
    reply would be, so nothing is guessed). A reply is judged by the statement's shape; one whose
    shape could not be judged is "cannot tell"."""
    if reply == "unreadable":
        return "unreadable"
    if reply != "replied":
        return "no_answer"
    if statement_state in ("right_shape", "wrong_shape"):
        return statement_state
    return fixed.CANNOT_TELL


def output_reply_to_keep(
    launched: bool, seen_empty: bool, look: str, found: str | None, saved: bool
) -> str:
    if not launched:
        return "none"
    if not seen_empty or look != "file":
        return "cannot tell"
    if found == "none":
        return "none"
    return "copy" if found == "replied" and saved else "cannot tell"


def instruction_reply_unknown(in_area: bool, launch: object, found: str | None) -> bool:
    """Whether what the instruction call replied cannot be told, so the part's answer and the kept
    final message read "cannot tell". `found` is what the driver said of the call's whole event
    stream: "replied" (and the reply was written whole), "none" or "unreadable"; it is None when the
    stream was not read, the reply could not be written, or the call's box was not seen empty.
    Anything but "replied" and "none" cannot be told: a reply not known whole must not stand as
    the caller's answer."""
    return not in_area and launch == "ok" and found not in ("replied", "none")


# The keys of a part's record on the receipt, each with the type of its value (a word the
# contract's generator reads) and whether every record has it. A key a call adds is added with
# `add_to_part`, which refuses a name not here, so the published shape cannot miss a key.
PART_FIELDS: dict[str, tuple[str, bool]] = {
    "asked": ("boolean", True),
    "reason": ("text or null", True),  # why the call was not made
    "ended": ("call ending or null", True),
    "answer": ("text", True),
    "seconds": ("number or null", True),
    "checks": ("check states", False),  # the setup call: each readiness check and how it went
    "not_asked": ("check reasons", False),  # the setup call: why a check was not asked
    "reply": ("text", False),  # the closing call: what the call's event stream held
}


def part_record(
    asked: bool, reason: str | None, ended: str | None, answer: str, seconds: float | None
) -> dict[str, object]:
    """One part's record on the receipt. `reason` is why it was not asked, null when it was."""
    required = [name for name, (_, always) in PART_FIELDS.items() if always]
    return dict(zip(required, (asked, reason, ended, answer, seconds), strict=True))


def add_to_part(record: dict[str, object], key: str, value: object) -> None:
    """Add a key the call alone knows to its part's record; the key must be in `PART_FIELDS`."""
    if key not in PART_FIELDS or PART_FIELDS[key][1]:
        raise KeyError(f"{key} is not a key a call adds to its part's record")
    record[key] = value
