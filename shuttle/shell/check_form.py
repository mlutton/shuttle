"""The check form: python3 -m shuttle check <input document>

Runs every check a run would make before it launches (the document, the input checks, the
executor driver's check, whether the driver's pool has room, the gates, whether the request id is already used (`request_id_used`) or
already has its closing reference in the place's repository (`request_id_branch_exists`), and whether the records
location can take a record) and nothing more. It launches no executor, but it does start the
gates; it writes no record, does not claim the request id and keeps no pool slot. An absent request
id is generated and printed first, as a run prints it. A refusal is printed as the outcome
record a run would have written, on one line; the last two lines are a verdict and the words
that passing is not a promise.

Exit codes (the check form writes no record, so the exit code is not about one):
  0  the check ran to its end, passing or refusing
  1  the document could not be read far enough to check; one line on standard error says why
"""

import json
from typing import TextIO

from shuttle import __version__
from shuttle.core import decisions, refusals
from shuttle.core.refusals import Found
from shuttle.core.shapes import (
    Conclusion,
    Decision,
    Operations,
    Receipt,
    ReceiptFacts,
    RunState,
)
from shuttle.shell import (
    gates,
    input_checks,
    pool_slot,
    records,
    run,
    scoped_run,
    the_driver,
    the_paths,
)


class _PoolLookFailed(Exception):
    """The look at the driver's pool raised; its one argument is the error's name."""


def _pool_refusal(state: RunState) -> Found | None:
    try:
        refusal, wait = pool_slot.look(state, keep=False)
    except BaseException as error:  # an interrupt too: the check ends with its one line
        raise _PoolLookFailed(type(error).__name__) from error
    if wait is not None:
        state["retry_after_seconds"] = wait
    return refusal


def _id_claim_refusal(state: RunState) -> Found | None:
    """What the claim in a run would refuse, found by looking only: an id already used, or a
    records location that is not a folder that exists and can be written."""
    source = run.header_source_of(state)
    location, request_id = source["records_location"], source["request_id"]
    world = state["world"]
    if not world.files.usable_folder(location):
        return {
            "reason": "records_location_unusable",
            "step": "id_claim",
            "problem": decisions.claim_problem(
                "unusable", request_id, location, "not a usable folder"
            ),
        }
    real = the_paths.real_path_when_through_place(world, state["raw"], location)
    if real is not None:
        return {
            "reason": "records_location_unusable",
            "step": "id_claim",
            "problem": decisions.claim_problem("through_place", request_id, location, real),
        }
    if world.files.exists(records.request_path(location, request_id)) or world.files.exists(
        records.outcome_path(location, request_id)
    ):
        return {
            "reason": "request_id_used",
            "step": "id_claim",
            "problem": decisions.claim_problem("used", request_id, location, ""),
        }
    return None


def _every_check(state: RunState) -> list[Found | None]:
    """Every check, in the order a run makes them. A document whose shape is refused has nothing
    further to look at."""
    world, raw = state["world"], state["raw"]
    shape = state["facts"].get("input_check")
    if shape:
        return [
            {"reason": shape, "step": "input_check", "problem": state["problems"]["input_check"]}
        ]
    inputs = input_checks.run_input_checks(world, raw)
    found: list[Found | None] = [_id_claim_refusal(state), *inputs]
    state["program_look"] = {
        "returned": False,
        "found_at": None,
        "resolves_to": None,
        "identity": None,
    }
    reason, text = run.driver_check(state, refusals.first_refusal(inputs) is None)
    if reason:
        found.append({"reason": reason, "step": "executor_driver_check", "problem": text or ""})
    found.append(_pool_refusal(state))
    gate_refusal, _ = gates.run_gates(world, state["scopes"], raw.get("gates", []), lambda: None)
    missing = the_driver.missing_setup_source(world, raw)
    setup: Found | None = None
    if missing is not None and not reason:
        setup = {
            "reason": "setup_failed",
            "step": "setup",
            "problem": f"the driver's set-up needs {missing!r}, which is not there; a run would "
            "end here, so nothing was launched; make it exist or choose another executor",
        }
    return [*found, gate_refusal, setup]


def _receipt(state: RunState, decision: Decision, problems: str) -> Receipt:
    world = state["world"]
    facts: ReceiptFacts = {
        "receipt_id": world.identity.new_id(),
        "request_id": run.header_source_of(state)["request_id"],
        "execution_version": __version__,
        "execution_commit": state.get("execution_commit"),
        "program_look": state.get("program_look"),
        "host": world.identity.host_name(),
        "input_hash": state.get("input_hash"),
        "launched": False,
        "started_at": None,
        "ended_at": None,
        "executor_duration": None,
        "exit_code": None,
        "signal": None,
        "executor_driver_observations": None,
        "stand_ins": {},
        "reason_text": problems,
        # The pool's wait belongs to its refusal when that is the one the record names.
        "retry_after_seconds": state.get("retry_after_seconds")
        if decision["failed_step"] == "pool"
        else None,
    }
    return decisions.build_receipt(decision, facts)


def _record_text(state: RunState, refusal: Found, problems: str) -> str:
    world = state["world"]
    # An id used before is not the refusal's step order: the decision takes the first found.
    decision: Decision = {
        "ending": "could_not_start",
        "reason": refusal["reason"],
        "failed_step": refusal["step"],
    }
    header = decisions.build_header(
        "outcome", run.header_source_of(state), world.identity.new_id(), world.clock.timestamp()
    )
    record = {"header": header, "receipt": _receipt(state, decision, problems)}
    return json.dumps(record)


def _conclude(state: RunState) -> Conclusion:
    if state["facts"].get("unreadable"):
        return decisions.conclude({"kind": "unreadable", "problem": state.get("problem")})
    found = _every_check(state)
    refusal = refusals.first_refusal(found)
    text = _record_text(state, refusal, refusals.all_problems(found)) if refusal else None
    return refusals.conclude_check(refusal, text)


def _not_completed(error_name: str) -> Conclusion:
    return decisions.conclude(
        {
            "kind": "unreadable",
            "problem": f"the check could not be completed ({error_name}); "
            "nothing was launched or written; it says nothing about the input",
        }
    )


def check(
    document_path: str,
    out: TextIO,
    err: TextIO,
    world: Operations,
    scopes_for: scoped_run.ScopesFor,
) -> int:
    state: RunState = {
        "document_path": document_path,
        "out": out,
        "err": err,
        "world": world,
        "facts": {},
        "stand_ins": {},
        "problems": {},
        "signal": None,
    }
    run.read_and_validate_document(state)
    run.print_request_id(state)
    state["run_part"] = world.identity.new_id()  # no record holds it: the check's own scopes only
    source = state["facts"].get("header_source")
    if source is not None:  # a document read too little to have an id makes no scope
        state["scopes"] = scopes_for(source["request_id"], state["run_part"])
    try:
        conclusion = _conclude(state)
    except _PoolLookFailed as error:
        conclusion = _not_completed(error.args[0])
    except Exception as error:  # fail closed: say what was not done
        conclusion = _not_completed(type(error).__name__)
    for line in conclusion["stdout"]:
        out.write(line + "\n")
    for line in conclusion["stderr"]:
        err.write(line + "\n")
    return conclusion["exit"]
