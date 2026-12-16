"""The anomalies list on the receipt: things Shuttle saw that an ordinary run never produces.

Which facts make which entry, and the fixed list of kinds (`fixed.ANOMALY_KINDS`), are here, as a
table over plain facts; the shell gathers the facts. Recording only: nothing here is read by any
decision about the ending, the statement or another field, and an entry holds the fact that
makes it checkable (a path relative to the run area, a count, which call), never what a file holds
and never a name the executor chose: a path is one the run itself reads.

The one kind that holds a command line (`child_not_started_by_the_scope_module`) names a process
that some code of Shuttle started, not one the executor started. That rests on a condition: the
executor runs inside bubblewrap's own process space and Shuttle's process is not a child
subreaper, so an orphan of the executor is never reparented to Shuttle's process and is never
among the children listed. `tests/by_value/test_an_orphan_of_the_executor_is_not_ours.py` fails
if either half stops holding. A command line is still cut and made printable, since a path
Shuttle passes to a child may come from the document.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from shuttle.core import fixed, run_area

type Entry = dict[str, object]


def link_met(looks: Sequence[str], last: str) -> bool:
    """Whether a name in the run area was reached through a link, or is one. `looks` is what
    looking at each folder from the run area down to the name's parent found, and `last` what
    looking at the name found, each as `look_at` says ("link" among "missing", "file", "folder",
    "other"; a look that could not be made is any other word)."""
    return "link" in (*looks, last)


def _entry(kind: str, value: object) -> Entry:
    return {"kind": kind, fixed.ANOMALY_KINDS[kind]: value}


def _capped(kind: str, found: list[Entry]) -> list[Entry]:
    """At most `fixed.ANOMALY_LIMIT` entries of the kind, then one saying how many were seen."""
    if len(found) <= fixed.ANOMALY_LIMIT:
        return found
    left_out = {**_entry("entries_left_out", len(found)), "of": kind}
    return [*found[: fixed.ANOMALY_LIMIT], left_out]


def entries(facts: Mapping[str, Any]) -> list[Entry]:
    """The entries the facts make, in the order of `fixed.ANOMALY_KINDS`, each kind capped, the
    paths and calls in the order given.

    Facts:
      reads: (path relative to the run area, what each folder above it looked like, what the name
        looked like) for each path Shuttle reads in the area; a path is named once.
      unlooked: the paths (relative, as above) whose look could not be made.
      statement_left: whether the first call left a file at the statement's path in a run where the
        closing call gives the statement.
      session_ids: `SessionIdFacts` of the first call's event stream, or missing.
      length_stops: how many assistant replies in the instruction call's event stream stopped at
        the output cap, as far as the reader could read the stream.
      boxes_not_empty: the calls after which the box was not seen empty.
      unscoped_children: the command line of each running child of the process that the scope
        module did not start, as the world gives them.
    A fact that is missing makes no entry.
    """
    links: list[Entry] = []
    seen: set[str] = set()
    for path, looks, last in facts.get("reads", ()):
        if link_met(looks, last) and path not in seen:
            seen.add(path)
            links.append(_entry("link_on_a_read_path", path))
    found = _capped("link_on_a_read_path", links)
    unlooked = [p for p in dict.fromkeys(facts.get("unlooked", ())) if p not in seen]
    found += _capped(
        "path_could_not_be_looked_at",
        [_entry("path_could_not_be_looked_at", path) for path in unlooked],
    )
    if facts.get("statement_left"):
        found.append(_entry("statement_file_left_by_first_call", run_area.STATEMENT_NAME))
    session = facts.get("session_ids") or {}
    if session.get("differ"):
        found.append(_entry("two_session_ids", session["named"]))
    if session.get("unshaped"):
        found.append(_entry("session_id_not_shaped_like_one", session["named"]))
    if facts.get("length_stops", 0) > 0:
        found.append(_entry("reply_stopped_at_length", facts["length_stops"]))
    for call in fixed.ANOMALY_CALLS:
        if call in facts.get("boxes_not_empty", ()):
            found.append(_entry("box_not_seen_empty", call))
    found += _capped(
        "child_not_started_by_the_scope_module",
        [
            _entry("child_not_started_by_the_scope_module", command)
            for command in facts.get("unscoped_children", ())
        ],
    )
    return found
