"""The run form: the steps of a run, in order, as a thin shell.

Each step gathers facts from the world (files, the clock, a process) into one
facts dictionary and hands every decision to shuttle.core.decisions. The world is
reached only through the operations `run` is handed (shuttle.core.shapes.Operations):
this module imports nothing that touches it. Steps marked "stand-in" call a function in
shuttle.shell.stand_ins that returns a marked value.

One guarantee: a claimed run always ends with an outcome record, and a run that claimed nothing
ends with a one-line refusal. `_the_run` is the one outermost guard that owes it: installing the
signal handlers, every step, the final clean-up and the final print are inside it, and the
conclusion is decided there. Each step runs under `guarded` only to name the step that failed:
an error becomes a fact for the decisions. A signal only sets a fact (the handlers never raise),
and the wait polls for it. The ending is decided by a total function, the receipt falls back to a
minimal one, and a record that cannot be written is printed instead. A print that fails changes
neither the ending nor the exit code, which is decided from the receipt that was written.
"""

import contextlib
import hashlib
import json
from collections.abc import Callable, Sequence
from typing import TextIO, cast

from shuttle import __version__
from shuttle.core import (
    anomalies,
    boundary,
    decisions,
    fixed,
    open_runs,
    parts,
    place,
    refusals,
    run_area,
    statement,
    statement_shape,
)
from shuttle.core.shapes import (
    Conclusion,
    Decision,
    HeaderSource,
    Operations,
    OutputFiles,
    Receipt,
    RunState,
)
from shuttle.shell import (
    bounded,
    box_not_empty,
    closing_call,
    closing_freeze,
    delivery,
    gates,
    input_checks,
    inside_area,
    launch_executor,
    liveness,
    move_kept_files,
    opening_fingerprint,
    own_commits,
    pool_slot,
    quota_save,
    records,
    scoped_run,
    session_record,
    set_up_run_area,
    setup_call,
    stop_and_confirm_empty,
    stop_record,
    sweep_records,
    tear_down,
    the_driver,
    the_paths,
    wait_for_the_end,
)


def read_own_commit(world: Operations) -> str | None:
    """The commit of the Shuttle that is running, or None when it cannot be told. Never an
    error: what Shuttle cannot say about itself changes nothing about a run."""
    try:
        environment = place.git_environment(world.environment.read_variable("PATH"))
        facts = world.git.look_at_package(world.identity.package_folder(), environment)
        return place.package_commit(facts)
    except Exception:
        return None


def step_read_and_validate_document(state: RunState) -> None:
    """The first step of a run: read and validate the document, refuse one that holds a
    credential-like environment value before anything is claimed or written, print the id."""
    read_and_validate_document(state)
    raw = state.get("raw")
    refusal = refusals.check_credential_values(
        raw.get("environment") if isinstance(raw, dict) else None
    )
    if refusal and not state["facts"].get("unreadable"):
        state["facts"]["unreadable"] = True
        state["problem"] = refusal["problem"]
        return
    print_request_id(state)


def read_and_validate_document(state: RunState) -> None:
    """Read and validate the document; print nothing. The check form uses this one. It narrows
    the PATH before anything is started, which needs the place the document names, and then says
    which Shuttle is running, so that a refused run's outcome says which Shuttle wrote it."""
    facts = state["facts"]
    try:
        data = state["world"].files.read(state["document_path"])
        text = data.decode("utf-8")
        raw = json.loads(text, object_pairs_hook=statement_shape.pairs_hook)
    except (OSError, ValueError) as error:
        facts["unreadable"] = True
        state["problem"] = (
            f"cannot read the input document as JSON ({type(error).__name__}); nothing was done; give a readable JSON file"
        )
        return
    state["caller_path"] = the_paths.narrow_path(state["world"], raw)
    state["execution_commit"] = read_own_commit(state["world"])
    if isinstance(raw, dict) and "request_id" not in raw:
        raw = refusals.fill_request_id(raw, state["world"].identity.new_id())
    state["raw"] = raw
    state["input_text"] = text
    state["input_hash"] = hashlib.sha256(data).hexdigest()
    checked = decisions.validate_document(raw)
    if checked["header_source"] is None:
        facts["unreadable"] = True
        state["problem"] = "{}; nothing was done; fix the input document and run again".format(
            checked["problem"]
        )
        return
    facts["header_source"] = checked["header_source"]
    if checked["refusal"]:
        facts["input_check"] = checked["refusal"]["reason"]
        state["problems"]["input_check"] = checked["problem"] or ""


