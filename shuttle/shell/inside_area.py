"""Looking at a name inside the run area without following a link on the way.

An executor's box has the run area writable, so after it has run any folder in the area may have
been replaced by a link. Whatever Shuttle reads or copies from the area afterwards (outside the box,
and only while no executor process exists) is first looked at here: every folder from the area down
must be a real folder (`shuttle.core.run_area.reached_plainly` decides), and the name itself is
looked at by `look_at`, which never follows a link. Looking never raises for anything an executor
can leave in the area: what cannot be looked at is not reached.
"""

from shuttle.core import run_area
from shuttle.core.shapes import Operations


def look(world: Operations, area: str, name: str) -> str:
    """ "missing", "file", "folder", "link" or "other" for `name` below `area`, as `look_at` says,
    but "other" (never "file") when a link or anything but a folder is on the way."""
    above = run_area.folders_above(area, name)
    if above is None:
        return "other"
    looks: list[str] = []
    try:
        for folder in above:
            looks.append(world.files.look_at(folder)[0])
            if looks[-1] != "folder":  # nothing below it can be looked at, and it is not reached
                return run_area.reached_plainly(looks, "other")
        return run_area.reached_plainly(looks, world.files.look_at(name)[0])
    except OSError:  # a look that cannot be made (a file where a folder was expected, a folder
        return "other"  # that cannot be searched): the name is not reached, which never raises
