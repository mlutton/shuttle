"""What a site asks the scope module to run, as plain data, and the command each kind of run
becomes.

A run is the part of a scoped process that is the site's own: the tool's command, its limit and
its environment. The scope module (`shuttle.shell.scoped_run`) builds the command of the scope
around it with `scope_command`, makes the world calls that start it and decides nothing about the
answer. Every function here is pure; nothing is read or started.

Only the gate and the freezes are runs so far. The calls that start a tool in the box (the
instruction call, the setup call and the closing call) are still started by a launch function
their site hands the scope module; that is temporary, until a run for them is added here.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from shuttle.core import boundary, place


@dataclass(frozen=True)
class GateRun:
    """A gate: `command` is the gate's command and its arguments. `report` is the descriptor of
    the gate's report: the scope module opens it, at its own position in the start, so a site
    leaves it None."""

    limit_seconds: float
    command: tuple[str, ...]
    environment: Mapping[str, str]
    report: int | None = None


@dataclass(frozen=True)
class FreezeRun:
    """A freeze of the place. `place` is the place as the document names it: the scope module
    resolves it, at its own position in the start, and `scope_command` takes the resolved one."""

    limit_seconds: float
    place: str
    opening: str
    request_id: str
    environment: Mapping[str, str]


def scope_command(name: str, run: GateRun | FreezeRun) -> list[str]:
    """The command that starts `run` in the scope called `name`. A GateRun whose report was not
    opened is a ValueError, and so is a FreezeRun with an opening that is not a commit id; any
    other kind of run is a TypeError, since no command is known for it."""
    if isinstance(run, GateRun):
        if run.report is None:
            raise ValueError("the gate's report was not opened")
        return boundary.gate_argv(name, float(run.limit_seconds), list(run.command), run.report)
    if isinstance(run, FreezeRun):
        return place.freeze_argv(
            name, float(run.limit_seconds), run.place, run.opening, run.request_id
        )
    raise TypeError(f"no command is known for {type(run).__name__}")
