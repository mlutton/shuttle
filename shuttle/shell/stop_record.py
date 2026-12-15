"""Why a run is to stop: a signal, or a stop record beside its request record.

One function, called by every place a run used to read `state["signal"]` (before each step, the
wait, the closing call, delivery), so they all see one answer. The stop record is looked at, never
opened: a regular file the user owns at the exact name is one, and a link, a folder, a pipe or
anything else is not (`docs/records.md`). The first cause seen is kept in the state, so a record
taken away by hand later does not change what the run already acted on.
"""

from shuttle.core import stop
from shuttle.core.shapes import RunState
from shuttle.shell import records


def _record_is_there(state: RunState) -> bool:
    """Whether the stop record is a regular file the user owns. A look that raises is "not a stop
    record": the run goes on."""
    source = state.get("facts", {}).get("header_source")
    if source is None:
        return False
    path = records.stop_path(source["records_location"], source["request_id"])
    try:
        kind, owned = state["world"].files.look_at(path)
    except Exception:
        return False
    return kind == "file" and owned


def cause(state: RunState) -> str | None:
    """`signal` or `stop_record`, whichever was seen first, or None. The record is looked for
    only once the request id is claimed and no cause is known yet."""
    latched = state.get("stop_cause")
    signal_name = state.get("signal")
    seen = False
    if stop.must_look(latched, signal_name, state.get("facts", {}).get("id_claim")):
        seen = _record_is_there(state)
    found = stop.cause(latched, signal_name, seen)
    if found is not None:
        state["stop_cause"] = found
    return found
