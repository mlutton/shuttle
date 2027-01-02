"""The steps of a run, in order, and for each: when it runs and what its failure leaves.

The order is the order of the rows of `_TABLE` and is written nowhere else in the core. The
shell binds a function to each name (`bind`), so a step missing from either side fails at import.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import NamedTuple

from shuttle.core.shapes import Facts

_FactsView = Mapping[str, object]
_DEFAULT_SENTENCE = "the step {step} failed ({error}); nothing more can be said"


def _failed_before_launch(f: Mapping[str, object]) -> bool:
    return bool(
        f.get("input_check")
        or f.get("executor_driver_check")
        or f.get("pool")
        or f.get("gates") in ("no", "failed")
        or f.get("setup") == "failed"
        or f.get("opening_freeze") == "failed"
        or f.get("setup_call") not in (None, "ok")
        or f.get("launch")
        in ("failed", "program_not_started", "program_not_confirmed", "stopped_before")
    )


def stop_is_confirmed(facts: Mapping[str, object]) -> bool:
    """Whether everything the executor started was seen to have ended, so nothing is writing the
    place."""
    return facts.get("stop") == "confirmed" and facts.get("wait") != "error"


def _can_proceed(facts: _FactsView) -> bool:
    return not (facts.get("unreadable") or facts.get("id_claim") in ("used", "unusable"))


def _needs_document(facts: _FactsView) -> bool:
    return _can_proceed(facts) and "header_source" not in facts


def _has_header(facts: _FactsView) -> bool:
    return _can_proceed(facts) and facts.get("header_source") is not None


def _normal_step(facts: _FactsView) -> bool:
    return _has_header(facts) and not _failed_before_launch(facts)


def _second_look(facts: _FactsView) -> bool:
    # Owed once a first look was tried, whatever became of the run after it.
    return _has_header(facts) and "tool_folders_looked" in facts


def _tear_down(facts: _FactsView) -> bool:
    # The run area needs removing whatever the ending, once set-up was tried.
    return _has_header(facts) and "setup" in facts


def _move_kept_files(facts: _FactsView) -> bool:
    # A box that failed to start the program can still produce output. A setup call's
    # files are kept whatever became of it.
    if (
        facts.get("launch") == "program_not_started"
        or facts.get("setup_call_made")
        or facts.get("relay_box_failed")
    ):
        return _has_header(facts) and facts.get("setup") == "ok"
    return _normal_step(facts)


def _take_closing_freeze(facts: _FactsView) -> bool:
    # Nothing is frozen or delivered unless the stop is confirmed: until then something may
    # still be writing the place.
    return _normal_step(facts) and stop_is_confirmed(facts)


def _deliver(facts: _FactsView) -> bool:
    return _take_closing_freeze(facts) and facts.get("closing_freeze") != "failed"


def _always_runs(facts: _FactsView) -> bool:
    return True


class _Step(NamedTuple):
    name: str
    runs: Callable[[_FactsView], bool]
    failed_step: str | None = None
    failure_facts: Facts | None = None
    has_handler: bool = False
    sentence: str | None = None


_TABLE = (
    _Step(
        "read_and_validate_document",
        _needs_document,
        failure_facts={"unreadable": True},
        has_handler=True,
        sentence="the input document could not be checked ({error}); nothing was done",
    ),
    _Step("sweep_records", _has_header),
    _Step("claim_request_id", _has_header, "id_claim", {"id_claim": "unusable"}),
    _Step(
        "run_input_checks_and_executor_driver_check",
        _normal_step,
        "executor_driver_check",
        {"executor_driver_check": "execution_error"},
    ),
    _Step("take_a_pool_slot", _normal_step, "pool", {"pool": "execution_error"}),
    _Step("run_gates", _normal_step, "gates", {"gates": "failed"}, has_handler=True),
    _Step("set_up_run_area", _normal_step, "setup", {"setup": "failed"}),
    _Step("take_opening_fingerprint", _normal_step, "opening_freeze", {"opening_freeze": "failed"}),
    _Step(
        "ask_the_setup_call", _normal_step, "setup_call", {"setup_call": "failed"}, has_handler=True
    ),
    _Step("launch_executor", _normal_step, "launch", {"launch": "failed"}),
    _Step("wait_for_the_end", _normal_step, "stop_not_confirmed", {"wait": "error"}),
    _Step(
        "stop_everything_and_confirm_empty",
        _normal_step,
        "stop_not_confirmed",
        {"stop": "not_confirmed"},
        has_handler=True,
    ),
    _Step("observe", _normal_step),
    _Step(
        "take_closing_freeze", _take_closing_freeze, "closing_freeze", {"closing_freeze": "failed"}
    ),
    _Step("deliver", _deliver, "delivery", {"delivery": "failed"}),
    _Step("ask_the_closing_call", _normal_step),
    # before the kept files are moved, so nothing Shuttle itself writes in the place is counted
    _Step("look_at_tool_folders", _second_look),
    _Step("move_kept_files", _move_kept_files, has_handler=True),
    _Step("tear_down", _tear_down),
    _Step("write_outcome_record", _always_runs),
)
_BY_NAME = {row.name: row for row in _TABLE}


def names() -> tuple[str, ...]:
    return tuple(row.name for row in _TABLE)


def names_with_a_handler() -> tuple[str, ...]:
    return tuple(row.name for row in _TABLE if row.has_handler)


def step_runs(step: str, facts: Mapping[str, object]) -> bool:
    row = _BY_NAME.get(step)
    return (_normal_step if row is None else row.runs)(facts)


def facts_after_error(step: str) -> Facts:
    row = _BY_NAME.get(step)
    return {} if row is None or row.failure_facts is None else row.failure_facts.copy()


def failed_step_after_error(step: str) -> str | None:
    row = _BY_NAME.get(step)
    return None if row is None else row.failed_step


def problem_after_error(step: str, error_name: str) -> tuple[str | None, str] | None:
    row = _BY_NAME.get(step)
    if row is None or (row.sentence is None and row.failed_step is None):
        return None
    sentence = row.sentence or _DEFAULT_SENTENCE
    return row.failed_step, sentence.format(step=step.replace("_", " "), error=error_name)


def bind[Function: Callable[..., object]](
    names: Sequence[str], functions: Mapping[str, Function]
) -> tuple[tuple[str, Function], ...]:
    missing = set(names).difference(functions)
    extra = functions.keys() - set(names)
    if missing or extra:
        raise ValueError(
            f"Step bindings do not match: missing {sorted(missing)}, extra {sorted(extra)}"
        )
    return tuple((name, functions[name]) for name in names)


def bind_handlers[Function: Callable[..., object]](
    functions: Mapping[str, Function],
) -> dict[str, Function]:
    return dict(bind(names_with_a_handler(), functions))
