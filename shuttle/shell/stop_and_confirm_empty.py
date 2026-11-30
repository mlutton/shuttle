"""Step 9, stop everything and confirm the scope is empty, and read why it ended.

The scope is stopped by name whatever ended the wait, and seen empty, through
`shuttle.shell.scoped_run`; this step writes what that showed into the run's facts. The scope's
reason for ending refines the cause of the wait: the limit is a time limit only when the scope
says it timed out, and the run is `memory_limit` only when the scope was given a cap and says the
kernel ended a process in it (`boundary.why_ended`).
"""

from shuttle.core import boundary, decisions, fixed
from shuttle.core.shapes import RunState
from shuttle.shell import scoped_run


def scope_of_the_run(state: RunState) -> scoped_run.Scope:
    """The instruction call's scope, made again from what the run's state holds (its name, its
    process and the cap it was given), so the step and the run's clean-up reach it the same way."""
    return scoped_run.Scope(
        state["world"],
        state["boundary_name"],
        capped=state.get("memory_limit_bytes") is not None,
        settle_a_capped_scope=True,
        process=state.get("boundary_process"),
    )


def _executor_status(state: RunState, returncode: int | None) -> None:
    """The executor's exit and the moment it ended, once the boundary is empty."""
    world, facts = state["world"], state["facts"]
    facts["exit_code"], facts["child_signal"] = decisions.exit_facts(
        returncode,
        world.signals.name_of(-returncode) if returncode is not None and returncode < 0 else None,
    )
    if facts.get("launch") in ("failed", "program_not_started"):
        facts["exit_code"] = facts["child_signal"] = (
            None  # no end was reported: no exit code or signal to claim
        )
    else:
        # What ended is the box's own tool, which reports a child killed by signal n as 128 + n,
        # as a script that exits with that number is reported: the signal is not read from it.
        facts["child_signal"] = fixed.CANNOT_TELL
    if facts.get("wait") == "memory_limit":
        # The scope ended the program, and whether bubblewrap saw the kill first (and reported it
        # as 128 + 9) or was ended with it (and reported nothing) is a race: the number, when
        # there is one, is not the program's own exit.
        facts["exit_code"] = None
    state["executor_duration"] = world.clock.now() - state["clock_start"]
    state["ended_at"] = world.clock.timestamp()


def step(state: RunState) -> None:
    facts = state["facts"]
    ended = scope_of_the_run(state).finish(exited_by_itself=facts.get("wait") == "exited")
    empty = ended.empty
    facts["stop"] = "confirmed" if empty else "not_confirmed"
    if not empty:
        state.setdefault("boxes_not_empty", []).append("instruction")
        state["problems"]["stop_not_confirmed"] = (
            "the boundary was stopped by name but not seen empty; the place is not to be trusted"
        )
    facts["wait"] = boundary.cause_of_end(facts.get("wait"), ended.why)
    if ended.late_read_error is not None:
        # what the stop's read showed is written above; a failed read after it fails the step
        raise ended.late_read_error
    report, returncode = ended.report, ended.returncode
    if boundary.launch_failed(facts["wait"], report):
        facts["launch"] = "failed"
        state["problems"]["launch"] = (
            "the boundary ended without ever starting the executor; the executor did not run"
        )
    elif boundary.program_not_started(facts["wait"], report, returncode):
        facts["launch"] = "program_not_started"
        state["problems"]["launch"] = boundary.program_not_started_line(state.get("program"))
    if facts["wait"] == "memory_limit":
        state["problems"]["memory_limit"] = boundary.memory_limit_line(
            state.get("memory_limit_bytes")
        )
    state["stand_ins"]["stop_confirmation"] = {
        "everything_stopped": empty,
        "stop_reason": "",
        "stop_asker": "",
    }
    _executor_status(state, returncode)
