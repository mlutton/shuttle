"""Making one call of the tool in a box of its own, for the calls Shuttle captures itself.

The setup call and the closing call each run in a scope of their own (named for the call, with
their own limit), start the driver's command with the text they are sent on standard input and
their standard output and standard error in files Shuttle made new in a private folder of its own
(never in the run area, never in any box), and are always stopped by name and seen empty, whatever
happens inside. This is the one place that does it; what the call is for, what is read of its
output and what its end means are each step's own.
"""

from typing import NamedTuple

from shuttle.core import boundary, parts
from shuttle.core.shapes import RunState
from shuttle.shell import launch_executor, stop_and_confirm_empty, wait_for_the_end


class CallResult(NamedTuple):
    ended: str  # how the call ended (`shuttle.core.parts.how_a_call_ended`); "failed" when the box
    # was not seen empty
    cause: str  # what ended the wait, refined by the scope's own reason
    seconds: float
    empty: bool  # the call's box was seen empty


def make_the_call(
    state: RunState,
    label: str,
    scope: str,
    limit_seconds: float,
    argv: list[str],
    place_writable: bool,
    files: tuple[str, str | None, str | None],
) -> CallResult:
    """Start `argv` in the box named `scope` with `limit_seconds` as the scope's limit, the place
    writable or not, and `files` as (the file it reads as standard input, where its standard
    output goes, where its standard error goes). `label` names the call in the run's list of boxes
    that were not seen empty. A box not seen empty makes the run's stop not confirmed, as the
    instruction call's does."""
    world, raw, facts = state["world"], state["raw"], state["facts"]
    sent, standard_output, standard_error = files
    names = raw.get("environment", [])
    reach = launch_executor.reach_of(state, place_writable)
    environment = launch_executor.tool_environment(state)
    report = world.processes.open_report()  # from here only `start` can fail, and it closes it
    full = boundary.launch_argv(
        scope, limit_seconds, argv, names, reach, report, raw.get("memory_limit_bytes")
    )
    started, process, cause = world.clock.now(), None, "error"
    try:
        process = world.processes.start(
            full, environment, report, sent, standard_output, standard_error
        )
        cause = wait_for_the_end.wait_for(state, process)
    except Exception:  # the call could not be made or watched: it failed
        cause = "error"
    finally:  # whatever happened, nothing of this call is left running
        properties = stop_and_confirm_empty.stop_boundary(world, scope)
    capped = raw.get("memory_limit_bytes") is not None
    cause = boundary.cause_of_end(cause, boundary.why_ended(properties, capped))
    code = None if process is None else world.processes.wait(process, boundary.GRACE_SECONDS)
    if process is not None:
        world.processes.read_report(process)  # reads what the report holds once, and closes it
    seconds = world.clock.now() - started
    empty = boundary.scope_is_empty(properties)
    ended = parts.how_a_call_ended(cause, code)
    if not empty:
        ended = "failed"
        state.setdefault("boxes_not_empty", []).append(label)
        facts["stop"] = "not_confirmed"
        state["problems"]["stop_not_confirmed"] = (
            f"the {label} call's boundary was stopped by name but not seen empty; "
            "the place is not to be trusted"
        )
        confirmation = state["stand_ins"].get("stop_confirmation")
        if isinstance(confirmation, dict):
            confirmation["everything_stopped"] = False
    return CallResult(ended, cause, seconds, empty)
