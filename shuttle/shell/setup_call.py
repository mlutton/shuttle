"""Step 7, ask the setup call: the first call of a run of three calls, made before the instruction.

Whether the run has one is data: the kind names the readiness checks its setup call carries
(`shuttle/data/kinds_with_setup_call.txt`) and the driver can resume a session
(`shuttle.core.parts.setup_decision`). The call is sent the driver's own setup text, with the rules
of the run, a request to restate them and the checks, and is asked for a reply of a fixed shape.
Its text, its standard output (its event stream) and its standard error are in a private folder in
the records folder (`<request id>.setup-work`, which no executor can see, removed at the
tear-down); the call is a box of its own with the run's limit, and it is always stopped by name and
seen empty (`shuttle.shell.part_call`, through `shuttle.shell.scoped_run`). Shuttle reads nothing from the run area for this call and
writes in it only before any executor exists: the one file the reading check reads.

Each check is decided by Shuttle from what it observed, once the call's box is seen empty
(`shuttle.core.setup`): the command from the call's own event stream, the reference from the reply
read from the same stream, and the file from a look, through the handle Shuttle took on the place's
top folder before the call, at the one name it chose. That name is then removed if it is an ordinary
file and nothing else is: the only removal in a run. If everything held so far, the place is
compared with its opening fingerprint by a freeze of its own; when that freeze's box is not seen empty
the run ends as the stop not confirmed, as it does for the call's own box.

A check that failed, a place that differs, no session id from the call's own stream, the run's
limit passing during the call and how the call ended not being read each end the run before the instruction (`setup_call` in the facts is
the reason). The reply's shape is recorded and never stops the run, and the restatement in it is
kept and never judged. A call stopped from outside is the stop before launch. Nothing is retried.
"""

from collections.abc import Iterator
from typing import Any, cast

from shuttle.core import boundary, decisions, fixed, pairs, parts, setup, tokens, unconfirmed
from shuttle.core.shapes import Line, RunState, StepResult
from shuttle.shell import (
    closing_freeze,
    kinds,
    move_kept_files,
    part_call,
    step_failure,
    the_driver,
)


class NotMade(Exception):
    """Something the call needs could not be made fresh or found: the call is not made."""


def _lines(state: RunState, name: str | None) -> Iterator[Line] | None:
    """The lines of one of the call's files, or None when it cannot be opened."""
    if name is None:
        return None
    try:
        return state["world"].files.read_lines(name, the_driver.LINE_LIMIT)
    except OSError:
        return None


def _prepare(state: RunState, checks: tuple[str, ...]) -> dict[str, Any]:
    """Everything the call needs, made while no executor exists: the folder for its files, the
    handle on the place, the three ids and what each check asks, the file the reading check reads,
    and the text it is sent (with its kept record, made from the run's own bytes)."""
    world, raw, facts = state["world"], state["raw"], state["facts"]
    driver, area = the_driver.of(raw), state["run_area"]
    source = facts["header_source"]
    if source is None:
        raise RuntimeError("no header source: the document was not read")
    try:
        wording = kinds.read_wording(world, driver.WORDING)
        folder = decisions.join_path(
            source["records_location"], f"{source['request_id']}.setup-work"
        )
        world.files.make_private_folder(folder)
        state["setup_work"] = folder
        place = state["reach"]["place"]
        asked = setup.plan([world.identity.new_id() for _ in range(3)], area)
        name = asked["write_file"]["name"]
        if "write_file" in checks:  # only a check that is asked needs the place held
            world.files.hold_folder(place)
            state["held_place"] = place
        if "write_file" in checks and world.files.look_in_held(place, name)[0] != "missing":
            raise NotMade(f"the write check's name {name!r} was not seen free in the place")
        if "read_reference" in checks:
            world.files.write_new(
                asked["read_reference"]["path"], asked["read_reference"]["value"] + "\n"
            )
        text = setup.text(wording, raw.get("references", []), checks, asked)
        sent = parts.sent_path(folder)
        world.files.write_new(sent, text)
        own_copy = f"{folder}/{parts.SENT_RECORD_NAME}"
        world.files.write_new(own_copy, text)  # the call holds `sent` open as its standard input
    except (OSError, ValueError, KeyError) as error:
        raise NotMade(f"{type(error).__name__}") from error
    state["setup_sent_kept"] = move_kept_files.keep_output_file(
        world, source, "setup_sent", own_copy
    )
    return {
        "asked": asked,
        "place": place,
        "folder": folder,
        "sent": sent,
        "version": setup.questions_version(wording, checks),
    }


