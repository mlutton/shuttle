"""Gathering what the receipt's anomalies list is made from (`shuttle.core.anomalies` decides).

Recording only: nothing here changes an ending, the statement or another field, and a failure to
look at any of it leaves the list `cannot tell` and nothing else. It is looked at once, after the
last call, when no executor process exists: a link met on any path Shuttle reads in the run area is
named by the path as the area holds it now, never followed.
"""

from collections.abc import Mapping
from typing import cast

from shuttle.core import anomalies, run_area
from shuttle.core.shapes import RunState, StepResult
from shuttle.shell import session_record, the_driver


def _read_paths(state: RunState, area: str) -> list[str]:
    """The paths in the run area that Shuttle reads or copies: the statement's, the files the
    driver says its tool leaves, and the session record's way."""
    driver = the_driver.of(state["raw"])
    names = (
        [] if state["raw"].get("statement_location") is None else [run_area.statement_path(area)]
    )
    names += cast("Mapping[str, str]", driver.output_files(area)).values()
    return [name for name in names if run_area.folders_above(area, name) is not None]


def gather(state: RunState, statement_left: bool) -> StepResult:
    """The step's result: the list's entries. `statement_left` is whether the first call left a
    file at the statement's path in a run where the closing call gives the statement."""
    area = state.get("run_area")
    world = state["world"]
    reads: list[tuple[str, list[str], str]] = []
    if area:
        for name in _read_paths(state, area):
            above = run_area.folders_above(area, name) or []
            looks = [world.files.look_at(folder)[0] for folder in above]
            reads.append((name[len(area) + 1 :], looks, world.files.look_at(name)[0]))
        for path in session_record.links(world, the_driver.of(state["raw"]), area):
            reads.append((path, [], "link"))
    facts = {
        "reads": reads,
        "statement_left": statement_left,
        "session_ids": state.get("session_ids"),
        "boxes_not_empty": state.get("boxes_not_empty", []),
    }
    return {"anomalies": anomalies.entries(facts)}
