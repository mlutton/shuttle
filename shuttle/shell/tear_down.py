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

from shuttle.core import run_area
from shuttle.core.shapes import RunState, StepResult


def remove(state: RunState) -> StepResult:
    """Remove the run area if there is one and it has not been removed; say how it went."""
    area = state.pop("run_area", None)
    if area is None:
        return {"failure": ""}
    files = state["world"].files
    held = state.pop("held_place", None)
    if held is not None:  # the handle on the place's top folder, taken for the setup call
        with contextlib.suppress(OSError):
            files.release_held(held)
    # Shuttle's own folders in the records folder, made for the calls it captures itself
    for work in (
        state.pop("setup_work", None),
        state.pop("instruction_work", None),
        state.pop("closing_work", None),
    ):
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
