"""Step 14, move kept files: the statement the executor left, and the executor's own output, each
kept exactly as written.

The executor writes its statement at one fixed path inside the run area (never at the document's
statement location, which it is not told), and this is the one place that moves it out. Only a
regular file at that path is a statement: a link (never followed), a pipe,
a device, a socket or a folder reads wrong_shape and nothing is copied. A final message that is the
statement is read where the tool left it, on the same terms. The file is copied, byte for byte, to a name beside the records (which
the executor cannot write) and the copy is what is hashed and judged, so the hash and the shape
are those of the file kept. Nothing here rewrites, completes or tidies the statement, and the
shape it is judged against is the request's own, and no field of it is read. The kept copy is then copied to the document's
statement location, where nothing is replaced: a name taken there since the start is left as it is
and does not change what was kept or judged. It is written into the folder the location's parent
resolved to when the run began, and only when the stop is confirmed and the parent still resolves
there; otherwise nowhere (a parent the executor swapped for a link is not followed). After a failure
in waiting for the executor the copy is not made either, whatever was seen of the box afterwards.

The executor's standard output and standard error, and the final message its driver's tool left, are
each copied unedited to a name beside the statement's (shuttle.core.evidence), made readable and
writable by the owner only, and the copy is what is hashed. Each is looked at on its own, and
a failure in one never changes another, the statement or the run's ending: a file that is not there
reads "none" only where it was never to be there (the driver has no such file, or the tool did not
write its final message); a standard output or standard error file that is gone, anything but a
regular file in its place (never followed), and a file that could not be moved or hashed read "cannot tell". Nothing is scrubbed. The step runs
before the tear-down, which removes the files it copies from, and for every ending in which the
executor was started, and for `program_not_started`, where the box was started and could not run
the program.

The receipt's anomalies list is gathered last (`shuttle.shell.anomalies`), from the run area as it
stands when the files are kept; whatever it finds, nothing above is changed by it.

The tool's session record is kept the same way (`keep_session_record`), when the one decision of
`shuttle.shell.session_record` names exactly one file; that decision also chose the file the driver
read at the observing step. Several files or an odd thing on the way, or a failure to copy or hash,
read "cannot tell" for that field alone.

A result key left out reads as "cannot tell" in the receipt; an empty text reads as "none".

While a call may still be writing, what reads "cannot tell" in place of "none" or a shape is
`shuttle.core.unconfirmed`'s to say.

Each file is noted as soon as it is kept, so that a step that raises before its result is complete
(`failed`) still names the files it kept. Past its time limit nothing the step did is known, so only
what was kept before it began is named.
"""

import contextlib
from collections.abc import Callable, Mapping
from typing import Any, cast

from shuttle.core import (
    decisions,
    evidence,
    parts,
    run_area,
    statement,
    statement_shape,
    unconfirmed,
)
from shuttle.core.shapes import (
    HeaderSource,
    NotARegularFile,
    Operations,
    OutputFiles,
    RunState,
    StepResult,
)
from shuttle.shell import anomalies, inside_area, session_record, the_driver

# Looked, and there is nothing.
NOTHING: StepResult = {
    "statement_state": "",
    "statement_hash": "",
    "statement_location": "",
}


# Looked, and there is nothing: the instruction call was never made, so none of its files exist.
NO_INSTRUCTION_CALL: StepResult = {
    "standard_output_kept": "",
    "standard_error_kept": "",
    "final_message_kept": "",
    "instruction_sent_kept": "",
    "instruction_statement_file_kept": "",
}


def _judged(
    world: Operations, kept: str, shape: Mapping[str, Any], noted: dict[str, Any] | None
) -> StepResult:
    """The hash, location and shape state of the kept file, judged against the request's shape."""
    data = world.files.read(kept)
    held: StepResult = {"statement_hash": world.files.hash(kept), "statement_location": kept}
    if noted is not None:
        noted.update(held)
    problems = statement.examine(data, shape)
    held["statement_state"] = statement.WRONG_SHAPE if problems else statement.RIGHT_SHAPE
    return held


