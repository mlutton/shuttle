"""Gathering what the receipt's anomalies list is made from (`shuttle.core.anomalies` decides).

Recording only: nothing here changes an ending, the statement or another field. It is looked at
once, after the last call: a link met on any path Shuttle reads in the run area is named by that
path (a name the run knows, not the link's own name or target), never followed. One path that
cannot be looked at costs at most its own entry. The same look names each running child of this
process that the scope module did not start, by command line (a read of the process table, which
starts and stops nothing); a table that cannot be read gives no entry. The list reads `cannot
tell` only when nothing could be gathered.
"""

from collections.abc import Mapping
from typing import cast

from shuttle.core import anomalies, run_area
from shuttle.core.shapes import Operations, RunState, StepResult
from shuttle.shell import inside_area, session_record, the_driver


def _read_paths(state: RunState, area: str) -> list[str]:
    """The paths in the run area that Shuttle reads or copies: the statement's and the files the
    driver says its tool leaves."""
    # the statement's path is looked at only once an instruction was sent
    names = (
        []
        if state["raw"].get("statement_location") is None or not state.get("instruction_sent")
        else [run_area.statement_path(area)]
    )
    files, in_area = the_driver.instruction_files(state)
    # the instruction call's files are read only once it was sent, and only when they are in the
    # area (in a run of three calls they are not)
    if state.get("instruction_sent") and in_area:
        names += cast("Mapping[str, str]", files).values()
    return [name for name in names if run_area.folders_above(area, name) is not None]


def _looks(world: Operations, area: str, name: str) -> tuple[list[str], str, bool]:
    """What each folder from the run area down to `name`'s parent looked like, then the name, and
    whether a look could not be made. The walk ends at the first thing that is not a folder (what
    is below it cannot be looked at, and a link there is already the answer), or at a look that
    cannot be made."""
    looks: list[str] = []
    for folder in run_area.folders_above(area, name) or []:
        try:
            looks.append(world.files.look_at(folder)[0])
        except OSError:
            return looks, inside_area.UNLOOKED, True
        if looks[-1] != "folder":
            return looks, "other", False
    try:
        return looks, world.files.look_at(name)[0], False
    except OSError:
        return looks, inside_area.UNLOOKED, True


def gather(state: RunState, statement_left: bool) -> StepResult:
    """The step's result: the list's entries. `statement_left` is whether the first call left a
    file at the statement's path in a run where the closing call gives the statement."""
    area = state.get("run_area")
    world = state["world"]
    reads: list[tuple[str, list[str], str]] = []
    unlooked: list[str] = []
    if area:
        for name in _read_paths(state, area):
            looks, last, failed = _looks(world, area, name)
            reads.append((name[len(area) + 1 :], looks, last))
            if failed and "link" not in looks:
                unlooked.append(name[len(area) + 1 :])
        try:
            links = session_record.links(world, the_driver.of(state["raw"]), area)
        except OSError:  # the way to the record cannot be looked at: it names nothing
            links = []
        reads += [(path, [], "link") for path in links]
    try:
        unscoped = list(world.processes.unscoped_children())
    except Exception:  # the look is only a record: whatever it raises, the other kinds are kept
        unscoped = []
    facts = {
        "reads": reads,
        "unlooked": unlooked,
        "statement_left": statement_left,
        "session_ids": state.get("session_ids"),
        "length_stops": state.get("length_stops", 0),
        "boxes_not_empty": state.get("boxes_not_empty", []),
        "unscoped_children": unscoped,
    }
    return {"anomalies": anomalies.entries(facts)}
