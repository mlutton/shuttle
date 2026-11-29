"""Step 7, launch the executor: start it in the boundary, with the limit and its reach.

The boundary is a systemd user scope around bubblewrap (shuttle.core.boundary). The scope owns the
time limit and the memory cap; nothing here times or measures the executor. The reach is built from resolved paths (the shell's
`the_reach` finds them), so the box binds what the checks looked at.
"""

from collections.abc import Sequence

from shuttle.core import boundary, decisions, fixed, notice, parts, run_area
from shuttle.core.shapes import Operations, RunState
from shuttle.shell import kinds, move_kept_files, statement_schema, the_driver, the_reach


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


def step(state: RunState) -> None:
    world = state["world"]
    raw = state["raw"]
    names = raw.get("environment", [])
    spec = the_driver.of(raw).launch(
        raw["executor"]["settings"], the_driver.launch_context(world, raw, state["run_area"])
    )
    state["program"] = spec["argv"][0]
    environment = tool_environment(state)
    instruction_file = put_instruction(state)
    source = state["facts"]["header_source"]
    if source is None:
        raise RuntimeError("no header source: the document was not read")
    if statement_flow(state) == parts.CLOSING_CALL:
        # kept now, from the file Shuttle has just written and before any executor exists: the
        # executor holds this file open as its standard input and could rewrite it
        state["instruction_sent_kept"] = move_kept_files.keep_output_file(
            world, source, "instruction_sent", instruction_file
        )
    name = boundary.scope_name(source["request_id"], state["run_part"])
    _, changes = decisions.standard_settings(raw)
    reach = reach_of(state, boundary.place_is_writable(changes))
    report = world.processes.open_report()
    state["memory_limit_bytes"] = raw.get("memory_limit_bytes")
    argv = boundary.launch_argv(
        name,
        float(raw["time_limit_seconds"]),
        spec["argv"],
        names,
        reach,
        report,
        state["memory_limit_bytes"],
    )
    state["started_at"] = world.clock.timestamp()
    state["clock_start"] = world.clock.now()
    files = the_driver.of(raw).output_files(state["run_area"])
    state["boundary_process"] = world.processes.start(
        argv,
        environment,
        report,
        instruction_file,
        files.get("standard_output"),
        files.get("standard_error"),
    )
    state["boundary_name"] = name
    # Peak memory and processor time are not read from the boundary yet.
    state["stand_ins"]["boundary"] = {fixed.STAND_IN_KEY: "boundary measurements"}
    state["facts"]["launch"] = "ok"