def keep_statement(
    world: Operations,
    source: HeaderSource,
    inner: str,
    location: str | None,
    copy_to: Callable[[str], str | None],
    shape: Mapping[str, Any],
    area: str | None = None,
    noted: dict[str, Any] | None = None,
) -> StepResult:
    """The step's result for the statement at `inner` (`location` None: this run has none, and
    nothing is looked at). `area` is the run area when `inner` is in it, and then a name reached
    through a link, or that is one, is never followed: it is not a statement; a name that could not
    be looked at leaves the four fields "cannot tell". `copy_to` gives where
    the document's location may be written, or None."""
    if location is None:
        return {**NOTHING}
    if area:
        look = inside_area.look(world, area, inner)
        if look == "missing":
            return {**NOTHING}
        if look == inside_area.UNLOOKED:
            return {}  # could not look: the four fields cannot tell
        if look != "file":
            return {**NOTHING, "statement_state": statement.WRONG_SHAPE}
    elif not world.files.exists(inner):
        return {**NOTHING}
    kept = decisions.join_path(
        source["records_location"], statement.kept_name(source["request_id"])
    )
    try:
        world.files.copy(inner, kept)
        held = _judged(world, kept, shape, noted)
    except (
        IsADirectoryError,
        NotARegularFile,
    ):  # a folder, a link, a pipe, a device: not a statement
        return {**NOTHING, "statement_state": statement.WRONG_SHAPE}
    except OSError:
        return {}  # looked and could not keep it: the four fields cannot tell
    target = copy_to(location)
    if target is not None:
        with contextlib.suppress(OSError):  # the location is another's if taken; leave it
            world.files.copy(kept, target)
    return held


def keep_output_file(
    world: Operations,
    source: HeaderSource,
    kind: str,
    name: str | None,
    area: str | None = None,
    noted: dict[str, Any] | None = None,
) -> dict[str, dict[str, str] | str]:
    """The result for one kept file of the executor's output, as its field's key alone. `name` is
    where the tool left it, None when the driver has no such file. What the look at the name
    means is `evidence.what_to_do`'s; when `area` is given the name is in the run area and is looked
    at through `inside_area.look`, so a link on the way is an odd thing, never followed. A key left
    out reads "cannot tell", an empty text "none". A file kept is put into `noted`, when given,
    as soon as its copy and hash are done."""
    field = evidence.field_name(kind)
    try:
        if name is None:
            look = "missing"
        elif area:
            look = inside_area.look(world, area, name)
        else:
            look = world.files.look_at(name)[0]
        todo = evidence.what_to_do(kind, name is not None, look)
        if todo != "copy" or name is None:
            return {field: ""} if todo == "none" else {}
        kept = decisions.join_path(
            source["records_location"], evidence.kept_name(source["request_id"], kind)
        )
        world.files.copy_private(name, kept)
        result: dict[str, dict[str, str] | str] = {
            field: {"kept_at": kept, "hash": world.files.hash(kept)}
        }
    except Exception:  # a failure to keep evidence never changes the run's ending
        return {}
    if noted is not None:
        noted.update(result)
    return result


def keep_output(
    world: Operations,
    source: HeaderSource,
    files: OutputFiles,
    area: str | None = None,
    unread: tuple[str, ...] = (),
    noted: dict[str, Any] | None = None,
) -> StepResult:
    """The results of keeping the standard output, the standard error and the final message.
    A kind named in `unread` is neither looked at nor copied, and its key is left out: it reads
    "cannot tell"."""
    named = cast("Mapping[str, str]", files)
    kept: dict[str, dict[str, str] | str] = {}
    for kind in evidence.KINDS:
        if kind in unread:
            continue
        name = named.get(evidence.SOURCE_KEYS[kind])
        kept.update(keep_output_file(world, source, kind, name, area, noted))
    return cast(StepResult, kept)


