"""The liveness file: `<request id>.liveness.json` in the records folder, locked for as long as the
run's Shuttle is alive and removed once the run's outcome record is in place.

A run killed at any point leaves the file with a free lock, which is how `status` and the sweep
over records tell a dead run from a live one. The file holds nothing that is read. `settle` closes
one whose lock is free: it writes the late outcome record (`decisions.late_outcome_record`) when a
request record has none, and removes the file. The records folder is held by the caller, so every
read is through it and no link is followed.
"""

import contextlib
from collections.abc import Callable

from shuttle.core import decisions, status, stop
from shuttle.core.shapes import Operations, RecordHeader
from shuttle.shell import records


def look_at_request(world: Operations, folder: str, request_id: str) -> str:
    """What the request record came to (`status.REQUEST_*`): a look at its name, and for a
    regular file its bytes, read through the held folder."""
    kind, owned = world.files.look_at(records.request_path(folder, request_id))
    data = None
    if kind == "file" and owned:
        name = decisions.record_name(request_id, "request")
        read, data = world.files.read_in_held(folder, name, stop.READ_LIMIT)
        if read in ("missing", "other", "too_big"):
            kind, data = ("missing" if read == "missing" else "other"), None
    return status.look_at_request(kind, owned, data, request_id, stop.header_from_request)


def request_header(world: Operations, folder: str, request_id: str) -> RecordHeader | None:
    """The request record's header, when it is a request record of that id."""
    name = decisions.record_name(request_id, "request")
    read, data = world.files.read_in_held(folder, name, stop.READ_LIMIT)
    return stop.header_from_request(data if read == "file" else None, request_id)


def look_at_outcome(world: Operations, folder: str, request_id: str) -> str:
    """What the outcome record came to (`status.OUTCOME_*`), as the stop form looks at it."""
    kind, owned = world.files.look_at(records.outcome_path(folder, request_id))
    data = None
    if kind == "file" and owned:
        name = decisions.record_name(request_id, "outcome")
        read, data = world.files.read_in_held(folder, name, stop.READ_LIMIT)
        if read in ("missing", "other"):
            kind, data = read, None
    return status.look_at_outcome(kind, owned, data)


def _write_the_late_record(world: Operations, folder: str, request_id: str) -> str:
    """Write the late outcome record; `status.LEFT` when the request record cannot be read as one
    of this id's by now. An outcome record that appears first stands and is not replaced."""
    header = request_header(world, folder, request_id)
    if header is None:
        return status.LEFT
    record = decisions.late_outcome_record(header, world.identity.new_id(), world.clock.timestamp())
    with contextlib.suppress(FileExistsError):
        records.write_outcome_record(world, folder, request_id, record)
    return status.CLOSE


def look_at_liveness(world: Operations, folder: str, request_id: str) -> str:
    """What the liveness file's name came to (`status.LIVENESS_*`)."""
    kind, owned = world.files.look_at(records.liveness_path(folder, request_id))
    if kind == "missing":
        return status.LIVENESS_NONE
    return status.LIVENESS_FILE if kind == "file" and owned else status.LIVENESS_OTHER


def try_the_lock(world: Operations, folder: str, request_id: str) -> str:
    """Try the liveness file's lock without waiting (`status.LOCK_*`); a lock taken is held by this
    process until `settle_held` lets it go."""
    try:
        taken = world.files.try_lock(records.liveness_path(folder, request_id))
    except FileNotFoundError:
        return status.LOCK_VANISHED
    except OSError:
        return status.LOCK_CANNOT
    return status.LOCK_TAKEN if taken else status.LOCK_HELD


def settle_held(
    world: Operations,
    folder: str,
    request_id: str,
    decide: Callable[[str, bool], str] = status.settle_action,
) -> str:
    """Close a run whose liveness file's lock this process holds, and let the lock go. `decide`
    gives the action from the request record's look and whether an outcome record is there (the
    status form's rule unless the caller has its own). Returns the action taken (`status.REMOVE`,
    `status.CLOSE` or `status.LEFT`). The file is removed while the lock is still held, and only
    once the run is closed; with `status.LEFT`, or when a write raises, it stays, so a later call
    tries again."""
    path = records.liveness_path(folder, request_id)
    done = False
    try:
        request = look_at_request(world, folder, request_id)
        outcome_there = look_at_outcome(world, folder, request_id) != status.OUTCOME_NONE
        action = decide(request, outcome_there)
        if action == status.CLOSE:
            action = _write_the_late_record(world, folder, request_id)
        done = action != status.LEFT
        return action
    finally:
        world.files.release_lock(path, done)


def settle(world: Operations, folder: str, request_id: str) -> str:
    """Take the lock of the liveness file and close the run: `settle_held`'s action, or `in_use`
    when another process holds the lock, `gone` when the file went before it could be locked."""
    path = records.liveness_path(folder, request_id)
    try:
        if not world.files.try_lock(path):
            return "in_use"
    except FileNotFoundError:
        return "gone"
    return settle_held(world, folder, request_id)
