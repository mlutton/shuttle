"""The functional core: every decision, as a pure function over plain data.

Nothing here touches a file, the clock, the environment or a process.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, cast

from shuttle.core import (
    boundary,
    delivery,
    exit_codes,
    fixed,
    open_runs,
    pairs,
    parts,
    place,
    pools,
    refusals,
    run_area,
    statement_shape,
    status,
    steps,
    stop,
    tokens,
    unconfirmed,
)
from shuttle.core.drivers import table
from shuttle.core.shapes import (
    Conclusion,
    Decision,
    Document,
    DocumentCheck,
    DriverFacts,
    EndingGroup,
    ExecutionGroup,
    ExecutorDriverGroup,
    ExecutorGroup,
    Facts,
    HeaderSource,
    Outcome,
    OutcomeRecord,
    Pair,
    ProgramLook,
    Receipt,
    ReceiptFacts,
    RecordHeader,
    StepResult,
)
from shuttle.core.steps import stop_is_confirmed as stop_is_confirmed

# ---------------------------------------------------------------- the ending

_LAUNCH = ("ok", "failed", "program_not_started", "program_not_confirmed", "stopped_before")
_WAIT = ("exited", "time_limit", "memory_limit", "stop_record", "signal", "error")
_CNS = "could_not_start"
_EF = "execution_failed"


def _decision(ending: str, reason: str = fixed.NONE, failed_step: str = fixed.NONE) -> Decision:
    return {"ending": ending, "reason": reason, "failed_step": failed_step}


def _before_launch_error(step: str) -> Decision:
    """Execution itself broke before the executor started, in this step."""
    return _decision(_CNS, "execution_error", step)


def _after_launch_error() -> Decision:
    """Execution itself broke after the executor started, in a step that is not known."""
    return _decision(_EF, "execution_error", fixed.CANNOT_TELL)


def decide_ending(facts: Facts) -> Decision:
    """Decide the ending from facts. Total: it never raises.

    For every combination of fact values, including facts that are missing or
    "cannot tell", it returns an (ending, reason, failed step) that the fixed
    list allows. A fact it cannot make sense of is "execution_error".

    The facts, by step of a run (a step that did not run has no fact):
      id_claim: "ok", "used" or "unusable".
      input_check, executor_driver_check, pool: None, or the reason code of the refusal.
      gates: "ok", "no" or "failed". setup, opening_freeze: "ok" or "failed".
      launch: "ok", "failed" (the executor was never reported forked), "program_not_started" (it
        was, and the program was never reported running), "program_not_confirmed" (the file at the
        program's path was not the one the check looked at, so the call was never started) or
        "stopped_before".
      wait: "exited", "time_limit", "memory_limit", "stop_record", "signal" or "error".
      stop: "confirmed" or "not_confirmed". closing_freeze, delivery: "ok" or "failed".
      closing_wait: only in a run that asks by closing call: "stop_record" or "signal", a stop
        from outside that kept the call from being made (whatever the instruction's wait) or that
        stopped the call. The ending is that stop only when the wait was "exited". Any other
        value changes nothing (a closing call that failed, passed its own limit or answered in
        the wrong shape leaves the work standing, so the ending is the instruction's).

    The executor's exit code and signal, and anything that happens after delivery
    (observing, kept files, teardown, the record write), are not read.
    """
    try:
        decision = _decide(facts)
    except Exception:
        return _after_launch_error()
    if check_decision(decision):
        return _after_launch_error()
    return decision


def _decide(f: Facts) -> Decision:
    before = _decide_before_launch(f)
    if before is not None:
        return before
    launch = f.get("launch")
    if launch == "failed":
        return _decision(_CNS, "launch_failed", "launch")
    if launch == "program_not_started":
        return _decision(_CNS, "program_not_started", "launch")
    if launch == "program_not_confirmed":
        return _decision(_CNS, "program_not_confirmed", "launch")
    if launch == "stopped_before":
        return _decision(_CNS, "stopped")
    if launch != "ok":
        return _before_launch_error("launch")
    return _decide_after_launch(f)


def _decide_before_launch(f: Mapping[str, object]) -> Decision | None:
    """The decision when a step before the launch refused or failed, else None."""
    claim = f.get("id_claim", "ok")
    if claim == "used":
        return _decision(_CNS, "request_id_used", "id_claim")
    if claim == "unusable":
        return _decision(_CNS, "records_location_unusable", "id_claim")
    if claim != "ok":
        return _before_launch_error("id_claim")
    for step in ("input_check", "executor_driver_check", "pool"):
        reason = f.get(step)
        if reason is None:
            continue
        if (
            isinstance(reason, str)
            and reason in fixed.REASONS_BY_ENDING[_CNS]
            and step in fixed.STEPS_FOR_REASON[reason]
        ):
            return _decision(_CNS, reason, step)
        return _before_launch_error(step)
    for step, bad in (
        ("gates", {"no": "gate_said_no", "failed": "gate_failed"}),
        ("setup", {"failed": "setup_failed"}),
        ("opening_freeze", {"failed": "freeze_failed"}),
    ):
        value = f.get(step)
        if value is None or value == "ok":
            continue
        if isinstance(value, str) and value in bad:
            return _decision(_CNS, bad[value], step)
        return _before_launch_error(step)
    return _decide_setup_call(f.get("setup_call"))


def _decide_setup_call(value: object) -> Decision | None:
    """The decision when the setup call of a run of three calls ended the run before the
    instruction (its value is the reason it names), else None. A box not seen empty is the ending
    of that name, as it is for any call."""
    if value is None or value == "ok":
        return None
    if value == "stop_not_confirmed":
        return _decision(_EF, "stop_not_confirmed", "stop_not_confirmed")
    if isinstance(value, str) and value in fixed.SETUP_ENDINGS:
        return _decision(_CNS, value, "setup_call")
    return _before_launch_error("setup_call")


# What the wait ended on, when that is not the executor going away by itself: the ending and
# its reason.
_ENDING_OF_WAIT = {
    "time_limit": ("time_limit", "time_limit"),
    "memory_limit": ("memory_limit", "memory_limit"),
    "stop_record": ("stopped_from_outside", "stop_record"),
    "signal": ("stopped_from_outside", "signal"),
}


def _ending_of(wait: str, stop_while_asking: object) -> tuple[str, str]:
    """(ending, reason) from what the instruction's wait ended on and the stop from outside seen
    while the session was to be asked. A call that had already ended for another reason keeps
    that reason."""
    cause = wait
    if wait == "exited" and stop_while_asking in ("stop_record", "signal"):
        cause = str(stop_while_asking)
    return _ENDING_OF_WAIT.get(cause, ("ended_by_itself", fixed.NONE))


def stop_while_to_be_asked(stop_cause: str | None, by_closing_call: bool) -> str | None:
    """The stop seen while the session was to be asked, else None: only a run whose statement
    is asked for by a closing call has a session still to ask."""
    return stop_cause if by_closing_call else None


def _decide_after_launch(f: Mapping[str, object]) -> Decision:
    wait = f.get("wait")
    if wait == "error" or f.get("stop") == "not_confirmed":
        return _decision(_EF, "stop_not_confirmed", "stop_not_confirmed")
    if wait not in _WAIT:
        return _after_launch_error()
    if f.get("stop") != "confirmed":
        return _after_launch_error()
    for step, failed_reason in (
        ("closing_freeze", "closing_freeze_failed"),
        ("delivery", "delivery_failed"),
    ):
        if f.get(step) == "failed":
            return _decision(_EF, failed_reason, step)
        if f.get(step) != "ok":
            return _after_launch_error()
    ending, reason = _ending_of(str(wait), f.get("closing_wait"))
    return _decision(ending, reason)


def ending_at_delivery(
    facts: Mapping[str, object], stop_signal_seen: bool, statement_by_closing_call: bool
) -> str:
    """The ending the run has when delivery runs, from what is known then. A stop that arrives
    during delivery or the closing call comes later and is not known here."""
    # only the ending is read, so either cause stands for a stop that was seen
    stop_seen = "signal" if stop_signal_seen else None
    asking = stop_while_to_be_asked(stop_seen, statement_by_closing_call)
    return _ending_of(str(facts.get("wait")), asking)[0]


def check_decision(decision: Mapping[str, object]) -> list[str]:
    """Problems with a decision, judged against the fixed list. Empty when fine.

    For a reader of records and for the tests; the writer never blocks on it.
    """
    ending = decision.get("ending")
    reason = decision.get("reason")
    step = decision.get("failed_step")
    if not isinstance(ending, str) or ending not in fixed.ENDINGS:
        return [f"ending {ending!r} is not on the list"]
    reasons = fixed.REASONS_BY_ENDING[ending]
    if reason == fixed.NONE:
        problems = [f"ending {ending} needs a reason"] if reasons else []
        if step != fixed.NONE:
            problems.append(f"failed step {step!r} needs a reason")
        return problems
    if not isinstance(reason, str) or reason not in reasons:
        return [f"reason {reason!r} does not belong to ending {ending}"]
    if step not in fixed.STEPS_FOR_REASON[reason]:
        return [f"failed step {step!r} does not go with reason {reason}"]
    if step not in fixed.STEPS_BY_ENDING.get(ending, ()) and step not in (
        fixed.NONE,
        fixed.CANNOT_TELL,
    ):
        return [f"failed step {step!r} does not belong to ending {ending}"]
    if step == fixed.CANNOT_TELL and ending == _CNS:
        return [f"ending {ending} always names its step"]
    return []


def ending_conflicts(known: Mapping[str, object], receipt: Mapping[str, object]) -> list[str]:
    """Problems when a receipt's ending differs from the ending already known."""
    shown = receipt.get("ending", {})
    if not isinstance(shown, Mapping):
        shown = {}
    return [
        f"{key} is {pairs.text_of(shown.get(key))!r} in the receipt but {known[key]!r} was known"
        for key in ("ending", "reason", "failed_step")
        if pairs.text_of(shown.get(key)) != known[key]
    ]


def reason_text(decision: Decision, problems: Mapping[str, str]) -> str:
    """The one line beside the reason: the problem recorded for its step, or none, or cannot tell."""
    if decision["reason"] == fixed.NONE:
        return fixed.NONE
    if decision["reason"] == "memory_limit":  # it names no step; its line is the cap's own
        return problems.get("memory_limit") or fixed.CANNOT_TELL
    return problems.get(decision["failed_step"]) or fixed.CANNOT_TELL


# ------------------------------------------------- the lookups over the table of steps


def facts_after_error(step: str) -> Facts:
    """The facts a step leaves when it raises an error. Observing, kept files and teardown leave none."""
    return steps.facts_after_error(step)


def failed_step_after_error(step: str) -> str | None:
    """The failed step an error in this step stands for, or None."""
    return steps.failed_step_after_error(step)


def exit_facts(returncode: int | None, signal_name: str | None) -> tuple[int | None, str | None]:
    """From a child's return code and the name of the signal numbered by its negation, if there
    is one: (exit code, signal name). A kill by signal has no exit code; a signal with no name
    is called "signal N"."""
    if returncode is None:
        return None, None
    if returncode < 0:
        return None, signal_name or f"signal {-returncode}"
    return returncode, None


def facts_after_signal(facts: Facts, stop_cause: str | None) -> Facts:
    """A stop (a signal or a stop record) that arrived before the executor started is a stop
    before launch.

    After launch it adds no fact: the wait sees the stop itself.
    """
    if stop_cause and facts.get("launch") != "ok":
        return {"launch": "stopped_before"}
    return {}


def step_runs(step: str, facts: Mapping[str, object]) -> bool:
    """Whether a step runs, given the facts so far; the rule of each step is its row in `steps`."""
    return steps.step_runs(step, facts)


def outcome_kind(facts: Mapping[str, object]) -> str:
    """What the last step must do: "unreadable", "not_recorded" or "record"."""
    if facts.get("unreadable") or facts.get("header_source") is None:
        return "unreadable"
    if facts.get("id_claim") in ("used", "unusable"):
        return "not_recorded"
    return "record"


def result_status(result: object) -> str:
    """A step's result as a fact: a stand-in never fails; a real step reports ok=False when it does."""
    return (
        "failed"
        if isinstance(result, dict) and result.get("ok") is False and not is_stand_in(result)
        else "ok"
    )


def conclude(outcome: Outcome) -> Conclusion:
    """What the command prints and returns, from how the last step went.

    outcome: {"kind": "written" | "write_failed" | "not_recorded" | "unreadable",
    "decision", "path", "receipt", "receipt_text", "problem"}.
    A written record's exit code is decided from its receipt (`exit_codes.of_receipt`); 1 means no
    record was written.
    """
    kind = outcome["kind"]
    if kind == "written":
        return {
            "stdout": [outcome["path"], outcome["decision"]["ending"]],
            "stderr": [],
            "exit": exit_codes.of_receipt(outcome["receipt"]),
        }
    if kind == "write_failed":
        return {
            "stdout": [outcome["receipt_text"], outcome["decision"]["ending"]],
            "stderr": [
                "shuttle: the outcome record was not written ({}); the receipt is printed below "
                "and the ending stands".format(outcome["problem"])
            ],
            "exit": exit_codes.NO_RECORD,
        }
    if kind == "not_recorded":
        problem = (
            outcome.get("problem")
            or "the request id could not be claimed; nothing was done; check the records_location"
        )
        return {
            "stdout": [outcome["decision"]["ending"]],
            "stderr": [f"shuttle: {problem}"],
            "exit": exit_codes.NO_RECORD,
        }
    problem = (
        outcome.get("problem")
        or "the input document could not be read far enough to start; nothing was done; fix it and run again"
    )
    return {"stdout": ["none"], "stderr": [f"shuttle: {problem}"], "exit": exit_codes.NO_RECORD}


# ------------------------------------------------------------------ the document

_DOCUMENT_FIELDS = tuple(fixed.REQUEST_FIELDS)
_REFERENCE_FIELDS = tuple(fixed.REFERENCE_FIELDS)
_GATE_FIELDS = tuple(fixed.GATE_FIELDS)
_EXECUTOR_FIELDS = ("name", "settings")
_ID_CHARACTERS = fixed.ID_CHARACTERS
_NAME_CHARACTERS = fixed.ID_CHARACTERS


def _valid_request_id(value: object) -> bool:
    return (
        isinstance(value, str) and 0 < len(value) <= 64 and all(c in _ID_CHARACTERS for c in value)
    )


def _plain_int(value: object) -> bool:
    return type(value) is int


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value)


def _usable_time_limit(value: object) -> bool:
    """A number the scope's own timer can take (shuttle.core.boundary)."""
    return boundary.usable_time_limit(value)


def _refusal(reason: str, problem: str, header_source: HeaderSource) -> DocumentCheck:
    return {
        "header_source": header_source,
        "refusal": {"reason": reason, "step": "input_check"},
        "problem": problem,
    }


def _no_header(problem: str) -> DocumentCheck:
    return {"header_source": None, "refusal": None, "problem": problem}


def _header_problem(raw: object) -> str | None:
    """The problem that stops a header being formed from the document, or None."""
    if not isinstance(raw, dict):
        return "the document is not a JSON object"
    if not _valid_request_id(raw.get("request_id")):
        return "request_id is missing or is not 1 to 64 letters, digits, '-' or '_'"
    for field in ("records_location", "thread", "kind"):
        if not _text(raw.get(field)):
            return f"{field} is missing or is not text"
    if not _plain_int(raw.get("round")):
        return "round is missing or is not an integer"
    for field in ("parent_session", "asked_by"):
        if field in raw and not _text(raw[field]):
            return f"{field} is not text"
    if "ticket" in raw and not pools.usable_ticket(raw["ticket"]):
        return (
            f"ticket is not 1 to {fixed.TICKET_LENGTH} ASCII letters, digits or '_', '-', '.', "
            "'/', '#' or ':'"
        )
    return None


def _header_source(raw: Document) -> HeaderSource:
    executor = raw.get("executor")
    name = fixed.CANNOT_TELL
    if isinstance(executor, dict) and _text(executor.get("name")):
        name = executor["name"]
    return {
        "request_id": raw["request_id"],
        "records_location": raw["records_location"],
        "thread": raw["thread"],
        "round": raw["round"],
        "kind": raw["kind"],
        "parent_session": raw.get("parent_session", fixed.NONE),
        "asked_by": raw.get("asked_by", fixed.NONE),
        "ticket": raw.get("ticket", fixed.NONE),
        "executor_name": name,
    }


def _unknown_names(found: Iterable[str], allowed: Iterable[str]) -> str:
    return ", ".join(sorted(set(found) - set(allowed)))


def _executor_refusal(executor: object) -> tuple[str, str] | None:
    """(reason, problem) when the executor part of the document is refused, else None."""
    if not isinstance(executor, dict):
        return "missing_setting", "executor is missing"
    unknown = _unknown_names(executor, _EXECUTOR_FIELDS)
    if unknown:
        return "unknown_field", f"unknown field in executor: {unknown}"
    driver = table.DRIVERS.get(str(executor.get("name")))
    if driver is None:
        return "unknown_executor", f"executor name must be one of: {', '.join(table.DRIVERS)}"
    settings = executor.get("settings")
    if not isinstance(settings, dict):
        return "missing_setting", "executor settings are missing"
    return driver.settings_refusal(settings)


def _later_addition_refusal(raw: Document, version: int) -> tuple[str, str] | None:
    """(reason, problem) when the document uses something added after the version it names, else
    None. Nothing has judged the executor yet, so its name is looked up only when it is text."""
    fields = ", ".join(
        f"{field} (added in format_version {added})"
        for field, added in sorted(fixed.FIELD_ADDED_IN.items())
        if field in raw and added > version
    )
    if fields:
        return "unknown_field", f"unknown field in format_version {version}: {fields}"
    executor = raw.get("executor")
    settings = executor.get("settings") if isinstance(executor, dict) else None
    if isinstance(settings, dict):
        for setting, added in fixed.SETTING_ADDED_IN.items():
            if setting in settings and added > version:
                return (
                    "unknown_setting",
                    f"unknown setting in format_version {version}: {setting} "
                    f"(added in format_version {added})",
                )
    name = executor.get("name") if isinstance(executor, dict) else None
    if isinstance(name, str) and fixed.EXECUTOR_ADDED_IN.get(name, version) > version:
        return (
            "unknown_executor",
            f"unknown executor in format_version {version}: {name} "
            f"(added in format_version {fixed.EXECUTOR_ADDED_IN[name]})",
        )
    return None


def _document_refusal(raw: Document) -> tuple[str, str] | None:
    """(reason, problem) when a document whose header can be formed is refused, else None."""
    version = raw.get("format_version")
    if type(version) is not int or not (
        fixed.OLDEST_INPUT_VERSION <= version <= fixed.INPUT_VERSION
    ):
        return (
            "unknown_format_version",
            "format_version must be an integer from "
            f"{fixed.OLDEST_INPUT_VERSION} to {fixed.INPUT_VERSION}",
        )
    unknown = _unknown_names(raw, _DOCUMENT_FIELDS)
    if unknown:
        return "unknown_field", f"unknown field: {unknown}"
    refusal = _later_addition_refusal(raw, version) or _executor_refusal(raw.get("executor"))
    if refusal:
        return refusal
    if not _usable_time_limit(raw.get("time_limit_seconds")):
        return (
            "no_time_limit",
            "time_limit_seconds is required and must be a number from "
            f"{boundary.SHORTEST_LIMIT_SECONDS:g} to {boundary.LONGEST_LIMIT_SECONDS} seconds",
        )
    env = refusals.check_environment_entries(raw.get("environment", []))
    if env:
        return env["reason"], env["problem"]
    return _parts_refusal(raw)


def _list_of_objects(value: object, what: str) -> tuple[str, str] | None:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        return "missing_setting", f"{what} must be a list of objects"
    return None


def _reference_refusal(reference: Document) -> tuple[str, str] | None:
    unknown = _unknown_names(reference, _REFERENCE_FIELDS)
    if unknown:
        return "unknown_field", f"unknown field in a reference: {unknown}"
    texts = all(_text(reference.get(f)) for f in ("name", "path", "hash", "hash_source"))
    if not texts or not _plain_int(reference.get("size")) or reference["size"] < 0:
        return "missing_setting", "a reference needs name, path, hash, size and hash_source"
    return None


def _gate_refusal(gate: Document) -> tuple[str, str] | None:
    unknown = _unknown_names(gate, _GATE_FIELDS)
    if unknown:
        return "unknown_field", f"unknown field in a gate: {unknown}"
    arguments = gate.get("arguments")
    if (
        not _text(gate.get("name"))
        or not _text(gate.get("command"))
        or not isinstance(arguments, list)
        or not all(isinstance(a, str) for a in arguments)
        or not _usable_time_limit(gate.get("limit_seconds"))
    ):
        return "missing_setting", "a gate needs name, command, arguments and limit_seconds above 0"
    return None


def _standard_settings_refusal(raw: Document) -> tuple[str, str] | None:
    for field, words in (
        ("network", ("on", "off")),
        ("changes_to_place", ("allowed", "not")),
        ("box", ("ordinary", "strict")),
    ):
        if field in raw and raw[field] not in words:
            return "unknown_setting", f"{field} must be one of: {', '.join(words)}"
    return None


def _destination_refusal(raw: Document) -> tuple[str, str] | None:
    if "destination" not in raw:
        return None
    destination = raw["destination"]
    refusal = delivery.shape_problem(destination)
    if refusal is None and destination["kind"] == "branch":
        found = delivery.not_valid(destination["branch"])
        if found:
            return found["reason"], found["problem"]
    return refusal


def _optional_limits_refusal(raw: Document) -> tuple[str, str] | None:
    """The optional limits, judged when the document gives them: the freeze's own time limit and
    the memory cap."""
    if "freeze_limit_seconds" in raw and not _usable_time_limit(raw["freeze_limit_seconds"]):
        return (
            "missing_setting",
            "freeze_limit_seconds must be a number from "
            f"{boundary.SHORTEST_LIMIT_SECONDS:g} to {boundary.LONGEST_LIMIT_SECONDS} seconds",
        )
    if "memory_limit_bytes" in raw and not boundary.usable_memory_limit(raw["memory_limit_bytes"]):
        return (
            "missing_setting",
            "memory_limit_bytes must be a whole number of bytes from "
            f"{boundary.SHORTEST_MEMORY_LIMIT_BYTES} to {boundary.LONGEST_MEMORY_LIMIT_BYTES}, "
            "or left out to run without a memory cap",
        )
    return None


def _parts_refusal(raw: Document) -> tuple[str, str] | None:
    """The shape of the parts the refusal checks judge; what they hold is judged by those checks."""
    for field in ("instruction", "instruction_hash", "statement_location", "place"):
        if field in raw and not isinstance(raw[field], str):
            return "missing_setting", f"{field} is not text"
    refusal = _standard_settings_refusal(raw) or _destination_refusal(raw)
    if refusal:
        return refusal
    refusal = _optional_limits_refusal(raw) or (
        statement_shape.check(raw["statement_shape"]) if "statement_shape" in raw else None
    )
    if refusal:
        return refusal
    for field, refuse in (("references", _reference_refusal), ("gates", _gate_refusal)):
        if field not in raw:
            continue
        refusal = _list_of_objects(raw[field], field)
        if refusal:
            return refusal
        for item in raw[field]:
            refusal = refuse(item)
            if refusal:
                return refusal
    return None


def validate_document(raw: object) -> DocumentCheck:
    """Check an input document read from JSON.

    Returns {"header_source", "refusal", "problem"}. header_source is None when
    the document cannot be read far enough to form a header; refusal is then
    None too, because nothing can be recorded. Otherwise refusal is None for a
    good document or {"reason", "step"} for a refusal that gets recorded.
    """
    problem = _header_problem(raw)
    if problem or not isinstance(raw, dict):
        return _no_header(problem or "the document is not a JSON object")
    header_source = _header_source(raw)
    refusal = _document_refusal(raw)
    if refusal:
        return _refusal(refusal[0], refusal[1], header_source)
    return {"header_source": header_source, "refusal": None, "problem": None}


_USAGE_LINE = (
    "shuttle: usage: python3 -m shuttle run|check <input document>"
    " | python3 -m shuttle usage <records folder> [--from <time>] [--to <time>]"
    " | python3 -m shuttle stop <records folder> <request id> <reason> [--wait <seconds>]"
    " | python3 -m shuttle status <records folder> <request id>"
    " | python3 -m shuttle sweep <records folder>"
)


def _usage_form(arguments: Sequence[str]) -> dict[str, str]:
    """The usage form's folder and bounds from the arguments after `usage`: one folder, and
    `--from` and `--to` each at most once, each followed by its time, in any order."""
    parsed: dict[str, str] = {}
    folders: list[str] = []
    at = 0
    while at < len(arguments):
        word = arguments[at]
        if word not in ("--from", "--to"):
            folders.append(word)
            at += 1
            continue
        if word[2:] in parsed or at + 1 >= len(arguments):
            return {"refusal": _USAGE_LINE}
        parsed[word[2:]] = arguments[at + 1]
        at += 2
    if len(folders) != 1:
        return {"refusal": _USAGE_LINE}
    return {"form": "usage", "records_folder": folders[0], **parsed}


def parse_command_line(argv: Sequence[str]) -> dict[str, str]:
    """Turn the arguments after the program name into a form, or a one-line refusal. The usage
    form gives `records_folder` and, when given, `from` and `to` (as text, not yet checked). The
    stop form gives `records_folder`, `request_id`, `reason` and `wait_seconds` (as text), all
    checked."""
    if len(argv) == 2 and argv[0] in ("run", "check"):
        return {"form": argv[0], "document_path": argv[1]}
    if argv and argv[0] == "usage":
        return _usage_form(argv[1:])
    if argv and argv[0] == "stop":
        return stop.parse_form(argv[1:])
    if argv and argv[0] == "status":
        return status.parse_form(argv[1:])
    if argv and argv[0] == "sweep":
        return open_runs.parse_form(argv[1:])
    return {"refusal": _USAGE_LINE}


def standard_settings(raw: Mapping[str, Any]) -> tuple[bool | None, bool | None]:
    """The document's two standard settings as (network on, changes to the place allowed); None
    for one the document did not give."""
    network, changes = raw.get("network"), raw.get("changes_to_place")
    return (
        None if network is None else network == "on",
        None if changes is None else changes == "allowed",
    )


def asks_strict_box(raw: Mapping[str, Any]) -> bool:
    """Whether the document asks for a strict box; one that names no box asks for an ordinary one."""
    return raw.get("box") == "strict"


def driver_facts(raw: Mapping[str, Any], tool_found: bool, login_found: bool) -> DriverFacts:
    """The facts for a driver's check, from a document whose shape was accepted and what was seen
    of the tool and its login."""
    network, changes = standard_settings(raw)
    return {
        "tool_found": tool_found,
        "login_found": login_found,
        "network": network,
        "changes_allowed": changes,
        "kind": raw["kind"],
        "memory_limit_bytes": raw.get("memory_limit_bytes"),
        "strict_box": asks_strict_box(raw),
        "names_environment": bool(raw.get("environment")),
        "names_references": bool(raw.get("references")),
    }


def copy_reply_to_statement(
    arrives: str,
    expects_statement: bool,
    statement_taken: bool,
    reply_given: bool,
    asked_by_closing_call: bool = False,
) -> bool:
    """Whether the tool's final message is the statement; a file the executor left itself at the
    statement path comes first. The instruction call's reply is the caller's answer, never the
    statement, when the statement is asked for by a closing call (that call's reply is read by
    its own step)."""
    return (
        arrives == "reply"
        and reply_given
        and expects_statement
        and not statement_taken
        and not asked_by_closing_call
    )


def executor_driver_check(
    executor: Mapping[str, Any],
    environment_names: Iterable[str],
    caller_environment: Mapping[str, str],
    facts: DriverFacts,
    program: boundary.ProgramFacts,
) -> tuple[str | None, str | None]:
    """The named variables' check, then whether the driver takes the box the document asks for,
    then the driver's own check, then whether the box shows the program the driver asked for (the
    same for every driver): (reason, one line) or (None, None)."""
    missing = [n for n in environment_names if n not in caller_environment]
    if missing:
        return (
            "missing_setting",
            "environment variable(s) {} named in the document are not set; set them or remove the names".format(
                ", ".join(missing)
            ),
        )
    driver = table.DRIVERS[executor["name"]]
    if facts.get("strict_box") and not driver.TAKES_STRICT_BOX:
        return (
            "unknown_setting",
            f'box "strict" is not supported by the {executor["name"]} executor driver',
        )
    refusal = driver.check(executor["settings"], facts) or boundary.hidden_program(program)
    if refusal:
        return refusal
    for name, helper in program.get("relay_helpers", {}).items():
        missing_helper = boundary.relay_helper_refusal(
            name, helper, program["relay_area_root"], run_area.AREA_PREFIX
        )
        if missing_helper:
            return missing_helper
    return None, None


def claim_problem(kind: str, request_id: str, records_location: str, error_name: str) -> str:
    """The one line for a request id that could not be claimed. For "through_place",
    `error_name` is the records folder's real path."""
    if kind == "used":
        return f"request id {request_id!r} was already used; nothing was done; give the run a new request id"
    if kind == "through_place":
        return (
            f"records_location {records_location!r} goes through the place by a link or '..', which "
            "what is in the place can redirect; nothing was done and the request id is NOT spent; "
            f"name its real path {error_name!r} instead"
        )
    if kind == "not_built":
        return (
            f"the request record could not be built from the document ({error_name}); nothing was done and "
            f"request id {request_id!r} is NOT spent; fix the document and run again"
        )
    return (
        f"records_location {records_location!r} cannot take the request record ({error_name}); nothing was done and the request id is NOT spent; "
        "name a folder that exists and can be written"
    )


def check_environment(names: Iterable[str], caller_environment: Mapping[str, str]) -> str | None:
    """The reason code that refuses the named variables, or None."""
    if any(name not in caller_environment for name in names):
        return "missing_setting"
    return None


def build_environment(
    names: Iterable[str], caller_environment: Mapping[str, str]
) -> dict[str, str]:
    """The executor's environment: PATH and the named variables, nothing else."""
    built = {"PATH": caller_environment.get("PATH", "/usr/bin:/bin")}
    for name in names:
        built[name] = caller_environment[name]
    return built


# --------------------------------------------------------------------- the records


def record_name(request_id: str, kind: str) -> str:
    """The name of a request id's record of one kind (a kind on `fixed.RECORD_KINDS`).

    The one place record names are made.
    """
    if kind not in fixed.RECORD_KINDS:
        raise ValueError(f"{kind!r} is not a kind of record")
    return f"{request_id}.{kind}.json"


def temporary_name(name: str, random_part: str) -> str:
    """The name a record has while it is being written: its own, then `.tmp-`, then a random part.

    The part is random so that a temporary left behind by a process that was killed, whatever its
    number was, is never the name a later write picks."""
    return f"{name}.tmp-{random_part}"


_PHASE_LIMITS = {
    "observe": fixed.OBSERVE_LIMIT_SECONDS,
    "move_kept_files": fixed.KEPT_FILES_LIMIT_SECONDS,
    "tear_down": fixed.TEAR_DOWN_LIMIT_SECONDS,
    "tool_folders": fixed.TOOL_FOLDERS_LIMIT_SECONDS,
}


def phase_limit_seconds(phase: str) -> float:
    """How long a bounded phase of a run may take; a phase with no limit is a mistake."""
    return _PHASE_LIMITS[phase]


def teardown_limit_failure(seconds: float) -> str:
    """What the receipt says when the tear-down did not finish within its limit."""
    return f"the run area could not be removed within {seconds:g} seconds"


def join_path(folder: str, name: str) -> str:
    """A name inside a folder, written the way os.path.join writes it on a POSIX system."""
    if not folder or folder.endswith("/"):
        return folder + name
    return f"{folder}/{name}"


def build_header(
    record_type: str, header_source: HeaderSource, record_id: str, time: str
) -> RecordHeader:
    return {
        "record_id": record_id,
        "record_type": record_type,
        "time": time,
        "request_id": header_source["request_id"],
        "thread": header_source["thread"],
        "round": header_source["round"],
        "parent_session": header_source["parent_session"],
        "asked_by": header_source["asked_by"],
        "ticket": header_source["ticket"],
        "kind": header_source["kind"],
        "executor_name": header_source["executor_name"],
        "record_version": fixed.RECORD_VERSION,
    }


def is_stand_in(value: object) -> bool:
    return isinstance(value, dict) and fixed.STAND_IN_KEY in value


def _from_step(result: StepResult | None, key: str) -> Pair:
    """A receipt field from a step's result.

    A step that was not reached gives none. A stand-in gives "not built".
    A real step gives what it returned under key: a value, "none" when that is empty,
    "cannot tell" when it returned nothing for the key or something JSON cannot hold.
    """
    if result is None:
        return pairs.none()
    if is_stand_in(result):
        return pairs.not_built()
    values: Mapping[str, object] = result
    if values.get(key) is None:
        return pairs.cannot_tell()
    return pairs.observed(values[key])


def _closing_freeze_duration(steps: Mapping[str, StepResult]) -> Pair:
    """The closing freeze's duration. A result that is the comparison after the setup call (in a
    run that ended before the instruction) stands in for the place fields only: no closing freeze
    was taken, so this reads as for a step never reached."""
    result = steps.get("closing_freeze")
    if result is not None and result.get("after_setup"):
        return pairs.none()
    return _from_step(result, "duration_seconds")


def _files_list(result: StepResult | None) -> Pair:
    """The list of files kept. No step builds it yet, so a step that did not give one has not
    built it ("not built"); "cannot tell" is for a step that tried to build it and could not."""
    if result is not None and not is_stand_in(result) and "files_list" not in result:
        return pairs.not_built()
    return _from_step(result, "files_list")


def _changed_nothing(steps: Mapping[str, StepResult]) -> Pair:
    before, after = steps.get("opening_fingerprint"), steps.get("closing_freeze")
    if before is None or after is None:
        return pairs.none()
    if is_stand_in(before) or is_stand_in(after):
        return pairs.not_built()
    if before.get("ok") is False or after.get("ok") is False:
        return pairs.cannot_tell()  # a freeze that failed has no fingerprint to compare
    return pairs.value(before.get("fingerprint") == after.get("fingerprint"))


def _driver_group_of(value: Pair) -> ExecutorDriverGroup:
    return {
        "executor_driver_name": value,
        "executor_driver_version": value,
        "tool_version": value,
        "model": value,
        "effort": value,
        "tokens_in": value,
        "tokens_out": value,
        "tokens_cached": value,
        "activity": value,
        "session_id": value,
        "refused_actions": value,
        "quota_level": value,
        "quota_window_minutes": value,
        "vendor_limit_reached": value,
        "vendor_limit_reset": value,
        "tool_made_own_commits": value,
        "load_lists_differ": value,
        "load_lists_kept_file": value,
        "changed_self_loaded_file": value,
        "waiting_question": value,
    }


def _executor_group_all(value: Pair) -> ExecutorGroup:
    return {
        "statement_state": value,
        "statement_hash": value,
        "statement_location": value,
        "statement_shape_hash": value,
    }


def _execution_group_of(value: Pair) -> ExecutionGroup:
    return {
        "execution_version": value,
        "execution_commit": value,
        "program_found_at": value,
        "program_resolves_to": value,
        "program_identity": value,
        "host": value,
        "box": value,
        "started_at": value,
        "ended_at": value,
        "observed_runtime": value,
        "duration_gates_seconds": value,
        "duration_opening_freeze_seconds": value,
        "duration_executor_seconds": value,
        "duration_closing_freeze_seconds": value,
        "duration_delivery_seconds": value,
        "input_hash": value,
        "reference_hashes": value,
        "fingerprint_before": value,
        "fingerprint_after": value,
        "closing_reference": value,
        "changed_nothing": value,
        "tool_folders_changed": value,
        "files_added": value,
        "files_changed": value,
        "files_deleted": value,
        "files_list_kept_file": value,
        "delivered": value,
        "delivery_branch": value,
        "delivery_branch_reason": value,
        "exit_code": value,
        "signal": value,
        "peak_memory_bytes": value,
        "processor_time_seconds": value,
        "session_file_kept_at": value,
        "standard_output_kept": value,
        "standard_error_kept": value,
        "final_message_kept": value,
        "instruction_sent_kept": value,
        "instruction_statement_file_kept": value,
        "setup_sent_kept": value,
        "setup_standard_output_kept": value,
        "setup_standard_error_kept": value,
        "setup_final_message_kept": value,
        "closing_sent_kept": value,
        "closing_standard_output_kept": value,
        "closing_standard_error_kept": value,
        "closing_final_message_kept": value,
        "statement_asked_by": value,
        "setup_part": value,
        "instruction_part": value,
        "closing_part": value,
        "anomalies": value,
        "teardown_failure": value,
        "stop_reason": value,
        "stop_asker": value,
        "setup_questions_version": value,
        "closing_questions_version": value,
        "setup_tokens_in": value,
        "setup_tokens_out": value,
        "setup_tokens_cached": value,
        "instruction_tokens_in": value,
        "instruction_tokens_out": value,
        "instruction_tokens_cached": value,
        "closing_tokens_in": value,
        "closing_tokens_out": value,
        "closing_tokens_cached": value,
        "framework_tokens_in": value,
        "framework_tokens_out": value,
        "framework_tokens_cached": value,
    }


def _program_pairs(look: ProgramLook | None) -> tuple[Pair, Pair, Pair]:
    """(where the program was found, what that leads to, the identity of that file). A step never
    reached looked for nothing; one that raised before its look returned cannot tell; a program
    found whose file could not be looked at has an identity that cannot be told."""
    if look is None:
        return pairs.none(), pairs.none(), pairs.none()
    if not look["returned"]:
        return pairs.cannot_tell(), pairs.cannot_tell(), pairs.cannot_tell()
    identity = (
        pairs.none()
        if look["found_at"] is None
        else pairs.cannot_tell()
        if look["identity"] is None
        else pairs.value(look["identity"])
    )
    return pairs.observed(look["found_at"]), pairs.observed(look["resolves_to"]), identity


def box_that_ran(launch: object, started: bool, child_reported: bool | None, strict: bool) -> Pair:
    """`execution.box`: the box the instruction call was given. It does not show that the program
    ran in it."""
    if not started or launch != "ok":
        return pairs.none()
    if not child_reported:
        return pairs.cannot_tell()
    return pairs.value("strict" if strict else "ordinary")


def _closing_reference(steps: Mapping[str, StepResult], request_id: str) -> Pair:
    """The reference that holds the closing commit. The freeze writes it exactly when its commit
    differs from the opening one (`place.FREEZE_SCRIPT`), so the two fingerprints say whether it
    was written; a freeze never taken wrote none, and a failed one cannot tell."""
    after = _from_step(steps.get("closing_freeze"), "fingerprint")
    if after["state"] != fixed.VALUE:
        return after
    before = _from_step(steps.get("opening_fingerprint"), "fingerprint")
    if before["state"] != fixed.VALUE:
        return pairs.cannot_tell()
    if before["value"] == after["value"]:
        return pairs.none()
    return pairs.value(place.freeze_reference(request_id))


def _version(result: StepResult | None, key: str) -> Pair:
    """The version of a call's questions: none when the call was not made (the step left none)."""
    if result is None or is_stand_in(result) or key not in result:
        return pairs.none()
    return pairs.observed(result[key])  # type: ignore[literal-required]


def _asked(result: StepResult | None, key: str) -> bool:
    """Whether the part record a step gave says the call was made."""
    if result is None or is_stand_in(result):
        return False
    record = result.get(key)
    return isinstance(record, dict) and record.get("asked") is True


def _part_tokens(
    steps: Mapping[str, StepResult], observed: Mapping[str, object] | None, closing_started: bool
) -> dict[str, Pair]:
    """What each part cost, from the totals each call's own stream ended on. A run that made no
    setup call and no closing call has one call and its fields read none: its figure is the
    existing token fields, the session's total. A total the run could not read is `cannot tell`."""
    setup, closing = steps.get("setup_call"), steps.get("closing_call")
    unknown = {count: pairs.cannot_tell() for count in tokens.COUNTS}
    totals: dict[str, Mapping[str, Pair] | None] = {}
    if _asked(setup, "setup_part"):
        held = setup.get("setup_total") if setup else None
        totals["setup"] = held if held is not None else unknown
    if _asked(closing, "instruction_part"):
        totals["instruction"] = (
            {count: cast(Pair, observed[count]) for count in tokens.COUNTS} if observed else unknown
        )
    if unconfirmed.closing_asked(_asked(closing, "closing_part"), closing_started):
        held = closing.get("closing_total") if closing else None
        totals["closing"] = held if held is not None else unknown
    if "setup" not in totals and "closing" not in totals:
        totals = {}
    return tokens.receipt_fields(totals)


def _with_session_total(
    observed: ExecutorDriverGroup, steps: Mapping[str, StepResult], closing_started: bool
) -> ExecutorDriverGroup:
    """The driver group with its token fields the whole session's total: the last call that ran
    gives it (`tokens.session_total`). The driver read the instruction call's stream only. A run
    that made neither a setup call nor a closing call is left as the driver read it."""
    setup, closing = steps.get("setup_call"), steps.get("closing_call")
    ran_setup = _asked(setup, "setup_part")
    ran_closing = unconfirmed.closing_asked(_asked(closing, "closing_part"), closing_started)
    if not _asked(closing, "instruction_part") or not (ran_setup or ran_closing):
        return observed
    before = setup.get("setup_total") if ran_setup and setup else None
    held = closing.get("closing_total") if ran_closing and closing else None
    group = dict(observed)
    for count in tokens.COUNTS:
        group[count] = tokens.session_total(
            {
                "setup": None if not ran_setup else (before or {}).get(count, pairs.cannot_tell()),
                "instruction": observed[count],  # type: ignore[literal-required]
                "closing": None
                if not ran_closing
                else (held or {}).get(count, pairs.cannot_tell()),
            }
        )
    return cast(ExecutorDriverGroup, group)


def _with_setup_total(
    driver: ExecutorDriverGroup, steps: Mapping[str, StepResult]
) -> ExecutorDriverGroup:
    """The driver group of a run that never started the instruction, with its token fields the
    setup call's total when that call was made: the last call that ran gives the session's total,
    and here it is the only call, so its total when it is usable (`tokens.usable`) and otherwise
    `cannot tell`, whatever the stream read as. A run that made no call leaves them `none`."""
    setup = steps.get("setup_call")
    if not _asked(setup, "setup_part"):
        return driver
    held = (setup.get("setup_total") if setup else None) or {}
    group = dict(driver)
    for count in tokens.COUNTS:
        figure = tokens.usable(held.get(count))
        group[count] = pairs.cannot_tell() if figure is None else pairs.value(figure)
    return cast(ExecutorDriverGroup, group)


def _closing_part(steps: Mapping[str, StepResult]) -> Pair:
    """The closing part's record: the step's, with the answer state filled in from the shape the
    kept statement was judged to have (that is decided after the closing call, when the statement
    is kept), so the report and the statement's own fields never disagree."""
    step = steps.get("closing_call")
    held = _from_step(step, "closing_part")
    if held["state"] != fixed.VALUE or step is None:
        return held
    record = dict(step["closing_part"])
    if record.get("asked") and record.get("ended") == "by_itself":
        kept = steps.get("kept_files")
        state = None if kept is None or is_stand_in(kept) else kept.get("statement_state")
        record["answer"] = parts.closing_answer(str(record.get("reply")), state or None)
    record.pop("reply", None)
    return pairs.observed(record)


def _executor_group_of(steps: Mapping[str, StepResult], launched: bool) -> ExecutorGroup:
    kept = steps.get("kept_files")
    if not launched:
        return _executor_group_all(pairs.none())
    return {
        "statement_state": _from_step(kept, "statement_state"),
        "statement_hash": _from_step(kept, "statement_hash"),
        "statement_location": _from_step(kept, "statement_location"),
        "statement_shape_hash": _from_step(kept, "statement_shape_hash"),
    }


class ReceiptNotBuilt(ValueError):
    """A receipt was assembled with a field that is not a state and value pair, or a missing one.

    `problems` names each field refused, as "<group>: field <name>: <why>".
    """

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def build_receipt(decision: Mapping[str, object], facts: ReceiptFacts) -> Receipt:
    """Build the receipt from the decision and the facts gathered. Every field is a pair.

    Raises ReceiptNotBuilt when any field is not a pair of a state and a value (a bare string
    where a pair belongs, from a step or a driver), or a field is missing.

    facts: receipt_id, execution_version, host, input_hash, launched, started_at,
    ended_at, executor_duration, exit_code, signal, executor_driver_observations (None
    when the observation failed or never happened), stand_ins (step name to
    result; a step not reached is absent), reason_text.
    """
    receipt = _assemble(decision, facts)
    problems = check_receipt(receipt)
    if problems:
        raise ReceiptNotBuilt(problems)
    return receipt


def _assemble(decision: Mapping[str, object], facts: ReceiptFacts) -> Receipt:
    steps = facts["stand_ins"]
    launched = facts["launched"]
    started, end_read = facts.get("start_returned", False), facts.get("end_read", True)
    reason = facts.get("reason_text")
    if reason is None:
        reason = fixed.NONE if decision["reason"] == fixed.NONE else fixed.CANNOT_TELL
    observed = facts.get("executor_driver_observations")
    boundary = steps.get("boundary")
    # A step the run never reached looked at nothing: "none".
    unlooked = pairs.none()

    ending: EndingGroup = {
        "ending": pairs.of_text(_text_of(decision, "ending")),
        "reason": pairs.of_text(_text_of(decision, "reason")),
        "failed_step": pairs.of_text(_text_of(decision, "failed_step")),
        "reason_text": pairs.of_text(reason),
        "receipt_id": pairs.observed(facts["receipt_id"]),
        "everything_stopped": unconfirmed.everything_stopped(
            _from_step(steps.get("stop_confirmation"), "everything_stopped"),
            facts.get("boxes_not_empty", ()),
            facts.get("listed_seen_empty", ()),
        ),
        "retry_after_seconds": pairs.observed(facts.get("retry_after_seconds")),
    }
    commit = facts["execution_commit"]
    found_at, resolves_to, identity = _program_pairs(facts["program_look"])
    saw: dict[str, Pair] = {
        "execution_version": pairs.observed(facts["execution_version"]),
        "execution_commit": pairs.cannot_tell() if commit is None else pairs.value(commit),
        "program_found_at": found_at,
        "program_resolves_to": resolves_to,
        "program_identity": identity,
        "host": pairs.observed(facts["host"]),
        "box": box_that_ran(
            facts.get("launch"),
            started,
            facts.get("child_reported"),
            facts.get("strict_box", False),
        ),
        "started_at": pairs.observed(facts["started_at"]),
        "ended_at": unconfirmed.end_field(facts["ended_at"], started, end_read),
        # The runtime is observed through the boundary, which is a stand-in.
        "observed_runtime": pairs.not_built() if launched else unlooked,
        "duration_gates_seconds": _from_step(steps.get("gates"), "duration_seconds"),
        "duration_opening_freeze_seconds": _from_step(
            steps.get("opening_fingerprint"), "duration_seconds"
        ),
        "duration_executor_seconds": unconfirmed.end_field(
            facts["executor_duration"], started, end_read
        ),
        "duration_closing_freeze_seconds": _closing_freeze_duration(steps),
        "duration_delivery_seconds": _from_step(steps.get("delivery"), "duration_seconds"),
        "input_hash": pairs.cannot_tell()
        if facts["input_hash"] is None
        else pairs.observed(facts["input_hash"]),
        "reference_hashes": pairs.observed(facts.get("reference_hashes", {})),
        "fingerprint_before": _from_step(steps.get("opening_fingerprint"), "fingerprint"),
        "fingerprint_after": _from_step(steps.get("closing_freeze"), "fingerprint"),
        "closing_reference": _closing_reference(steps, facts["request_id"]),
        "changed_nothing": _changed_nothing(steps),
        # a form that looked at nothing looked for nothing: "none"
        "tool_folders_changed": facts.get("tool_folders_changed", unlooked),
        "files_added": _from_step(steps.get("closing_freeze"), "files_added"),
        "files_changed": _from_step(steps.get("closing_freeze"), "files_changed"),
        "files_deleted": _from_step(steps.get("closing_freeze"), "files_deleted"),
        "files_list_kept_file": _files_list(steps.get("kept_files")),
        "delivered": _from_step(steps.get("delivery"), "delivered"),
        "delivery_branch": _from_step(steps.get("delivery"), "branch"),
        "delivery_branch_reason": _from_step(steps.get("delivery"), "branch_reason"),
        "exit_code": unconfirmed.end_field(facts["exit_code"], launched, end_read),
        "signal": unconfirmed.end_field(facts["signal"], launched, end_read),
        "peak_memory_bytes": _from_step(boundary, "peak_memory_bytes") if launched else unlooked,
        "processor_time_seconds": _from_step(boundary, "processor_time_seconds")
        if launched
        else unlooked,
        "session_file_kept_at": _from_step(steps.get("kept_files"), "session_file"),
        "standard_output_kept": _from_step(steps.get("kept_files"), "standard_output_kept"),
        "standard_error_kept": _from_step(steps.get("kept_files"), "standard_error_kept"),
        "final_message_kept": _from_step(steps.get("kept_files"), "final_message_kept"),
        "instruction_sent_kept": _from_step(steps.get("kept_files"), "instruction_sent_kept"),
        "instruction_statement_file_kept": _from_step(
            steps.get("kept_files"), "instruction_statement_file_kept"
        ),
        "setup_sent_kept": _from_step(steps.get("kept_files"), "setup_sent_kept"),
        "setup_standard_output_kept": _from_step(
            steps.get("kept_files"), "setup_standard_output_kept"
        ),
        "setup_standard_error_kept": _from_step(
            steps.get("kept_files"), "setup_standard_error_kept"
        ),
        "setup_final_message_kept": _from_step(steps.get("kept_files"), "setup_final_message_kept"),
        "closing_sent_kept": _from_step(steps.get("kept_files"), "closing_sent_kept"),
        "closing_standard_output_kept": _from_step(
            steps.get("kept_files"), "closing_standard_output_kept"
        ),
        "closing_standard_error_kept": _from_step(
            steps.get("kept_files"), "closing_standard_error_kept"
        ),
        "closing_final_message_kept": _from_step(
            steps.get("kept_files"), "closing_final_message_kept"
        ),
        "statement_asked_by": _from_step(steps.get("closing_call"), "asked_by"),
        "setup_part": _from_step(steps.get("setup_call"), "setup_part"),
        "instruction_part": _from_step(steps.get("closing_call"), "instruction_part"),
        "closing_part": _closing_part(steps),
        "anomalies": _from_step(steps.get("anomalies"), "anomalies"),
        "teardown_failure": _from_step(steps.get("teardown"), "failure"),
        "stop_reason": _from_step(steps.get("stop_confirmation"), "stop_reason"),
        "stop_asker": _from_step(steps.get("stop_confirmation"), "stop_asker"),
        "setup_questions_version": _version(steps.get("setup_call"), "setup_questions_version"),
        "closing_questions_version": _version(
            steps.get("closing_call"), "closing_questions_version"
        ),
        **_part_tokens(steps, observed, facts.get("closing_start_asked", False)),
    }
    driver = (
        _with_session_total(observed, steps, facts.get("closing_start_asked", False))
        if observed is not None
        else _driver_group_of(pairs.cannot_tell() if launched else unlooked)
    )
    if observed is None and not launched:
        driver = _with_setup_total(driver, steps)
    return {
        "ending": ending,
        "execution": cast(ExecutionGroup, saw),
        "executor_driver": driver,
        "executor": _executor_group_of(steps, launched),
    }


def verified_reference_hashes(raw: object, input_check: str | None) -> dict[str, str]:
    """The hash of each reference by name, when the input checks passed and so found each file
    to hold the hash the document gave; empty when a check refused the run, or there are none."""
    if input_check or not isinstance(raw, dict):
        return {}
    return {reference["name"]: reference["hash"] for reference in raw.get("references", [])}


def _text_of(decision: Mapping[str, object], key: str) -> str:
    value = decision[key]
    return value if isinstance(value, str) else fixed.CANNOT_TELL


def minimal_receipt(decision: Mapping[str, object]) -> Receipt:
    """The receipt when building the full one failed: the decision, and "cannot tell" for everything else."""
    unknown = pairs.cannot_tell()
    ending: EndingGroup = {
        "ending": pairs.of_text(_text_of(decision, "ending")),
        "reason": pairs.of_text(_text_of(decision, "reason")),
        "failed_step": pairs.of_text(_text_of(decision, "failed_step")),
        "reason_text": unknown,
        "receipt_id": unknown,
        "everything_stopped": unknown,
        "retry_after_seconds": unknown,
    }
    return {
        "ending": ending,
        "execution": _execution_group_of(unknown),
        "executor_driver": _driver_group_of(unknown),
        "executor": _executor_group_all(unknown),
    }


def late_outcome_record(request_header: RecordHeader, record_id: str, time: str) -> OutcomeRecord:
    """The outcome record the status form or the sweep over records writes for a run that was
    killed: the request record's header with the outcome type, a new id, the time and the current
    record version, the ending `execution_failed` with reason `lost`, the failed step and every
    other field `cannot tell`. It is an ordinary outcome record and it ends nothing."""
    receipt = minimal_receipt(
        {
            "ending": "execution_failed",
            "reason": "lost",
            "failed_step": fixed.CANNOT_TELL,
        }
    )
    header: RecordHeader = {
        **request_header,
        "record_type": "outcome",
        "record_id": record_id,
        "time": time,
        "record_version": fixed.RECORD_VERSION,
    }
    return {"header": header, "receipt": receipt}


# The ending group's own "nothing" and "cannot tell" are states, never the word held as a value.
_FIELDS_THAT_SAY_IT_BY_STATE = ("ending", "reason", "failed_step", "reason_text")


def _state_words_held_as_values(ending: Mapping[str, object]) -> list[str]:
    problems = []
    for name in _FIELDS_THAT_SAY_IT_BY_STATE:
        held = ending.get(name)
        if (
            isinstance(held, dict)
            and held.get("state") == fixed.VALUE
            and held.get("value") in (fixed.NONE, fixed.CANNOT_TELL, fixed.NOT_BUILT)
        ):
            problems.append(
                f"ending: field {name} holds the word {held['value']!r} as a value; "
                "that is said by the state"
            )
    return problems


def check_receipt(receipt: Mapping[str, object]) -> list[str]:
    """Problems with a receipt as read back (or built), judged against the fixed list. Empty when fine."""
    problems = []
    if set(receipt) != set(fixed.RECEIPT_GROUPS):
        return [f"the receipt's groups are {sorted(receipt)}"]
    for group, names in fixed.RECEIPT_GROUPS.items():
        held = receipt[group]
        if not isinstance(held, Mapping):
            problems.append(f"{group}: is not a group of fields")
            continue
        for name in sorted(set(names) - set(held)):
            problems.append(f"{group}: field {name} is missing")
        for name in sorted(set(held) - set(names)):
            problems.append(f"{group}: field {name} is not on the list")
        for name in names:
            problem = pairs.problem_with(held[name]) if name in held else None
            if problem:
                problems.append(f"{group}: field {name}: {problem}")
    ending = receipt["ending"]
    if isinstance(ending, Mapping):
        problems += _state_words_held_as_values(ending)
    if isinstance(ending, Mapping) and all(
        k in ending for k in ("ending", "reason", "failed_step")
    ):
        problems += check_decision(
            {k: pairs.text_of(ending[k]) for k in ("ending", "reason", "failed_step")}
        )
    return problems
