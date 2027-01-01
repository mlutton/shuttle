"""Whether anything under the coding tools' folders in the place changed during a run.

A look (`ToolFolderLook`) is what the world found at one moment: every entry under a folder, file or
link of one of `TOOL_FOLDERS`, at any depth, and what the links there lead to inside the place.
Everything here is a decision over plain data; the looking is the world's.
"""

from collections.abc import Mapping, Sequence

from shuttle.core import pairs, steps
from shuttle.core.drivers.interface import TOOL_FOLDERS
from shuttle.core.refusals import inside_folder
from shuttle.core.shapes import JsonValue, Pair, ToolFolderLook

LOOK = "look"
PASS = "pass"
UNKNOWN = "unknown"


def link_target(place: str, end: str, complete: bool, there: bool) -> tuple[str, str]:
    """What to do about a link under one of the folders, from what following it found: `end` is
    where it leads, `complete` is whether all of it could be followed, `there` is whether anything
    is at `end`. `place` is resolved.

    (`LOOK`, the path below the place, "" for the place itself) for a target inside the place;
    (`PASS`, "") for one that is not looked at and leaves the look whole (outside the place, in the
    place's top `.git`, or missing: making it is then a change); (`UNKNOWN`, "") for a link that
    could not be followed, which leaves the look not whole."""
    if not complete:
        return UNKNOWN, ""
    inside = inside_folder(end, place) and not inside_folder(end, f"{place.rstrip('/')}/.git")
    if not inside or not there:
        return PASS, ""
    return LOOK, end[len(place) :].lstrip("/")


def _names(path: str, looks: Sequence[ToolFolderLook]) -> set[str]:
    """The folder names a path counts for: the ones on its own way, and the ones that have a link
    leading to it."""
    found = set(path.split("/")).intersection(TOOL_FOLDERS)
    for look in looks:
        found.update(look["linked"].get(path, ()))
    return found


def changed(first: ToolFolderLook | None, second: ToolFolderLook | None, stopped: bool) -> Pair:
    """The receipt's `tool_folders_changed`: the sorted names under which something differs between
    the two looks. "none" when both looks agree, or no first look was tried; "cannot tell" when a
    look is missing or not whole, or something that could write the place was not seen to stop."""
    if first is None:
        return pairs.none()
    if second is None or not (first["whole"] and second["whole"] and stopped):
        return pairs.cannot_tell()
    before, after = first["entries"], second["entries"]
    names: set[str] = set()
    for path in before.keys() | after.keys():
        if before.get(path) != after.get(path):
            names |= _names(path, (first, second))
    changed_under: list[JsonValue] = [*sorted(names)]
    return pairs.value(changed_under) if names else pairs.none()


def stopped(facts: Mapping[str, object], boxes_not_empty: Sequence[str]) -> bool:
    """Whether everything that could write the place was seen to have stopped: for a run that
    reached the stop step, as `steps.stop_is_confirmed` says; before that, no box was listed as
    not seen empty."""
    if "stop" in facts:
        return steps.stop_is_confirmed(facts)
    return not boxes_not_empty
