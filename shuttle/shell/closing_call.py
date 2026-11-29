"""Step 13, ask the closing call: when the statement is asked for by one, the session is asked
again, after the place is frozen, and the reply is the statement.

Whether to ask is `shuttle.core.parts.closing_decision`; this step gathers its facts, asks, and
records each part. The call is a box of its own (a scope with `fixed.CLOSING_LIMIT_SECONDS` as its
limit) with the place read-only, the run area (and so the tool's home, where the session record
is) writable, and the tool's own sandbox read-only. It resumes the session by the id the first
call's own output gave, which must have the shape of the tool's ids, and by no other name; with no
id nothing is started.

The closing call touches nothing in the run area on Shuttle's side: Shuttle reads nothing from it
for this call and writes, makes and removes nothing in it. Everything of the call that Shuttle
holds is in a private folder it makes in the records folder (`<request id>.closing-work`, which no
executor can see, and which is removed at the tear-down): the text it is sent, which reaches the
tool on standard input; its standard output (its event stream) and standard error, which Shuttle
makes new there and hands the process; and the reply. The reply is read by the driver from the
call's own event stream, as a pure function (`closing_reply`), and counts only when the call was
made, ended by itself with exit 0 inside its limit and its box was seen empty: the reply text is
then written to a file in that folder, the one thing the step that keeps the statement reads, and
the copy of it in the records folder is what is judged. A stream that cannot be read where the
reply would be gives no statement, never a partial one.

A closing call that cannot be made, fails, passes its limit or answers in the wrong shape leaves
the work as it stands: the ending is the instruction's, and the receipt's closing part says why the
statement is absent or what shape it has. Only a stop from outside changes the ending, as it does
for any call. A call that is made is always stopped by name and seen empty, whatever happens
inside this step; a scope not seen empty is the run's `stop_not_confirmed`, as the first call's is.
Before the call this step keeps what the instruction call left (its files, and a file at the
statement path): the call's box has the run area writable.
"""

from collections.abc import Mapping
from typing import Any, cast

from shuttle.core import boundary, decisions, fixed, notice, parts
from shuttle.core.shapes import Pair, RunState, StepResult
from shuttle.shell import (
    inside_area,
    kinds,
    launch_executor,
    move_kept_files,
    statement_schema,
    stop_and_confirm_empty,
    the_driver,
    wait_for_the_end,
)


def _value(held: Pair | None) -> object:
    """What a driver's pair holds when it holds a value, else None."""
    return held["value"] if held is not None and held["state"] == fixed.VALUE else None


def _decision_facts(state: RunState, takes_closing_call: bool) -> dict[str, object]:
    facts = state["facts"]
    seen = cast("Mapping[str, Pair]", state.get("executor_driver_observations") or {})
    return {
        "takes_closing_call": takes_closing_call,
        "driver_resumes": the_driver.of(state["raw"]).RESUMES,
        "wait": facts.get("wait"),
        "stop": facts.get("stop"),
        "closing_freeze": facts.get("closing_freeze"),
        "stop_signal_seen": bool(state["signal"]),
        "vendor_limit_reached": _value(seen.get("vendor_limit_reached")),
        "session_id": _session_id(state, _value(seen.get("session_id"))),
    }


def _session_id(state: RunState, held: object) -> str | None:
    """The id to resume by: the one the instruction call's own stream named (the driver reads
    "cannot tell" for a stream that named several), when it has the shape of the tool's ids."""
    if isinstance(held, str) and the_driver.of(state["raw"]).is_session_id(held):
        return held
    return None


def _instruction_part(state: RunState) -> dict[str, object]:
    world, facts = state["world"], state["facts"]
    reply = the_driver.of(state["raw"]).output_files(state["run_area"]).get("last_message")
    looked = None if reply is None else inside_area.look(world, state["run_area"], reply)
    answer = "answered" if looked == "file" else "no_answer"
    if looked == inside_area.UNLOOKED:
        answer = fixed.CANNOT_TELL  # the file may be there: not "no answer"
    return parts.part_record(
        True,
        None,
        parts.how_a_call_ended(facts.get("wait"), facts.get("exit_code")),
        answer,
        state.get("executor_duration"),
    )


class NotMade(Exception):
    """The folder the closing call's files go in could not be made: the call is not made."""


