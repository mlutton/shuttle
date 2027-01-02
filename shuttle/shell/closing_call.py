"""Step 13, ask the closing call: when the statement is asked for by one, the session is asked
again, after the place is frozen, and the reply is the statement.

Whether to ask is `shuttle.core.parts.closing_decision`; this step gathers its facts, asks, and
records each part. The call is a box of its own (a scope with `fixed.CLOSING_LIMIT_SECONDS` as its
limit) with the place read-only, the run area (and so the tool's home, where the session record
is) writable, and, in an ordinary box, the tool's own sandbox read-only. It resumes the session by the id the first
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
Before the call this step keeps what the calls before it left (the instruction call's files, and a file at the
statement path): the call's box has the run area writable.
"""

from collections.abc import Mapping
from typing import Any, cast

from shuttle.core import decisions, fixed, notice, pairs, parts, stop, tokens, unconfirmed
from shuttle.core.shapes import Facts, Pair, RunState, StepResult
from shuttle.shell import (
    inside_area,
    kinds,
    launch_executor,
    move_kept_files,
    part_call,
    stop_record,
    the_driver,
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
        "stop_signal_seen": stop_record.cause(state) is not None,
        "vendor_limit_reached": _value(seen.get("vendor_limit_reached")),
        "session_id": _session_id(state, _value(seen.get("session_id"))),
    }


def _session_id(state: RunState, held: object) -> str | None:
    """The id to resume by: the one the first call's own stream named (the driver reads "cannot
    tell" for a stream that named several), when it has the shape of the tool's ids. The first
    call is the setup call when the run opened with one, and then its id is the one in the run's
    state, taken from its own stream before the instruction was sent."""
    held = state.get("setup_session_id", held)
    if isinstance(held, str) and the_driver.of(state["raw"]).is_session_id(held):
        return held
    return None


def _instruction_part(state: RunState) -> dict[str, object]:
    world, facts = state["world"], state["facts"]
    files, in_area = the_driver.instruction_files(state)
    reply = files.get("last_message")
    if reply is None:
        looked = None
    elif in_area:
        looked = inside_area.look(world, state["run_area"], reply)
    else:  # Shuttle's own file in its private folder, written when the call's box was seen empty
        try:
            looked = world.files.look_at(reply)[0]
        except OSError:
            looked = inside_area.UNLOOKED
    answer = "answered" if looked == "file" else "no_answer"
    if looked == inside_area.UNLOOKED or the_driver.instruction_reply_unknown(state):
        answer = fixed.CANNOT_TELL  # the file may be there, or the reply not known whole
    if in_area and reply is not None:
        answer = unconfirmed.answer(answer, move_kept_files.may_still_be_writing(state))
    return parts.part_record(
        True,
        None,
        parts.how_a_call_ended(
            facts.get("wait"), facts.get("exit_code"), end_read="exit_code" in facts
        ),
        answer,
        state.get("executor_duration"),
    )


def _record_closing_wait(facts: Facts, stop_cause: str | None) -> None:
    """The one writer of `closing_wait`: a stop from outside seen around the closing call."""
    if stop_cause is not None:
        facts["closing_wait"] = stop_cause


class NotMade(Exception):
    """The folder the closing call's files go in could not be made: the call is not made."""


