"""Finding the tool's session record in the run area, once, for the two steps that use it.

The step that observes reads the record to fill the receipt's driver group, and the step that moves
kept files keeps it. Both ask here, and the first to ask looks: the answer is held in the run's
state, so the file read and the file kept are the same name by one decision
(`shuttle.core.evidence.which_session_record`). Looking is the world's `list_names` and `look_at`,
which never follow a link, and only names the driver's path goes through are looked at. The later
read for the driver (`read_lines`) opens that name and may follow a link put there after the
decision, and the copy refuses one: the same name is not a guarantee of the same file.
"""

from shuttle.core import evidence
from shuttle.core.drivers.interface import Driver
from shuttle.core.shapes import Operations, RunState
from shuttle.shell import the_driver


def _seen(world: Operations, levels: tuple[str, ...], folder: str, depth: int) -> evidence.Seen:
    """What is below `folder` (found at `depth` - 1) on the driver's way."""
    seen: dict[str, tuple[str, evidence.Seen]] = {}
    for name in world.files.list_names(folder, ""):
        if not evidence.on_the_way(levels, depth, name):
            continue
        path = f"{folder}/{name}"
        look = world.files.look_at(path)[0]
        below = (
            _seen(world, levels, path, depth + 1)
            if look == "folder" and depth + 1 < len(levels)
            else {}
        )
        seen[name] = (look, below)
    return seen


def find(world: Operations, driver: Driver, area: str | None) -> tuple[evidence.Step, str]:
    """What to do for the session record, and where it is when that is "copy". A run with no area,
    or a driver that names no place, has none; a failure to look cannot be told."""
    levels = driver.session_record_path()
    if levels is None or not area:
        return "none", ""
    try:
        todo, names = evidence.which_session_record(levels, _seen(world, levels, area, 0))
    except Exception:  # a failure to look never changes the run's ending
        return "cannot_tell", ""
    return todo, "/".join([area, *names]) if todo == "copy" else ""


def links(world: Operations, driver: Driver, area: str) -> list[str]:
    """Where a link was met on the way to the session record, as looking at the names the driver's
    path goes through finds them, named only as far as the driver's own patterns spell the way out
    (never by a name the tool chose); none for a driver with no path. The path is relative to the
    run area."""
    levels = driver.session_record_path()
    if levels is None:
        return []
    found = evidence.links_on_the_way(levels, _seen(world, levels, area, 0))
    return ["/".join(known) for names in found if (known := evidence.known_way(levels, names))]


def of(state: RunState) -> tuple[evidence.Step, str]:
    """The run's answer, looked for the first time it is asked."""
    held = state.get("session_record")
    if held is None:
        area = state.get("run_area")
        held = find(state["world"], the_driver.of(state["raw"]), area)
        state["session_record"] = held
    return held
