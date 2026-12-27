"""What a receipt may say of a file that a call may still be writing.

A look that found nothing, or a shape read from a file, says nothing lasting while a process may
still change the file, so it reads "cannot tell". What was found and kept, and what was seen,
stays as it is. A kept-file or statement result here is a step result: a key left out reads
"cannot tell" and an empty text reads "none".
"""

from collections.abc import Mapping, Sequence

from shuttle.core import fixed, pairs, parts
from shuttle.core.shapes import Pair

# The boxes of the calls of the executor. A gate or a freeze runs none of it.
CALL_BOXES = ("setup", "instruction", "closing")


def may_still_be_writing(facts: Mapping[str, object], boxes_not_empty: Sequence[str]) -> bool:
    """Whether a call's process may still be writing: the instruction call's wait failed, or a
    call's box was not seen empty."""
    return facts.get("wait") == "error" or any(box in boxes_not_empty for box in CALL_BOXES)


def kept(result: Mapping[str, object], writing: bool, looked: Sequence[str]) -> dict[str, object]:
    """A kept-file result: while `writing`, "none" is left out for each name in `looked`, those
    that came from a look at a file the call may write. A "none" known without a look stays."""
    return {
        name: held
        for name, held in result.items()
        if not (writing and name in looked and held == "")
    }


def statement(result: Mapping[str, object], writing: bool) -> dict[str, object]:
    """A statement result: while `writing`, its shape cannot be told and "none" is left out; the
    kept copy's hash and location stay."""
    return {
        name: held
        for name, held in kept(result, writing, tuple(result)).items()
        if not (writing and name == "statement_state")
    }


def answer(held: str, writing: bool) -> str:
    """A part's answer: while `writing`, "no_answer" cannot be told."""
    return fixed.CANNOT_TELL if writing and held == "no_answer" else held


def everything_stopped(confirmed: Pair, listed: Sequence[str], seen_empty: Sequence[str]) -> Pair:
    """The receipt's `everything_stopped`, from the stop confirmation's pair. With no
    confirmation, a listed box keeps it from reading "none": False for a box that was not seen
    empty, "cannot tell" when every listed box is one of `seen_empty`."""
    if confirmed["state"] != fixed.NONE or not listed:
        return confirmed
    if any(box not in seen_empty for box in listed):
        return pairs.value(False)
    return pairs.cannot_tell()


def failed_setup_part(
    part: Mapping[str, object], start_asked: bool, judged: bool, unseen: bool
) -> dict[str, object]:
    """The setup part of a setup step that failed, from the record the step left. A call whose
    start was asked for was made, whether or not a record of it was, and a reply that was not
    judged was not "no_answer"."""
    if start_asked and not part["asked"]:
        return parts.part_record(True, None, fixed.CANNOT_TELL, fixed.CANNOT_TELL, None)
    if start_asked and not judged:
        return {**part, "answer": fixed.CANNOT_TELL}
    return {**part, "answer": answer(str(part["answer"]), unseen)}


def closing_asked(part_asked: bool, start_asked: bool) -> bool:
    """A step that failed after it asked for the closing call's start recorded no part, so either
    fact alone says the call was asked for."""
    return part_asked or start_asked


def closing_reply_lost(start_asked: bool, part_recorded: bool, reply_read: bool) -> bool:
    """Whether a closing call's start was asked for and the step failed before anything read its
    reply."""
    return start_asked and not part_recorded and not reply_read


def setup_reply_untold(
    start_asked: bool, ended: str | None, cause: str | None, answer: str
) -> bool:
    """Whether a missing setup reply file leaves it untold that there was a reply. `ended` and
    `cause` are what the step saw of the call's end, None when it never learned them. There was
    none to read where the call was never asked for, passed its limit or failed by itself; a call
    that ended by itself had none only when its reply was judged and held no answer."""
    if not start_asked or ended == "limit_passed":
        return False
    if ended == "failed" and cause == "exited":
        return False
    return not (ended == "by_itself" and answer == "no_answer")


def closing_reply_untold(
    start_asked: bool, ended: str | None, cause: str | None, found: str | None
) -> bool:
    """Whether it cannot be told that the closing call had no reply. `found` is what the driver
    found in the call's event stream ("none", "replied" or "unreadable"), None when it was not
    read. A reply that was read is kept and judged, so nothing about it is untold; otherwise the
    rule is the setup call's (`setup_reply_untold`)."""
    answer = "no_answer" if found == "none" else fixed.CANNOT_TELL
    return found != "replied" and setup_reply_untold(start_asked, ended, cause, answer)


def closing_answer_untold(start_asked: bool, ended: str | None, cause: str | None) -> bool:
    """Whether a part's answer cannot be told, for the closing call and the setup call alike: the
    call did not end by itself, so nothing was read of its reply, and it is untold that it had
    none."""
    return ended != "by_itself" and closing_reply_untold(start_asked, ended, cause, None)


def setup_check_states(
    states: Mapping[str, tuple[str, str]], start_asked: bool, ended: str | None, cause: str | None
) -> dict[str, tuple[str, str]]:
    """Each asked readiness check's (state, why): "cannot tell" where it is untold that the setup
    call had no reply (`closing_answer_untold`), since neither its reply nor its event stream was
    read for a check; otherwise the pairs given."""
    if not closing_answer_untold(start_asked, ended, cause):
        return dict(states)
    unread = (fixed.CANNOT_TELL, "how the setup call ended was not read")
    return {check: unread for check in states}


def with_the_sent_text(
    result: Mapping[str, object], sent: Mapping[str, object] | None
) -> dict[str, object]:
    """A kept-files result with what the keeping of the instruction's sent text found laid over
    it. `sent` is None where keeping it was never tried, and empty where it was tried and nothing
    is held, which leaves the key out."""
    if sent is None:
        return dict(result)
    rest = {name: held for name, held in result.items() if name != "instruction_sent_kept"}
    return {**rest, **sent}


def end_field(held: object, began: bool, end_read: bool) -> Pair:
    """A receipt field about how the instruction call ended. `began` is whether there was
    something whose end the field describes; where its end was not read, holding nothing does not
    say there is nothing."""
    if held == fixed.CANNOT_TELL or (held is None and began and not end_read):
        return pairs.cannot_tell()
    return pairs.observed(held)


def kept_after_a_failure(noted: Mapping[str, object], shape_hash: str) -> dict[str, object]:
    """The kept-files result of a step that failed: the files noted as kept, and the statement
    shape's hash, which comes from the request. A key left out reads "cannot tell", so an entry
    that holds nothing is left out."""
    found = {name: held for name, held in noted.items() if held}
    return {**found, "statement_shape_hash": shape_hash}


def statement_unlooked(launched: bool, finished: bool, to_come: bool, found: bool) -> bool:
    """Whether "no statement" cannot be told: the step that notes the reply was owed (the program
    was launched) and did not finish, the statement was to come in that reply, and nothing was
    found."""
    return launched and not finished and to_come and not found
