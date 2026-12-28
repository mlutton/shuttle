"""The setup call of a run of three calls: the readiness checks, the text the call is sent, the
shape of its reply and what its outcome means for the run. Pure tables over plain facts; the shell
gathers the facts (`shuttle.shell.setup_call`) and the driver reads the tool's event stream.

The setup call is the first call of the session. It is sent the rules of the run, asked to
restate them, and asked to carry out the readiness checks of the kind with its own tools. Shuttle
decides each check from what it observed and holds, never from what the call says it did:

- `run_command`: Shuttle names a command that prints a value it chose for this run. The check
  holds when the call's own event stream shows that command ended well with that value.
- `read_reference`: Shuttle made a small file with a value it chose before any executor existed.
  The check holds when the reply gives that value for it. Shuttle compares with the value it holds,
  not with the file.
- `write_file`: Shuttle names a file directly in the place's top folder, a name it saw was not
  there. The check holds when, after the call's box is seen empty, that name is an ordinary file
  holding the value Shuttle chose. Shuttle then removes that one name (the only removal in a run)
  and compares the place with its opening fingerprint.

The reply has a fixed shape (the restatement and the check results); its shape state is recorded
and a wrong shape does not stop the run. The restatement is kept and never judged.
"""

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from shuttle.core import boundary, fixed, notice, run_area, statement

PASSED = "passed"
FAILED = "failed"
CANNOT_TELL = fixed.CANNOT_TELL
NOT_RUN = "not_run"

_SECTION = re.compile(r"== (.+) ==")


def parse_kind_checks(text: str) -> dict[str, tuple[str, ...]]:
    """Kind to its readiness checks, from the data file: `<kind>: <check> <check> ...` a line,
    blank lines and lines that start with `#` left out. Raises ValueError for a line that is not
    one, a kind named twice, a check that is not on the fixed list, one named twice for a kind, or
    a kind with none."""
    found: dict[str, tuple[str, ...]] = {}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        kind, colon, rest = line.partition(":")
        names = tuple(rest.split())
        if not colon or not kind.strip() or kind.strip() != kind or not names:
            raise ValueError(f"not a kind with its checks: {line!r}")
        if kind in found:
            raise ValueError(f"the kind {kind!r} is there twice")
        unknown = sorted(set(names) - set(fixed.READINESS_CHECKS))
        if unknown or len(set(names)) != len(names):
            raise ValueError(f"the checks of {kind!r} are not each one of the fixed list once")
        found[kind] = names
    return found


def asked_checks(
    checks: Sequence[str], changes_allowed: bool | None
) -> tuple[tuple[str, ...], dict[str, str]]:
    """(the checks asked in this run, each check not asked and why). The kind's data names the
    checks; one condition of the run is added to it: the writing check is asked only when the run
    allows changes to the place, since a box with the place read-only could never hold it. A
    check not asked is not mentioned in the setup text, looked at or removed, and not in the
    reply's shape."""
    skipped = {
        check: "changes_to_place_not_allowed"
        for check in checks
        if check == "write_file" and changes_allowed is not True
    }
    return tuple(check for check in checks if check not in skipped), skipped


def parse_wording(text: str) -> dict[str, str]:
    """A driver's wording file as its sections by name; each body without the blank lines at its
    ends. Raises ValueError for a section named twice."""
    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in text.splitlines():
        header = _SECTION.fullmatch(line)
        if header:
            if header.group(1) in sections:
                raise ValueError(f"the section {header.group(1)!r} is there twice")
            current = sections.setdefault(header.group(1), [])
        elif current is not None:
            current.append(line)
    return {name: "\n".join(body).strip("\n") for name, body in sections.items()}


# --------------------------------------------------------------------------- what is asked


def plan(ids: Sequence[str], area: str) -> dict[str, dict[str, str]]:
    """What each check asks for, from three fresh ids Shuttle made (a request id's characters, so
    each is safe in a command, a file name and a line of text): the command and the value it
    prints, the path of the reference and the value in it, the name of the file to write and the
    text it is to hold."""
    values = [f"shuttle-check-{identifier}" for identifier in ids[:3]]
    return {
        "run_command": {"command": f"echo {values[0]}", "value": values[0]},
        "read_reference": {
            "path": run_area.read_check_path(area),
            "value": values[1],
        },
        "write_file": {"name": f"shuttle-write-check-{ids[2]}", "value": values[2]},
    }


