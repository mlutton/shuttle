"""Step 12, deliver: the closing commit goes to a branch of the repository, when it should.

Which branch, and why, is `shuttle.core.delivery.target`. The write is one `git update-ref` with
the value the branch must have, so the check and the write are one step in git; a branch that was
moved after the run began is never overwritten. A named branch that cannot be written is followed
by one write to the branch of the request id. The write goes through the repository recorded
before any executor ran, with the environment that names it, never the place's own `.git` found
again after the executor ran.
"""

from shuttle.core import decisions, delivery, parts, place
from shuttle.core.shapes import RunState, StepResult
from shuttle.shell import launch_executor


def deliver(state: RunState) -> StepResult:
    world, raw, facts = state["world"], state["raw"], state["facts"]
    started = world.clock.now()
    source = facts["header_source"]
    if source is None:
        raise RuntimeError("no header source: the document was not read")
    request_id = source["request_id"]
    opening = state["stand_ins"]["opening_fingerprint"]["fingerprint"]
    closing = state["stand_ins"]["closing_freeze"]["fingerprint"]
    chosen = delivery.target(
        delivery.destination_of(raw),
        decisions.ending_at_delivery(
            facts,
            bool(state["signal"]),
            launch_executor.statement_flow(state) == parts.CLOSING_CALL,
        ),
        request_id,
        closing != opening,
    )
    if chosen is None:
        return delivery.nothing_delivered(world.clock.now() - started)
    environment = place.git_environment(
        world.environment.read_variable("PATH"), state["repository"]
    )
    where = state["repository"]["work_tree"]
    try:
        tips: dict[str, str] | None = world.git.branch_tips(where, environment)
    except OSError:
        tips = None  # the named branch is not tried: what it must be now is not known
    tried = delivery.attempts(chosen, request_id)
    for branch, reason in tried:
        if reason == delivery.ASKED_BRANCH and tips is None:
            continue
        try:
            world.git.update_ref(
                where,
                environment,
                f"refs/heads/{branch}",
                closing,
                delivery.old_value(branch, reason, tips or {}, opening),
            )
        except (OSError, ValueError):
            continue
        return delivery.delivered(closing, branch, reason, world.clock.now() - started)
    return delivery.not_delivered([branch for branch, _ in tried], world.clock.now() - started)


def step(state: RunState) -> None:
    result = deliver(state)
    state["stand_ins"]["delivery"] = result
    state["facts"]["delivery"] = "ok" if result["ok"] else "failed"
    if not result["ok"]:
        state["problems"]["delivery"] = result["problem"]
