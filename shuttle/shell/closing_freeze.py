"""Step 11, take the closing freeze: one commit of the place's files, made by Shuttle.

The hook name readings share the freeze limit and happen outside the scope, before the script.
The script runs in a scope of its own with the limit on the scope, the way a gate is run
(shuttle.shell.gates). Afterwards the scope is
stopped by name and seen empty, and why it ended is read from it (`shuttle.shell.scoped_run`).
The step runs only when the executor's scope was seen empty, so nothing is writing the place. A
freeze that does not give a whole answer is a failed closing freeze: no closing fingerprint, the opening one stands.
A freeze whose own scope was not seen empty (or whose stop raised) is that too, and also ends the
run with its stop not confirmed, as a call's box not seen empty does: a freeze writes into the
place's git folders, so something may still be writing the place (`shuttle.shell.box_not_empty`).
"""

from shuttle.core import boundary, place
from shuttle.core.scope_names import ScopeKind
from shuttle.core.scope_runs import FreezeRun
from shuttle.core.shapes import LimitPassed, RunState, StepResult
from shuttle.shell import box_not_empty, the_place


def freeze(state: RunState, kind: ScopeKind) -> StepResult:
    """One freeze of the place's files in a scope of `kind` ("freeze" or "setup_freeze"), the result as
    `place.closing_result` gives it. The closing freeze and the comparison after the setup call
    are this, each in a scope of its own."""
    world, raw = state["world"], state["raw"]
    source = state["facts"]["header_source"]
    if source is None:
        raise RuntimeError("no header source: the document was not read")
    opening = state["stand_ins"]["opening_fingerprint"]
    scopes = state["scopes"]
    git_environment = place.git_environment(
        world.environment.read_variable("PATH"), state["repository"]
    )
    limit = raw.get("freeze_limit_seconds") or raw["time_limit_seconds"]
    started = world.clock.now()

    def seconds_left() -> float:
        left = place.freeze_time_left(limit, world.clock.now() - started)
        if left <= 0.0:
            raise LimitPassed("the freeze has no time left to read configured hook names")
        return left

    try:
        environment = the_place.reference_write_environment(
            world.git, state["repository"], git_environment, seconds_left
        )
    except (OSError, LimitPassed) as error:
        return place.freeze_hook_read_failed(
            isinstance(error, LimitPassed), world.clock.now() - started
        )

    scope = scopes.begin(kind)
    for variable in boundary.BUS_VARIABLES:  # to reach the user's systemd
        value = world.environment.read_variable(variable)
        if value is not None:
            environment[variable] = value
    answer = None

    run = FreezeRun(
        limit,
        state["repository"]["work_tree"],
        opening["fingerprint"],
        source["request_id"],
        environment,
        raw["thread"],
        raw["round"],
        state.get("opening_file_record", b""),
        world.identity.interpreter(),
    )
    try:
        answer = scopes.start(scope, run)
    except (OSError, ValueError):
        answer = None
    finally:  # whatever happened, nothing of the freeze's is left running
        # a box not seen empty (or a stop that raised) ends the run as a call's does: something
        # may still be writing the place
        ended = box_not_empty.finish(state, scope, kind)
    result = place.closing_result(answer, ended.why, ended.the_seconds())
    if not ended.empty or not result["ok"] or result["fingerprint"] == opening["fingerprint"]:
        return result
    try:
        paths = world.git.commit_paths(run.place, git_environment, result["fingerprint"])
        return place.checked_closing_result(result, paths)
    except Exception:
        return place.checked_closing_result(result, None)


def step(state: RunState) -> None:
    source = state["facts"]["header_source"]
    if source is None:
        raise RuntimeError("no header source: the document was not read")
    result = freeze(state, "freeze")
    state["stand_ins"]["closing_freeze"] = result
    state["facts"]["closing_freeze"] = "ok" if result["ok"] else "failed"
    if not result["ok"]:
        state["problems"]["closing_freeze"] = result["problem"]