def reply_schema(checks: Sequence[str]) -> dict[str, Any]:
    """The shape of the setup reply, as the statement's schema is written: the restatement and an
    object of one text per check, exactly the kind's checks."""
    return {
        "fields": [
            {
                "name": "restatement",
                "kind": "text",
                "about": "The rules above and what you expect to be asked next, in your own words.",
            },
            {
                "name": "check_results",
                "kind": "object",
                "fields": [
                    {"name": check, "kind": "text", "about": f"What the {check} check gave."}
                    for check in checks
                ],
                "about": "What each check gave, in your own words or as asked.",
            },
        ]
    }


def text(
    wording: Mapping[str, str],
    references: Sequence[Mapping[str, Any]],
    checks: Sequence[str],
    asked: Mapping[str, Mapping[str, str]],
) -> str:
    """The setup text the call is sent: the driver's own words for it, with the rules of the run,
    the checks of the kind (each in the driver's words, numbered) and the shape of the reply put
    where the words say. Nothing of the caller's instruction is in it, and nothing of how the run
    asks for its statement. Raises KeyError when the wording lacks a section."""
    blocks = [
        f"{number}. " + notice.fill(wording[f"check {check}"], asked[check])
        for number, check in enumerate(checks, 1)
    ]
    fields = notice.field_lines(reply_schema(checks)["fields"], "  ")
    return (
        notice.fill(
            wording["setup"],
            {
                "version": str(fixed.SETUP_VERSION),
                "rules": "\n".join(notice.rules(references)),
                "checks": "\n".join(blocks),
                "reply_fields": "\n".join(fields),
            },
        )
        + "\n"
    )


def questions_version(wording: Mapping[str, str], checks: Sequence[str]) -> str:
    """The version of the setup questions of a run that asks `checks`: the driver's wording for the
    call and for each check, in order, and the lines that describe the reply's fields, exactly what
    `text` is made from before any fact of the run is put in. A word of the wording that is not
    used for these checks does not change it. Raises KeyError when the wording lacks a section."""
    return notice.version_of(
        [
            wording["setup"],
            *(wording[f"check {check}"] for check in checks),
            *notice.field_lines(reply_schema(checks)["fields"], "  "),
        ]
    )


# ---------------------------------------------------------------------------- the reply


def reply_state(found: str, reply: str | None, checks: Sequence[str]) -> str:
    """The setup reply's shape state: "right_shape" or "wrong_shape" for a reply found, "no_answer"
    for none, "unreadable" when the stream could not be read where it would be. `found` is the
    driver's word for what the call's event stream held ("replied", "none", "unreadable")."""
    if found == "unreadable":
        return "unreadable"
    if found != "replied" or reply is None:
        return "no_answer"
    problems = statement.examine(reply.encode("utf-8"), reply_schema(checks))
    return statement.WRONG_SHAPE if problems else statement.RIGHT_SHAPE


def _given_for(reply: str, check: str) -> str | None:
    """What the reply gives for `check`, when it is a JSON object with an object of results with
    a text for it: found whatever else is wrong with the shape."""
    try:
        parsed = json.loads(reply)
    except (ValueError, RecursionError):
        return None
    results = parsed.get("check_results") if isinstance(parsed, dict) else None
    given = results.get(check) if isinstance(results, dict) else None
    return given if isinstance(given, str) else None


# ---------------------------------------------------------------------------- the checks


def judge_command(found: tuple[str, str | None] | None, value: str) -> tuple[str, str]:
    """(state, why) of the command check, from what the driver found in the call's event stream:
    ("ran", its output), ("failed", None), ("not_seen", None) or ("unreadable", None); None when
    the stream could not be opened."""
    if found is None or found[0] == "unreadable":
        return CANNOT_TELL, "the setup call's event stream could not be read"
    if found[0] == "not_seen":
        return FAILED, "the setup call's event stream shows no such command"
    if found[0] == "failed":
        return FAILED, "the command ended with a failure"
    if found[1] is None or found[1].strip() != value:
        return FAILED, "the command's output was not the value Shuttle chose"
    return PASSED, ""


