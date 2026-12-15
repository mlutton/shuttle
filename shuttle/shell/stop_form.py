"""The stop form: python3 -m shuttle stop <records folder> <request id> <reason> [--wait <seconds>]

Puts a stop record beside a run's request record and waits, up to `--wait` seconds (0 to 3600,
default 60), for the run's outcome record. The run looks for the record wherever it looks for a
signal and ends as a signal ends it. The form kills nothing and removes nothing. What the answers
are is in `shuttle.core.stop`.

Exit codes, one meaning each; the answer is one word on standard output:
  0  stopped: the outcome record says the run took notice (ended `stopped_from_outside`, reason
     `stop_record`, or `could_not_start`, reason `stopped`)
  1  refused: nothing on standard output; one line on standard error says what was not done (the
     command line is wrong, the folder cannot be opened, the request id has no request record, or
     a look failed)
  2  already_ended: the run's outcome record was there before the stop record or says another
     ending, or is there and cannot be read as a record; the run ended before it saw the stop
  3  not_acknowledged: no outcome record by the bound; the stop record stays in place
"""

from typing import TextIO

from shuttle.core import decisions, stop
from shuttle.core.shapes import Operations
from shuttle.shell import records


def _refuse(err: TextIO, line: str) -> int:
    err.write(line + "\n")
    return 1


def _look_at_outcome(world: Operations, folder: str, request_id: str) -> str:
    """What the outcome record came to (`stop.look_at_outcome`): a look at its name, and for a
    regular file its bytes, read through the held folder."""
    kind, owned = world.files.look_at(records.outcome_path(folder, request_id))
    data = None
    if kind == "file" and owned:
        name = decisions.record_name(request_id, "outcome")
        read, data = world.files.read_in_held(folder, name, stop.READ_LIMIT)
        if read in ("missing", "other"):
            kind, data = read, None
    return stop.look_at_outcome(kind, owned, data)


def _answer(out: TextIO, word: str) -> int:
    out.write(word + "\n")
    return stop.EXIT_CODES[word]


def _the_stop(
    folder: str,
    request_id: str,
    reason: str,
    wait_seconds: int,
    out: TextIO,
    err: TextIO,
    world: Operations,
) -> int:
    request = decisions.record_name(request_id, "request")
    kind, owned = world.files.look_at(records.request_path(folder, request_id))
    if kind != "file" or not owned:
        return _refuse(
            err,
            f"shuttle: stop: there is no request record for {request_id} in the folder "
            "(a regular file you own is needed); nothing was written",
        )
    read, data = world.files.read_in_held(folder, request, stop.READ_LIMIT)
    header = stop.header_from_request(data if read == "file" else None, request_id)
    if header is None:
        return _refuse(
            err,
            f"shuttle: stop: the request record for {request_id} cannot be read as a request "
            "record of that id; nothing was written",
        )
    answer = stop.answer_at_call(_look_at_outcome(world, folder, request_id))
    if answer is not None:
        return _answer(out, answer)
    record = stop.stop_record(header, world.identity.new_id(), world.clock.timestamp(), reason)
    try:
        records.write_stop_record(world, folder, request_id, record)
    except FileExistsError:
        pass  # the first stop record stands; this call waits for the same outcome
    except (records.RecordNotBuilt, OSError) as error:
        return _refuse(
            err,
            f"shuttle: stop: the stop record could not be written ({type(error).__name__}); "
            "check that you may write the folder",
        )
    started = world.clock.now()
    while True:
        answer = stop.answer_while_waiting(
            _look_at_outcome(world, folder, request_id),
            world.clock.now() - started,
            wait_seconds,
        )
        if answer is not None:
            return _answer(out, answer)
        world.clock.sleep(stop.POLL_SECONDS)


def stop_form(
    folder: str,
    request_id: str,
    reason: str,
    wait_seconds: int,
    out: TextIO,
    err: TextIO,
    world: Operations,
) -> int:
    try:
        world.files.hold_walked_folder(folder)
    except ValueError:
        return _refuse(
            err,
            "shuttle: stop: the records folder must be an absolute path with no . or .. in it; "
            "nothing was written",
        )
    except OSError as error:
        return _refuse(
            err,
            "shuttle: stop: the records folder could not be opened "
            f"({type(error).__name__}); check that it is there, that you may read it and every "
            "folder above it, and that none of them is a link; nothing was written",
        )
    try:
        return _the_stop(folder, request_id, reason, wait_seconds, out, err, world)
    except OSError as error:
        return _refuse(
            err,
            f"shuttle: stop: a look at the folder failed ({type(error).__name__}); the stop "
            "record may be in place; look at the folder",
        )
    finally:
        world.files.release_held(folder)
