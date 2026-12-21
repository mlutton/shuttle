"""What a failed step leaves by default: the core says the sentence and where it goes; this writes it."""

from collections.abc import Callable

from shuttle.core import steps
from shuttle.core.shapes import RunState

type FailureHandler = Callable[[str, BaseException, RunState], None]


def file_the_sentence(name: str, error: BaseException, state: RunState) -> None:
    problem = steps.problem_after_error(name, type(error).__name__)
    if problem is None:
        return
    key, text = problem
    if key is None:
        state["problem"] = text
    else:
        state["problems"][key] = text
