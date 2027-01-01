"""The executor driver a document names, and what the shell gathers for it.

The only module of the shell that reaches the table of drivers: every step asks here, so no step
names a driver. What is gathered is looked at, never opened: whether the program is found,
whether the login's name is there, and whether each source the driver's setup needs is there.
"""

from collections.abc import Callable, Iterator, Mapping
from typing import Any

from shuttle.core import boundary, decisions, line_reader, parts, program_held, relay, run_area
from shuttle.core.drivers import table
from shuttle.core.drivers.interface import Driver
from shuttle.core.shapes import (
    DriverFacts,
    LaunchContext,
    Line,
    Operations,
    OutputFiles,
    RunState,
    SavedOutput,
)
from shuttle.shell import inside_area, the_reach


def of(raw: Mapping[str, Any]) -> Driver:
    """The driver the checked document names."""
    return table.DRIVERS[raw["executor"]["name"]]


def caller_variables(world: Operations, driver: Driver) -> dict[str, str]:
    """The caller's variables the driver reads, those that are set."""
    found: dict[str, str] = {}
    for name in driver.READS:
        value = world.environment.read_variable(name)
        if value is not None:
            found[name] = value
    return found


def gather(
    world: Operations,
    raw: Mapping[str, Any],
    inputs_accepted: bool,
    looked: Callable[[str | None, str | None, str | None], None],
    caller_path: str | None,
) -> tuple[DriverFacts, boundary.ProgramFacts]:
    """What the driver's check reads, and what the decision on whether the box shows its program
    reads: where the caller's machine finds the program the driver asks for and the file that
    leads to (looked at only when it is found), with the paths the box would show. Those are
    gathered only when the input checks passed: a document refused for its place, reach or
    references has no reach to judge the program against, and is refused anyway. `looked` is
    handed the two paths and the file's identity as soon as the look returns, so a later failure
    does not lose them. The identity is what each call's start compares (`unconfirmed_line`).
    `caller_path` is the PATH the box is given, so the program is the one found with it."""
    driver = of(raw)
    login = driver.login_path(caller_variables(world, driver))
    found = world.processes.find_program(driver.program(raw["executor"]["settings"]), caller_path)
    resolves_to = None if found is None else world.boundary.resolve(found)
    identity = None if resolves_to is None else world.files.identity(resolves_to)
    looked(found, resolves_to, identity)
    login_found = login is not None and world.files.exists(login)
    driver_facts = decisions.driver_facts(raw, found is not None, login_found)
    program: boundary.ProgramFacts = {
        "found_at": found,
        "folder_leads_to": None,
        "resolves_to": resolves_to,
        "shown": None,
        "records": None,
        "runtime": None,
        "home": None,
    }
    if found is not None and inputs_accepted:
        program["folder_leads_to"] = world.boundary.resolve(boundary.folder_of(found))
        program["shown"] = the_reach.shown(world, raw)
        program["records"] = world.boundary.resolve(raw["records_location"])
        program["runtime"], program["home"] = the_reach.account_folders(world)
    if inputs_accepted and driver.endpoint(raw["executor"]["settings"]) is not None:
        program["relay_helpers"], program["relay_area_root"] = relay_helpers(world, raw)
    return driver_facts, program


def relay_helpers(
    world: Operations, raw: Mapping[str, Any]
) -> tuple[dict[str, boundary.ProgramFacts], str]:
    """What the check reads of each program the relay needs, found on this process's PATH, which
    is the narrowed one, and the folder run areas are made in, resolved."""
    shown = the_reach.shown(world, raw)
    records = world.boundary.resolve(raw["records_location"])
    runtime, home = the_reach.account_folders(world)
    path = world.environment.read_variable("PATH")
    found: dict[str, boundary.ProgramFacts] = {}
    for name in ("socat", "python3", "setpriv"):
        program = world.processes.find_program(name, path)
        found[name] = {
            "found_at": program,
            "resolves_to": None if program is None else world.boundary.resolve(program),
            "folder_leads_to": None
            if program is None
            else world.boundary.resolve(boundary.folder_of(program)),
            "shown": shown,
            "records": records,
            "runtime": runtime,
            "home": home,
        }
    temporary = world.files.temporary_folder()
    return found, world.boundary.resolve(temporary) or temporary


def found_programs(program: boundary.ProgramFacts) -> dict[str, str]:
    """The paths the check found for the relay's programs, by name; empty without an endpoint."""
    return {
        name: helper["found_at"]
        for name, helper in program.get("relay_helpers", {}).items()
        if helper["found_at"] is not None
    }


def relay_for_launch(state: RunState) -> relay.Relay | None:
    """The relay the launch starts, of the programs the check found and did not refuse; None for a
    run that names no endpoint."""
    raw = state["raw"]
    endpoint = of(raw).endpoint(raw["executor"]["settings"])
    if endpoint is None:
        return None
    found = state["relay_programs"]
    return relay.Relay(endpoint, found["socat"], found["python3"], found["setpriv"])


