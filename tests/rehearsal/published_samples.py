"""The runs whose documents and records are published as the contract's samples.

Each scenario is a run of the real `run` on the simulated world, whose clock does not move and
whose ids count up, so the same scenario gives the same bytes every time. `contract/generate.py`
writes the results as files; a test regenerates them and compares, so a sample is never made by
hand.

`scenarios()` gives, in a fixed order, a `Scenario` for each run: its name, the input document it
was given, the request record Shuttle wrote and the outcome record Shuttle wrote (both as the text
of the file).
"""

import json
from typing import NamedTuple

from shuttle.core import run_area

from rehearsal import scene

# The statement a run of a kind that expects one leaves. Only the shape matters to a sample.
STATEMENT = {
    "claim": "done",
    "summary": "Did it.",
    "asked_for": "Make it work.",
    "evidence": [{"claim": "it works", "command": "make test"}],
    "failures": [],
    "not_done_as_asked": [],
    "not_tested": [],
    "feedback": "none",
}
LOCATION = "/out/statement.json"
# Where the executor writes its statement: inside the first run area the simulated world makes.
INSIDE = run_area.statement_path("/tmp/shuttle-run-area-" + f"{1:032x}")
MEMORY_CAP_BYTES = 1 << 30


class Scenario(NamedTuple):
    name: str
    document: dict
    request_record: str
    outcome_record: str


def _leaves_a_statement(world):
    world.make_folder("/out")
    world.on_call("processes.start", lambda: world.put_file(INSIDE, json.dumps(STATEMENT)))


def _with_statement(kind):
    doc = scene.document(kind=kind, statement_location=LOCATION)
    world = scene.scene(doc)
    _leaves_a_statement(world)
    return doc, world


def _plain():
    return scene.document(), scene.scene()


def _time_limit():
    doc, world = _plain()
    world.program("tool", times_out=True)
    return doc, world


def _memory_limit():
    doc = scene.document(memory_limit_bytes=MEMORY_CAP_BYTES)
    world = scene.scene(doc)
    world.program("tool", oom_kills=True)
    return doc, world


def _stopped():
    doc, world = _plain()
    world.program("tool", hangs=True)
    world.on_call("processes.poll", lambda: world.deliver("SIGINT"), nth=2)
    return doc, world


def _stop_not_confirmed():
    doc, world = _plain()
    world.program("tool", hangs=True, survives_stop=True)
    world.on_call("processes.poll", lambda: world.deliver("SIGINT"), nth=2)
    return doc, world


def _refused():
    doc = scene.document(no_such_field=1)
    return doc, scene.scene(doc)


# name, how to set the run up. `asked_for_a_human` has no row: nothing writes that ending yet.
_RUNS = (
    ("plain-ended-by-itself", _plain),
    ("judge-ended-by-itself", lambda: _with_statement("judge")),
    ("build-ended-by-itself", lambda: _with_statement("build")),
    ("time-limit", _time_limit),
    ("memory-limit", _memory_limit),
    ("stopped-from-outside", _stopped),
    ("execution-failed", _stop_not_confirmed),
    ("refused-unknown-field", _refused),
)


def scenarios():
    """Every scenario, run afresh on its own world, in the order of `_RUNS`."""
    made = []
    for name, setup in _RUNS:
        doc, world = setup()
        scene.run_in(world)
        records = f"{scene.RECORDS}/{scene.REQUEST_ID}"
        made.append(
            Scenario(
                name,
                doc,
                world.text_of(records + ".request.json"),
                world.text_of(records + ".outcome.json"),
            )
        )
    return made
