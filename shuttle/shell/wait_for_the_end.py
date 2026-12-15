"""Step 8, wait for the end: until the executor exits or a signal or a stop record is seen.

The wait keeps no deadline: the scope owns the time limit and ends the executor when it runs
out, so the wait sees an exit. Why it ended is read in the next step.
"""

from typing import Any

from shuttle.core import boundary
from shuttle.core.shapes import RunState
from shuttle.shell import stop_record

POLL_SECONDS = 0.05  # how often a signal is looked for while the executor runs


def wait_for(state: RunState, process: Any) -> str:
    """Wait until `process` exits or a signal or a stop record is seen; what ended the wait."""
    world = state["world"]
    while True:
        cause = boundary.wait_cause(
            world.processes.poll(process) is not None, stop_record.cause(state)
        )
        if cause:
            return cause
        world.processes.wait(process, POLL_SECONDS)


def step(state: RunState) -> None:
    state["facts"]["wait"] = wait_for(state, state["boundary_process"])
