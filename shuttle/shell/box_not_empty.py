"""A box that was not seen empty, recorded the same way at every site that runs a scope.

The run keeps one list of the boxes that were not seen empty (`boxes_not_empty` in its state, which
the receipt's anomalies list is made from), and this module is the one place that writes to it. A
site finishes its scope through `finish`, so a scope whose stop raised (and so gave no answer) is
recorded as one that was not seen empty, as one that was read and not found empty is. What it means
for the run is the site's: a call's or a freeze's box not seen empty ends the run with its stop not
confirmed (`end_the_run`), a gate's box is only listed (`list_it`) and the gate stays a failed gate.
"""

from shuttle.core import boundary
from shuttle.core.shapes import RunState
from shuttle.shell import scoped_run


def list_it(state: RunState, site: str) -> None:
    """Name the site among the boxes not seen empty, once."""
    boxes = state.setdefault("boxes_not_empty", [])
    if site not in boxes:
        boxes.append(site)


def end_the_run(state: RunState, site: str, error: str | None = None) -> None:
    """The site's box was not seen empty and something may still be writing the place: list it and
    make the run's stop not confirmed, with the one sentence for it (it replaces the line an
    earlier failed step left: the sentence says the place is not to be trusted)."""
    list_it(state, site)
    state["facts"]["stop"] = "not_confirmed"
    state["problems"]["stop_not_confirmed"] = boundary.not_seen_empty_line(site, error)
    confirmation = state["stand_ins"].get("stop_confirmation")
    if isinstance(confirmation, dict):
        confirmation["everything_stopped"] = False


def finish(state: RunState, scope: scoped_run.ScopeId, site: str) -> scoped_run.Ended:
    """Finish the run's scope and record its box as not seen empty when it was not: whether
    `finish` answered that or raised before it could. The exception goes on."""
    scopes: scoped_run.Scopes = state["scopes"]
    try:
        ended = scopes.finish(scope)
    except BaseException as error:
        try:
            unseen = scopes.not_seen_empty(scope)
        except scoped_run.ScopeMisuse:  # a scope the run did not issue was never stopped
            unseen = True
        if unseen:
            end_the_run(state, site, type(error).__name__)
        raise
    if not ended.empty:
        end_the_run(state, site)
    return ended
