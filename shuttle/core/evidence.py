"""The executor's own output, kept: what is kept, under what name, and how a failure reads.

A run keeps three files unedited beside the statement, in the records folder the
executor cannot see: what the executor wrote to its standard output and to its standard error,
and the final message the driver's tool left (a driver whose tool leaves none keeps none). It
keeps a fourth, the tool's session record, when exactly one regular file is where the driver says
the tool writes it. Nothing is scrubbed: a kept file holds whatever the executor printed.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Final, Literal

# The three kept files, by what each is. A kind names the receipt field (`<kind>_kept`) and, with
# its underscores made dashes, the kept file (`<request id>.<kind>.kept`).
KINDS: Final = ("standard_output", "standard_error", "final_message")
# What a run that asks the session a second time (shuttle.core.parts) keeps besides, named for its
# part as the receipt's field and the kept file are (`closing_final_message_kept`,
# `<id>.closing-final-message.kept`): the text each call was sent (`instruction_sent`,
# `closing_sent`) and the closing call's own output, from the private folder it was made in.
# What a call before the closing call (setup or instruction: which is not known) left at the path a statement is written at, in a run that asks twice:
# it is not the statement (the closing call's reply is), and it is kept so it is not lost.
LEFT_STATEMENT: Final = "instruction_statement_file"

# The key of a driver's `output_files` that says where the tool leaves each kind.
SOURCE_KEYS: Final = {
    "standard_output": "standard_output",
    "standard_error": "standard_error",
    "final_message": "last_message",
}


def kept_name(request_id: str, kind: str) -> str:
    """The name of the kept file, beside the records. A request id holds no dot, so no record's
    name (`<id>.<kind>.json`) can be this one."""
    return f"{request_id}.{kind.replace('_', '-')}.kept"


def field_name(kind: str) -> str:
    return f"{kind}_kept"


Step = Literal["copy", "none", "cannot_tell"]


def what_to_do(kind: str, named: bool, look: str) -> Step:
    """What the step does for one kept file, from what looking at its name found.

    `look` is what `look_at` of the file operations says: "missing", "file", "folder", "link" (to
    anything) or "other" (a pipe, a device, a socket).

    "none" means looked, and there is nothing: the driver has no such file (`named` False), or the
    tool did not write its final message. A standard output or standard error file was made new
    for the executor before it started, so one that is missing now was removed, and output may
    have been written and cannot be shown: "cannot tell". So is anything but a regular file at the
    name (a link is never followed), since something is there that was not kept.
    """
    if not named:
        return "none"
    if look == "file":
        return "copy"
    if look == "missing" and (kind.endswith("final_message") or kind == LEFT_STATEMENT):
        return "none"
    return "cannot_tell"


# The kind of the session record, which is kept under `kept_name` like the others. Its receipt field
# is `session_file_kept_at`, so it is not one of `KINDS`.
SESSION_FILE: Final = "session_file"

# What the shell saw below a folder: each name looked at, with what it found there ("file", "folder",
# "link", "other" or "missing", as `look_at` says; a name gone since the listing reads as an odd
# thing) and what it saw below that name (nothing unless it was a folder the way leads through).
type Seen = Mapping[str, tuple[str, Seen]]


def on_the_way(levels: Sequence[str], depth: int, name: str) -> bool:
    """Whether `name`, found at `depth` below the run area, is a name the way to the session record
    goes through. `levels` is the driver's `session_record_path`: a pattern for each name from the
    run area down to the record, the last for the record itself. Names that are not on the way are
    never looked at."""
    return depth < len(levels) and re.fullmatch(levels[depth], name) is not None


def _records_below(
    levels: Sequence[str], depth: int, seen: Seen, way: tuple[str, ...]
) -> tuple[list[tuple[str, ...]], bool]:
    """(the regular files at the end of the way, whether anything on the way is not a plain folder
    or, at the end, not a regular file). A name that is not on the way is not looked at."""
    files: list[tuple[str, ...]] = []
    odd = False
    for name, (look, below) in seen.items():
        if not on_the_way(levels, depth, name):
            continue
        if depth == len(levels) - 1:
            if look == "file":
                files.append((*way, name))
            else:
                odd = True
        elif look == "folder":
            more, wrong = _records_below(levels, depth + 1, below, (*way, name))
            files += more
            odd = odd or wrong
        else:
            odd = True
    return files, odd


def links_on_the_way(levels: Sequence[str], seen: Seen, depth: int = 0) -> list[tuple[str, ...]]:
    """The names, from the run area down, of each link `seen` shows on the driver's way to the
    session record (folders are followed only when they are real folders). A name that is not on
    the way is not looked at, so it is never named."""
    found: list[tuple[str, ...]] = []
    for name, (look, below) in seen.items():
        if not on_the_way(levels, depth, name):
            continue
        if look == "link":
            found.append((name,))
        elif look == "folder":
            found += [(name, *rest) for rest in links_on_the_way(levels, below, depth + 1)]
    return found


def known_way(levels: Sequence[str], names: Sequence[str]) -> tuple[str, ...]:
    """The part of `names` (the way to a link, from `links_on_the_way`) that the driver's own
    patterns spell out whole: the names the run knows, never one the tool chose. A level that
    only matches a name (a year, say) ends the part."""
    known: list[str] = []
    for level, name in zip(levels, names, strict=False):
        spelled = re.sub(r"\\(.)", r"\1", level)
        if re.escape(spelled) != level or spelled != name:
            break
        known.append(name)
    return tuple(known)


def which_session_record(levels: Sequence[str], seen: Seen) -> tuple[Step, tuple[str, ...]]:
    """What the step does for the session record, and the names from the run area down to the file
    when it is "copy". The same decision says which file the driver reads and which file is kept.

    "copy" is exactly one regular file at the end of the way. "none" is nothing at the end of it:
    the way is not there, or no folder on it holds the file. "cannot_tell" is anything else: several
    files (the newest is never picked), or a link, a pipe, a device or a socket anywhere on the way
    (a link is never followed), or a file where a folder is expected, or a folder or other thing
    where the file is expected.
    """
    files, odd = _records_below(levels, 0, seen, ())
    if odd or len(files) > 1:
        return "cannot_tell", ()
    return ("copy", files[0]) if files else ("none", ())
