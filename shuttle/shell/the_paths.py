"""What the shell finds of the paths an executor could redirect: the caller's PATH, and whether a
path the document names passes through the place. What to make of it is the core's
(shuttle.core.boundary.host_path, shuttle.core.refusals.passes_through).
"""

from collections.abc import Mapping
from typing import Any

from shuttle.core import boundary, refusals
from shuttle.core import place as git_place
from shuttle.core.shapes import Operations


def resolved_place(world: Operations, raw: object) -> str | None:
    """The place the document names, resolved, or None when it names none that can be looked at."""
    path = raw.get("place") if isinstance(raw, Mapping) else None
    if not isinstance(path, str) or not git_place.usable_place(path):
        return None
    return world.boundary.resolve(path)


def narrow_path(world: Operations, raw: object) -> str | None:
    """Make this process's PATH the one for what is started outside the box, and return the
    caller's own, which the box and the look for the executor's program are given. It is done
    before the first program is started."""
    caller = world.environment.read_variable("PATH")
    followed = {
        entry: world.files.follow(entry)
        for entry in (caller or "").split(":")
        if entry.startswith("/")
    }
    world.environment.use_path(boundary.host_path(caller, followed, resolved_place(world, raw)))
    return caller


def real_path_when_through_place(
    world: Operations, raw: Mapping[str, Any], path: str
) -> str | None:
    """Where `path` really leads, when it passes through the place; else None."""
    place = resolved_place(world, raw)
    if place is None:
        return None
    followed = world.files.follow(path)
    return followed["end"] if refusals.passes_through(followed, place) else None
