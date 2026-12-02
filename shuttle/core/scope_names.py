"""The names of the scopes a run makes, and the pattern that finds them again.

A run makes scopes of a closed set of kinds, each tied to the run's part. This is the one place
that knows every kind, builds a name from the kind, and defines the glob the sweep
(`shuttle.core.sweep`) uses to find the scopes of a run that is gone. Both are made of the same
pieces, so every name the builder makes is found by the pattern for its run's part, and carries
that part, whatever kind is added to the set.

The memory-cap trial's scope is not one of them: its name is made in the world adapter
(`try_memory_cap` in `shuttle/world/boundary.py`), carries no run part and is not found by the
pattern.

The names are an interface: a person lists units by them, and the sweep of an older run's areas
finds scopes by them. A change to a name is a change to that interface.
"""

from typing import Literal

# The kinds of scope a run makes. `executor` is the instruction call's scope, `setup` and `closing`
# are the setup call's and the closing call's, `gate` is one gate's, and `freeze` and
# `setup_freeze` are the closing freeze's and the freeze after the setup call.
ScopeKind = Literal["executor", "gate", "freeze", "setup_freeze", "setup", "closing"]
# Written out, not read back from the type: `typing.get_args` is one of the names the package may not
# use (it evaluates annotations), and a test holds the two together.
KINDS: tuple[ScopeKind, ...] = ("executor", "gate", "freeze", "setup_freeze", "setup", "closing")

# Every name starts with this, so the pattern can start with it too.
_START = "shuttle-"

# For each kind: the word after `shuttle-`, and what follows the run's part. The setup freeze
# shares the closing freeze's word, so it ends in `-setup` to be another name.
_WORD: dict[ScopeKind, str] = {
    "executor": "run",
    "gate": "gate",
    "freeze": "freeze",
    "setup_freeze": "freeze",
    "setup": "setup",
    "closing": "closing",
}
_ENDING: dict[ScopeKind, str] = {"setup_freeze": "-setup"}


def scope_name(kind: ScopeKind, request_id: str, run_part: str, position: int | None = None) -> str:
    """A scope's name: the kind's word, the request id (so a person listing units can match it to
    its request), then the run's own part (so no other run asks the manager for the same name),
    and for a gate its place in the list. The part is the id of the run's request record (read
    back with `boundary.run_part_of`); the name, with `.scope`, must fit the 255 characters the
    manager allows a unit name. A string that is not a kind, a gate without its place, or another
    kind with one, is a ValueError. Nothing else is checked: a kind that is not a string or a
    place that is not a whole number is for the types to keep out, and a negative place or a
    boolean is not refused."""
    if kind not in _WORD:
        raise ValueError(f"not a kind of scope: {kind!r}")
    if (position is None) == (kind == "gate"):
        raise ValueError("a gate's scope name takes its place in the list, and no other does")
    ending = f"-{position}" if kind == "gate" else _ENDING.get(kind, "")
    return f"{_START}{_WORD[kind]}-{request_id}-{run_part}{ending}"


def unit_pattern(run_part: str) -> str:
    """What fits the unit of every scope of the run, whatever its kind: a name ends in the run
    part or in the part and an ending. The part is hex, so the pattern holds no character that is
    special to the manager's glob but the stars."""
    return f"{_START}*-{run_part}*"
