"""The sweep over records: closes the runs a killed Shuttle left open, in one held records folder.

It looks at the folder's open requests (`shuttle.core.open_runs`) in name order, within the
bounds there, takes the lock of each liveness file it can, and does what the status form does with
a run whose lock is free (`liveness.settle_held`): remove the file, or write the late outcome
record and then remove it. It removes nothing else: no run area, place, destination, branch or
record that exists. The caller holds the folder (`hold_walked_folder`) and lets it go.
"""

from typing import Any

from shuttle.core import open_runs, status
from shuttle.core.shapes import Operations
from shuttle.shell import liveness


def _look_at_one(world: Operations, folder: str, request_id: str) -> tuple[str, str, str | None]:
    """Look at one open request and act: its id, the action taken (`open_runs.sweep_action`) and,
    for a run whose lock is held, the request record's header time."""
    kind = liveness.look_at_liveness(world, folder, request_id)
    lock = status.LOCK_NOT_TRIED
    if kind == status.LIVENESS_FILE:
        lock = liveness.try_the_lock(world, folder, request_id)
    if lock == status.LOCK_TAKEN:

        def decide(request: str, outcome_there: bool) -> str:
            return open_runs.sweep_action(kind, lock, request, outcome_there)

        return request_id, liveness.settle_held(world, folder, request_id, decide), None
    action = open_runs.sweep_action(kind, lock, status.REQUEST_NONE, False)
    header_time = None
    if action == open_runs.IN_USE:
        header = liveness.request_header(world, folder, request_id)
        header_time = header["time"] if header is not None else None
    return request_id, action, header_time


def sweep(world: Operations, folder: str) -> dict[str, Any]:
    """Sweep the records of the held folder once; the report `open_runs.report` makes. An error
    from the world ends the sweep where it is: what was closed stays closed."""
    ids = open_runs.open_request_ids(world.files.names_in_held(folder))
    started = world.clock.now()
    seen: list[tuple[str, str, str | None]] = []
    for request_id in ids:
        if not open_runs.may_look_at_next(len(seen), started, world.clock.now()):
            break
        seen.append(_look_at_one(world, folder, request_id))
    # the clock's wall time is read only to age a held run, so a sweep with none asks nothing of it
    held = any(action == open_runs.IN_USE for _, action, _ in seen)
    return open_runs.report(seen, len(ids) - len(seen), world.clock.epoch_seconds() if held else 0)