def _judge(
    state: RunState, checks: tuple[str, ...], made: part_call.CallResult, prepared: dict[str, Any]
) -> tuple[dict[str, tuple[str, str]], str, str | None, str | None, bool]:
    """After the box is seen empty: (each check's (state, why), the reply's shape state, the
    session id the call's own stream gave or None, the reply's text or None, whether the call
    ended by itself). Reads only Shuttle's own files and looks, through the handle, at the one
    name; removes that name if it is an ordinary file."""
    world, raw = state["world"], state["raw"]
    driver, asked, place = the_driver.of(raw), prepared["asked"], prepared["place"]
    files = driver.closing_output_files(prepared["folder"])
    events = files.get("events")
    by_itself = made.ended == "by_itself"
    found, reply = "none", None
    command_found: tuple[str, str | None] | None = None
    if by_itself:
        try:
            found, reply = driver.call_reply(_lines(state, events))
            command_found = driver.ran_command(
                _lines(state, events), asked["run_command"]["command"]
            )
        except Exception:  # whatever cannot be read is not guessed at
            found, reply = "unreadable", None
    states: dict[str, tuple[str, str]] = {}
    why = "the setup call did not end by itself (it failed)"
    for check in checks:
        states[check] = (setup.FAILED, why)
    if by_itself:
        value = asked
        if "run_command" in checks:
            states["run_command"] = setup.judge_command(
                command_found, value["run_command"]["value"]
            )
        if "read_reference" in checks:
            states["read_reference"] = setup.judge_reference(
                found, reply, value["read_reference"]["value"]
            )
    if "write_file" in checks:
        states["write_file"] = _write_check(state, place, asked["write_file"], by_itself)
    states = unconfirmed.setup_check_states(
        states, "setup" in state.get("starts_asked", ()), made.ended, made.cause
    )
    session = _session(state, driver, events) if by_itself else None
    if found == "replied" and reply is not None:
        try:
            world.files.write_new(parts.reply_path(prepared["folder"]), reply)
            state["setup_reply"] = parts.reply_path(prepared["folder"])
        except OSError:
            found = "unreadable"
    return states, setup.reply_state(found, reply, checks), session, reply, by_itself


def _write_check(
    state: RunState, place: str, wanted: dict[str, str], by_itself: bool
) -> tuple[str, str]:
    """Look at the one name through the handle on the place's top folder and remove it when it is
    an ordinary file, whatever it holds; decide the check from what was seen. The look is made
    whatever became of the call (its box is seen empty), so a file it left is not left; a name
    that is not an ordinary file is left as it is."""
    files = state["world"].files
    try:
        looked = files.look_in_held(place, wanted["name"])
    except OSError:
        return setup.CANNOT_TELL, "the file's name in the place could not be looked at"
    removed: bool | None = None
    if looked[0] == "file":
        try:
            removed = files.remove_in_held(place, wanted["name"])
        except OSError:
            removed = False
    if not by_itself:
        return setup.FAILED, "the setup call did not end by itself (it failed)"
    return setup.judge_write(looked, removed, wanted["value"])


def _session(state: RunState, driver: Any, events: str | None) -> str | None:
    """The session id the call's own event stream named, when it named exactly one of the tool's
    shape; None otherwise (nothing else is ever resumed by)."""
    seen = driver.observe(
        state["raw"]["executor"]["settings"],
        {"events": _lines(state, events), "last_message": None, "session_record": None},
    )
    state["setup_session_ids"] = state["session_ids"] = seen["session_ids"]
    state["setup_total"] = {count: seen["group"][count] for count in tokens.COUNTS}
    held = seen["group"]["session_id"]
    value = held["value"] if held["state"] == fixed.VALUE else None
    return value if isinstance(value, str) and driver.is_session_id(value) else None


def _place(state: RunState) -> tuple[str, StepResult]:
    """(whether the place is as it was at its opening fingerprint ("same"), differs ("changed") or
    could not be compared ("cannot tell"), the freeze's result) by a freeze of its own after the
    call's clean-up. A comparison that could not be made has the result `{"ok": False}`, which
    the receipt's place fields read as "cannot tell"."""
    opening = state["stand_ins"]["opening_fingerprint"]
    try:
        result = closing_freeze.freeze(state, "setup_freeze")
    except Exception:
        return fixed.CANNOT_TELL, {"ok": False}
    if result.get("git_shaped_folders"):
        return "changed", result
    if not result.get("ok"):
        return fixed.CANNOT_TELL, result
    same = result.get("fingerprint") == opening.get("fingerprint")
    return ("same" if same else "changed"), result


def _end(state: RunState, reason: str, text: str) -> None:
    """The run ends before the instruction: the reason and the line that says it."""
    state["facts"]["setup_call"] = reason
    if reason != "stop_not_confirmed":  # that one's line was made by the call's own bookkeeping
        state["problems"]["setup_call"] = text


