"""The notice execution adds after the instruction of every kind.

One fixed, versioned text. Its statement part (where and how to write the statement) is there only
for a kind that expects a statement; its references part (where each reference is found, and that
a reference wins over a file of the same name in the place) only when the document has references;
its line that the executor cannot commit in the place always. A kind whose statement is asked for
by a closing call is given the notice without its statement part, and the closing call is sent
`closing_text`, which is not the notice. The words are fixed; only the facts
(the statement's path, the references, the fields of the schema) are filled in. A tool that gives its
statement as its final message is told that instead of being given a path. The path is one inside
the run area, never the document's statement location. The place is not named: the
notice says "the place" and nothing depends on where it is.
"""

import hashlib
import re
from collections.abc import Mapping, Sequence
from typing import Any

from shuttle.core import fixed
from shuttle.core.shapes import StatementArrival

# Wording only: Shuttle does not check that an evidence command was run. The closing call's
# wording file says the same of the closing call.
EVIDENCE_RULE = (
    "Every command you give as evidence must be one you ran while doing this work and saw "
    "succeed; if you ran none, say so in the item instead of giving one. A command that failed "
    "goes in failures, not in evidence."
)


def _describe(spec: Mapping[str, Any]) -> str:
    kind = spec["kind"]
    if kind == "word":
        return "one of: " + ", ".join(spec["words"])
    if kind == "text":
        return "text that is not blank"
    if kind == "list":
        return "a list (it may be empty) of " + _describe(spec["items"])
    names = ", ".join(field["name"] for field in spec["fields"])
    return f"an object with exactly the fields {names}"


def field_lines(fields: Sequence[Mapping[str, Any]], indent: str) -> list[str]:
    lines: list[str] = []
    for field in fields:
        lines.append(f"{indent}- {field['name']}: {_describe(field)}. {field.get('about', '')}")
        inner = field.get("items", {})
        if inner.get("kind") == "object":
            lines += field_lines(inner["fields"], indent + "    ")
    return lines


def rules(references: Sequence[Mapping[str, Any]]) -> list[str]:
    """The rules of a run the executor needs to do its work, each line after a blank one: where
    each reference is found and that it wins over a file of the same name in the place (only when
    the document has references), and that the executor cannot commit in the place. A run of three
    calls gives them in its setup text, and any other run in the notice."""
    lines: list[str] = []
    if references:
        lines += ["", "References are read-only for you. Each is found at this path:"]
        lines += [f"- {reference['name']}: {reference['path']}" for reference in references]
        lines.append("A reference wins over a file of the same name in the place.")
    lines += ["", "You cannot commit in the place; leave your changes as files."]
    return lines


def notice(
    statement_path: str | None,
    schema: Mapping[str, Any],
    references: Sequence[Mapping[str, Any]],
    arrives: StatementArrival = "file",
) -> str:
    """The notice's text. `references` are the document's, each with a name and a path. A tool
    that cannot write at the statement path gives its statement as its final message
    (`arrives` is "reply"), and is told so instead of being given a path."""
    lines = [f"Shuttle notice, version {fixed.NOTICE_VERSION}"]
    if statement_path is not None and arrives == "reply":
        lines += [
            "",
            "Give your statement as your final message: one JSON object with exactly these "
            "fields, and no others, and nothing else in the message (no words before or after "
            "it, no code fence):",
            *field_lines(schema["fields"], "  "),
            EVIDENCE_RULE,
            "Execution keeps your final message exactly as you wrote it and never changes or "
            "completes it.",
        ]
    elif statement_path is not None:
        lines += [
            "",
            f"Write your statement as one JSON file at this exact path: {statement_path}",
            "It must be one JSON object with exactly these fields, and no others:",
            *field_lines(schema["fields"], "  "),
            EVIDENCE_RULE,
            "Execution keeps the file exactly as you wrote it and never changes or completes it.",
        ]
    lines += rules(references)
    return "\n".join(lines) + "\n"


def with_notice(
    instruction: str | None,
    expects_statement: bool,
    statement_path: str | None,
    schema: Mapping[str, Any],
    references: Sequence[Mapping[str, Any]],
    arrives: StatementArrival = "file",
) -> str:
    """The instruction the executor is given: the caller's, then the notice. A kind that expects
    no statement gets the notice without its statement part; with no instruction either, the
    notice alone."""
    text = notice(statement_path if expects_statement else None, schema, references, arrives)
    return text if instruction is None else instruction + "\n\n" + text


def closing_text(wording: str, schema: Mapping[str, Any]) -> str:
    """What the closing call is sent: the whole of it, nothing of the caller's. `wording` is the
    driver's own text for it (its wording file, section `closing`), with `{fields}` where the
    fields of the statement's schema go. The words say that no more work is wanted (a message into
    a session that has done work is otherwise read as more work), that the place is read-only
    now, that the answers come from memory, and which of the session's commands an evidence item
    may name. The reply is the statement, in the shape the schema gives; it is kept exactly as
    written."""
    return fill(wording, {"fields": "\n".join(field_lines(schema["fields"], "  "))}) + "\n"


def fill(template: str, values: Mapping[str, str]) -> str:
    """The template with each `{name}` the values name replaced, in one pass: what was put in is
    never read again for a name of its own, and a `{name}` the values do not name stays as it is."""
    return re.sub(r"\{(\w+)\}", lambda found: values.get(found.group(1), found.group(0)), template)


def version_of(texts: Sequence[str]) -> str:
    """A short hash of the texts, each followed by a zero byte so that where one ends cannot be
    moved into the next: twelve hex digits of their SHA-256. It is how a call's questions are
    named on the receipt, from the bytes that decide what is sent."""
    digest = hashlib.sha256()
    for text in texts:
        digest.update(text.encode("utf-8") + b"\0")
    return digest.hexdigest()[:12]


def closing_version(wording: str, schema: Mapping[str, Any]) -> str:
    """The version of the closing questions: the driver's wording for the call and the lines that
    describe the statement's fields, as `closing_text` puts them in, before anything of a run is."""
    return version_of([wording, *field_lines(schema["fields"], "  ")])
