"""Writes the published contract's generated files from Shuttle's code and the stand-in's runs.

    python3 contract/generate.py            write every generated file
    python3 contract/generate.py --check    say which files differ from what the code gives

Exit codes: 0 every file was written, or none differs; 1 with --check, some file differs; 2 the
arguments were not recognised (one line on standard error says so).

The shapes (`request.schema.json`, `request-record.schema.json`, `outcome.schema.json`) and the exit
codes (`exit-codes.json`) are read from `shuttle/core`; the samples (`samples/`) are the records
of the runs in `tests/rehearsal/published_samples.py`, made on the simulated world. Nothing here is
written by hand, so a committed file that differs from this script's output is a defect, and a test
fails on it (`tests/by_value/test_contract.py`). The shapes are JSON Schema, draft 2020-12.
"""

# This script reads and writes files and lines up paths; the ban on that is for the package.
# ruff: noqa: TID251

import hashlib
import json
import os
import sys
import typing

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for folder in (ROOT, os.path.join(ROOT, "tests")):
    if folder not in sys.path:
        sys.path.insert(0, folder)

from shuttle.core import (  # noqa: E402
    exit_codes,
    fixed,
    parts,
    relay,
    statement_shape,
    tool_folders,
)
from shuttle.core.drivers import table  # noqa: E402
from shuttle.core.shapes import RecordHeader  # noqa: E402

DRAFT = "https://json-schema.org/draft/2020-12/schema"
VERSION_KEY = "x-contract-version"
SHA256 = "^[0-9a-f]{64}$"
FILES_WITH_STATEMENT = "kinds_with_statement.txt"
FILES_WITHOUT_STATEMENT = "kinds_without_statement.txt"


def _names(file_name):
    with open(os.path.join(ROOT, "shuttle", "data", file_name), encoding="utf-8") as f:
        lines = (line.strip() for line in f)
        return [line for line in lines if line and not line.startswith("#")]


def _character_class():
    # A hyphen last, so it is a hyphen and not a range.
    chars = fixed.ID_CHARACTERS.replace("-", "")
    return f"[{chars}-]"


def _ticket_class():
    chars = fixed.TICKET_CHARACTERS.replace("-", "")
    return f"[{chars}-]"


# ------------------------------------------------------------------ the request

_SIMPLE = {
    "endpoint": {"type": "string", "pattern": relay.PATTERN},
    "text": {"type": "string"},
    "nonblank": {"type": "string", "minLength": 1},
    "integer": {"type": "integer"},
    "nonnegative": {"type": "integer", "minimum": 0},
    "hash": {"type": "string", "pattern": SHA256},
    "texts": {"type": "array", "items": {"type": "string"}},
}


def _request_type(kind_of_value):
    """The schema of one request field's value, from its type word in `fixed.REQUEST_FIELDS`."""
    if isinstance(kind_of_value, tuple):
        return {"enum": list(kind_of_value)}
    if kind_of_value in _SIMPLE:
        return dict(_SIMPLE[kind_of_value])
    from shuttle.core import boundary

    special = {
        "id": {"type": "string", "pattern": f"^{_character_class()}{{1,64}}$"},
        "time": {
            "type": "number",
            "minimum": boundary.SHORTEST_LIMIT_SECONDS,
            "maximum": boundary.LONGEST_LIMIT_SECONDS,
        },
        "memory": {
            "type": "integer",
            "minimum": boundary.SHORTEST_MEMORY_LIMIT_BYTES,
            "maximum": boundary.LONGEST_MEMORY_LIMIT_BYTES,
        },
        "ticket": {
            "type": "string",
            "pattern": f"^{_ticket_class()}{{1,{fixed.TICKET_LENGTH}}}$",
        },
        "names": {
            "type": "array",
            "items": {"type": "string", "pattern": f"^{_character_class()}+$"},
        },
        "destination": _destination,
        "kind": {"enum": _names(FILES_WITH_STATEMENT) + _names(FILES_WITHOUT_STATEMENT)},
        "reach": {
            "type": "object",
            "properties": {"visible": {"type": "array", "items": {"type": "string"}}},
            "additionalProperties": False,
        },
        "executor": _executor,
        "shape": {"$ref": "#/$defs/statement_shape"},
        "references": lambda: _list_of_objects(fixed.REFERENCE_FIELDS),
        "gates": lambda: _list_of_objects(fixed.GATE_FIELDS),
    }
    return special[kind_of_value]() if callable(special[kind_of_value]) else special[kind_of_value]


def _object(fields, required):
    return {
        "type": "object",
        "properties": {name: _request_type(kind) for name, kind in fields.items()},
        "required": list(required),
        "additionalProperties": False,
    }


def _list_of_objects(fields):
    return {"type": "array", "items": _object(fields, fields)}


