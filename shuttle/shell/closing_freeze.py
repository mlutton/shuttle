"""Step 11, take the closing freeze: one commit of the place's files, made by Shuttle.

The git work is one command run to its end in a scope of its own with its limit on the scope,
the way a gate is run (shuttle.shell.gates): nothing here times it. Afterwards the scope is
stopped by name and seen empty, and why it ended is read from it (`shuttle.shell.scoped_run`).
The step runs only when the executor's scope was seen empty, so nothing is writing the place. A
freeze that does not give a whole answer is a failed closing freeze: no closing fingerprint, the opening one stands.
A freeze whose own scope was not seen empty (or whose stop raised) is that too, and also ends the
run with its stop not confirmed, as a call's box not seen empty does: a freeze writes into the
place's git folders, so something may still be writing the place (`shuttle.shell.box_not_empty`).
"""

from shuttle.core import boundary, place
from shuttle.core.scope_names import ScopeKind
from shuttle.core.shapes import FreezeAnswer, RunState, StepResult
from shuttle.shell import box_not_empty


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
    scope = scopes.begin(kind)
    environment = place.git_environment(world.environment.read_variable("PATH"))
    for variable in boundary.BUS_VARIABLES:  # to reach the user's systemd
        value = world.environment.read_variable(variable)
        if value is not None:
            environment[variable] = value
    answer = None

    def freeze_it(scope_name: str) -> FreezeAnswer:
        command = place.freeze_argv(
            scope_name,
            float(raw.get("freeze_limit_seconds") or raw["time_limit_seconds"]),
            world.boundary.resolve(raw["place"]),
            opening["fingerprint"],
            source["request_id"],
        )
        return world.git.freeze(command, environment)

    try:
        answer = scopes.start(scope, freeze_it, a_process=False)
    except (OSError, ValueError):
        answer = None
    finally:  # whatever happened, nothing of the freeze's is left running
        # a box not seen empty (or a stop that raised) ends the run as a call's does: something
        # may still be writing the place
        ended = box_not_empty.finish(state, scope, kind)
    return place.closing_result(answer, ended.why, ended.the_seconds())


def step(state: RunState) -> None:
    source = state["facts"]["header_source"]
    if source is None:
        raise RuntimeError("no header source: the document was not read")
    result = freeze(state, "freeze")
    state["stand_ins"]["closing_freeze"] = result
    state["facts"]["closing_freeze"] = "ok" if result["ok"] else "failed"
    if not result["ok"]:
        state["problems"]["closing_freeze"] = result["problem"]
