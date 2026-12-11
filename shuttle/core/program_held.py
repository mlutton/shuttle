"""Whether the program a call is about to start is still the file the check looked at.

The check looked up the program once: the path it was found at, the file that path led to, and that
file's identity (`shuttle.world.files.identity`). Gates, a setup call and an earlier call run before
a later call, and any of them may have put another file where the program was. At the start of each
call the shell looks again, from the found path, and this module judges the two looks. Nothing here
looks at a file or the clock.

A call starts only when everything matches and every part was read: the same path once links are
followed (a link put back to where it led is the same), and the same identity. Anything else is
refused: another file, the same file changed, a path that leads elsewhere, and a part that could not
be read at the look or now. Two unread identities are not the same.

What this does not see is a change after the look at a call's start and before the program is
executed, an interpreter, and what a wrapper goes on to start.
"""

from shuttle.core.shapes import ProgramLook

DIFFERS = "differs"
UNKNOWN = "unknown"


def refusal(
    held: ProgramLook | None, leads_to_now: str | None, identity_now: str | None
) -> str | None:
    """None when the call may start, else why not: `DIFFERS` (both looks were read and they are not
    the same) or `UNKNOWN` (a part could not be read, at the check or now)."""
    if held is None or not held["returned"] or held["found_at"] is None:
        return UNKNOWN
    if held["resolves_to"] is None or held["identity"] is None:
        return UNKNOWN
    if leads_to_now is None or identity_now is None:
        return UNKNOWN
    if leads_to_now != held["resolves_to"] or identity_now != held["identity"]:
        return DIFFERS
    return None


def line(program: str | None, why: str) -> str:
    """The reason text of a run whose call was not started because of `refusal`'s answer."""
    named = "the program" if program is None else f"the program at {program!r}"
    if why == DIFFERS:
        said = "is not the file the check looked at"
    else:
        said = "could not be looked at again, or was not looked at by the check"
    return f"{named} {said}; nothing of the call was made or sent; run again with a new request id"