def _destination():
    return {
        "oneOf": [
            {
                "type": "object",
                "properties": {"kind": {"const": kind}},
                "required": ["kind"],
                "additionalProperties": False,
            }
            for kind in ("none", "repository")
        ]
        + [
            {
                "type": "object",
                "properties": {"kind": {"const": "branch"}, "branch": {"type": "string"}},
                "required": ["kind", "branch"],
                "additionalProperties": False,
            }
        ],
    }


def _executor():
    drivers = []
    for name, driver in table.DRIVERS.items():
        settings = {setting: kind for setting, (kind, _) in driver.SETTINGS.items()}
        needed = [setting for setting, (_, required) in driver.SETTINGS.items() if required]
        drivers.append(
            {
                "type": "object",
                "properties": {"name": {"const": name}, "settings": _object(settings, needed)},
                "required": ["name", "settings"],
                "additionalProperties": False,
            }
        )
    return {"oneOf": drivers}


def _shape_text(limit):
    return {"type": "string", "minLength": 1, "maxLength": limit}


def _shape_spec(named):
    """The schema of one field of a statement shape (`named`) or of the item of a list field, one
    branch for each field kind. What a schema cannot say (a name used twice among the fields of one
    object, the depth and the total size) is checked when Shuttle runs."""
    branches = []
    for kind, members in statement_shape.KINDS.items():
        properties = {"kind": {"const": kind}}
        if named:
            properties["name"] = {
                "type": "string",
                "pattern": f"^{_character_class()}{{1,{statement_shape.MAX_NAME}}}$",
            }
            properties["about"] = _shape_text(statement_shape.MAX_TEXT)
        for member in members:
            properties[member] = {
                "words": {
                    "type": "array",
                    "items": _shape_text(statement_shape.MAX_TEXT),
                    "minItems": 1,
                    "maxItems": statement_shape.MAX_WORDS,
                },
                "items": {"$ref": "#/$defs/statement_shape_item"},
                "fields": {"$ref": "#/$defs/statement_shape_fields"},
            }[member]
        branches.append(
            {
                "type": "object",
                "properties": properties,
                "required": list(properties),
                "additionalProperties": False,
            }
        )
    return {"oneOf": branches}


def _shape_defs():
    return {
        "statement_shape": {
            "type": "object",
            "properties": {"fields": {"$ref": "#/$defs/statement_shape_fields"}},
            "required": ["fields"],
            "additionalProperties": False,
        },
        "statement_shape_fields": {
            "type": "array",
            "items": {"$ref": "#/$defs/statement_shape_field"},
            "minItems": 1,
        },
        "statement_shape_field": _shape_spec(True),
        "statement_shape_item": _shape_spec(False),
    }


def request_schema():
    fields = fixed.REQUEST_FIELDS
    with_statement = _names(FILES_WITH_STATEMENT)
    needs = [n for n, (_, r) in fields.items() if r in ("with_statement", "only_with_statement")]
    only = [n for n, (_, r) in fields.items() if r == "only_with_statement"]
    return {
        "$schema": DRAFT,
        "title": "A Shuttle request: the input document",
        VERSION_KEY: fixed.INPUT_VERSION,
        "description": (
            "The document a caller gives `run` and `check`. This is the shape of the current "
            "`format_version`. What a schema cannot say is checked when Shuttle runs: that the "
            "instruction's hash is the hash of the instruction, that the place is a clean "
            "working copy, that each reference and the statement location are as described, "
            "and that a shape stays within its limits (no two fields of an object with one name; "
            f"at most {statement_shape.MAX_DEPTH} levels, {statement_shape.MAX_SPECS} fields and "
            f"items, {statement_shape.MAX_BYTES} bytes written out)."
        ),
        "type": "object",
        "properties": {name: _request_type(kind) for name, (kind, _) in fields.items()}
        | {"format_version": {"const": fixed.INPUT_VERSION}},
        "required": [n for n, (_, r) in fields.items() if r == "always"],
        "additionalProperties": False,
        "dependentRequired": {
            "instruction": ["instruction_hash"],
            "instruction_hash": ["instruction"],
        },
        "if": {"properties": {"kind": {"enum": with_statement}}, "required": ["kind"]},
        "then": {"required": needs},
        "else": {"properties": {n: False for n in only}},
        "$defs": _shape_defs(),
    }


# ------------------------------------------------------------------ the records


def _header_schema(record_type):
    hints = typing.get_type_hints(RecordHeader)
    json_types = {str: "string", int: "integer"}
    properties = {name: {"type": json_types[kind]} for name, kind in hints.items()}
    properties["record_id"]["pattern"] = "^[0-9a-f]{32}$"
    properties["request_id"] = _request_type("id")
    properties["record_type"] = {"const": record_type}
    properties["record_version"] = {"const": fixed.RECORD_VERSION}
    return {
        "type": "object",
        "properties": properties,
        "required": list(hints),
        "additionalProperties": False,
    }


