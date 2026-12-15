"""The status form: python3 -m shuttle status <records folder> <request id>

Says whether a run is `running`, `ended` or `lost`, in one word on standard output. A run whose
Shuttle was killed (a request record, a liveness file whose lock nothing holds, and no outcome
record) is closed first, with a late outcome record, and then reads `lost`. What each answer rests
on is in `shuttle.core.status`.

Exit codes:
  0  an answer was given: `running`, `ended` or `lost`
  1  refused: nothing on standard output; one line on standard error says what could not be
     established (the command line is wrong, the folder cannot be opened, a record or the liveness
     file is not what it should be, or a look failed)
"""

from typing import TextIO

from shuttle.core import status
from shuttle.core.shapes import Operations
from shuttle.shell import liveness, records


def _refuse(err: TextIO, line: str) -> int:
    err.write(line + "\n")
    return 1


def _look_at_liveness(world: Operations, folder: str, request_id: str) -> str:
    kind, owned = world.files.look_at(records.liveness_path(folder, request_id))
    if kind == "missing":
        return status.LIVENESS_NONE
    return status.LIVENESS_FILE if kind == "file" and owned else status.LIVENESS_OTHER


def _try_the_lock(world: Operations, folder: str, request_id: str) -> str:
    try:
        taken = world.files.try_lock(records.liveness_path(folder, request_id))
    except FileNotFoundError:
        return status.LOCK_VANISHED
    except OSError:
        return status.LOCK_CANNOT
    return status.LOCK_TAKEN if taken else status.LOCK_HELD


def _the_status(folder: str, request_id: str, out: TextIO, err: TextIO, world: Operations) -> int:
    outcome = liveness.look_at_outcome(world, folder, request_id)
    request = liveness.look_at_request(world, folder, request_id)
    kind = status.LIVENESS_NONE
    lock = status.LOCK_NOT_TRIED
    if outcome == status.OUTCOME_NONE and request == status.REQUEST_OK:
        kind = _look_at_liveness(world, folder, request_id)
        if kind == status.LIVENESS_FILE:
            lock = _try_the_lock(world, folder, request_id)
    answer = status.status_answer(outcome, request, kind, lock, False)
    if answer == status.SETTLE:
        liveness.settle_held(world, folder, request_id)
        # the record that is there decides: the late record, or one a run wrote first
        answer = status.status_answer(
            liveness.look_at_outcome(world, folder, request_id),
            status.REQUEST_OK,
            status.LIVENESS_NONE,
            status.LOCK_NOT_TRIED,
            True,
        )
    elif answer == status.LOOK_AGAIN:
        answer = status.status_answer(
            liveness.look_at_outcome(world, folder, request_id), request, kind, lock, True
        )
    if answer in (status.RUNNING, status.ENDED, status.LOST):
        out.write(answer + "\n")
        return status.exit_code(answer)
    return _refuse(
        err,
        f"shuttle: status: the state of {request_id} cannot be established from what is in the "
        "folder (a request record of that id, a liveness file that is a regular file you own, or "
        "an outcome record is needed); nothing was written",
    )


def status_form(folder: str, request_id: str, out: TextIO, err: TextIO, world: Operations) -> int:
    try:
        world.files.hold_walked_folder(folder)
    except ValueError:
        return _refuse(
            err,
            "shuttle: status: the records folder must be an absolute path with no . or .. in it; "
            "nothing was written",
        )
    except OSError as error:
        return _refuse(
            err,
            "shuttle: status: the records folder could not be opened "
            f"({type(error).__name__}); check that it is there, that you may read it and every "
            "folder above it, and that none of them is a link; nothing was written",
        )
    try:
        return _the_status(folder, request_id, out, err, world)
    except OSError as error:
        return _refuse(
            err,
            f"shuttle: status: a look at the folder failed ({type(error).__name__}); "
            "an outcome record may have been written: look at the folder",
        )
    finally:
        world.files.release_held(folder)