def print_request_id(state: RunState) -> None:
    """The request id, first on standard output, once the document was read far enough to have one."""
    source = state["facts"].get("header_source")
    if source is not None:
        state["out"].write(source["request_id"] + "\n")
        state["out"].flush()


def header_source_of(state: RunState) -> HeaderSource:
    """The header source the steps after reading the document may rely on."""
    source = state["facts"].get("header_source")
    if source is None:
        raise RuntimeError("no header source: the document was not read")
    return source


def _note_on_standard_error(state: RunState) -> Callable[[str], None]:
    def note(line: str) -> None:
        state["err"].write(line + "\n")

    return note


def _settle_what_is_stale(state: RunState, folder: str, request_id: str) -> None:
    """Close a run of the same id that was killed, so its liveness file does not refuse this one.
    Whatever goes wrong here is left to the retry, which then refuses as the claim does."""
    world = state["world"]
    try:
        world.files.hold_walked_folder(folder)
    except (ValueError, OSError):
        return
    try:
        liveness.settle(world, folder, request_id)
    except OSError:
        pass  # the file stays; the second make is refused
    finally:
        world.files.release_held(folder)


def _sweep_the_records(state: RunState, folder: str, quiet_when_unusable: bool) -> None:
    """Sweep the run's records folder once (`sweep_records`). It never changes the run's ending or
    its exit code: a failure is one line on standard error, and what was closed stays closed. A
    folder that cannot be held as a folder is left to the claim, which refuses it with its own
    reason, when `quiet_when_unusable`."""
    world = state["world"]
    try:
        world.files.hold_walked_folder(folder)
    except Exception as error:
        if not (quiet_when_unusable and open_runs.not_a_folder(type(error).__name__)):
            _note_the_sweep_did_not_finish(state, error)
        return
    try:
        sweep_records.sweep(world, folder)
    except Exception as error:
        _note_the_sweep_did_not_finish(state, error)
    finally:
        try:
            world.files.release_held(folder)
        except Exception as error:
            _note_the_sweep_did_not_finish(state, error)


def _note_the_sweep_did_not_finish(state: RunState, error: BaseException) -> None:
    with contextlib.suppress(Exception):
        state["err"].write(
            f"shuttle: the sweep of the records folder did not finish ({type(error).__name__}); "
            "what it closed stays closed\n"
        )


def step_sweep_records(state: RunState) -> None:
    """Before the claim, close the runs a killed Shuttle left open in the records folder, so a
    stale liveness file of this run's id is cleared first. Nothing is done when the location
    passes through the place: the claim refuses it."""
    source, world = header_source_of(state), state["world"]
    try:
        through = the_paths.real_path_when_through_place(
            world, state["raw"], source["records_location"]
        )
    except Exception as error:
        _note_the_sweep_did_not_finish(state, error)
        return
    if through is None:
        _sweep_the_records(state, source["records_location"], quiet_when_unusable=True)


def _sweep_after_the_outcome(state: RunState) -> None:
    """After this run's outcome record is in place and its liveness file removed, and never
    between: nothing of another run's is touched while this run's request is open."""
    _sweep_the_records(
        state, header_source_of(state)["records_location"], quiet_when_unusable=False
    )


def _make_the_liveness_file(state: RunState, folder: str, request_id: str) -> None:
    """Make and lock `<id>.liveness.json` just before the claim, the way the run area's lock is
    made. A name that is taken is settled once (a run of this id that was killed leaves its file
    with a free lock) and made again; a second refusal is the claim's `used`."""
    world, path = state["world"], records.liveness_path(folder, request_id)
    try:
        world.files.create_lock(path)
    except FileExistsError:
        _settle_what_is_stale(state, folder, request_id)
        world.files.create_lock(path)
    state["liveness_made"] = True


