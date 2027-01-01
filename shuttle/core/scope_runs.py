"""What a site asks the scope module to run, as plain data, and the command each kind of run
becomes.

A run is the part of a scoped process that is the site's own: the tool's command, its limit and
its environment. The scope module (`shuttle.shell.scoped_run`) builds the command of the scope
around it with `scope_command`, makes the world calls that start it and decides nothing about the
answer. Every function here is pure; nothing is read or started.

The gate, the freezes and the calls that start a tool in the box (the instruction call, the setup
call and the closing call) are the runs there are.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from shuttle.core import boundary, place, relay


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
class BoxCall:
    """A call of a tool in the box, for the instruction call, the setup call and the closing call.
    `tool_argv` is the tool's own command, which the box command is built around, not the scope's
    command. `report` is the descriptor of the box's status report, which the site opened before it
    handed the call over. `input_from`, `output_to` and `error_to` are the paths the tool's
    standard input is read from and its standard output and standard error are made new at (an
    absent one goes to the null device); the module passes them on and opens none of them."""

    limit_seconds: float
    tool_argv: tuple[str, ...]
    environment_names: tuple[str, ...]
    reach: boundary.Reach
    memory_limit_bytes: int | None
    environment: Mapping[str, str]
    report: int
    input_from: str | None
    output_to: str | None
    error_to: str | None
    # the PATH the tool is given in the box, where `environment` holds the scope's own
    box_path: str | None = None
    endpoint: relay.Relay | None = None
    mark_fd: int | None = None
    parent_pid: int | None = None


@dataclass(frozen=True)
class FreezeRun:
    """A freeze of the place. `place` is the resolved place, as recorded before any executor."""

    limit_seconds: float
    place: str
    opening: str
    request_id: str
    environment: Mapping[str, str]
    thread: str
    round_number: int
    opening_file_record: bytes = b""
    interpreter: str = "python3"


def scope_command(name: str, run: GateRun | BoxCall | FreezeRun) -> list[str]:
    """The command that starts `run` in the scope called `name`. A GateRun whose report was not
    opened is a ValueError, and so is a FreezeRun with an opening that is not a commit id; any
    other kind of run is a TypeError, since no command is known for it."""
    if isinstance(run, GateRun):
        if run.report is None:
            raise ValueError("the gate's report was not opened")
        return boundary.gate_argv(name, float(run.limit_seconds), list(run.command), run.report)
    if isinstance(run, BoxCall):
        return boundary.launch_argv(
            name,
            run.limit_seconds,
            list(run.tool_argv),
            list(run.environment_names),
            run.reach,
            run.report,
            run.memory_limit_bytes,
            run.box_path,
            run.endpoint,
            run.mark_fd,
            run.parent_pid,
        )
    if isinstance(run, FreezeRun):
        return place.freeze_argv(
            name,
            float(run.limit_seconds),
            run.place,
            run.opening,
            run.request_id,
            run.thread,
            run.round_number,
            run.interpreter,
        )
    raise TypeError(f"no command is known for {type(run).__name__}")
