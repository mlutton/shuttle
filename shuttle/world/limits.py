"""A bound on time: the real set."""

import dataclasses
import threading
from collections.abc import Callable
from typing import Any

from shuttle.core.shapes import LimitPassed, LimitsOperations, Operations


def within(seconds: float, function: Callable[[], Any]) -> tuple[bool, Any]:
    """Run `function` in a thread of its own and wait for it at most `seconds`.

    The thread is a daemon: one that is still running when the limit passes is left alone and
    never keeps the process from ending. Whatever the function raises, an interrupt or an exit
    included, is carried here and raised here; a thread that cannot be started is an error to
    the caller, not a pass.
    """
    outcome: dict[str, Any] = {}

    def work() -> None:
        try:
            outcome["value"] = function()
        except BaseException as error:  # carried to the caller, whatever it is
            outcome["error"] = error

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(seconds)
    if worker.is_alive():
        return False, None
    if "error" in outcome:
        raise outcome["error"]
    return True, outcome.get("value")


def _guard(operation: Any, closed: Callable[[], bool]) -> Any:
    if not callable(operation):
        return operation

    def guarded(*arguments: Any, **keywords: Any) -> Any:
        if closed():
            raise LimitPassed("the limit of this phase has passed")
        return operation(*arguments, **keywords)

    return guarded


def gated(world: Operations, closed: Callable[[], bool]) -> Operations:
    """The same operations, each of which refuses once `closed()` is true."""
    groups = {}
    for group_field in dataclasses.fields(world):
        group = getattr(world, group_field.name)
        groups[group_field.name] = type(group)(
            **{f.name: _guard(getattr(group, f.name), closed) for f in dataclasses.fields(group)}
        )
    return Operations(**groups)


LIMITS = LimitsOperations(gated=gated, within=within)
