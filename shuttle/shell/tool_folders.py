"""The two looks at the coding tools' folders in the place, each bounded in time.

The first is taken before any call of the executor, the second once no call that could write the
place is left. Neither can fail a run: a look that raises or passes its limit is a look not made
whole, and only the receipt's `tool_folders_changed` says so. What the looks mean is
`shuttle.core.tool_folders`'s to say.
"""

from shuttle.core import fixed, tool_folders
from shuttle.core.drivers.interface import TOOL_FOLDERS
from shuttle.core.shapes import Operations, RunState, ToolFolderLook
from shuttle.shell import bounded


def _look(state: RunState) -> ToolFolderLook:
    place = state["reach"]["place"]

    def work(world: Operations) -> ToolFolderLook:
        return world.files.look_tool_folders(
            place,
            TOOL_FOLDERS,
            fixed.TOOL_FOLDERS_MOST_ENTRIES,
            fixed.TOOL_FOLDERS_MOST_BYTES,
            tool_folders.link_target,
        )

    not_whole: ToolFolderLook = {"whole": False, "entries": {}, "linked": {}}
    try:
        finished, found, _ = bounded.within(state["world"], "tool_folders", work)
    except BaseException:  # whatever the look raises: it could not be made
        return not_whole
    return found if finished else not_whole


def first_look(state: RunState) -> None:
    """Before the first call of the executor; the fact is what makes the second look owed."""
    state["facts"]["tool_folders_looked"] = True
    state["tool_folders_before"] = _look(state)


def step(state: RunState) -> None:
    """The second look."""
    state["tool_folders_after"] = _look(state)