def _states(names):
    """The pair schemas for the states other than `value`, as one branch each."""
    return [
        {
            "properties": {"state": {"const": s}, "value": {"type": "null"}},
            "required": ["state", "value"],
        }
        for s in names
    ]


def _pair(value_schema, states):
    branches = _states(s for s in states if s != fixed.VALUE)
    branches.append(
        {
            "properties": {"state": {"const": fixed.VALUE}, "value": value_schema},
            "required": ["state", "value"],
        }
    )
    return {
        "type": "object",
        "properties": {"state": {"enum": list(states)}, "value": {}},
        "required": ["state", "value"],
        "additionalProperties": False,
        "oneOf": branches,
    }


def _part_value(kind_of_value):
    """The schema of one key of a part's record, from its type word in `parts.PART_FIELDS`."""
    checks = {"propertyNames": {"enum": list(fixed.READINESS_CHECKS)}, "type": "object"}
    return {
        "boolean": {"type": "boolean"},
        "text": {"type": "string"},
        "text or null": {"type": ["string", "null"]},
        "number or null": {"type": ["number", "null"]},
        "call ending or null": {"enum": [None, *fixed.CALL_ENDINGS]},
        "check states": checks | {"additionalProperties": {"type": "string"}},
        "check reasons": checks | {"additionalProperties": {"type": "string"}},
    }[kind_of_value]


def _part():
    properties = {name: _part_value(kind) for name, (kind, _) in parts.PART_FIELDS.items()}
    return {
        "type": "object",
        "properties": properties,
        "required": [name for name, (_, always) in parts.PART_FIELDS.items() if always],
        "additionalProperties": False,
    }


def _anomaly(kind, fact):
    fact_types = {
        "path": {"type": "string"},
        "command": {"type": "string"},
        "count": {"type": "integer"},
    }
    properties = {
        "kind": {"const": kind},
        fact: {"enum": list(fixed.ANOMALY_CALLS)} if fact == "call" else fact_types[fact],
    }
    if kind == "entries_left_out":
        properties["of"] = {"enum": [k for k in fixed.ANOMALY_KINDS if k != kind]}
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _value_schema(kind_of_value):
    anomalies = {
        "type": "array",
        "items": {"oneOf": [_anomaly(k, f) for k, f in fixed.ANOMALY_KINDS.items()]},
    }
    return {
        "text": {"type": "string", "minLength": 1},
        "integer": {"type": "integer"},
        "number": {"type": "number"},
        "boolean": {"type": "boolean"},
        "hash": {"type": "string", "pattern": SHA256},
        "hashes": {"type": "object", "additionalProperties": {"type": "string", "pattern": SHA256}},
        "kept": {
            "type": "object",
            "properties": {"kept_at": {"type": "string"}, "hash": {"type": "string"}},
            "required": ["kept_at", "hash"],
            "additionalProperties": False,
        },
        "part": _part(),
        "anomalies": anomalies,
        "tool_folders": {
            "type": "array",
            "items": {"enum": list(tool_folders.TOOL_FOLDERS)},
            "minItems": 1,
            "uniqueItems": True,
        },
        "unspecified": {"not": {"type": "null"}},
    }[kind_of_value]


# Fields whose value is one of a fixed list.
_WORDS = {
    ("ending", "ending"): fixed.ENDINGS,
    ("ending", "reason"): fixed.REASONS,
    ("ending", "failed_step"): fixed.STEPS,
    ("execution", "statement_asked_by"): fixed.STATEMENT_ASKED_BY,
    ("execution", "delivery_branch_reason"): fixed.DELIVERY_BRANCH_REASONS,
}


def _field(group, name, kind_of_value, states, defs):
    """A reference to the field's pair schema; the schemas are shared in `defs`, one for each type
    and set of states (and one for each field that holds one of a fixed list of words)."""
    words = _WORDS.get((group, name))
    label = f"{group}.{name}" if words else kind_of_value
    suffix = "any-state" if fixed.NOT_BUILT in states else "observed"
    key = f"{label}-{suffix}"
    if key not in defs:
        defs[key] = _pair({"enum": list(words)} if words else _value_schema(kind_of_value), states)
    return {"$ref": f"#/$defs/{key}"}


def _receipt(defs):
    groups = {}
    for group, fields in fixed.RECEIPT_FIELDS.items():
        properties = {
            n: _field(group, n, kind, states, defs) for n, (kind, states) in fields.items()
        }
        groups[group] = {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        }
    return {
        "type": "object",
        "properties": groups,
        "required": list(groups),
        "additionalProperties": False,
    }