def step_claim_request_id(state: RunState) -> None:
    facts, source, world = state["facts"], header_source_of(state), state["world"]
    # The request record's id is the run's own part of every scope name it makes: the record
    # holds it, so a later command that reads the record can name the run's scopes.
    state["run_part"] = world.identity.new_id()
    # The run's scopes are made from the same identity and kept in its state: every scope the run
    # begins is in this one record, and only these are finished.
    state["scopes"] = state["scopes_for"](source["request_id"], state["run_part"])
    header = decisions.build_header("request", source, state["run_part"], world.clock.timestamp())
    real = the_paths.real_path_when_through_place(world, state["raw"], source["records_location"])
    if real is not None:
        facts["id_claim"] = "unusable"
        state["problem"] = decisions.claim_problem(
            "through_place", source["request_id"], source["records_location"], real
        )
        return
    try:
        _make_the_liveness_file(state, source["records_location"], source["request_id"])
        records.claim_request_record(
            state["world"],
            source["records_location"],
            source["request_id"],
            {"header": header, "input": state["input_text"]},
            _note_on_standard_error(state),
        )
    except records.RecordNotBuilt as error:
        facts["id_claim"] = "unusable"  # nothing is claimed; no record is written either way
        state["problem"] = decisions.claim_problem(
            "not_built", source["request_id"], source["records_location"], str(error)
        )
    except FileExistsError as error:
        facts["id_claim"] = "used"
        state["problem"] = decisions.claim_problem(
            "used", source["request_id"], source["records_location"], type(error).__name__
        )
    except OSError as error:
        facts["id_claim"] = "unusable"
        state["problem"] = decisions.claim_problem(
            "unusable", source["request_id"], source["records_location"], type(error).__name__
        )
    else:
        facts["id_claim"] = "ok"


def step_run_input_checks_and_executor_driver_check(state: RunState) -> None:
    """The input checks that need the world, then the executor driver's check. Each is recorded
    under its own fact, so a run that fails both says the input check first."""
    world, facts = state["world"], state["facts"]
    state["program_look"] = {
        "returned": False,
        "found_at": None,
        "resolves_to": None,
        "identity": None,
    }
    refusal = refusals.first_refusal(input_checks.run_input_checks(world, state["raw"]))
    if refusal:
        facts["input_check"] = refusal["reason"]
        state["problems"]["input_check"] = refusal["problem"]
    location = state["raw"].get("statement_location")
    if isinstance(location, str):
        state["statement_parent"] = world.boundary.resolve(statement.location_parent(location))
    reason, text = driver_check(state, refusal is None)
    if reason:
        facts["executor_driver_check"] = reason
        state["problems"]["executor_driver_check"] = text or ""


def driver_check(state: RunState, inputs_accepted: bool) -> tuple[str | None, str | None]:
    """The executor driver's check, and the check of the environment variables the document names;
    `inputs_accepted` is whether the input checks found nothing to refuse. What the look for the
    program found is kept in the run's state: the record says it, and it is what a call starts."""
    world, raw = state["world"], state["raw"]
    names = raw.get("environment", [])

    def looked(found_at: str | None, resolves_to: str | None, identity: str | None) -> None:
        state["program_look"] = {
            "returned": True,
            "found_at": found_at,
            "resolves_to": resolves_to,
            "identity": identity,
        }

    driver_facts, program = the_driver.gather(
        world, raw, inputs_accepted, looked, state["caller_path"]
    )
    return decisions.executor_driver_check(
        raw["executor"],
        names,
        launch_executor.caller_environment(world, names, state["caller_path"]),
        driver_facts,
        program,
    )


def step_run_gates(state: RunState) -> None:
    refusal, result = gates.run_gates(
        state["world"],
        state["scopes"],
        state["raw"].get("gates", []),
        lambda: box_not_empty.list_it(state, "gate"),
    )
    state["stand_ins"]["gates"] = result
    state["facts"]["gates"] = "ok"
    if refusal:
        state["facts"]["gates"] = "no" if refusal["reason"] == "gate_said_no" else "failed"
        state["problems"]["gates"] = refusal["problem"]


