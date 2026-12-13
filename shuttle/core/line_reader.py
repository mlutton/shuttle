"""Reading one line of a tool's output as one JSON object, with the limits named once.

A tool's output is text the tool chose, so a line may be anything: cut short, nested very deep,
full of very long numbers, written in another encoding or with a key twice. `read_object` gives
back the line's object or `None`; it never raises, and a driver reads `None` as a line that is
not an object (its fields then read `cannot tell`). Every driver reads its lines through this
one function, so the limits below are the same for all of them and a new driver inherits them.

It refuses, beyond what JSON itself refuses: a line over `LINE_LIMIT` bytes, one that is not
strict UTF-8 or that starts with a byte order mark (a UTF-16 or UTF-32 line would otherwise be
detected and read), one nested more than `MOST_DEPTH` levels, one with an integer of more than
`MOST_NUMBER_DIGITS` digits, and one with a key twice in an object. It does not refuse `NaN`,
`Infinity`, a number too large for a float or half a surrogate pair: a driver keeps such a
value out of a field itself, and refusing the whole line would make its other fields unreadable.
"""

import json
import re
from typing import Any

# The longest line (bytes) the files layer hands over whole; a longer one arrives cut.
LINE_LIMIT = 1 << 20
# The deepest a line may nest, `{}` being 1. The deepest line in the saved real output is 11.
MOST_DEPTH = 64
# The most digits an integer may have (a leading minus not counted): Python's own default limit,
# held here so that `PYTHONINTMAXSTRDIGITS` does not change what a line is read as.
MOST_NUMBER_DIGITS = 4300

_PIECE = 600
_BOM = "\ufeff"
# A string (to its end, or the line's end when it has none) or a bracket: nothing else in a
# line changes its depth. Linear in the line's length, whatever it holds.
_STRING_OR_BRACKET = re.compile(r'(?s)"[^"\\]*(?:\\.[^"\\]*)*"?|[\[\]{}]')


def _too_deep(text: str) -> bool:
    """Whether the brackets outside strings nest more than `MOST_DEPTH` levels at any point."""
    depth = 0
    for found in _STRING_OR_BRACKET.finditer(text):
        bracket = found.group()
        if bracket in "[{":
            depth += 1
            if depth > MOST_DEPTH:
                return True
        elif bracket in "]}":
            depth -= 1
    return False


def _whole_number(digits: str) -> int:
    """The integer, read in pieces under the lowest limit Python allows on turning text into an
    integer (640 digits), so that no setting of the interpreter changes the answer."""
    if len(digits.lstrip("-")) > MOST_NUMBER_DIGITS:
        raise ValueError("an integer of too many digits")
    magnitude = 0
    body = digits.lstrip("-")
    for start in range(0, len(body), _PIECE):
        piece = body[start : start + _PIECE]
        magnitude = magnitude * 10 ** len(piece) + int(piece)
    return -magnitude if digits.startswith("-") else magnitude


def _each_key_once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    held = dict(pairs)
    if len(held) != len(pairs):
        raise ValueError("a key twice")
    return held


def read_object(line: bytes) -> dict[str, Any] | None:
    """The one JSON object the line holds, or `None` when it holds anything else or breaks a limit."""
    if len(line) > LINE_LIMIT:
        return None
    try:
        text = line.decode("utf-8")
        if text.startswith(_BOM) or _too_deep(text):
            return None
        held = json.loads(text, parse_int=_whole_number, object_pairs_hook=_each_key_once)
    except (ValueError, RecursionError):
        return None
    return held if isinstance(held, dict) else None
