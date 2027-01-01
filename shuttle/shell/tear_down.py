"""Step 15, tear down: the run area is removed whole, whatever the ending.

It runs whenever the set-up ran, even for a run that was refused after it or that ended any way at
all. A tree removed leaves nothing behind and a link inside it is removed without being followed
(a path shared in place keeps its original). A failure is reported in the receipt and changes no ending. The area's lock goes
after the area, so no moment exists, while its Shuttle lives, when the area is there and its lock is free; a lock that
cannot be removed is harmless, a later run's sweep removes it. An area that could not be removed
keeps its lock until the process ends. `remove` is also the run's last resort, called when the
step did not run.
"""

import contextlib
from typing import Any, cast

from shuttle.core import decisions, run_area
from shuttle.core.shapes import Operations, RunState, StepResult
from shuttle.shell import bounded


def remove(state: RunState) -> StepResult:
    """Remove the run area if there is one and it has not been removed; say how it went.

    The removal is bounded (`fixed.TEAR_DOWN_LIMIT_SECONDS`): past the limit it is left behind,
    the area is no longer the run's to remove, and the failure says so. The state is changed only
    here, before the removal starts, so a removal that ends late changes nothing of the run's.
    """
    area = state.pop("run_area", None)
    if area is None:
        return {"failure": ""}
    held = state.pop("held_place", None)
    # Shuttle's own folders in the records folder, made for the calls it captures itself
    works = [
        state.pop("setup_work", None),
        state.pop("instruction_work", None),
        state.pop("closing_work", None),
        state.pop("reply_work", None),
    ]
    finished, result, seconds = bounded.within(
        state["world"], "tear_down", lambda world: _remove_all(world, area, held, works)
    )
    if not finished:
        return {"failure": decisions.teardown_limit_failure(seconds)}
    return cast(StepResult, result)


def _remove_all(world: Operations, area: str, held: Any, works: list[str | None]) -> StepResult:
    files = world.files
    if held is not None:  # the handle on the place's top folder, taken for the setup call
        with contextlib.suppress(OSError):
            files.release_held(held)
    for work in works:
        if work is not None:
            with contextlib.suppress(OSError):
                files.remove_tree(work)
    try:
        files.remove_tree(area)
    except FileNotFoundError:
        pass  # already gone: nothing is left
    except OSError as error:
        return {"failure": f"the run area could not be removed ({type(error).__name__})"}
    with contextlib.suppress(OSError):
        files.release_lock(run_area.lock_path(area), True)
    return {"failure": ""}


def step(state: RunState) -> None:
    state["stand_ins"]["teardown"] = remove(state)