def step_observe(state: RunState) -> None:
    """Ask the driver what the tool left. A final message the tool gave is copied to the statement
    path in the run area (when nothing is there), for the step that keeps it."""
    world, raw = state["world"], state["raw"]
    driver = the_driver.of(raw)
    area = state.get("run_area")
    record = session_record.of(state)[1] or None
    files, in_area = the_driver.instruction_files(state)
    if not in_area:
        _keep_the_instruction_reply(state, files)
    if the_driver.instruction_reply_unknown(state):
        # a reply not known whole is not handed to the driver, so `waiting_question` reads "cannot tell"
        files = cast(OutputFiles, {k: v for k, v in files.items() if k != "last_message"})
    saved = the_driver.saved_output(world, driver, area, record, files, in_area) if area else None
    if saved is None:
        saved = {"events": None, "last_message": None, "session_record": None}
    observed = driver.observe(raw["executor"]["settings"], saved)
    # The driver reads what the tool left; whether it made commits is Shuttle's to see in the place.
    observed["group"]["tool_made_own_commits"] = own_commits.after(state)
    state["executor_driver_observations"] = observed["group"]
    state["session_ids"] = observed["session_ids"]
    state["length_stops"] = observed["length_stops"]
    setup_id = state.get("setup_session_id")
    if setup_id is not None:  # the calls of one session: the stream of each says what it says
        named = observed["group"]["session_id"]
        state["session_ids"] = parts.merged_session_ids(
            state["setup_session_ids"],
            observed["session_ids"],
            setup_id,
            named["value"] if named["state"] == fixed.VALUE else None,
        )
    reply = files.get("last_message") if in_area else None
    if reply and area:
        inner = run_area.statement_path(area)
        if decisions.copy_reply_to_statement(
            driver.STATEMENT,
            raw.get("statement_location") is not None,
            world.files.exists(inner),
            observed["reply_given"] and inside_area.look(world, area, reply) == "file",
            launch_executor.statement_flow(state) == parts.CLOSING_CALL,
        ):
            with contextlib.suppress(OSError):  # nothing left there is a statement not given
                world.files.copy(reply, inner)
    quota_save.save(state, observed["group"])


def _keep_the_instruction_reply(state: RunState, files: OutputFiles) -> None:
    """The instruction call's reply, in a run of three calls: the last agent message of its own
    event stream, written to a file in its private folder once its box is seen empty, so that file
    is kept as the caller's answer. What the driver said is noted only when the stream was read
    and the reply, where there is one, was written whole; otherwise nothing is noted and the
    record says "cannot tell" (`shuttle.core.parts.instruction_reply_unknown`)."""
    world, facts = state["world"], state["facts"]
    events, reply = files.get("events"), files.get("last_message")
    if events is None or reply is None or not decisions.stop_is_confirmed(facts):
        return
    try:
        found, text = the_driver.of(state["raw"]).call_reply(
            world.files.read_lines(events, the_driver.LINE_LIMIT)
        )
        if found == "replied":
            if text is None:
                return
            world.files.write_new(reply, text)
    except OSError:
        return
    state["instruction_reply_found"] = found


def _full_receipt(state: RunState, decision: Decision) -> Receipt:
    facts, world = state["facts"], state["world"]
    if not state.get("instruction_sent") and "setup_comparison" in state:
        # a run that ended before the instruction (the setup call's own ending, or a stop after
        # it): no closing freeze was taken, and the place fields carry the comparison that was
        state["stand_ins"]["closing_freeze"] = state["setup_comparison"]
    if (
        "anomalies" not in state["stand_ins"]
        and state.get("boxes_not_empty")
        and facts.get("gates") in ("no", "failed")
    ):
        # a run refused by a gate never reaches the step that gathers the anomalies, and still says
        # which box was not seen empty: made from the list alone, since nothing in the area is
        # looked at while a box may be running (a step that fails while it gathers leaves a list that reads
        # cannot tell: see `guarded`)
        state["stand_ins"]["anomalies"] = {
            "anomalies": anomalies.entries({"boxes_not_empty": state["boxes_not_empty"]})
        }
    return decisions.build_receipt(
        decision,
        {
            "receipt_id": world.identity.new_id(),
            "request_id": header_source_of(state)["request_id"],
            "execution_version": __version__,
            "execution_commit": state.get("execution_commit"),
            "program_look": state.get("program_look"),
            "host": world.identity.host_name(),
            "input_hash": state.get("input_hash"),
            "launched": facts.get("launch") == "ok",
            "started_at": state.get("started_at"),
            "ended_at": state.get("ended_at"),
            "executor_duration": state.get("executor_duration"),
            "exit_code": facts.get("exit_code"),
            "signal": facts.get("child_signal"),
            "executor_driver_observations": state.get("executor_driver_observations"),
            "stand_ins": state["stand_ins"],
            "reason_text": decisions.reason_text(decision, state["problems"]),
            "reference_hashes": decisions.verified_reference_hashes(
                state.get("raw"), facts.get("input_check")
            ),
            "retry_after_seconds": state.get("retry_after_seconds"),
        },
    )