def keep_instruction_files(
    world: Operations,
    source: HeaderSource,
    files: OutputFiles,
    sent: str | None,
    left: str | None = None,
    area: str | None = None,
    reply_unknown: bool = False,
    writing: bool = False,
    noted: dict[str, Any] | None = None,
) -> StepResult:
    """The instruction call's three output files, and the text it was sent when `sent` names it
    (None: the run asked once and has no such file, so the field reads "none"), and what it left
    at the statement's path when `left` names it (a run that asks more than once: not the statement, and
    kept so it is not lost). When `reply_unknown`, the final message is not kept and reads
    "cannot tell". While `writing`, a look that found nothing reads "cannot tell" too."""
    kept: dict[str, dict[str, str] | str] = {}
    unread = ("final_message",) if reply_unknown else ()
    kept.update(
        cast(
            "Mapping[str, dict[str, str] | str]",
            keep_output(world, source, files, area, unread, noted),
        )
    )
    kept.update(keep_output_file(world, source, "instruction_sent", sent, area, noted))
    kept.update(keep_output_file(world, source, evidence.LEFT_STATEMENT, left, area, noted))
    looked = []
    if area is not None and files.get("last_message") is not None:
        looked.append(evidence.field_name("final_message"))
    if left is not None:
        looked.append(evidence.field_name(evidence.LEFT_STATEMENT))
    return cast(StepResult, unconfirmed.kept(kept, writing, looked))


def may_still_be_writing(state: RunState) -> bool:
    """The rule of `shuttle.core.unconfirmed` for the run as it stands now."""
    return unconfirmed.may_still_be_writing(state["facts"], state.get("boxes_not_empty", ()))


def keep_instruction_call(state: RunState) -> StepResult:
    """What the calls before the closing call left (the setup call's file at the statement path
    is not told from the instruction call's), kept now. The closing call has the run area writable, so a
    run that asks twice keeps these before it starts that call, and nothing the call does can
    change what is kept: the step that moves the kept files uses this result and does not copy
    them again. The session record is not here: the closing call appends to it by design."""
    area = state.get("run_area")
    source = state["facts"].get("header_source")
    if source is None or not area:
        raise RuntimeError("no header source or run area")
    files, in_area = the_driver.instruction_files(state)
    kept = keep_instruction_files(
        state["world"],
        source,
        files,
        None,
        run_area.statement_path(area),
        area if in_area else None,
        the_driver.instruction_reply_unknown(state),
        may_still_be_writing(state),
    )
    return cast(
        StepResult,
        unconfirmed.with_the_sent_text(
            cast("Mapping[str, object]", kept), state.get("instruction_sent_kept")
        ),
    )


def keep_parts(
    world: Operations,
    source: HeaderSource,
    state: RunState,
    prefix: str = "closing",
    noted: dict[str, Any] | None = None,
) -> StepResult:
    """The results for the closing call's own files: the text it was sent, its event stream, its
    error output and its reply. They are in the private folder the closing step made in the
    records folder (`state["closing_work"]`), which no executor could ever write, so they are
    copied as they stand. A run that did not make the call has none and reads "none"; a call that
    was made keeps its files whatever became of it, a failed one included, since its error output
    is the account of why it failed."""
    work, sent_kept = (
        (state.get("setup_work"), state.get("setup_sent_kept"))
        if prefix == "setup"
        else (state.get("closing_work"), state.get("closing_sent_kept"))
    )
    named: dict[str, str | None] = dict.fromkeys(
        (
            f"{prefix}_standard_output",
            f"{prefix}_standard_error",
            f"{prefix}_final_message",
        )
    )
    if work is not None:
        driver = the_driver.of(state["raw"])
        files = cast("Mapping[str, str]", driver.closing_output_files(work))
        named = {
            f"{prefix}_standard_output": files.get("standard_output"),
            f"{prefix}_standard_error": files.get("standard_error"),
            f"{prefix}_final_message": parts.reply_path(work),
        }
    kept: dict[str, dict[str, str] | str] = {}
    # the text sent was kept before the call started, from the run's own bytes
    kept.update(sent_kept if sent_kept is not None else {f"{prefix}_sent_kept": ""})
    for kind, name in named.items():
        kept.update(keep_output_file(world, source, kind, name, noted=noted))
    return cast(StepResult, kept)


