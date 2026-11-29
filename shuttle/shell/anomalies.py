"""Gathering what the receipt's anomalies list is made from (`shuttle.core.anomalies` decides).

Recording only: nothing here changes an ending, the statement or another field. It is looked at
once, after the last call: a link met on any path Shuttle reads in the run area is named by that
path (a name the run knows, not the link's own name or target), never followed. One path that
cannot be looked at costs at most its own entry; the list reads `cannot tell` only when nothing
could be gathered.
"""

from collections.abc import Mapping
from typing import cast

from shuttle.core import anomalies, run_area
from shuttle.core.shapes import Operations, RunState, StepResult
from shuttle.shell import session_record, the_driver

UNLOOKED = "unlooked"  # a look that could not be made: not a link, and nothing more is known


def _read_paths(state: RunState, area: str) -> list[str]:
    """The paths in the run area that Shuttle reads or copies: the statement's and the files the
    driver says its tool leaves."""
    driver = the_driver.of(state["raw"])
    names = (
        [] if state["raw"].get("statement_location") is None else [run_area.statement_path(area)]
    )
    names += cast("Mapping[str, str]", driver.output_files(area)).values()
    return [name for name in names if run_area.folders_above(area, name) is not None]


def _looks(world: Operations, area: str, name: str) -> tuple[list[str], str]:
    """What each folder from the run area down to `name`'s parent looked like, then the name. The
    walk ends at the first thing that is not a folder (what is below it cannot be looked at, and a
    link there is already the answer), or at a look that cannot be made."""
    looks: list[str] = []
    for folder in run_area.folders_above(area, name) or []:
        try:
            looks.append(world.files.look_at(folder)[0])
        except OSError:
            return [*looks, UNLOOKED], UNLOOKED
        if looks[-1] != "folder":
            return looks, UNLOOKED
    try:
        return looks, world.files.look_at(name)[0]
    except OSError:
        return looks, UNLOOKED


def gather(state: RunState, statement_left: bool) -> StepResult:
    """The step's result: the list's entries. `statement_left` is whether the first call left a
    file at the statement's path in a run where the closing call gives the statement."""
    area = state.get("run_area")
    world = state["world"]
    reads: list[tuple[str, list[str], str]] = []
    if area:
        for name in _read_paths(state, area):
            looks, last = _looks(world, area, name)
            reads.append((name[len(area) + 1 :], looks, last))
        try:
            links = session_record.links(world, the_driver.of(state["raw"]), area)
        except OSError:  # the way to the record cannot be looked at: it names nothing
            links = []
        reads += [(path, [], "link") for path in links]
    facts = {
        "reads": reads,
        "statement_left": statement_left,
        "session_ids": state.get("session_ids"),
        "boxes_not_empty": state.get("boxes_not_empty", []),
    }
    return {"anomalies": anomalies.entries(facts)}