def _minimal_receipt_line(error: BaseException) -> str:
    """The one line on standard error when the full receipt could not be built."""
    if isinstance(error, decisions.ReceiptNotBuilt):
        why = "fields refused: " + "; ".join(error.problems)
    else:
        why = type(error).__name__
    return " ".join(
        f"shuttle: the full receipt could not be built ({why}); the minimal receipt, with "
        "'cannot tell' for every field but the ending, was written instead".split()
    )


def conclude_run(state: RunState) -> Conclusion:
    """The conclusion: decide, build the receipt, write the record. Each part has its own fallback."""
    facts = state["facts"]
    kind = decisions.outcome_kind(facts)
    if kind == "unreadable":
        return decisions.conclude({"kind": "unreadable", "problem": state.get("problem")})
    decision = decisions.decide_ending(facts)
    if kind == "not_recorded":
        return decisions.conclude(
            {"kind": "not_recorded", "decision": decision, "problem": state.get("problem")}
        )
    try:
        receipt = _full_receipt(state, decision)
    except BaseException as error:
        receipt = decisions.minimal_receipt(decision)
        state["err"].write(_minimal_receipt_line(error) + "\n")
    source = header_source_of(state)
    try:
        world = state["world"]
        header = decisions.build_header(
            "outcome", source, world.identity.new_id(), world.clock.timestamp()
        )
        path = records.write_outcome_record(
            world,
            source["records_location"],
            source["request_id"],
            {"header": header, "receipt": receipt},
            _note_on_standard_error(state),
        )
    except BaseException as error:  # nothing may prevent the receipt: print it instead
        return decisions.conclude(
            {
                "kind": "write_failed",
                "decision": decision,
                "problem": type(error).__name__,
                "receipt_text": json.dumps(receipt, indent=2, default=str),
            }
        )
    state["outcome_written"] = True
    return decisions.conclude(
        {"kind": "written", "decision": decision, "path": path, "receipt": receipt}
    )


def step_write_outcome_record(state: RunState) -> None:
    state["conclusion"] = conclude_run(state)


# The ordered steps of a run are the design. That `run_steps` takes the table as an argument is a test
# seam only for the placeholder steps, which touch nothing; as each becomes a real step that uses the
# operations, its failures are made through them and the argument goes.
STEPS = (
    ("read_and_validate_document", step_read_and_validate_document),
    ("sweep_records", step_sweep_records),
    ("claim_request_id", step_claim_request_id),
    ("run_input_checks_and_executor_driver_check", step_run_input_checks_and_executor_driver_check),
    ("take_a_pool_slot", pool_slot.step),
    ("run_gates", step_run_gates),
    ("set_up_run_area", set_up_run_area.step),
    ("take_opening_fingerprint", opening_fingerprint.step),
    ("ask_the_setup_call", setup_call.step),
    ("launch_executor", launch_executor.step),
    ("wait_for_the_end", wait_for_the_end.step),
    ("stop_everything_and_confirm_empty", stop_and_confirm_empty.step),
    ("observe", bounded.step("observe", step_observe)),
    ("take_closing_freeze", closing_freeze.step),
    ("deliver", delivery.step),
    ("ask_the_closing_call", closing_call.step),
    ("move_kept_files", bounded.step("move_kept_files", move_kept_files.step)),
    ("tear_down", tear_down.step),
    ("write_outcome_record", step_write_outcome_record),
)