def _keep_a_part(
    state: RunState, source: HeaderSource, prefix: str, lost: bool = False
) -> StepResult:
    """A part's kept files. Its reply is read only when its box was seen empty, so when it was
    not, or a missing reply file does not say there was no reply (`lost`), it reads "cannot
    tell"."""
    result = keep_parts(state["world"], source, state, prefix, state["kept_notes"])
    unseen = lost or prefix in state.get("boxes_not_empty", ())
    reply = evidence.field_name(f"{prefix}_final_message")
    return cast(
        StepResult, unconfirmed.kept(cast("Mapping[str, object]", result), unseen, (reply,))
    )


def keep_session_record(
    world: Operations,
    source: HeaderSource,
    found: tuple[str, str],
    area: str | None = None,
    noted: dict[str, Any] | None = None,
) -> StepResult:
    """The result for the session record, as its field's key alone: "none" for nothing looked for
    or found there, where it was kept and its hash for the one file, and no key (cannot tell) for
    several or an odd thing on the way, or for a failure to copy or hash. `found` is the decision
    (`shuttle.shell.session_record`) that also chose the file the driver read."""
    todo, name = found
    if todo != "copy":
        return {"session_file": ""} if todo == "none" else {}
    try:
        if area and inside_area.look(world, area, name) != "file":
            return {}  # something on the way is not a real folder now: cannot tell
        kept = decisions.join_path(
            source["records_location"],
            evidence.kept_name(source["request_id"], evidence.SESSION_FILE),
        )
        world.files.copy_private(name, kept)
        result: StepResult = {"session_file": {"kept_at": kept, "hash": world.files.hash(kept)}}
    except Exception:  # a failure to keep evidence never changes the run's ending
        return {}
    if noted is not None:
        noted.update(result)
    return result


def _setup_reply_untold(state: RunState) -> bool:
    ended, cause = state.get("setup_call_end", (None, None))
    part = state["stand_ins"].get("setup_call", {}).get("setup_part", {})
    return unconfirmed.setup_reply_untold(
        "setup" in state.get("starts_asked", ()), ended, cause, str(part.get("answer"))
    )


def _asked_twice(state: RunState) -> bool:
    closing = state["stand_ins"].get("closing_call", {})
    return closing.get("asked_by") == parts.CLOSING_CALL


def _shape_hash(state: RunState) -> str:
    """Known from the request alone; empty text for a request with no shape."""
    shape = state["raw"].get("statement_shape")
    return "" if shape is None else statement_shape.shape_hash(shape)


def _statement(state: RunState, source: HeaderSource, lost: bool) -> StepResult:
    """`lost` is a closing call's reply whose statement cannot be told."""
    area = state.get("run_area")
    location = state["raw"].get("statement_location")
    inner = run_area.statement_path(area) if area else ""
    twice = _asked_twice(state)
    if area and twice:
        # only what the closing step observed is a statement, never whatever is at a path in the
        # run area: its reply, read from the call's own event stream, in a private folder
        inner = state.get("closing_reply", "")
    elif area:
        inner = state.get("statement_source", inner)
    world, facts = state["world"], state["facts"]

    def copy_to(wanted: str) -> str | None:
        # The folder the location's parent was at the start, looked at again just before the write.
        start = state.get("statement_parent")
        now = world.boundary.resolve(statement.location_parent(wanted)) if start else None
        return statement.location_copy_target(
            wanted, start, now, decisions.stop_is_confirmed(facts)
        )

    # the instruction was never sent when the setup call ended the run: nothing in the run area is
    # a statement or an output of it, whatever the setup call left there
    never_sent = not state.get("instruction_sent")
    shape = state["raw"].get("statement_shape")
    statement_result: StepResult = (
        {**NOTHING}
        if never_sent or shape is None
        else keep_statement(
            world,
            source,
            inner,
            location if area else None,
            copy_to,
            shape,
            None if twice or inner == state.get("stdout_reply") else area,
            state["kept_notes"],
        )
    )
    boxes = state.get("boxes_not_empty", ())
    if not (never_sent or shape is None or location is None):
        to_come = decisions.copy_reply_to_statement(
            the_driver.of(state["raw"]).STATEMENT, True, False, True, twice
        )
        unlooked = unconfirmed.statement_unlooked(
            facts.get("launch") == "ok",
            state.get("observe_finished", False),
            to_come,
            statement_result != NOTHING,
        )
        if lost or unlooked:
            statement_result = {}
        # a closing call's reply is read only from its own box, seen empty
        unsure = "closing" in boxes if twice else may_still_be_writing(state)
        statement_result = cast(StepResult, unconfirmed.statement(statement_result, unsure))
    # known from the request alone, so it is there for every run that was launched
    statement_result["statement_shape_hash"] = _shape_hash(state)
    return statement_result


