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


# The largest count that is used. A count above it is not a token count a tool gave, and a bigger
# whole number does not survive a sum with a decimal one; it is read as not usable.
MOST = 2**53


def usable(total: Pair | None) -> int | float | None:
    """What a total gives for arithmetic, or None when it gives none: the pair holds a value that
    is a whole or decimal number (never a boolean, text, a list or an object), finite, not
    negative and not above `MOST`. Every rule here (a part's figure, the framework's, the
    session's total) uses this one reading, and none of them raises for any value."""
    if total is None or total["state"] != fixed.VALUE:
        return None
    held = total["value"]
    if isinstance(held, bool) or not isinstance(held, int | float):
        return None
    if isinstance(held, float) and not math.isfinite(held):
        return None
    return held if 0 <= held <= MOST else None


def part_figures(totals: Mapping[str, Pair | None]) -> dict[str, Pair]:
    """One count's figure for each part (`PARTS`) and for the framework. `totals` gives, for each
    part, the pair the end of its call's stream gave, or None when the part did not run.

    A part that ran reads its difference from the call before it that ran (from nothing, for the
    first) only when both totals are usable and the later is not below the earlier. Once a total
    is not usable or went down, it and every part measured after it read `cannot tell`: they are
    measured from a number that is not the session's. A part that did not run reads `none`. The
    framework is the setup and closing figures added; `none` when neither ran, and `cannot tell`
    when one that ran cannot be told."""
    figures: dict[str, Pair] = {}
    before: int | float | None = 0
    for part in PARTS:
        total = totals.get(part)
        if total is None:
            figures[part] = pairs.none()
            continue
        now = usable(total)
        if before is None or now is None or now < before:
            figures[part], before = pairs.cannot_tell(), None
        else:
            figures[part], before = pairs.value(now - before), now
    ran = [usable(figures[part]) for part in FRAMEWORK_PARTS if totals.get(part) is not None]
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


def session_total(totals: Mapping[str, Pair | None]) -> Pair:
    """One count of the session's total, for the receipt's existing token fields. `totals` is as
    for `part_figures`.

    The last call that ran gives it: its total when it is usable and not below any usable total
    before it; otherwise `cannot tell`, never an earlier call's, since the true total is then
    unknown. A total before it that is not usable does not stop the last call's from being the
    session's. A run of one call has nothing to be compared with and reads as the driver read it
    (nothing is checked), and no call at all reads `none`. Where every part is known the parts of
    `part_figures` add up to this."""
    ran = [(part, totals[part]) for part in PARTS if totals.get(part) is not None]
    if not ran:
        return pairs.none()
    last = ran[-1][1]
    if len(ran) == 1 and last is not None:
        return last
    now = usable(last)
    earlier = [usable(held) for _, held in ran[:-1]]
    if now is None or any(held is not None and held > now for held in earlier):
        return pairs.cannot_tell()
    return pairs.value(now)