def judge_reference(found: str | None, reply: str | None, value: str) -> tuple[str, str]:
    """(state, why) of the reading check, from the reply the driver found ("replied", "none",
    "unreadable"; None when the stream could not be opened) and its text."""
    if found is None or found == "unreadable":
        return CANNOT_TELL, "the setup call's reply could not be read"
    if found != "replied" or reply is None:
        return FAILED, "the setup call gave no reply"
    given = _given_for(reply, "read_reference")
    if given is None:
        return FAILED, "the reply gave no value for the reference"
    if given.strip() != value:
        return FAILED, "the value the reply gave was not the one Shuttle holds"
    return PASSED, ""


def judge_write(
    looked: tuple[str, bytes | None] | None, removed: bool | None, value: str
) -> tuple[str, str]:
    """(state, why) of the writing check. `looked` is what looking at the name in the held place
    folder found after the box was seen empty (`look_in_held`; None when a look could not be
    made) and `removed` whether the one removal was done (None: it was not tried)."""
    if looked is None:
        return CANNOT_TELL, "the file's name in the place could not be looked at"
    look, data = looked
    if look == "missing":
        return FAILED, "no file was made at the name"
    if look != "file":
        return FAILED, f"something that is not an ordinary file ({look}) is at the name"
    try:
        held = (data or b"").decode("utf-8").strip()
    except UnicodeDecodeError:
        held = ""
    if held != value:
        return FAILED, "the file does not hold the text Shuttle asked for"
    if removed is not True:
        return FAILED, "the file could not be removed"
    return PASSED, ""


# ---------------------------------------------------------------------------- the outcome


def verdict(facts: Mapping[str, Any]) -> tuple[str | None, str]:
    """(the reason the run ends before the instruction with, a line that says it), or
    (None, "") when the setup call went well. The first row that applies wins.

    Facts: empty (the call's box was seen empty); ended (`parts.how_a_call_ended`); checks (the
    kind's checks in order); states (check name to (state, why), as the judges above say);
    place ("same", "changed", "cannot tell", or missing when the place was not compared);
    session (whether the call's own stream gave a session id of the tool's shape). A fact that is
    missing does not hold.
    """
    if facts.get("empty") is not True:
        return "stop_not_confirmed", boundary.not_seen_empty_line("setup")
    if facts.get("ended") == "limit_passed":
        return "setup_limit_passed", "the run's limit passed during the setup call"
    if facts.get("ended") == CANNOT_TELL:
        return (
            "execution_error",
            "how the setup call ended was not read; the instruction was not sent",
        )
    states = facts.get("states") or {}
    for check in facts.get("checks") or ():
        state, why = states.get(check, (CANNOT_TELL, "the check was not judged"))
        if state != PASSED:
            return (
                f"readiness_{check}_failed",
                f"the readiness check {check} did not hold ({state}: {why}); "
                "the instruction was not sent",
            )
    place = facts.get("place")
    if place == "changed":
        return (
            "place_changed_by_setup",
            "the place differs from its opening fingerprint after the setup call and the "
            "removal of the write check's file; the instruction was not sent",
        )
    if place != "same":
        return (
            "place_not_compared_after_setup",
            "the place could not be compared with its opening fingerprint after the setup "
            "call; the instruction was not sent",
        )
    if not facts.get("session"):
        return (
            "no_session_id_from_setup",
            "the setup call's own output gave no single session id of the tool's shape to resume "
            "(none, several, or one that is not shaped like the tool's ids); the instruction was "
            "not sent",
        )
    return None, ""


def check_states(
    checks: Sequence[str],
    states: Mapping[str, tuple[str, str]],
    not_asked: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Each of the kind's checks and its state, for the receipt: "passed", "failed", "cannot
    tell", "not_run" for one nothing judged, or "not_asked" for one this run does not ask
    (`asked_checks` says why)."""
    return {
        check: "not_asked" if check in (not_asked or {}) else states.get(check, (NOT_RUN, ""))[0]
        for check in checks
    }