def _ask(state: RunState, session_id: str) -> dict[str, object]:
    """Make the closing call and say how it went (the part's record, with `reply`, what the
    driver found in the call's event stream, for the step that keeps the statement)."""
    world, raw, facts = state["world"], state["raw"], state["facts"]
    driver = the_driver.of(raw)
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
    wording = kinds.read_wording(world, driver.WORDING)
    text = notice.closing_text(wording["closing"], raw["statement_shape"])
    world.files.write_new(sent, text)
    # The kept record of what was sent is made now, from the run's own bytes, from a second copy
    # the call is never handed: the call holds `sent` open as its standard input.
    own_copy = f"{work}/{parts.SENT_RECORD_NAME}"
    world.files.write_new(own_copy, text)
    state["closing_sent_kept"] = move_kept_files.keep_output_file(
        world, source, "closing_sent", own_copy
    )
    state["closing_questions_version"] = notice.closing_version(wording["closing"])
    state["closing_total"] = {count: pairs.cannot_tell() for count in tokens.COUNTS}
    context = {**the_driver.launch_context(state), "changes_allowed": False}
    spec = driver.resume_launch(raw["executor"]["settings"], context, session_id)  # type: ignore[arg-type]
    made = part_call.make_the_call(
        state,
        "closing",
        "closing",
        fixed.CLOSING_LIMIT_SECONDS,
        spec["argv"],
        False,
        (sent, files.get("standard_output"), files.get("standard_error")),
    )
    ended, seconds = made.ended, made.seconds
    state["closing_call_end"] = (ended, made.cause)
    if ended == "stopped":
        _record_closing_wait(facts, made.cause)
    reply = "none"
    if ended == "by_itself":  # the box is seen empty: nothing else is writing anything
        reply = _read_the_reply(state, work, files.get("events"))
        state["closing_reply_found"] = reply
        state["closing_total"] = _total(state, driver, files.get("events"))
    record = parts.part_record(True, None, ended, "no_answer", seconds)
    parts.add_to_part(record, "reply", reply)
    return record


def _total(state: RunState, driver: Any, events: str | None) -> dict[str, Pair]:
    """What the call's own event stream ended on, for each count; "cannot tell" for a stream that
    cannot be opened."""
    try:
        lines = (
            None
            if events is None
            else state["world"].files.read_lines(events, the_driver.LINE_LIMIT)
        )
        group = driver.observe(
            state["raw"]["executor"]["settings"],
            {"events": lines, "last_message": None, "session_record": None},
        )["group"]
    except OSError:
        return {count: pairs.cannot_tell() for count in tokens.COUNTS}
    return {count: group[count] for count in tokens.COUNTS}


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
    # Who was asked is recorded ahead of the rest, so a step that fails there still says
    # which reply a statement may come from. The empty closing part reads "none" until the kinds
    # are read, and "cannot tell" after that.
    early: dict[str, object] = {"asked_by": flow, "closing_part": ""}
    result = cast(StepResult, early)
    state["stand_ins"]["closing_call"] = result
    # Recorded first, so the ending is decided with a stop already held, whatever the rest does.
    _record_closing_wait(
        state["facts"],
        decisions.stop_while_to_be_asked(
            stop.cause(state.get("stop_cause"), state.get("signal"), False),
            flow == parts.CLOSING_CALL,
        ),
    )
    result["instruction_part"] = _instruction_part(state)
    takes = state["raw"]["kind"] in kinds.read_closing_call_kinds(state["world"])
    del result["closing_part"]
    facts_so_far = _decision_facts(state, takes)
    asked, reason = parts.closing_decision({**facts_so_far, "program_confirmed": True})
    if asked:  # the program is looked at again only for a call that would otherwise be made
        confirmed = the_driver.unconfirmed_line(state) is None
        asked, reason = parts.closing_decision({**facts_so_far, "program_confirmed": confirmed})
    stopped_by = stop_record.cause(state)
    if reason == "stopped":
        by_closing_call = flow == parts.CLOSING_CALL
        _record_closing_wait(
            state["facts"], decisions.stop_while_to_be_asked(stopped_by, by_closing_call)
        )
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
        return
    except BaseException:
        # the version is of the words the call was sent, so a call that was started has one
        if "closing" in state.get("starts_asked", ()):
            result["closing_questions_version"] = state["closing_questions_version"]
        raise
    part = cast("dict[str, str]", result["closing_part"])
    unseen = "closing" in state.get("boxes_not_empty", ())
    untold = unconfirmed.closing_answer_untold(
        "closing" in state.get("starts_asked", ()), *state["closing_call_end"]
    )
    part["answer"] = unconfirmed.answer(part["answer"], unseen or untold)
    result["closing_questions_version"] = state["closing_questions_version"]
    result["closing_total"] = state["closing_total"]
