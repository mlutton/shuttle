"""The gates: named checks run before the executor starts.

A gate is a command with its own limit. It is read-only by its nature: it is started with PATH
only in its environment and answers by its exit code (0 yes, 1 no, anything else, a limit passed
or a start that failed: failed). Each runs in a scope of its own (shuttle.core.boundary) with its
limit on the scope: nothing here times it. After it ends the scope is stopped by name and seen
empty and why it ended is read from the scope (`shuttle.shell.scoped_run`), whether or not it
reported that it started and after a start that failed, since a start that was not reported may
still have made the scope. The same holds whatever ends the wait for the gate, an error or an
interrupt included: the scope is stopped by name and the error goes on. `boundary.gate_answer`
decides the answer, and the first that is not a yes refuses the run, naming the gate and its
answer. A gate whose box was not seen empty (its stop raised, or what was read after it did not
show the scope settled) is told to the caller, who lists it among the boxes not seen empty
(`shuttle.shell.box_not_empty`); it is a failed gate all the same, and the refusal says so in the
one sentence for it.
"""

import contextlib
from collections.abc import Callable
from typing import Any

from shuttle.core import boundary, decisions, refusals
from shuttle.core.refusals import Found
from shuttle.core.shapes import Document, Operations, StepResult
from shuttle.shell import scoped_run

POLL_SECONDS = 0.05  # how often the wait for a gate's exit looks again; it is not a deadline


def ask_gate(
    world: Operations,
    scopes: scoped_run.Scopes,
    gate: Document,
    environment: dict[str, str],
    position: int,
    not_seen_empty: Callable[[], None],
) -> str:
    """Run one gate in its scope, wait for it to end, and return its answer: yes, no or failed.
    `not_seen_empty` is called once when the gate's box was not seen empty, whether the gate gave
    an answer or an exception leaves instead (its stop raised, or a read after it). A gate not
    seen empty answers failed; that is all it changes about the gate."""
    scope = scopes.begin("gate", position=position, start_reported=boundary.gate_started)
    try:
        answer = _answer_of(world, scopes, scope, gate, environment)
    except BaseException:
        if scopes.not_seen_empty(scope):
            not_seen_empty()
        raise
    if scopes.not_seen_empty(scope):
        not_seen_empty()
    return answer


def _answer_of(
    world: Operations,
    scopes: scoped_run.Scopes,
    scope: scoped_run.ScopeId,
    gate: Document,
    environment: dict[str, str],
) -> str:
    def start(name: str) -> Any:
        report = world.processes.open_report()
        argv = boundary.gate_argv(
            name, float(gate["limit_seconds"]), [gate["command"], *gate["arguments"]], report
        )
        return world.processes.start(argv, environment, report)

    try:
        process = scopes.start(scope, start)
    except (OSError, ValueError):
        return refusals.gate_answer(False, None, False)
    try:
        while (returncode := world.processes.wait(process, POLL_SECONDS)) is None:
            pass  # the scope ends the gate when its limit runs out
    except BaseException:
        # whatever ends the wait, the scope is not left to its own limit: it is stopped by name
        # and read, and the error that ended the wait goes on, not one the stop itself raises
        with contextlib.suppress(Exception):
            scopes.finish(scope)
        raise
    ended = scopes.finish(scope)
    if ended.clock_error is not None:
        raise ended.clock_error  # as a read of the clock in the gate's own step would have raised
    for late in (ended.report_error, ended.wait_error):
        if late is not None and not isinstance(late, Exception):
            raise late  # an interrupt or an exit is never dropped
    if ended.report_error is not None:
        raise ended.report_error  # the start's report could not be read: not an answer, as before
    if not ended.start_reported:
        return refusals.gate_answer(False, None, False)
    # the status the wait saw: the read after the stop is only a second look, and a gate's answer
    # does not hang on it
    return boundary.gate_answer(ended.report, ended.why, returncode)


def run_gates(
    world: Operations,
    scopes: scoped_run.Scopes,
    gates: list[Document],
    not_seen_empty: Callable[[], None],
) -> tuple[Found | None, StepResult]:
    """Ask every gate in order, stopping at the first that does not say yes.

    Every scope is made by `scopes`, the run's own (a run that writes a request record has the
    record's id as its part; the check form, which writes none, a fresh one), so a gate's scope is
    never one that another run, or a check of the same document, makes.

    `not_seen_empty` is called when a gate's box was not seen empty (see `ask_gate`), whether or
    not the gates step then returns; a refusal that follows says so in the one sentence.

    Returns the refusal (or None) and the step's result: the time the gates took.
    """
    environment = decisions.build_environment([], _path_only(world))
    for (
        variable
    ) in boundary.BUS_VARIABLES:  # to reach the user's systemd; the gate is not given them
        value = world.environment.read_variable(variable)
        if value is not None:
            environment[variable] = value
    started = world.clock.now()
    answers: list[tuple[str, str]] = []
    unseen = False

    def note() -> None:
        nonlocal unseen
        unseen = True
        not_seen_empty()

    for index, gate in enumerate(gates):
        answers.append((gate["name"], ask_gate(world, scopes, gate, environment, index, note)))
        if answers[-1][1] != "yes":
            break
    refusal = refusals.check_gates(answers)
    if refusal is not None and unseen:
        refusal = {
            **refusal,
            "problem": f"{refusal['problem']}; {boundary.not_seen_empty_line('gate')}",
        }
    return refusal, {"duration_seconds": world.clock.now() - started}


def _path_only(world: Operations) -> dict[str, str]:
    path = world.environment.read_variable("PATH")
    return {} if path is None else {"PATH": path}