def step(state: RunState) -> None:
    world, raw, facts = state["world"], state["raw"], state["facts"]
    driver = the_driver.of(raw)
    named = kinds.read_setup_checks(world).get(raw["kind"])
    made_at_all, why_not = parts.setup_decision(named, driver.RESUMES)
    result: StepResult = {"setup_part": parts.part_record(False, why_not, None, "no_answer", None)}
    state["stand_ins"]["setup_call"] = result
    if not made_at_all or named is None:
        return
    held_back = the_driver.unconfirmed_line(state)
    if held_back is not None:  # before anything of the call is made, written or sent
        result["setup_part"] = parts.part_record(
            False, "program_not_confirmed", None, "no_answer", None
        )
        _end(state, "program_not_confirmed", held_back)
        return
    _, changes = decisions.standard_settings(raw)
    checks, not_asked = setup.asked_checks(named, changes)
    try:
        prepared = _prepare(state, checks)
    except NotMade as error:
        result["setup_part"] = parts.part_record(
            False, "setup_call_not_made", None, "no_answer", None
        )
        _end(
            state,
            "setup_call_not_made",
            f"the setup call could not be made ({error}); nothing was launched",
        )
        return
    source = facts["header_source"]
    if source is None:
        raise RuntimeError("no header source: the document was not read")
    context = the_driver.launch_context(state)
    spec = driver.setup_launch(raw["executor"]["settings"], context)
    files = driver.closing_output_files(prepared["folder"])
    facts["setup_call_made"] = True
    result["setup_questions_version"] = prepared["version"]
    # a total that was not read is not a total of nothing: the call's own stream is looked at only
    # when it ended by itself and its box was seen empty
    result["setup_total"] = {count: pairs.cannot_tell() for count in tokens.COUNTS}
    try:
        made = part_call.make_the_call(
            state,
            "setup",
            "setup",
            float(raw["time_limit_seconds"]),
            spec["argv"],
            boundary.place_is_writable(changes),
            (prepared["sent"], files.get("standard_output"), files.get("standard_error")),
        )
        state["setup_call_end"] = (made.ended, made.cause)
        state["setup_seconds"] = made.seconds
        record = parts.part_record(True, None, made.ended, "no_answer", made.seconds)
        result["setup_part"] = record
        if not_asked:
            parts.add_to_part(record, "not_asked", not_asked)
        if not made.empty:  # nothing is looked at while a box may run: no comparison either
            state["setup_comparison"] = {
                "ok": False,
                "after_setup": True,
            }  # cannot tell, never none
            record["answer"] = unconfirmed.answer("no_answer", True)  # the reply was never read
            parts.add_to_part(record, "checks", setup.check_states(named, {}, not_asked))
            _end(state, "stop_not_confirmed", "")
            return
        states, answer, session, _, _ = _judge(state, checks, made, prepared)
        result["setup_total"] = state.get("setup_total", result["setup_total"])
        record["answer"] = unconfirmed.answer(
            answer,
            unconfirmed.closing_answer_untold(
                "setup" in state.get("starts_asked", ()), made.ended, made.cause
            ),
        )
        state["setup_answer_judged"] = True
        parts.add_to_part(record, "checks", setup.check_states(named, states, not_asked))
        # whatever became of the call, once its box is seen empty the place is compared with its
        # opening fingerprint, and a run that ends here shows what was found in its place fields
        place, compared = _place(state)
        # what was found, for the place fields of a run that ends before the instruction (it is
        # not a closing freeze: its duration is not reported)
        state["setup_comparison"] = cast(
            StepResult,
            {**{k: v for k, v in compared.items() if k != "duration_seconds"}, "after_setup": True},
        )
        if "setup_freeze" in state.get("boxes_not_empty", ()):
            # the freeze's own box was not seen empty: something may be writing the place, as
            # for a call's box; the comparison above says nothing
            _end(state, "stop_not_confirmed", "")
            return
        if made.ended == "stopped":
            facts["launch"] = "stopped_before"  # a stop from outside, before the instruction
            return
        reason, text = setup.verdict(
            {
                "empty": made.empty,
                "ended": made.ended,
                "checks": checks,
                "states": states,
                "place": place,
                "session": session,
            }
        )
        if reason is not None:
            _end(state, reason, text)
            return
        state["setup_session_id"] = str(session)
        facts["setup_call"] = "ok"
    finally:
        world.files.release_held(prepared["place"])
        state.pop("held_place", None)


def failed(name: str, error: BaseException, state: RunState) -> None:
    step_failure.file_the_sentence(name, error, state)
    if {"setup", "setup_freeze"} & set(state.get("boxes_not_empty", ())):
        # a box of the setup call or its freeze was not seen empty before the step failed:
        # the run ends as that, as it does when the step does not fail
        state["facts"]["setup_call"] = "stop_not_confirmed"
    result = state["stand_ins"].get("setup_call")
    if result and isinstance(result.get("setup_part"), dict):
        result["setup_part"] = unconfirmed.failed_setup_part(
            result["setup_part"],
            "setup" in state.get("starts_asked", ()),
            state.get("setup_answer_judged", False),
            "setup" in state.get("boxes_not_empty", ()),
        )
