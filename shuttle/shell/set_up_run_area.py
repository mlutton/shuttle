"""Step 5, set up the run area: the run's own folder, and what the driver's setup asks of it.

The folder is made new, empty and private, named for the run, with a lock held beside it for as
long as the run lives. The driver's requests (shuttle.core.run_area) are
turned into a plan by the core and carried out here, in order, through the world's operations:
each path the plan writes is inside the area. Copy and variable sources are only read.
The folder is remembered in the state as soon as
it exists, so the tear-down finds it however this step ends. A refused plan or a failed action
fails the step with one line saying which.
"""

import contextlib
from collections.abc import Sequence
from typing import assert_never

from shuttle.core import decisions, relay, run_area
from shuttle.core.shapes import Operations, RunState, SetupRequest, SetupStep, StepResult
from shuttle.shell import sweep_run_areas, the_driver


def _carry_out(state: RunState, step: SetupStep) -> None:
    files = state["world"].files
    match step["do"]:
        case "folder":
            files.make_folders(step["target"])
        case "copy":
            # a link is followed only where the request said so (a login kept elsewhere and linked
            # to); the file it leads to is what is copied
            source = (
                state["world"].boundary.resolve(step["source"])
                if step.get("follow")
                else step["source"]
            )
            if step.get("optional") and not files.exists(source):
                return  # the request said a missing source is no error
            files.copy_path(source, step["target"], step["leave_out"])
        case "write":
            files.write_new(step["target"], step["text"])
            if step.get("check_after_run"):
                state["checked_file"] = step["target"], step["text"].encode()
        case "read_variable":
            data = files.read_bounded(step["source"], run_area.VARIABLE_READ_BYTES, True)
            value = run_area.variable_from_file(data)
            if value is None:
                raise ValueError("invalid variable file")
            state["setup_variables"][step["variable"]] = value
        case "writable":
            files.make_writable(step["target"])
        case never:
            assert_never(never)  # the type checker refuses a kind of step with no case here


def _for(step: SetupStep) -> str:
    """What a failed copy names: the file it was to copy and what to do about it. The name is the
    caller's own path, shown as a quoted literal."""
    if step["do"] != "copy":
        return ""
    return (
        f" on {step['source']!r}; give a regular file the run may read at that path "
        "(a pipe, a device or a socket cannot be copied), or take it out of the tool's setup"
    )


def _make_area(world: Operations, run_part: str) -> str:
    """The run's area and its lock. The lock is made and held first, so the area is never on disk
    with its lock free while its Shuttle lives: a sweep that finds the area of a live run finds
    the lock held. A lock whose area could
    not be made is let go and removed."""
    files = world.files
    area = f"{files.temporary_folder()}/{run_area.area_name(run_part)}"
    lock = run_area.lock_path(area)
    files.create_lock(lock)
    try:
        files.make_private_folder(area)
    except BaseException:
        with contextlib.suppress(OSError):
            files.release_lock(lock, True)
        raise
    return area


def set_up(state: RunState, requests: Sequence[SetupRequest]) -> StepResult:
    world = state["world"]
    problem = run_area.refusal(requests)
    if problem:  # refused before anything is made
        state["problems"]["setup"] = f"{problem}; nothing was made and nothing was launched"
        return {"ok": False}
    sweep_run_areas.sweep_before_the_run_makes_its_area(state)
    area = _make_area(world, state["run_part"])
    state["run_area"] = area
    plan = run_area.plan(area, requests)
    state["setup_variables"] = plan["variables"]
    for number, step in enumerate(plan["steps"], 1):
        try:
            _carry_out(state, step)
        except (OSError, ValueError) as error:
            if isinstance(error, ValueError) and step["do"] != "read_variable":
                raise
            if step["do"] == "read_variable":
                problem = run_area.variable_file_problem(step["source"])
                state["problems"]["setup"] = problem
                state["err"].write(problem + "\n")
                return {"ok": False}
            state["problems"]["setup"] = (
                f"setup step {number} ({step['do']}) failed ({type(error).__name__})"
                f"{_for(step)}; nothing was launched"
            )
            return {"ok": False}
    return {"ok": True}


def _prepare_reply_work(state: RunState) -> None:
    # Make it before the bounded observation so a timeout cannot lose the path for tear-down.
    source = state["facts"].get("header_source")
    if source is None:
        return
    folder = decisions.join_path(source["records_location"], f"{source['request_id']}.reply-work")
    with contextlib.suppress(OSError):
        state["world"].files.make_private_folder(folder)
        state["reply_work"] = folder


def step(state: RunState) -> None:
    raw = state["raw"]
    driver = the_driver.of(raw)
    requests = driver.setup_requests(
        raw["executor"]["settings"], the_driver.caller_variables(state["world"], driver)
    )
    result = set_up(state, requests)
    if result.get("ok") and driver.endpoint(raw["executor"]["settings"]) is not None:
        state["world"].files.make_private_folder(relay.folder(state["run_area"]))
    if result.get("ok") and driver.REPLY_IN_OUTPUT:
        _prepare_reply_work(state)
    state["stand_ins"]["setup"] = result
    state["facts"]["setup"] = "failed" if result.get("ok") is False else "ok"
