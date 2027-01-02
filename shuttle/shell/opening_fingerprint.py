"""Step 6, take the opening fingerprint: the place's own commit, after confirming the checkout is clean.

No commit is made. Where the place's repository is, and the paths every box is built from, are
recorded here, before any executor exists, and the first look at the coding tools' folders in the
place is taken.
The place was looked at by the input checks before anything started; it is
looked at again here, since the gates ran in between, and a place that is not clean now (or not
there, or not a checkout) is a failed opening freeze: no fingerprint, and the executor does not
start. So is a place with a tracked file whose bytes cannot be read.
"""

from shuttle.core import place
from shuttle.core.shapes import RunState
from shuttle.shell import own_commits, the_place, the_reach, tool_folders


def step(state: RunState) -> None:
    world, raw = state["world"], state["raw"]
    started = world.clock.now()
    facts = the_place.look(world, raw)
    refusal = place.check_place(raw.get("place"), facts)
    problem = refusal["problem"] if refusal else None
    if refusal is None and facts is not None:
        repository = place.recorded_repository(facts)
        environment = place.git_environment(world.environment.read_variable("PATH"), repository)
        try:
            read = world.git.opening_file_ids(
                repository["work_tree"], environment, place.REGULAR_MODES
            )
            files = place.opening_files(read)
        except (OSError, ValueError) as error:
            problem = str(error)
        else:
            state["repository"] = repository
            state["opening_file_record"] = place.opening_file_record(files)
    seen = None if problem else facts  # a place whose files cannot be read has no fingerprint
    result = place.opening_result(refusal, seen, world.clock.now() - started)
    state["stand_ins"]["opening_fingerprint"] = result
    state["facts"]["opening_freeze"] = "ok" if result["ok"] else "failed"
    if problem is not None:
        state["problems"]["opening_freeze"] = problem
    if result["ok"]:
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
        tool_folders.first_look(state)