def unconfirmed_line(state: RunState) -> str | None:
    """None when the call about to start may start the program the check found; otherwise the line
    that says why it may not (`program_not_confirmed`). A look that raises, of whatever kind, is a
    program that could not be looked at: refused, never an error of the run. It is asked before
    anything of the call is made, so a refused call leaves nothing behind."""
    world = state["world"]
    look = state.get("program_look")
    found = None if look is None else look["found_at"]
    leads_to = identity = None
    if found is not None:
        try:
            leads_to = world.boundary.resolve(found)
            identity = world.files.identity(leads_to)
        except BaseException:  # whatever the look raises: the file could not be looked at
            leads_to = identity = None
    why = program_held.refusal(look, leads_to, identity)
    return None if why is None else program_held.line(found, why)


def launch_context(state: RunState) -> LaunchContext:
    """What a launch command is built from; a standard setting the document left out is the
    cautious one (the check has refused a driver that needs it). The program is the path the
    check's look found: a call never looks the name up again."""
    raw, run_area = state["raw"], state["run_area"]
    look = state.get("program_look")
    program = None if look is None else look["found_at"]
    if program is None:
        raise RuntimeError("no program: the check did not find one")
    network, changes = decisions.standard_settings(raw)
    return {
        "program": program,
        "place": state["reach"]["place"],
        "run_area": run_area,
        "network": network is True,
        "changes_allowed": changes is True,
        "strict_box": state["reach"]["strict_box"],
    }


# The longest line read from the tool's output, named once in the line reader. It bounds what one
# line can cost; the stream as a whole has no size limit, since it is never held.
LINE_LIMIT = line_reader.LINE_LIMIT


def instruction_files(state: RunState) -> tuple[OutputFiles, bool]:
    """Where the instruction call's own files are (its event stream, standard error and final
    message) and whether they are in the run area: they are, in a run of one call, where the
    driver says its tool leaves them; in a run of three calls they are in a private folder of
    Shuttle's own, which no box shows."""
    held = state.get("instruction_files")
    if held is not None:
        return held, state["instruction_files_in_area"]
    return of(state["raw"]).output_files(state.get("run_area") or ""), True


def instruction_reply_unknown(state: RunState) -> bool:
    if of(state["raw"]).REPLY_IN_OUTPUT:
        default = parts.output_reply_to_keep(
            state["facts"].get("launch") == "ok", False, inside_area.UNLOOKED, None, False
        )
        return state.get("output_reply_to_keep", default) == "cannot tell"
    _, in_area = instruction_files(state)
    return parts.instruction_reply_unknown(
        in_area, state["facts"].get("launch"), state.get("instruction_reply_found")
    )


def saved_instruction_output(
    state: RunState, files: OutputFiles, session: str | None, in_area: bool
) -> SavedOutput | None:
    driver = of(state["raw"])
    area = state.get("run_area")
    if not area or (driver.REPLY_IN_OUTPUT and not decisions.stop_is_confirmed(state["facts"])):
        return None
    return saved_output(state["world"], driver, area, session, files, in_area)


def saved_output(
    world: Operations,
    driver: Driver,
    run_area: str,
    session_record: str | None,
    files: OutputFiles | None = None,
    in_area: bool = True,
) -> SavedOutput:
    """What the tool left, each file a single pass over its lines, or None when it is not there
    or cannot be opened. `session_record` is the name of the one session record the decision found
    (shuttle.shell.session_record), None when there is not one."""
    files = driver.output_files(run_area) if files is None else files

    def lines(name: str | None, inside: bool = True) -> Iterator[Line] | None:
        if name is None or (inside and inside_area.look(world, run_area, name) != "file"):
            return None  # a name reached through a link, or that is one, is not read
        try:
            if inside and driver.REPLY_IN_OUTPUT:
                return world.files.read_lines(name, LINE_LIMIT, False)
            return world.files.read_lines(name, LINE_LIMIT)
        except OSError:
            return None

    return {
        "events": lines(files.get("events"), in_area),
        "last_message": lines(files.get("last_message"), in_area),
        "session_record": lines(session_record),
    }


def missing_setup_source(world: Operations, raw: Mapping[str, Any]) -> str | None:
    """The first path the driver's set-up needs and that is not there, or None; looked at, never
    opened. The run's set-up fails on exactly such a path."""
    driver = of(raw)
    requests = driver.setup_requests(raw["executor"]["settings"], caller_variables(world, driver))
    followed = run_area.followed_sources(requests)

    def there(source: str) -> bool:
        return world.files.exists(world.boundary.resolve(source) if source in followed else source)

    return next((s for s in run_area.required_sources(requests) if not there(s)), None)
