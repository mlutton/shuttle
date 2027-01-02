"""Step 7, launch the executor: start it in the boundary, with the limit and its reach.

The boundary is a systemd user scope around bubblewrap (shuttle.core.boundary). The scope owns the
time limit and the memory cap; nothing here times or measures the executor. The reach is built from
resolved paths (recorded before any executor), so the box binds what the checks looked at.
"""

from collections.abc import Sequence

from shuttle.core import boundary, decisions, fixed, notice, parts, run_area
from shuttle.core.scope_runs import BoxCall
from shuttle.core.shapes import LaunchSpec, Operations, RunState
from shuttle.shell import (
    box_not_empty,
    kinds,
    move_kept_files,
    the_driver,
)


def caller_environment(
    world: Operations, names: Sequence[str], caller_path: str | None
) -> dict[str, str]:
    """The variables the run may look at: the caller's PATH and the named ones, those that are
    set."""
    found: dict[str, str] = {} if caller_path is None else {"PATH": caller_path}
    for name in (name for name in names if name != "PATH"):
        value = world.environment.read_variable(name)
        if value is not None:
            found[name] = value
    return found


def statement_flow(state: RunState) -> str:
    """How the statement is asked for in this run (shuttle.core.parts), decided once from the
    kind's data and the driver's declared capability, and held in the run's state."""
    held = state.get("statement_flow")
    if held is None:
        world, raw = state["world"], state["raw"]
        held = parts.how_the_statement_is_asked(
            kinds.read_kinds(world)[raw["kind"]],
            raw["kind"] in kinds.read_closing_call_kinds(world),
            the_driver.of(raw).RESUMES,
        )
        state["statement_flow"] = held
    return str(held)


def put_instruction(state: RunState) -> str:
    """The instruction the executor is given (the caller's and the notice) put in a file in the
    run area, for its standard input. Never on the command line. Returns the file's name. When
    the statement is asked for by a closing call, the notice says nothing about the statement."""
    world, raw = state["world"], state["raw"]
    expects = statement_flow(state) == parts.SINGLE_CALL
    text = notice.with_notice(
        raw.get("instruction"),
        expects,
        run_area.statement_path(state["run_area"]),
        raw.get("statement_shape"),
        raw.get("references", []),
        the_driver.of(raw).STATEMENT,
    )
    name = decisions.join_path(state["run_area"], run_area.INSTRUCTION_NAME)
    world.files.write_new(name, text)
    return name


def tool_environment(state: RunState) -> tuple[dict[str, str], str]:
    """The environment a call of the tool is started with, and the PATH it has in the box: the
    document's named variables, what the driver's set-up made, and the variables that reach the
    user's systemd (the box takes them out again). The scope's tool is found with the narrowed
    PATH; the box is given the caller's."""
    world, raw = state["world"], state["raw"]
    names = raw.get("environment", [])
    environment = decisions.build_environment(
        names, caller_environment(world, names, state["caller_path"])
    )
    box_path = environment["PATH"]
    host_path = world.environment.read_variable("PATH")
    if host_path is not None:
        environment["PATH"] = host_path
    environment.update(state.get("setup_variables", {}))
    for variable in boundary.BUS_VARIABLES:
        value = world.environment.read_variable(variable)
        if value is not None:
            environment.setdefault(variable, value)
    return environment, box_path


def reach_of(state: RunState, place_writable: bool) -> boundary.Reach:
    """The reach of a box of this run, from the record made before any executor. The place is
    writable only when `place_writable` says so (the closing call's is not, whatever the document
    allowed the instruction)."""
    return {**state["reach"], "place_writable": place_writable}


