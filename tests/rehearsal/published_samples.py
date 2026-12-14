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
import os
from typing import NamedTuple

from shuttle.core import run_area

from rehearsal import scene, statements

# The shape a caller asks for in the sample of the kind whose notice asks for the statement: a
# verdict in the caller's own words, not a builder's hand-off.
VERDICT_SHAPE = {
    "fields": [
        {
            "name": "verdict",
            "kind": "word",
            "words": ["pass", "fail"],
            "about": "Whether the work does what was asked.",
        },
        {"name": "reasons", "kind": "text", "about": "Why, in a few sentences."},
    ]
}
# Shapes published with their hash, so a caller in any language can check its own way of writing the
# hash. The last holds characters whose writing differs between encoders: text outside ASCII (in a
# description and in a word), a character outside the Basic Multilingual Plane, a quotation mark and a
# backslash (a shape refuses a description with a line break or a control character).
NON_ASCII_SHAPE = {
    "fields": [
        {
            "name": "verdict",
            "kind": "word",
            "words": ["bestanden", "nicht bestanden", "\u00e9chou\u00e9", "\u5408\u683c"],
            "about": 'Das Urteil \u2014 caf\u00e9, \u65e5\u672c\u8a9e, \U0001f600; say "why" with a back\\slash.',
        }
    ]
}
SHAPE_SAMPLES = (
    ("verdict", VERDICT_SHAPE),
    ("hand-off", statements.example_shape()),
    ("non-ascii", NON_ASCII_SHAPE),
)
LOCATION = "/out/statement.json"
# Where the executor writes its statement: inside the first run area the simulated world makes.
INSIDE = run_area.statement_path("/tmp/shuttle-run-area-" + f"{1:032x}")
MEMORY_CAP_BYTES = 1 << 30


class Scenario(NamedTuple):
    name: str
    document: dict
    request_record: str
    outcome_record: str


def _leaves_a_statement(world, doc):
    """The stand-in leaves the statement its request's shape asks for."""
    statement = statements.statement_from_shape(statements.shape_of(doc))
    world.make_folder("/out")
    world.on_call("processes.start", lambda: world.put_file(INSIDE, json.dumps(statement)))


def _with_statement(kind, **extra):
    doc = scene.document(kind=kind, statement_location=LOCATION, **extra)
    world = scene.scene(doc)
    _leaves_a_statement(world, doc)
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


def _leaves_a_file(world):
    """The tool leaves a file in the place, so the run changed something."""
    world.on_call(
        "processes.wait", lambda: world.put_file(f"{scene.PLACE}/made.txt", "made"), nth=1
    )


def _delivered_to_a_branch():
    """A run that changes the place and ends by itself, with a branch of the repository named as
    the destination: the changes are delivered to it."""
    doc = scene.document(destination={"kind": "branch", "branch": "work"})
    world = scene.scene(doc)
    world.point_branch_at(scene.PLACE, "work", world.places[scene.PLACE]["head"])
    _leaves_a_file(world)
    return doc, world


def _delivered_to_the_request_id_branch():
    """A run that changes the place and hits its time limit, with a branch named as the
    destination: the branch is left alone and the changes go to the branch of the request id."""
    doc = scene.document(destination={"kind": "branch", "branch": "work"})
    world = scene.scene(doc)
    world.point_branch_at(scene.PLACE, "work", world.places[scene.PLACE]["head"])
    world.program("tool", times_out=True)
    _leaves_a_file(world)
    return doc, world


def _refused():
    doc = scene.document(no_such_field=1)
    return doc, scene.scene(doc)


# name, how to set the run up. `asked_for_a_human` has no row: nothing writes that ending yet.
_RUNS = (
    ("plain-ended-by-itself", _plain),
    (
        "statement_in_notice-ended-by-itself",
        lambda: _with_statement("statement_in_notice", statement_shape=VERDICT_SHAPE),
    ),
    (
        "statement_in_closing_call-ended-by-itself",
        lambda: _with_statement("statement_in_closing_call"),
    ),
    ("delivered-to-a-branch", _delivered_to_a_branch),
    ("delivered-to-the-request-id-branch", _delivered_to_the_request_id_branch),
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
        # a clean checkout above the package, so a sample shows a commit
        world.make_place(os.path.dirname(world.package), {"shuttle/__init__.py": ""})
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
