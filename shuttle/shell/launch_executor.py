"""Step 7, launch the executor: start it in the boundary, with the limit and its reach.

The boundary is a systemd user scope around bubblewrap (shuttle.core.boundary). The scope owns the
time limit and the memory cap; nothing here times or measures the executor. The reach is built from resolved paths (the shell's
`the_reach` finds them), so the box binds what the checks looked at.
"""

from collections.abc import Sequence
from typing import Any

from shuttle.core import boundary, decisions, fixed, notice, parts, run_area
from shuttle.core.shapes import LaunchSpec, Operations, RunState
from shuttle.shell import (
    kinds,
    move_kept_files,
    statement_schema,
    the_driver,
    the_reach,
)


def caller_environment(world: Operations, names: Sequence[str]) -> dict[str, str]:
    """The variables the run may look at: PATH and the named ones, those that are set."""
    found: dict[str, str] = {}
    for name in ("PATH", *names):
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
        statement_schema.read_schema(world),
        raw.get("references", []),
        the_driver.of(raw).STATEMENT,
    )
    name = decisions.join_path(state["run_area"], run_area.INSTRUCTION_NAME)
    world.files.write_new(name, text)
    return name


def tool_environment(state: RunState) -> dict[str, str]:
    """The environment of a call of the tool: the document's named variables, what the driver's
    set-up made, and the variables that reach the user's systemd (the box takes them out again)."""
    world, raw = state["world"], state["raw"]
    names = raw.get("environment", [])
    environment = decisions.build_environment(names, caller_environment(world, names))
    environment.update(state.get("setup_variables", {}))
    for variable in boundary.BUS_VARIABLES:
        value = world.environment.read_variable(variable)
        if value is not None:
            environment.setdefault(variable, value)
    return environment


def reach_of(state: RunState, place_writable: bool) -> boundary.Reach:
    """The reach of a box of this run. The place is writable only when `place_writable` says so
    (the closing call's is not, whatever the document allowed the instruction)."""
    world, raw = state["world"], state["raw"]
    seen = the_reach.shown(world, raw)
    if seen is None:
        raise RuntimeError("no place: the document was not checked")
    source = state["facts"]["header_source"]
    if source is None:
        raise RuntimeError("no header source: the document was not read")
    area = world.boundary.resolve(state["run_area"])
    return {
        **seen,
        "area": area,
        "home": run_area.home_path(area),
        "tmp": run_area.tmp_path(area),
        "place_writable": place_writable,
        "records": world.boundary.resolve(source["records_location"]),
    }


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
    context = the_driver.launch_context(world, raw, state["run_area"])
    return driver.resume_launch(raw["executor"]["settings"], context, session_id), sent


def step(state: RunState) -> None:
    world = state["world"]
    raw = state["raw"]
    names = raw.get("environment", [])
    session_id = state.get("setup_session_id")
    if session_id is None:
        spec = the_driver.of(raw).launch(
            raw["executor"]["settings"], the_driver.launch_context(world, raw, state["run_area"])
        )
        instruction_file = put_instruction(state)
    else:
        spec, instruction_file = resume_the_session(state, session_id)
    state["program"] = spec["argv"][0]
    environment = tool_environment(state)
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
    report = world.processes.open_report()
    state["memory_limit_bytes"] = raw.get("memory_limit_bytes")
    scopes = state["scopes"]
    scope = scopes.begin(
        "executor",
        capped=state["memory_limit_bytes"] is not None,
        start_reported=boundary.executor_started,
    )

    def start(name: str) -> Any:
        argv = boundary.launch_argv(
            name,
            float(raw["time_limit_seconds"]) - state.get("setup_seconds", 0.0),
            spec["argv"],
            names,
            reach,
            report,
            state["memory_limit_bytes"],
        )
        files, _ = the_driver.instruction_files(state)
        return world.processes.start(
            argv,
            environment,
            report,
            instruction_file,
            files.get("standard_output"),
            files.get("standard_error"),
        )

    try:
        state["boundary_process"] = scopes.start(scope, start)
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
