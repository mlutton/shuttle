"""Where a run's changeset is to go: the request's destination, judged as pure functions.

The destination is optional in the request; one left out means `{"kind": "none"}`. The branch
check says whether a name may be used at all, and the start check says, from facts the shell read
from the place's repository, whether the destination can be used by this run. Nothing here reads
the world.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from shuttle.core import fixed
from shuttle.core.refusals import Found
from shuttle.core.shapes import Document, StepResult

KINDS = ("none", "repository", "branch")
NO_DESTINATION: Document = {"kind": "none"}

# `git update-ref` fails on a longer name than this although `git check-ref-format` accepts it
# (found with git 2.56.1: a 300-character name, and 200 two-byte characters), so Shuttle refuses
# what it could not write. The limit is in bytes, the way the file name git makes is.
LONGEST_BRANCH_NAME = 200
_REFUSED_CHARACTERS = frozenset(" ~^:?*[\\\x7f")


def destination_of(raw: Mapping[str, Any]) -> Document:
    named = raw.get("destination")
    return named if isinstance(named, dict) else NO_DESTINATION


def request_id_branch(request_id: str) -> str:
    """The branch named from the request id. A request id is 1 to 64 letters, digits, '-' and
    '_', so the name is always one git accepts."""
    return f"shuttle/{request_id}"


def shape_problem(destination: object) -> tuple[str, str] | None:
    if not isinstance(destination, dict):
        return "missing_setting", "destination must be an object"
    unknown = sorted(set(destination) - {"kind", "branch"})
    if unknown:
        return "unknown_field", f"unknown field in destination: {', '.join(unknown)}"
    kind = destination.get("kind")
    if kind not in KINDS:
        return "unknown_setting", f"destination kind must be one of: {', '.join(KINDS)}"
    if kind == "branch":
        branch = destination.get("branch")
        if not isinstance(branch, str):
            return "missing_setting", "a destination of kind branch needs branch, the name as text"
        return None
    if "branch" in destination:
        return "unknown_field", f"unknown field in destination of kind {kind}: branch"
    return None


def _component_problem(component: str) -> str | None:
    if not component:
        return "has an empty part between slashes, or begins or ends with a slash"
    if component.startswith("."):
        return "has a part that begins with a dot"
    if component.endswith(".lock"):
        return "has a part that ends with .lock"
    return None


def branch_name_problem(name: str) -> str | None:
    """Why a branch name may not be used, or None. Git's own rules for a branch name
    (`git check-ref-format --branch`), then two of Shuttle's: no more than
    LONGEST_BRANCH_NAME bytes, and not beginning `refs/`."""
    problem = _git_rules_problem(name)
    if problem:
        return problem
    if len(name.encode("utf-8")) > LONGEST_BRANCH_NAME:
        return f"is longer than {LONGEST_BRANCH_NAME} bytes"
    if name.startswith("refs/"):
        return "begins with refs/"
    return None


def _git_rules_problem(name: str) -> str | None:
    if not name:
        return "is empty"
    if name.startswith("-"):
        return "begins with a dash"
    if name == "HEAD":
        return "is HEAD"
    if any(c < " " or c in _REFUSED_CHARACTERS or "\ud800" <= c <= "\udfff" for c in name):
        return "has a control character, a space, a lone surrogate or one of ~ ^ : ? * [ \\"
    if ".." in name or "@{" in name:
        return "has .. or @{"
    if name.endswith("."):
        return "ends with a dot"
    for component in name.split("/"):
        problem = _component_problem(component)
        if problem:
            return problem
    return None


def not_valid(name: str) -> Found | None:
    problem = branch_name_problem(name)
    if problem is None:
        return None
    return {
        "reason": "destination_not_valid",
        "step": "input_check",
        "problem": f"the destination branch {name[:80]!r} {problem}; "
        "name a branch git accepts and a run can write",
    }


def names_to_ask(destination: Mapping[str, Any], request_id: str) -> list[str]:
    """The branch names whose being a link the start check must ask git about, because a listing
    leaves a link that leads nowhere out: the named branch, the request id branch and what stops
    git making it (its first part, `shuttle`). Nothing is asked for a destination of none."""
    kind = destination.get("kind", "none")
    if kind == "none":
        return []
    wanted = request_id_branch(request_id)
    names = [wanted, *(wanted.rsplit("/", 1)[0],)]
    named = destination.get("branch")
    if kind == "branch" and isinstance(named, str):
        names.insert(0, named)
    return list(dict.fromkeys(names))


def _blocks(existing: str, wanted: str) -> bool:
    """Whether the branch `existing` is the branch `wanted` or stops git creating it: `a` stops
    `a/b`, and `a/b/c` stops `a/b`."""
    return (
        existing == wanted or wanted.startswith(existing + "/") or existing.startswith(wanted + "/")
    )


def start_refusal(
    destination: Mapping[str, Any],
    request_id: str,
    opening_commit: str,
    branch_tips: Mapping[str, str],
    checked_out: Sequence[str],
    symbolic: Sequence[str] = (),
) -> Found | None:
    """The refusal for a destination the repository cannot take, or None. In this order, the first
    that applies: a branch named that is a link to another branch (a write would follow it to a
    branch that may be checked out); a branch named and checked out in any working copy; a
    branch named and somewhere else than the opening commit; a branch for the request id that
    exists or that git could not create (for a named branch and for the repository alone).
    `symbolic` is which of `names_to_ask` are links; a link that leads nowhere is in no listing
    of branches and counts as a branch that exists. A named branch that does not exist passes:
    delivery makes it. A destination of none is never refused."""
    kind = destination.get("kind", "none")
    if kind == "none":
        return None
    named = destination.get("branch")
    if kind == "branch" and isinstance(named, str):
        if named in symbolic:
            return {
                "reason": "destination_not_valid",
                "step": "input_check",
                "problem": f"the destination branch {named[:80]!r} is a link to another branch, "
                "which a write would follow to a branch that may be checked out; name the "
                "branch the link leads to",
            }
        if named in checked_out:
            return {
                "reason": "destination_branch_checked_out",
                "step": "input_check",
                "problem": f"the destination branch {named[:80]!r} is checked out in a working "
                "copy of the repository, so nothing is written to it; check out another branch "
                "there or name another destination",
            }
        at = branch_tips.get(named)
        if at is not None and at != opening_commit:
            return {
                "reason": "destination_branch_not_at_opening_commit",
                "step": "input_check",
                "problem": f"the destination branch {named[:80]!r} is not at the commit the run "
                "opens on, so nothing could be written to it without losing a commit; name a "
                "branch at the opening commit, or one that does not exist",
            }
    wanted = request_id_branch(request_id)
    if any(_blocks(existing, wanted) for existing in [*branch_tips, *symbolic]):
        return {
            "reason": "request_id_branch_exists",
            "step": "input_check",
            "problem": f"the branch {wanted!r}, which this request id would deliver to, exists or "
            "cannot be made beside a branch that is there; use another request id or remove "
            "the branch",
        }
    return None


ASKED_BRANCH, REPOSITORY_DESTINATION, ENDING_NOT_ENDED_BY_ITSELF, ASKED_BRANCH_WRITE_FAILED = (
    fixed.DELIVERY_BRANCH_REASONS
)

# The endings of a run that reached the closing freeze; any other ending delivers nothing.
_ENDED_BY_ITSELF = "ended_by_itself"
_NOT_ENDED_BY_ITSELF = ("time_limit", "memory_limit", "stopped_from_outside")


def target(
    destination: Mapping[str, Any], ending: str, request_id: str, changed: bool
) -> tuple[str, str] | None:
    """The branch a run's changes go to and why, or None when nothing is delivered: a destination
    of none, a run that changed nothing, and an ending that is neither the tool's own nor one of
    the three that stop it. A named branch takes only the changes of a run that ended by itself;
    any other ending, and a destination of the repository alone, go to the branch of the request
    id."""
    kind = destination.get("kind", "none")
    if kind == "none" or not changed:
        return None
    if ending != _ENDED_BY_ITSELF and ending not in _NOT_ENDED_BY_ITSELF:
        return None
    if kind == "repository":
        return request_id_branch(request_id), REPOSITORY_DESTINATION
    if ending == _ENDED_BY_ITSELF:
        return str(destination["branch"]), ASKED_BRANCH
    return request_id_branch(request_id), ENDING_NOT_ENDED_BY_ITSELF


def attempts(chosen: tuple[str, str], request_id: str) -> list[tuple[str, str]]:
    """A write to the named branch that fails is followed by one to the branch of the request id;
    every other target is tried once."""
    branch, reason = chosen
    if reason == ASKED_BRANCH:
        return [chosen, (request_id_branch(request_id), ASKED_BRANCH_WRITE_FAILED)]
    return [chosen]


def old_value(branch: str, reason: str, branch_tips: Mapping[str, str], opening_commit: str) -> str:
    """What the branch must be for the write to be made: the opening commit for a named branch
    that exists, and the empty value, which git reads as "must not exist", for a branch that is
    not there and for every branch of the request id (nothing may be there already)."""
    if reason == ASKED_BRANCH and branch in branch_tips:
        return opening_commit
    return ""


def nothing_delivered(seconds: float) -> StepResult:
    return {
        "ok": True,
        "delivered": "",
        "branch": "",
        "branch_reason": "",
        "duration_seconds": seconds,
    }


def delivered(commit: str, branch: str, reason: str, seconds: float) -> StepResult:
    return {
        "ok": True,
        "delivered": commit,
        "branch": branch,
        "branch_reason": reason,
        "duration_seconds": seconds,
    }


def time_left(elapsed_seconds: float) -> float:
    """The seconds the delivery step may still take: its limit less the time taken, never below
    zero. A call given zero seconds is not made."""
    return max(0.0, fixed.DELIVERY_LIMIT_SECONDS - elapsed_seconds)


def not_confirmed(elapsed_seconds: float) -> StepResult:
    """The result of a delivery that ran out of time. The branch may or may not have been written
    (it is untouched, or at the closing commit), so the result carries no `delivered`, `branch` or
    `branch_reason`: the receipt reads `cannot tell` for each."""
    return {
        "ok": False,
        "duration_seconds": elapsed_seconds,
        "problem": f"the delivery did not finish within {fixed.DELIVERY_LIMIT_SECONDS:g} seconds "
        "(git did not answer in time); the branch may or may not have been written, and the "
        "closing commit is kept at its freeze reference, which still leads to the work",
    }


def not_delivered(wanted: Sequence[str], seconds: float) -> StepResult:
    names = ", ".join(repr(name[:80]) for name in wanted)
    return {
        "ok": False,
        "duration_seconds": seconds,
        "problem": f"the delivery failed (git did not write {names}); the closing commit is kept "
        "at its freeze reference, which still leads to the work",
    }
