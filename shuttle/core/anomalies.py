"""The anomalies list on the receipt: things Shuttle saw that an ordinary run never produces.

Which facts make which entry, and the fixed list of kinds (`fixed.ANOMALY_KINDS`), are here, as a
table over plain facts; the shell gathers the facts. Recording only: nothing here is read by any
decision about the ending, the statement or another field, and an entry holds the one fact that
makes it checkable (a path relative to the run area, a count, which call), never what a file holds.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from shuttle.core import fixed, run_area

type Entry = dict[str, object]


def link_met(looks: Sequence[str], last: str) -> bool:
    """Whether a name in the run area was reached through a link, or is one. `looks` is what
    looking at each folder from the run area down to the name's parent found, and `last` what
    looking at the name found, each as `look_at` says ("link" among "missing", "file", "folder",
    "other")."""
    return "link" in (*looks, last)


def _entry(kind: str, value: object) -> Entry:
    return {"kind": kind, fixed.ANOMALY_KINDS[kind]: value}


def entries(facts: Mapping[str, Any]) -> list[Entry]:
    """The entries the facts make, in the order of `fixed.ANOMALY_KINDS`, each of a kind with one
    value once; the paths and calls in the order given.

    Facts:
      reads: (path relative to the run area, what each folder above it looked like, what the name
        looked like) for each path Shuttle reads in the area.
      statement_left: whether the first call left a file at the statement's path in a run where the
        closing call gives the statement.
      session_ids: `SessionIdFacts` of the first call's event stream, or missing.
      boxes_not_empty: the calls after which the box was not seen empty.
    A fact that is missing makes no entry.
    """
    found: list[Entry] = []
    seen: set[str] = set()
    for path, looks, last in facts.get("reads", ()):
        if link_met(looks, last) and path not in seen:
            seen.add(path)
            found.append(_entry("link_on_a_read_path", path))
    if facts.get("statement_left"):
        found.append(_entry("statement_file_left_by_first_call", run_area.STATEMENT_NAME))
    session = facts.get("session_ids") or {}
    if session.get("differ"):
        found.append(_entry("two_session_ids", session["named"]))
    if session.get("unshaped"):
        found.append(_entry("session_id_not_shaped_like_one", session["named"]))
    for call in fixed.ANOMALY_CALLS:
        if call in facts.get("boxes_not_empty", ()):
            found.append(_entry("box_not_seen_empty", call))
    return found
