"""What each part of a run cost in tokens, from the tool's running totals.

A tool that keeps a session reports a running total of it: what a call's own event stream gives at
its end is the session's total up to then. A part's figure is the difference between the total at
the end of its call's stream and the one at the end of the call before it (nothing, for the first
call). A pure table over the totals; the shell reads each stream and the receipt's fields are
named here.
"""

import math
from collections.abc import Mapping

from shuttle.core import fixed, pairs
from shuttle.core.shapes import Pair

# The three counts, as the driver's own fields name them, and the part's field for each.
COUNTS = ("tokens_in", "tokens_out", "tokens_cached")
# The parts in the order their calls are made; the framework is the setup and the closing call.
PARTS = ("setup", "instruction", "closing")
FRAMEWORK_PARTS = ("setup", "closing")
FIELDS = tuple(f"{part}_{count}" for part in (*PARTS, "framework") for count in COUNTS)


def _number(total: Pair | None) -> int | float | None:
    """The total when it is a number that can be subtracted: a whole or finite number that is not
    negative. Anything else (missing, unreadable, no turn finished) is None."""
    if total is None or total["state"] != fixed.VALUE:
        return None
    held = total["value"]
    if isinstance(held, bool) or not isinstance(held, int | float):
        return None
    return held if math.isfinite(held) and held >= 0 else None


def _difference(now: int | float | None, before: int | float | None) -> Pair:
    if now is None or before is None or now < before:
        return pairs.cannot_tell()
    return pairs.value(now - before)


def part_figures(totals: Mapping[str, Pair | None]) -> dict[str, Pair]:
    """One count's figure for each part (`PARTS`) and for the framework. `totals` gives, for each
    part, the pair the end of its call's stream gave, or None when the part did not run.

    A part that ran reads its difference from the call before it that ran; it is `cannot tell`
    when either total is missing or unreadable, not finite, or when the total went down. A part
    that did not run reads `none`. The framework is the setup and closing figures added; `none`
    when neither ran, and `cannot tell` when one that ran cannot be told."""
    figures: dict[str, Pair] = {}
    before: int | float | None = 0
    for part in PARTS:
        total = totals.get(part)
        if total is None:
            figures[part] = pairs.none()
            continue
        now = _number(total)
        figures[part] = _difference(now, before)
        before = now
    ran = [_number(figures[part]) for part in FRAMEWORK_PARTS if totals.get(part) is not None]
    if not ran:
        figures["framework"] = pairs.none()
    elif any(held is None for held in ran):
        figures["framework"] = pairs.cannot_tell()
    else:
        figures["framework"] = pairs.value(sum(held for held in ran if held is not None))
    return figures


def receipt_fields(totals: Mapping[str, Mapping[str, Pair] | None]) -> dict[str, Pair]:
    """Every part's receipt field (`FIELDS`). `totals` gives for each part that ran the pair of
    each count its call's stream ended on; a part missing from it did not run."""
    fields: dict[str, Pair] = {}
    for count in COUNTS:
        figures = part_figures(
            {part: None if held is None else held[count] for part, held in totals.items()}
        )
        for part, figure in figures.items():
            fields[f"{part}_{count}"] = figure
    return fields


def session_total(instruction: Pair, closing: Pair | None) -> Pair:
    """One count of the session's total, for the receipt's existing token fields, from the total the
    instruction call's stream ended on and the closing call's (None when no closing call was made).

    No closing call: the instruction's, as it was read. A closing call made: its total when it is a
    number that can be subtracted and has not gone down from the instruction's (a total the
    instruction's cannot be compared with is taken as it stands); otherwise `cannot tell`, never the
    instruction's, since the true total is then unknown. Where every part is known the parts of
    `part_figures` add up to this."""
    if closing is None:
        return instruction
    now, before = _number(closing), _number(instruction)
    if now is None or (before is not None and now < before):
        return pairs.cannot_tell()
    return pairs.value(now)
