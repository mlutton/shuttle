"""Step 9, stop everything and confirm the scope is empty, and read why it ended.

The scope is stopped by name whatever ended the wait, and seen empty, through
`shuttle.shell.scoped_run`, with the identifier the launch step kept in the run's state; this step writes what that showed into the run's facts. The scope's
reason for ending refines the cause of the wait: the limit is a time limit only when the scope
says it timed out, and the run is `memory_limit` only when the scope was given a cap and says the
kernel ended a process in it (`boundary.why_ended`).
"""

from shuttle.core import boundary, decisions, fixed
from shuttle.core.shapes import RunState
from shuttle.shell import box_not_empty, scoped_run, step_failure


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
    # through the one place that lists a box: it names an error only when the stop or the look raised
    ended = box_not_empty.finish(state, state["boundary_scope"], "instruction")
    empty = ended.empty
    facts["stop"] = "confirmed" if empty else "not_confirmed"
    facts["wait"] = boundary.cause_of_end(facts.get("wait"), ended.why)
    if ended.late_read_error is not None:
        # what the stop's read showed is written above; a failed read after it fails the step
        raise ended.late_read_error
    report, returncode = ended.report, ended.returncode
    state["child_reported"] = boundary.executor_started(report)
    strict = decisions.asks_strict_box(state.get("raw", {}))
    if ended.relay_mark is not None:
        launch, returncode = boundary.relay_result(
            facts["wait"], report, ended.relay_mark, returncode
        )
        facts["launch"] = launch
        if launch == "failed":
            state["problems"]["launch"] = boundary.relay_launch_failed_line(strict)
            facts["relay_box_failed"] = boundary.executor_started(report)
        elif launch == "program_not_started":
            state["problems"]["launch"] = boundary.program_not_started_line(
                state.get("program"), strict
            )
    elif boundary.launch_failed(facts["wait"], report):
        facts["launch"] = "failed"
        state["problems"]["launch"] = (
            "the boundary ended without ever starting the executor; the executor did not run"
        )
    elif boundary.program_not_started(facts["wait"], report, returncode):
        facts["launch"] = "program_not_started"
        state["problems"]["launch"] = boundary.program_not_started_line(
            state.get("program"), strict
        )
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


def instruction_box_not_seen_empty(state: RunState) -> bool:
    """Whether the instruction call's scope was started and nothing showed it empty: the scope
    module's fact, which a step that fails after the stop read the box settled does not change."""
    scope = state.get("boundary_scope")
    try:
        return scope is not None and bool(state["scopes"].not_seen_empty(scope))
    except scoped_run.ScopeMisuse:  # an identifier the run did not issue: nothing was stopped
        return True


def list_the_instruction_box(state: RunState) -> None:
    """List the instruction call's box as not seen empty, with no error named, unless the stop step
    already listed it (naming the error when the stop or the look raised)."""
    if "instruction" not in state.get("boxes_not_empty", ()):
        box_not_empty.end_the_run(state, "instruction")


def failed(name: str, error: BaseException, state: RunState) -> None:
    if instruction_box_not_seen_empty(state):
        # the stop step names an error itself when the stop or the look raised; an error that
        # came after (a clock, a read) is not why the box was not seen empty
        list_the_instruction_box(state)
    else:
        step_failure.file_the_sentence(name, error, state)
        if "instruction" not in state.get("boxes_not_empty", ()):
            state["listed_seen_empty"] = ["instruction"]
    # the step failed with the box not said to be unseen: it was seen empty first, so the
    # run's record of the box is what it always was (listed, and the step's own line)
    box_not_empty.list_it(state, "instruction")
