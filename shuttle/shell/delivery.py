"""Delivery: the closing commit goes to a branch of the repository, when it should
(`shuttle.core.delivery.target` chooses which). The write is one `git update-ref` with
the value the branch must have, so the check and the write are one step in git; a branch that was
moved after the run began is never overwritten. The write goes through the repository recorded
before any executor ran, with the environment that names it, never the place's own `.git` found
again after the executor ran. The whole step is bounded (`fixed.DELIVERY_LIMIT_SECONDS`): each git
call is given the time left and stops git when it passes, so a hang cannot stop the outcome record.
"""

from collections.abc import Mapping

from shuttle.core import decisions, delivery, parts, place
from shuttle.core.shapes import LimitPassed, Operations, Repository, RunState, StepResult
from shuttle.shell import launch_executor, stop_record, the_place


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
            stop_record.cause(state) is not None,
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
    try:
        written = _write(
            world, state["repository"], environment, chosen, request_id, (opening, closing), started
        )
    except LimitPassed:
        return delivery.not_confirmed(world.clock.now() - started)
    if written is None:
        tried = delivery.attempts(chosen, request_id)
        return delivery.not_delivered([name for name, _ in tried], world.clock.now() - started)
    return delivery.delivered(closing, *written, world.clock.now() - started)


def _seconds_left(world: Operations, started: float) -> float:
    """The time the step has left, for the next git call. With none left the call is not made:
    the step is as if the call had passed its limit."""
    left = delivery.time_left(world.clock.now() - started)
    if left <= 0.0:
        raise LimitPassed("the delivery has no time left")
    return left


def _write(
    world: Operations,
    repository: Repository,
    environment: Mapping[str, str],
    chosen: tuple[str, str],
    request_id: str,
    commits: tuple[str, str],
    started: float,
) -> tuple[str, str] | None:
    """The branch and reason of the write that went through, or None when no write went through.
    A call that passes the step's limit raises LimitPassed, and no other attempt follows: the time
    is spent, and the earlier write may or may not have gone through."""
    opening, closing = commits
    where = repository["work_tree"]
    try:
        tips: dict[str, str] | None = world.git.branch_tips(
            where, environment, _seconds_left(world, started)
        )
    except OSError:
        tips = None  # the named branch is not tried: what it must be now is not known
    try:
        environment = the_place.reference_write_environment(
            world.git, repository, environment, lambda: _seconds_left(world, started)
        )
    except OSError:
        return None
    for branch, reason in delivery.attempts(chosen, request_id):
        if reason == delivery.ASKED_BRANCH and tips is None:
            continue
        try:
            world.git.update_ref(
                where,
                environment,
                f"refs/heads/{branch}",
                closing,
                delivery.old_value(branch, reason, tips or {}, opening),
                _seconds_left(world, started),
            )
        except (OSError, ValueError):
            continue
        return branch, reason
    return None


def step(state: RunState) -> None:
    result = deliver(state)
    state["stand_ins"]["delivery"] = result
    state["facts"]["delivery"] = "ok" if result["ok"] else "failed"
    if not result["ok"]:
        state["problems"]["delivery"] = result["problem"]
