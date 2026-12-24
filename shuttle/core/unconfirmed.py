"""What a receipt may say of a file that a call may still be writing.

A look that found nothing, or a shape read from a file, says nothing lasting while a process may
still change the file, so it reads "cannot tell". What was found and kept, and what was seen,
stays as it is. A kept-file or statement result here is a step result: a key left out reads
"cannot tell" and an empty text reads "none".
"""

from collections.abc import Mapping, Sequence

from shuttle.core import fixed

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