def _instruction_box_not_seen_empty(state: RunState) -> bool:
    """Whether the instruction call's scope was started and nothing showed it empty: the scope
    module's fact, which a step that fails after the stop read the box settled does not change."""
    scope = state.get("boundary_scope")
    try:
        return scope is not None and bool(state["scopes"].not_seen_empty(scope))
    except scoped_run.ScopeMisuse:  # an identifier the run did not issue: nothing was stopped
        return True


def _list_the_instruction_box(state: RunState) -> None:
    """List the instruction call's box as not seen empty, with no error named, unless the stop step
    already listed it (naming the error when the stop or the look raised)."""
    if "instruction" not in state.get("boxes_not_empty", ()):
        box_not_empty.end_the_run(state, "instruction")


def guarded(name: str, step: Callable[[RunState], None], state: RunState) -> None:
    """Run one step. An error becomes a fact; it never escapes."""
    facts = state["facts"]
    try:
        step(state)
    except BaseException as error:
        facts.update(decisions.facts_after_error(name))
        failed = decisions.failed_step_after_error(name)
        if name == "stop_everything_and_confirm_empty" and _instruction_box_not_seen_empty(state):
            # the stop step names an error itself when the stop or the look raised; an error that
            # came after (a clock, a read) is not why the box was not seen empty
            _list_the_instruction_box(state)
        elif failed:
            state["problems"][failed] = "the step {} failed ({}); nothing more can be said".format(
                name.replace("_", " "),
                type(error).__name__,
            )
        elif name == "read_and_validate_document":
            state["problem"] = (
                f"the input document could not be checked ({type(error).__name__}); nothing was done"
            )
        if name == "stop_everything_and_confirm_empty":
            # the step failed with the box not said to be unseen: it was seen empty first, so the
            # run's record of the box is what it always was (listed, and the step's own line)
            box_not_empty.list_it(state, "instruction")
        if name == "move_kept_files":
            # the step that gathers the anomalies did not finish: the list could not be gathered,
            # which is not "looked, and none" (a step that never ran leaves no entry at all)
            state["stand_ins"].setdefault("anomalies", {})
        if name == "run_gates" and "gate" in state.get("boxes_not_empty", ()):
            state["problems"]["gates"] += "; " + boundary.not_seen_empty_line("gate")
        if name == "ask_the_setup_call" and {"setup", "setup_freeze"} & set(
            state.get("boxes_not_empty", ())
        ):
            # a box of the setup call or its freeze was not seen empty before the step failed:
            # the run ends as that, as it does when the step does not fail
            facts["setup_call"] = "stop_not_confirmed"


def _install_handlers(state: RunState) -> Callable[[], None]:
    """Signals only record which one came first. They never raise.

    Returns the undo, which the run itself never calls (only a test that installs them in its own
    process does): the handlers are never given back: the run is the command's whole life, and a signal that
    arrives after the conclusion (during the final flush, the exit or the interpreter's shutdown)
    must be caught, not end the process by that signal with the record already written.
    """

    def note(name: str) -> None:
        if state["signal"] is None:
            state["signal"] = name

    restore: Callable[[], None] = state["world"].signals.install(note)
    return restore


def run(
    document_path: str,
    out: TextIO,
    err: TextIO,
    world: Operations,
    scopes_for: scoped_run.ScopesFor,
) -> int:
    """Run one input document end to end. Returns the exit code.

    world: everything the run does to the world goes through it; the command passes the real set.
    scopes_for: makes the run's `Scopes`, the one holder of the means to start a scope.
    """
    return run_steps(STEPS, document_path, out, err, world, scopes_for)


def run_steps(
    steps: Sequence[tuple[str, Callable[[RunState], None]]],
    document_path: str,
    out: TextIO,
    err: TextIO,
    world: Operations,
    scopes_for: scoped_run.ScopesFor,
) -> int:
    """`run` over any ordered table of steps; `run` passes the real one (STEPS).

    The table is plain data: the order of a run and the function each step is. It is an
    argument so a by-value test can put a step that fails where one of the placeholder steps
    (gates, set-up, fingerprints, stop confirmation, closing, tidying, tear-down)
    stands: they touch nothing, so no operation can be made to fail inside them.
    """
    state: RunState = {
        "document_path": document_path,
        "out": out,
        "err": err,
        "world": world,
        "scopes_for": scopes_for,
        "facts": {},
        "stand_ins": {},
        "problems": {},
        "signal": None,
    }
    return _the_run(steps, state)