def _ask(state: RunState, session_id: str) -> dict[str, object]:
    """Make the closing call and say how it went (the part's record, with `reply`, what the
    driver found in the call's event stream, for the step that keeps the statement)."""
    world, raw, facts = state["world"], state["raw"], state["facts"]
    driver, area = the_driver.of(raw), state["run_area"]
    source = facts["header_source"]
    if source is None:
        raise RuntimeError("no header source: the document was not read")
    work = decisions.join_path(source["records_location"], f"{source['request_id']}.closing-work")
    try:
        world.files.make_private_folder(work)
    except OSError as error:
        raise NotMade(work) from error
    state["closing_work"] = work
    files = driver.closing_output_files(work)
    sent = parts.sent_path(work)
    text = notice.closing_text(statement_schema.read_schema(world))
    world.files.write_new(sent, text)
    # The kept record of what was sent is made now, from the run's own bytes, from a second copy
    # the call is never handed: the call holds `sent` open as its standard input.
    own_copy = f"{work}/{parts.SENT_RECORD_NAME}"
    world.files.write_new(own_copy, text)
    state["closing_sent_kept"] = move_kept_files.keep_output_file(
        world, source, "closing_sent", own_copy
    )
    context = {**the_driver.launch_context(world, raw, area), "changes_allowed": False}
    spec = driver.resume_launch(raw["executor"]["settings"], context, session_id)  # type: ignore[arg-type]
    names = raw.get("environment", [])
    name = boundary.closing_scope_name(source["request_id"], state["run_part"])
    reach = launch_executor.reach_of(state, False)
    environment = launch_executor.tool_environment(state)
    report = world.processes.open_report()  # from here only `start` can fail, and it closes it
    argv = boundary.launch_argv(
        name,
        fixed.CLOSING_LIMIT_SECONDS,
        spec["argv"],
        names,
        reach,
        report,
        raw.get("memory_limit_bytes"),
    )
    started, process, cause = world.clock.now(), None, "error"
    try:
        process = world.processes.start(
            argv,
            environment,
            report,
            sent,
            files.get("standard_output"),
            files.get("standard_error"),
        )
        cause = wait_for_the_end.wait_for(state, process)
    except Exception:  # the call could not be made or watched: it failed, and the work stands
        cause = "error"
    finally:  # whatever happened, nothing of this call is left running
        properties = stop_and_confirm_empty.stop_boundary(world, name)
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
        state.setdefault("boxes_not_empty", []).append("closing")
        facts["stop"] = "not_confirmed"
        state["problems"]["stop_not_confirmed"] = (
            "the closing call's boundary was stopped by name but not seen empty; "
            "the place is not to be trusted"
        )
        confirmation = state["stand_ins"].get("stop_confirmation")
        if isinstance(confirmation, dict):
            confirmation["everything_stopped"] = False
    if ended == "stopped":
        facts["closing_wait"] = cause
    reply = "none"
    if ended == "by_itself":  # the box is seen empty: nothing else is writing anything
        reply = _read_the_reply(state, work, files.get("events"))
    record = parts.part_record(True, None, ended, "no_answer", seconds)
    record["reply"] = reply
    return record


def _read_the_reply(state: RunState, work: str, events: str | None) -> str:
    """What the driver finds in the call's own event stream, and, when it is a reply, its text
    written to the folder's reply file for the step that keeps the statement."""
    world, driver = state["world"], the_driver.of(state["raw"])
    if events is None:
        return "none"
    try:
        found, text = driver.closing_reply(world.files.read_lines(events, the_driver.LINE_LIMIT))
    except OSError:
        return "unreadable"
    if found == "replied" and text is not None:
        try:
            world.files.write_new(parts.reply_path(work), text)
        except OSError:
            return "unreadable"
        state["closing_reply"] = parts.reply_path(work)
    return found


def step(state: RunState) -> None:
    flow = launch_executor.statement_flow(state)
    takes = state["raw"]["kind"] in kinds.read_closing_call_kinds(state["world"])
    asked, reason = parts.closing_decision(_decision_facts(state, takes))
    result: StepResult = {
        "asked_by": "" if flow == "" else flow,
        "instruction_part": _instruction_part(state),
    }
    state["stand_ins"]["closing_call"] = result
    if (
        reason == "stopped"
        and flow == parts.CLOSING_CALL
        and state["facts"].get("wait") == "exited"
    ):
        state["facts"]["closing_wait"] = "signal"  # the stop came while the session was to be asked
    if not asked:
        result["closing_part"] = parts.part_record(False, reason, None, "no_answer", None)
        return
    # The closing call has the run area writable: keep what the instruction call left first.
    state["instruction_call_kept"] = move_kept_files.keep_instruction_call(state)
    seen: Any = state["executor_driver_observations"]
    try:
        result["closing_part"] = _ask(state, str(_session_id(state, _value(seen["session_id"]))))
    except NotMade:
        result["closing_part"] = parts.part_record(
            False, "closing_folder_not_made", None, "no_answer", None
        )
