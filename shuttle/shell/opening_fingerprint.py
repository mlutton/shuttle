"""Step 6, take the opening fingerprint: the place's own commit, after confirming the checkout is clean.

No commit is made. Where the place's repository is, and the paths every box is built from, are
recorded here, before any executor exists.
The place was looked at by the input checks before anything started; it is
looked at again here, since the gates ran in between, and a place that is not clean now (or not
there, or not a checkout) is a failed opening freeze: no fingerprint, and the executor does not
start.
"""

from shuttle.core import place
from shuttle.core.shapes import RunState
from shuttle.shell import own_commits, the_place, the_reach


def step(state: RunState) -> None:
    world, raw = state["world"], state["raw"]
    started = world.clock.now()
    facts = the_place.look(world, raw)
    refusal = place.check_place(raw.get("place"), facts)
    result = place.opening_result(refusal, facts, world.clock.now() - started)
    state["stand_ins"]["opening_fingerprint"] = result
    state["facts"]["opening_freeze"] = "ok" if result["ok"] else "failed"
    if refusal:
        state["problems"]["opening_freeze"] = refusal["problem"]
    elif facts is not None:
        state["repository"] = place.recorded_repository(facts)
        source = state["facts"]["header_source"]
        if source is None:
            raise RuntimeError("no header source: the document was not read")
        state["reach"] = the_reach.record(
            state["world"],
            state["raw"],
            state["repository"],
            state["run_area"],
            source["records_location"],
        )
        own_commits.before(state)
