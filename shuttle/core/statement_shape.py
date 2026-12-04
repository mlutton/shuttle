"""The shape of the statement a caller asks for, carried in its request: what a shape may hold, the
check that refuses one Shuttle cannot judge an answer against, and the hash a record carries.

A shape is `{"fields": [field, ...]}`. A field is an object with a `name`, a `kind`, an `about`
(what the executor is told it is) and what its kind takes: `words` for a `word` (text that is one of
a list), nothing for a `text` (text that is not blank), `items` for a `list` (a list, empty or not,
whose every item has the item's kind) and `fields` for an `object` (an object with exactly those
fields). An item is a field without a name or an `about`.

The rule for a shape's hash is in one place, `canonical`: the hash is its SHA-256. The contract
publishes it as the shape's RFC 8785 (JCS) canonical form, which is what `canonical` writes for
every shape this module lets through: a shape holds no number, boolean or null (JCS writes those by
rules that differ between languages), and the keys of every object in it are Shuttle's own ASCII
words, so sorting them by code point and by UTF-16 unit give one order.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

from shuttle.core import fixed

# The field kinds, each with the member besides `kind`, `name` and `about` it takes.
KINDS: Mapping[str, tuple[str, ...]] = {
    "word": ("words",),
    "text": (),
    "list": ("items",),
    "object": ("fields",),
}
SHAPE_MEMBERS = ("fields",)
FIELD_MEMBERS = ("name", "about")

# How much a shape may hold. A field of the shape is at depth 1, what it holds one deeper.
MAX_DEPTH = 6
MAX_SPECS = 64  # fields and items together
MAX_WORDS = 32  # in one list of words
MAX_NAME = 64  # characters of a field's name
MAX_TEXT = 1000  # characters of a description or a word
MAX_BYTES = 32768  # of the canonical form

NAME_CHARACTERS = frozenset(fixed.ID_CHARACTERS)

# A refusal: the reason and the one line that says what was found.
Refusal = tuple[str, str]
NOT_VALID = "statement_shape_not_valid"
NOT_TEXT = "statement_shape_not_text"
UNKNOWN_FIELD_KIND = "statement_shape_unknown_field_kind"
CONTROL_CHARACTER = "statement_shape_control_character"
REPEATED_NAME = "statement_shape_repeated_name"
EMPTY_WORDS = "statement_shape_empty_words"
TOO_DEEP = "statement_shape_too_deep"
TOO_LARGE = "statement_shape_too_large"
REASONS = (
    NOT_VALID,
    NOT_TEXT,
    CONTROL_CHARACTER,
    UNKNOWN_FIELD_KIND,
    REPEATED_NAME,
    EMPTY_WORDS,
    TOO_DEEP,
    TOO_LARGE,
)

# What a description or a word may not hold, because the notice and the closing text show it on a
# line of its own among Shuttle's lines: a control character (category Cc: tab, line breaks, NUL,
# escape, NEL), a line or paragraph separator (Zl, Zp) and a bidirectional embedding, override or
# isolate control, which can make a line read in another order than it is written.
_CONTROL = re.compile("[\u0000-\u001f\u007f-\u009f\u2028\u2029\u202a-\u202e\u2066-\u2069]")


def _control(text: str) -> bool:
    return _CONTROL.search(text) is not None


class RepeatedKeys(dict[str, Any]):
    """An object the request wrote with a key twice (the last value is kept, as `json` does)."""


def pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """`object_pairs_hook` for reading a request: an object with a repeated key comes out as
    `RepeatedKeys`, so the shape check can refuse a shape whose hash would be of an ambiguous
    document. It is the same dictionary `json` makes otherwise."""
    made = dict(pairs)
    return RepeatedKeys(made) if len(made) != len(pairs) else made


def canonical(shape: Mapping[str, Any]) -> str:
    """The shape's canonical form: JSON with the keys sorted, no space after a comma or a colon,
    and characters outside ASCII written as they are."""
    return json.dumps(shape, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def shape_hash(shape: Mapping[str, Any]) -> str:
    """The hash a record carries: the SHA-256 of the canonical form encoded as UTF-8, in lower-case
    hexadecimal. Only for a shape `check` let through."""
    return hashlib.sha256(canonical(shape).encode("utf-8")).hexdigest()


def _not_text(where: str) -> Refusal:
    return (
        NOT_TEXT,
        f"{where} is not text; a shape holds only text, lists and objects (no number, true, "
        "false or null)",
    )


def _bad_text(value: object, where: str, longest: int, controls: bool = True) -> Refusal | None:
    """The refusal for a value that must be text of a usable length, or None."""
    if value is None or isinstance(value, bool | int | float):
        return _not_text(where)
    if not isinstance(value, str):
        return NOT_VALID, f"{where} must be text"
    try:
        value.encode("utf-8")
    except ValueError:  # UnicodeEncodeError is one
        return NOT_TEXT, f"{where} is not text that can be written as UTF-8 (a lone surrogate)"
    if not value.strip():
        return NOT_VALID, f"{where} must not be blank"
    if controls and _control(value):
        return CONTROL_CHARACTER, f"{where} holds a control or line-break character"
    if len(value) > longest:
        return TOO_LARGE, f"{where} is longer than {longest} characters"
    return None


def _fields(fields: object, depth: int, where: str, count: list[int]) -> Refusal | None:
    if not isinstance(fields, list) or not fields:
        return NOT_VALID, f"{where} must be a list of at least one field"
    seen: set[str] = set()
    for number, field in enumerate(fields):
        refusal = _spec(field, depth, f"{where}[{number}]", True, count)
        if refusal:
            return refusal
        if field["name"] in seen:
            return REPEATED_NAME, f"{where}[{number}] repeats the name {field['name']!r}"
        seen.add(field["name"])
    return None


def _named(spec: Mapping[str, Any], where: str) -> Refusal | None:
    for member in FIELD_MEMBERS:
        if member not in spec:
            return NOT_VALID, f"{where} needs {member}"
    name = spec.get("name")
    refusal = _bad_text(name, f"{where}.name", MAX_NAME, controls=False)
    if refusal:
        return refusal
    if not isinstance(name, str) or not all(c in NAME_CHARACTERS for c in name):
        return NOT_VALID, f"{where}.name may hold only letters, digits, '-' and '_'"
    return _bad_text(spec.get("about"), f"{where}.about", MAX_TEXT)


def _words(words: object, where: str) -> Refusal | None:
    if not isinstance(words, list):
        return NOT_VALID, f"{where}.words must be a list of words"
    if not words:
        return EMPTY_WORDS, f"{where}.words is empty; a word field needs at least one word"
    if len(words) > MAX_WORDS:
        return TOO_LARGE, f"{where}.words holds more than {MAX_WORDS} words"
    for number, word in enumerate(words):
        refusal = _bad_text(word, f"{where}.words[{number}]", MAX_TEXT)
        if refusal:
            return refusal
    return None


def _spec(spec: object, depth: int, where: str, named: bool, count: list[int]) -> Refusal | None:
    if depth > MAX_DEPTH:
        return TOO_DEEP, f"{where} is deeper than {MAX_DEPTH} levels"
    count[0] += 1
    if count[0] > MAX_SPECS:
        return TOO_LARGE, f"the shape holds more than {MAX_SPECS} fields and items"
    if not isinstance(spec, dict) or isinstance(spec, RepeatedKeys):
        return NOT_VALID, f"{where} must be an object that writes each key once"
    for member, value in spec.items():
        if value is None or isinstance(value, bool | int | float):
            return _not_text(f"{where}.{member}")
    kind = spec.get("kind")
    if not isinstance(kind, str):
        return NOT_VALID, f"{where}.kind is missing or is not text"
    if kind not in KINDS:
        return UNKNOWN_FIELD_KIND, f"{where}.kind {kind!r} is not one of: {', '.join(KINDS)}"
    allowed = {"kind", *KINDS[kind], *(FIELD_MEMBERS if named else ())}
    unknown = sorted(str(m) for m in spec if m not in allowed)
    if unknown:
        return (
            NOT_VALID,
            f"{where} has {', '.join(map(repr, unknown))}, which a {kind} does not take",
        )
    refusal = _named(spec, where) if named else None
    if refusal:
        return refusal
    return _inside(kind, spec, depth, where, count)


def _inside(
    kind: str, spec: Mapping[str, Any], depth: int, where: str, count: list[int]
) -> Refusal | None:
    for member in KINDS[kind]:
        if member not in spec:
            return NOT_VALID if member != "words" else EMPTY_WORDS, f"{where} needs {member}"
    if kind == "word":
        return _words(spec["words"], where)
    if kind == "list":
        return _spec(spec["items"], depth + 1, f"{where}.items", False, count)
    if kind == "object":
        return _fields(spec["fields"], depth + 1, f"{where}.fields", count)
    return None


def check(shape: object) -> Refusal | None:
    """Why a shape cannot be used, as (reason, one line), or None for one Shuttle can judge an
    answer against and hash. Its own walk is bounded by the limits above, so a shape nested deeper
    is refused before it is followed."""
    where = "statement_shape"
    if not isinstance(shape, dict):
        return NOT_VALID, f"{where} must be an object holding fields"
    if isinstance(shape, RepeatedKeys):
        return NOT_VALID, f"{where} writes a key twice"
    unknown = sorted(str(m) for m in shape if m not in SHAPE_MEMBERS)
    if unknown:
        return NOT_VALID, f"{where} has {', '.join(map(repr, unknown))}, which it does not take"
    refusal = _fields(shape.get("fields"), 1, f"{where}.fields", [0])
    if refusal:
        return refusal
    if len(canonical(shape).encode("utf-8")) > MAX_BYTES:
        return TOO_LARGE, f"{where} is larger than {MAX_BYTES} bytes written out"
    return None
