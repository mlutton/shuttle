"""A bound on the time of one phase of a run, so a hang in it cannot stop the outcome record.

A phase that passes its limit is left behind, not stopped: nothing here can stop a thread. What
makes it harmless is that it is given a copy of the run's state and a world whose operations
refuse once the limit has passed, so when it wakes later it reaches nothing: no file, no process,
no part of the run's state. A phase that finishes within its limit has its copy folded back into
the run's own state, and an error it raises goes up as it would have without the bound.
"""

from collections.abc import Callable
from typing import Any, cast

from shuttle.core import decisions
from shuttle.core.shapes import LimitPassed, Operations, RunState


class _Gate:
    def __init__(self) -> None:
        self.closed = False

    def is_closed(self) -> bool:
        return self.closed


def within(
    world: Operations, phase: str, work: Callable[[Operations], Any]
) -> tuple[bool, Any, float]:
    """Run `work(world)` within the phase's limit: (finished, its value, the limit in seconds).

    `work` is given a world whose operations refuse once the limit has passed. An error it
    raises comes out here as that error.
    """
    seconds = decisions.phase_limit_seconds(phase)
    gate = _Gate()
    gated = world.limits.gated(
        world, gate.is_closed
    )  # made now: a late finish asks the world for nothing
    finished, value = world.limits.within(seconds, lambda: work(gated))
    if not finished:
        gate.closed = True
    return finished, value, seconds


def _copy(value: Any) -> Any:
    """A copy of plain containers, all the way down; anything else is shared."""
    if type(value) is dict:
        return {key: _copy(item) for key, item in value.items()}
    if type(value) is list:
        return [_copy(item) for item in value]
    if type(value) is set:
        return {_copy(item) for item in value}
    return value


def _fold(original: Any, changed: Any) -> None:
    """Make `original` hold what `changed` holds, in place, so what points at it still sees it."""
    if type(original) is dict and type(changed) is dict:
        for key in [k for k in original if k not in changed]:
            del original[key]
        for key, item in changed.items():
            if (
                key in original
                and type(original[key]) is type(item)
                and type(item) in (dict, list, set)
            ):
                _fold(original[key], item)
            else:
                original[key] = item
    elif type(original) is list and type(changed) is list:
        original[:] = changed
    elif type(original) is set and type(changed) is set:
        original.clear()
        original.update(changed)


def step(phase: str, run_step: Callable[[RunState], None]) -> Callable[[RunState], None]:
    """`run_step` bounded by the phase's limit.

    The step runs on a copy of the state, with the gated world in place of the world. Within its
    limit, whatever it did to the copy (an error it raises included) is folded into the run's
    state. Past it, nothing is, and `LimitPassed` is raised for the step's guard to read as any
    other error of the step.
    """

    def bounded(state: RunState) -> None:
        copy = cast(RunState, _copy(dict(state)))

        def work(world: Operations) -> None:
            copy["world"] = world
            run_step(copy)

        def keep() -> None:
            copy["world"] = state["world"]
            _fold(state, copy)

        try:
            finished, _, seconds = within(state["world"], phase, work)
        except BaseException:
            keep()
            raise
        if not finished:
            raise LimitPassed(
                f"the {phase.replace('_', ' ')} did not finish within {seconds:g} seconds"
            )
        keep()

    return bounded