def step(state: RunState) -> None:
    source = state["facts"].get("header_source")
    if source is None:
        raise RuntimeError("no header source: the document was not read")
    area = state.get("run_area")
    world = state["world"]
    twice = _asked_twice(state)
    never_sent = not state.get("instruction_sent")
    writing = may_still_be_writing(state)
    asked = "closing" in state.get("starts_asked", ())
    ended, cause = state.get("closing_call_end", (None, None))
    found = state.get("closing_reply_found")
    lost = unconfirmed.closing_reply_lost(
        asked, "closing_part" in state["stand_ins"].get("closing_call", {}), found is not None
    ) or unconfirmed.closing_reply_untold(asked, ended, cause, found)
    notes = state.setdefault("kept_notes", {})
    statement_result = _statement(state, source, lost)
    notes.update(statement_result)
    files, in_area = the_driver.instruction_files(state)
    if not area:
        files = {}
    session = keep_session_record(world, source, session_record.of(state), area, notes)
    if area and the_driver.of(state["raw"]).session_record_path() is not None:
        session = cast(StepResult, unconfirmed.kept(session, writing, ("session_file",)))
    early = state.get("instruction_call_kept")
    if never_sent:
        early = cast(StepResult, dict(NO_INSTRUCTION_CALL))
    elif early is None:  # not kept before a closing call: keep it now
        left = run_area.statement_path(area) if twice and area else None
        early = keep_instruction_files(
            world,
            source,
            files,
            None,
            left,
            area if in_area else None,
            the_driver.instruction_reply_unknown(state),
            writing,
            notes,
        )
    if state.get("output_reply_to_keep") == "copy":
        final = keep_output_file(world, source, "final_message", state["stdout_reply"], noted=notes)
        # a copy that failed must read "cannot tell", not the "none" the driver's own files left
        early.pop("final_message_kept", None)
        notes.pop("final_message_kept", None)
        notes.update(final)
        early.update(cast(StepResult, final))
    early = cast(
        StepResult,
        unconfirmed.with_the_sent_text(
            cast("Mapping[str, object]", early), state.get("instruction_sent_kept")
        ),
    )
    state["stand_ins"]["kept_files"] = {
        **statement_result,
        **early,
        **_keep_a_part(state, source, "closing", lost),
        **_keep_a_part(state, source, "setup", _setup_reply_untold(state)),
        **session,
    }
    statement_left = twice and isinstance(early.get("instruction_statement_file_kept"), dict)
    try:
        state["stand_ins"]["anomalies"] = anomalies.gather(state, statement_left)
    except Exception:  # a list that could not be made reads "cannot tell"; nothing else changes
        state["stand_ins"]["anomalies"] = {}


def failed(name: str, error: BaseException, state: RunState) -> None:
    # the step that gathers the anomalies did not finish: the list could not be gathered,
    # which is not "looked, and none" (a step that never ran leaves no entry at all)
    state["stand_ins"].setdefault("anomalies", {})
    # a result already complete stays; otherwise what is known to have been kept is named
    if "kept_files" not in state["stand_ins"]:
        noted: dict[str, Any] = {}
        for held in (
            state.get("setup_sent_kept"),
            state.get("instruction_sent_kept"),
            state.get("closing_sent_kept"),
            state.get("instruction_call_kept"),
            state.get("kept_notes"),
        ):
            noted.update(cast("Mapping[str, Any]", held or {}))
        state["stand_ins"]["kept_files"] = cast(
            StepResult, unconfirmed.kept_after_a_failure(noted, _shape_hash(state))
        )