def _the_run(steps: Sequence[tuple[str, Callable[[RunState], None]]], state: RunState) -> int:
    """The outermost guard of the run: whatever happens inside it, it owes a conclusion.

    Installing the handlers, every step, the final clean-up (ending the child, concluding) and the
    final print are inside it, and the handlers stay installed to the end of the process. The conclusion is the
    outcome record, or before a claim the one-line refusal. The per-step guards (`guarded`) are
    inside it only to name the step that failed. Returns the exit code.
    """
    try:
        _install_handlers(state)
        for name, step in steps:
            state["facts"].update(
                decisions.facts_after_signal(state["facts"], stop_record.cause(state))
            )
            if decisions.step_runs(name, state["facts"]):
                guarded(name, step, state)
    except BaseException as error:  # outside every step: nothing here may prevent the conclusion
        if "header_source" not in state["facts"]:
            state["problem"] = (
                f"the run could not be set up ({type(error).__name__}); nothing was done"
            )
    _clean_up(state)
    if state.get("outcome_written"):
        _sweep_after_the_outcome(state)
    return _print_the_conclusion(state)


def _clean_up(state: RunState) -> None:
    """Whatever went wrong, nothing is left running, and there is a conclusion."""
    scope = state.get("boundary_scope")
    if scope is not None and "stop" not in state["facts"]:  # the stop step did not run or finish
        try:
            # through the run's record: a stop step that failed part-way has kept what it read
            ended = box_not_empty.finish(state, scope, "instruction")
            late = ended.late_read_error
            if late is not None and not isinstance(late, Exception):
                raise late  # an interrupt or an exit is never dropped; the stop's read stands
            if ended.empty:
                state["facts"]["stop"] = "confirmed"
        except BaseException as error:  # the last look at the scope failed
            if _instruction_box_not_seen_empty(state):
                _list_the_instruction_box(state)
            else:  # the box was read settled and an interrupt came after: not confirmed, as ever
                state["facts"]["stop"] = "not_confirmed"
                state["problems"].setdefault(
                    "stop_not_confirmed",
                    f"the last check on the boundary failed ({type(error).__name__}); "
                    "it cannot be said to have emptied",
                )
    if "run_area" in state:  # the tear-down did not run, or did not finish
        state["stand_ins"]["teardown"] = tear_down.remove(state)
    if "conclusion" not in state:  # the last step did not run, or did not finish
        state["conclusion"] = conclude_run(state)
    _let_go_of_the_liveness_file(state)


def _let_go_of_the_liveness_file(state: RunState) -> None:
    """After the outcome record is in place, remove the liveness file this run made, and let its
    lock go. When no outcome record was written but a request record was, the file stays with its
    lock released, so a later `status` closes the run as lost, which is true."""
    if not state.get("liveness_made"):
        return
    remove = bool(state.get("outcome_written")) or state["facts"].get("id_claim") != "ok"
    source = header_source_of(state)
    folder, request_id = source["records_location"], source["request_id"]
    try:
        state["world"].files.release_lock(records.liveness_path(folder, request_id), remove)
    except Exception as error:  # nothing here may change the ending or the exit code
        state["err"].write(
            f"shuttle: the liveness file could not be removed ({type(error).__name__}); a later "
            "sweep will clear it\n"
        )


def _print_the_conclusion(state: RunState) -> int:
    """Print the conclusion. The exit code is decided from the record, never by whether the print worked."""
    conclusion = state["conclusion"]
    try:
        for line in conclusion["stdout"]:
            state["out"].write(line + "\n")
        state["out"].flush()
    except (OSError, ValueError) as error:  # the reader went away: the record stands
        with contextlib.suppress(Exception):
            state["err"].write(
                f"shuttle: the result could not be printed ({type(error).__name__}); "
                "the exit code still comes from the outcome record\n"
            )
    with contextlib.suppress(OSError, ValueError):
        for line in conclusion["stderr"]:
            state["err"].write(line + "\n")
    exit_code: int = conclusion["exit"]
    return exit_code
