"""A statement made from a shape: what a test stand-in leaves when a request carries one.

`statement_from_shape` is plain Python with no import of its own, so the stand-in tool's script
can carry its source (`tests/rehearsal/session_tool.py`) and the simulated world can call it:
both make the statement the same way, from the shape in the request.
"""

import inspect
import json
import os

EXAMPLE_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "shuttle",
    "data",
    "statement_schema.json",
)


def statement_from_shape(shape):
    """A statement that fits `shape` (an object with a list of `fields`): a word field holds its
    first word, a text field a text naming it, a list nothing (an empty list fits every list), an
    object its own fields."""

    def value(spec, name):
        kind = spec["kind"]
        if kind == "word":
            return spec["words"][0]
        if kind == "text":
            return f"stand-in text for {name}"
        if kind == "list":
            return []
        return {field["name"]: value(field, field["name"]) for field in spec["fields"]}

    return {field["name"]: value(field, field["name"]) for field in shape["fields"]}


SOURCE = inspect.getsource(statement_from_shape)


def example_shape():
    """The example statement shape file's shape, as a request carries it."""
    with open(EXAMPLE_FILE, encoding="utf-8") as f:
        return {"fields": json.load(f)["fields"]}


def shape_of(document):
    """The shape the stand-in writes its statement in for a request document: the one the request
    carries, and for a request that carries none the example file's (today's statement)."""
    if document.get("statement_shape") is not None:
        return document["statement_shape"]
    return example_shape()
