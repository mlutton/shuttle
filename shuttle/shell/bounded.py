"""A bound on the time of one phase of a run, so a hang in it cannot stop the outcome record.

A phase that passes its limit is left behind, not stopped: nothing here can stop a thread. What
makes it harmless is that it is given a copy of the run's state, a world whose operations refuse
once the limit has passed, and streams that drop what is written once it has, so when it wakes
later it reaches nothing: no file, no process, no part of the run's state, no output. A phase that
finishes within its limit has what it changed in its copy, and only that, put into the run's own
state (a signal that came while it ran is not undone), and an error it raises goes up as it would
have without the bound.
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


class _Sink:
    """A stream of the run that takes no more once the gate is closed."""

    def __init__(self, stream: Any, gate: _Gate) -> None:
        self.stream, self.gate = stream, gate

    def write(self, text: str) -> int:
        return 0 if self.gate.closed else int(self.stream.write(text))

    def flush(self) -> None:
        if not self.gate.closed:
            self.stream.flush()


def within(
    world: Operations, phase: str, work: Callable[[Operations], Any], gate: _Gate | None = None
) -> tuple[bool, Any, float]:
    """Run `work(world)` within the phase's limit: (finished, its value, the limit in seconds).

    `work` is given a world whose operations refuse once the limit has passed. An error it
    raises comes out here as that error.
    """
    seconds = decisions.phase_limit_seconds(phase)
    gate = gate or _Gate()
    gated = world.limits.gated(
        world, gate.is_closed
    )  # made now: a late finish asks the world for nothing
    finished, value = world.limits.within(seconds, lambda: work(gated))
    if not finished:
        gate.closed = True
    return finished, value, seconds


def _copy(value: Any, seen: list[tuple[Any, Any]]) -> Any:
    """A copy of plain containers, all the way down, each shared one copied once; anything else
    is shared. `seen` holds the pairs of an original and its copy made so far."""
    if type(value) not in (dict, list, set):
        return value
    for original, copied in seen:
        if original is value:
            return copied
    if type(value) is dict:
        new_dict: dict[Any, Any] = {}
        seen.append((value, new_dict))
        for key, item in value.items():
            new_dict[key] = _copy(item, seen)
        return new_dict
    if type(value) is list:
        new_list: list[Any] = []
        seen.append((value, new_list))
        new_list.extend(_copy(item, seen) for item in value)
        return new_list
    new_set = set(value)
    seen.append((value, new_set))
    return new_set


def _apply(target: Any, before: Any, after: Any) -> None:
    """Put into `target`, in place, what changed between `before` and `after`, and nothing else,
    so what points at `target` still sees it and a change made elsewhere meanwhile stays."""
    if type(target) is dict and type(before) is dict and type(after) is dict:
        for key in [k for k in before if k not in after]:
            target.pop(key, None)
        for key, item in after.items():
            if key in before and (item is before[key] or item == before[key]):
                continue
            if (
                key in before
                and key in target
                and type(item) in (dict, list, set)
                and type(target[key]) is type(item) is type(before[key])
            ):
                _apply(target[key], before[key], item)
            else:
                target[key] = item
    elif type(target) is list and type(after) is list:
        target[:] = after
    elif type(target) is set and type(after) is set:
        target.clear()
        target.update(after)


def step(phase: str, run_step: Callable[[RunState], None]) -> Callable[[RunState], None]:
    """`run_step` bounded by the phase's limit.

    The step runs on a copy of the state, with the gated world and gated streams in place of the
    run's. Within its limit, what it changed in the copy (an error it raises included) is put
    into the run's state. Past it, nothing is, and `LimitPassed` is raised for the step's guard
    to read as any other error of the step.
    """

    def bounded(state: RunState) -> None:
        before = cast(RunState, _copy(dict(state), []))
        copy = cast(RunState, _copy(dict(state), []))
        gate = _Gate()

        def work(world: Operations) -> None:
            copy["world"] = world
            copy["out"] = cast(Any, _Sink(state["out"], gate))
            copy["err"] = cast(Any, _Sink(state["err"], gate))
            run_step(copy)

        def keep() -> None:
            copy["world"], copy["out"], copy["err"] = state["world"], state["out"], state["err"]
            _apply(state, before, copy)

        try:
            finished, _, seconds = within(state["world"], phase, work, gate)
        except BaseException:
            keep()
            raise
        if not finished:
            raise LimitPassed(
                f"the {phase.replace('_', ' ')} did not finish within {seconds:g} seconds"
            )
        keep()

    return bounded