def outcome_schema():
    defs = {}
    receipt = _receipt(defs)
    return {
        "$schema": DRAFT,
        "title": "A Shuttle outcome record: <request id>.outcome.json",
        VERSION_KEY: fixed.RECORD_VERSION,
        "description": (
            "The record Shuttle writes when a run ends or is refused. Every receipt field is a "
            "pair of a state and a value: `value` holds the value; `none` (looked, found nothing), "
            "`cannot tell` (could not look) and `not built` (its step is not built yet) hold null. "
            "A field lists the states it can be in."
        ),
        "type": "object",
        "properties": {"header": _header_schema("outcome"), "receipt": receipt},
        "required": ["header", "receipt"],
        "additionalProperties": False,
        "$defs": defs,
        "x-reasons-by-ending": {k: list(v) for k, v in fixed.REASONS_BY_ENDING.items()},
        "x-failed-steps-by-ending": {k: list(v) for k, v in fixed.STEPS_BY_ENDING.items()},
        "x-failed-steps-by-reason": {k: list(v) for k, v in fixed.STEPS_FOR_REASON.items()},
    }


def request_record_schema():
    return {
        "$schema": DRAFT,
        "title": "A Shuttle request record: <request id>.request.json",
        VERSION_KEY: fixed.RECORD_VERSION,
        "description": (
            "The record Shuttle writes when it takes a request: the header, and the input "
            "document as the caller gave it, kept as text so its hash can be checked."
        ),
        "type": "object",
        "properties": {"header": _header_schema("request"), "input": {"type": "string"}},
        "required": ["header", "input"],
        "additionalProperties": False,
    }


def canonical_text(shape):
    """The shape as the text its hash is taken of: the shape without its `x-contract-version`
    member (so the version does not move the hash), as JSON with the keys sorted, no space after
    a comma or a colon, and non-ASCII characters written as they are, in UTF-8."""
    kept = {k: v for k, v in shape.items() if k != VERSION_KEY}
    return json.dumps(kept, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def shape_hash(shape):
    return hashlib.sha256(canonical_text(shape).encode("utf-8")).hexdigest()


def shapes():
    """The published shapes by the name `lock.json` knows each by, each with its version."""
    made = {
        "input": request_schema(),
        "record": outcome_schema(),
        "request-record": request_record_schema(),
        "exit-codes": exit_codes_table(),
    }
    return {name: (shape[VERSION_KEY], shape) for name, shape in made.items()}


def exit_codes_table():
    return {
        "title": "The exit codes of the run form (python3 -m shuttle run)",
        VERSION_KEY: exit_codes.EXIT_CODES_VERSION,
        "codes": [{"code": code, "meaning": meaning} for code, meaning in exit_codes.TABLE],
        "check_form": [{"code": c, "meaning": m} for c, m in exit_codes.CHECK_TABLE],
    }


# ------------------------------------------------------------------ the samples


def _text(value):
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def _samples():
    from rehearsal import published_samples

    files = {}
    for scenario in published_samples.scenarios():
        files[f"samples/outcomes/{scenario.name}.json"] = scenario.outcome_record
        kind = scenario.document["kind"]
        if scenario.name == f"{kind}-ended-by-itself":
            files[f"samples/requests/{kind}.json"] = _text(scenario.document)
            files[f"samples/request-records/{kind}.json"] = scenario.request_record
        if "destination" in scenario.document:  # a request that names where its changes go
            files[f"samples/requests/{scenario.name}.json"] = _text(scenario.document)
            files[f"samples/request-records/{scenario.name}.json"] = scenario.request_record
    for name, shape in published_samples.SHAPE_SAMPLES:
        files[f"samples/shapes/{name}.json"] = _text(
            {
                "shape": shape,
                "canonical": statement_shape.canonical(shape),
                "sha256": statement_shape.shape_hash(shape),
            }
        )
    return files


def files():
    """Every generated file, by its path under `contract/`, with the text it should hold."""
    made = {
        "request.schema.json": _text(request_schema()),
        "request-record.schema.json": _text(request_record_schema()),
        "outcome.schema.json": _text(outcome_schema()),
        "exit-codes.json": _text(exit_codes_table()),
    }
    return made | _samples()


def main(argv):
    here = os.path.join(ROOT, "contract")
    wanted = files()
    if argv == ["--check"]:
        differing = [n for n, text in wanted.items() if _read(os.path.join(here, n)) != text]
        for name in differing:
            print(f"differs: contract/{name}")
        return 1 if differing else 0
    if argv:
        print("usage: python3 contract/generate.py [--check]", file=sys.stderr)
        return 2
    for name, text in wanted.items():
        path = os.path.join(here, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return 0


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
