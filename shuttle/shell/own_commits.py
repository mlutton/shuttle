"""Whether the tool made commits in the place, answered by looking at the place itself.

Before the executor starts the commits the place's references and checkout lead to are taken
(`before`); after its boundary was seen empty, and before the closing freeze, the commits the
place reaches that those did not are counted (`after`). Nothing the tool printed or was asked to
run is read: a commit it tried and failed to make leaves no trace in the place. A read that fails
is not a failed run: it leaves the answer "cannot tell".
"""

import contextlib

from shuttle.core import decisions, place
from shuttle.core.shapes import Pair, RunState


def _where(state: RunState) -> tuple[str, dict[str, str]]:
    world, raw = state["world"], state["raw"]
    return (
        world.boundary.resolve(raw["place"]),
        place.git_environment(world.environment.read_variable("PATH")),
    )


def before(state: RunState) -> None:
    """Take where the place's references lead, once the opening fingerprint is taken."""
    state["tips_before"] = None
    with contextlib.suppress(OSError):
        path, environment = _where(state)
        state["tips_before"] = state["world"].git.ref_tips(path, environment)


def after(state: RunState) -> Pair:
    """The receipt's answer, with the count taken only when the stop was confirmed."""
    confirmed = decisions.stop_is_confirmed(state["facts"])
    tips, beyond = state.get("tips_before"), None
    if confirmed and tips is not None:
        with contextlib.suppress(OSError):
            path, environment = _where(state)
            beyond = state["world"].git.commits_beyond(path, environment, tips)
    return place.own_commits(confirmed, tips, beyond)