def resume_the_session(state: RunState, session_id: str) -> tuple[LaunchSpec, str]:
    """The instruction call of a run of three calls: the session the setup call started, asked
    again with the caller's instruction and nothing else, by the id that call's own output gave.
    Shuttle writes nothing in the run area now (an executor has run in it): the text it is sent
    and the call's standard output and standard error are in a private folder of its own in the
    records folder. Returns the command and the file the text is in."""
    world, raw = state["world"], state["raw"]
    source = state["facts"]["header_source"]
    if source is None:
        raise RuntimeError("no header source: the document was not read")
    driver = the_driver.of(raw)
    folder = decisions.join_path(
        source["records_location"], f"{source['request_id']}.instruction-work"
    )
    world.files.make_private_folder(folder)
    state["instruction_work"] = folder
    sent = parts.sent_path(folder)
    text = raw.get("instruction") or ""  # the caller's instruction, byte for byte
    world.files.write_new(sent, text)
    own_copy = f"{folder}/{parts.SENT_RECORD_NAME}"
    world.files.write_new(own_copy, text)  # the call holds `sent` open as its standard input
    state["instruction_sent_kept"] = move_kept_files.keep_output_file(
        world, source, "instruction_sent", own_copy
    )
    state["instruction_files"] = {
        **driver.closing_output_files(folder),
        "last_message": parts.reply_path(folder),
    }
    state["instruction_files_in_area"] = False
    context = the_driver.launch_context(state)
    return driver.resume_launch(raw["executor"]["settings"], context, session_id), sent


def step(state: RunState) -> None:
    world = state["world"]
    raw = state["raw"]
    names = raw.get("environment", [])
    unconfirmed = the_driver.unconfirmed_line(state)
    if unconfirmed is not None:  # before anything of the call is made or sent
        state["facts"]["launch"] = "program_not_confirmed"
        state["problems"]["launch"] = unconfirmed
        return
    endpoint = the_driver.relay_for_launch(state)
    session_id = state.get("setup_session_id")
    if session_id is None:
        spec = the_driver.of(raw).launch(
            raw["executor"]["settings"], the_driver.launch_context(state)
        )
        instruction_file = put_instruction(state)
    else:
        spec, instruction_file = resume_the_session(state, session_id)
    state["program"] = spec["argv"][0]
    environment, box_path = tool_environment(state)
    source = state["facts"]["header_source"]
    if source is None:
        raise RuntimeError("no header source: the document was not read")
    if session_id is None and statement_flow(state) == parts.CLOSING_CALL:
        # kept now, from the file Shuttle has just written and before any executor exists: the
        # executor holds this file open as its standard input and could rewrite it
        state["instruction_sent_kept"] = move_kept_files.keep_output_file(
            world, source, "instruction_sent", instruction_file
        )
    _, changes = decisions.standard_settings(raw)
    reach = reach_of(state, boundary.place_is_writable(changes))
    mark_fd = parent_pid = None
    if endpoint is not None:
        report, mark_fd, parent_pid = world.processes.open_relay_report()
    else:
        report = world.processes.open_report()
    state["memory_limit_bytes"] = raw.get("memory_limit_bytes")
    scopes = state["scopes"]
    scope = scopes.begin("executor")
    try:
        files, _ = the_driver.instruction_files(state)
        state["boundary_process"] = scopes.start(
            scope,
            BoxCall(
                float(raw["time_limit_seconds"]) - state.get("setup_seconds", 0.0),
                tuple(spec["argv"]),
                tuple(names),
                reach,
                state["memory_limit_bytes"],
                environment,
                report,
                instruction_file,
                files.get("standard_output"),
                files.get("standard_error"),
                box_path,
                endpoint,
                mark_fd,
                parent_pid,
            ),
        )
    except BaseException:
        if scopes.not_seen_empty(scope):  # no stop step follows a launch that raised
            box_not_empty.list_it(state, "instruction")
        raise
    finally:  # read after a start that failed too: the receipt stamps it
        started_at, clock_start = scopes.start_times(scope)
        if started_at is not None:
            state["started_at"] = started_at
        if clock_start is not None:
            state["clock_start"] = clock_start
    state["instruction_sent"] = True
    state["boundary_scope"] = scope  # set only once the start is made, as the name was
    # Peak memory and processor time are not read from the boundary yet.
    state["stand_ins"]["boundary"] = {fixed.STAND_IN_KEY: "boundary measurements"}
    state["facts"]["launch"] = "ok"
