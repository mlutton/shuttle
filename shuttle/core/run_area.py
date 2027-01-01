"""The run area: the run's own folder, and the plan for what a driver asks to be set up in it.

A driver says what its tool needs, as data. This module turns those requests into a plan of
whole paths, or says why they are refused; the shell acts on the plan through the world's
operations. Nothing here touches the world.

What an action means is one block (a subclass of `_Action`: its fields' shape check and the
steps it becomes), found by name in `ACTIONS`. The rules that hold between requests are in
`plan`, which calls the blocks.

The area also holds the executor's own home and temporary folders (`home` and `tmp`, made first,
empty): the box binds `tmp` as the executor's `/tmp` and points `HOME` at `home`. Files a driver
copies under `home` go when the area does. A variable read from a file needs no copy. Nothing
is shared by link: the box hides the caller's own folders, so a link to one would lead nowhere
inside it, and a copy cannot write back to the original.

Why the refusals are what they are: a name is plain and relative so nothing a request names can
be outside the area; a source is only handed on, never split or quoted.
"""

import re
from collections.abc import Sequence
from typing import Literal, cast

from shuttle.core import boundary, fixed, pairs
from shuttle.core.shapes import Pair, SetupAction, SetupPlan, SetupRequest, SetupStep

# The run area's name: this prefix, then the run's own part of its scope names (the id of its
# request record), so a later run that finds the folder can ask whether a scope of that run is
# still active.
AREA_PREFIX = "shuttle-run-area-"
# What is added to the area's name for the lock file beside it.
LOCK_SUFFIX = ".lock"
# Where the instruction is put for the executor's standard input; no request may name it.
INSTRUCTION_NAME = "shuttle-instruction.txt"
# Where the executor writes its statement, in place of the document's own statement location. No
# request may name it.
STATEMENT_NAME = "shuttle-statement.json"
# Where the command driver writes the executor's standard output and standard error, and where the
# Codex driver writes its standard error (its standard output is its event stream file). No
# request may name either.
STANDARD_OUTPUT_NAME = "shuttle-standard-output"
STANDARD_ERROR_NAME = "shuttle-standard-error"
# The file Shuttle makes before the setup call, for the check that reads a reference. No request
# may name it.
READ_CHECK_NAME = "shuttle-read-check.txt"
_KEPT_NAMES = (
    READ_CHECK_NAME,
    INSTRUCTION_NAME,
    STATEMENT_NAME,
    STANDARD_OUTPUT_NAME,
    STANDARD_ERROR_NAME,
)
# The executor's home and its temporary folder, made in every area before any request is carried
# out. They are made here, never by a request, so the box can bind them whatever a driver asks.
HOME_NAME = "home"
TMP_NAME = "tmp"

_PART = r"(?!\.{1,2}(?:/|$))[A-Za-z0-9._-]+"
_NAME = re.compile(f"{_PART}(?:/{_PART})*")
# The variables the shell and the boundary handle themselves, and the prefix of those that change
# how a program starts (the dynamic loader's): no request may pass one.
_OWN_VARIABLES = ("PATH", *boundary.BUS_VARIABLES)
_LOADER_PREFIX = "LD_"
VARIABLE_LIMIT_BYTES = 4096
VARIABLE_READ_BYTES = VARIABLE_LIMIT_BYTES + 2


def area_name(run_part: str) -> str:
    """The name of a run's area, in the temporary folder."""
    return AREA_PREFIX + run_part


def lock_path(area: str) -> str:
    """The lock file that says the run is alive: beside the area, never in it, so the box (which
    binds the area and not the folder above it) cannot see it."""
    return area + LOCK_SUFFIX


def valid_name(name: object) -> bool:
    return isinstance(name, str) and len(name) <= 200 and _NAME.fullmatch(name) is not None


def valid_source(source: object) -> bool:
    return isinstance(source, str) and source.startswith("/") and "\0" not in source


def variable_from_file(data: bytes) -> str | None:
    line = data.removesuffix(b"\n")
    if (
        not 0 < len(line) <= VARIABLE_LIMIT_BYTES
        or line.startswith(b"{")
        or any(not 32 <= byte <= 126 for byte in line)
    ):
        return None
    return line.decode("ascii")


def variable_file_problem(source: str) -> str:
    return (
        f"setup could not read a variable from {source!r}; give a readable regular file "
        f"holding one line of 1 to {VARIABLE_LIMIT_BYTES} bytes of printable ASCII "
        "that does not start with '{'; nothing was launched"
    )


def checked_file_changed(seen_empty: bool, look: str, expected: bytes, read: bytes | None) -> Pair:
    if not seen_empty or look == "unlooked" or (look == "file" and read is None):
        return pairs.cannot_tell()
    return pairs.value(look != "file" or read != expected)


def _under(name: str, folder: str) -> bool:
    return name.startswith(folder + "/")


def _inside(area: str, name: str) -> str:
    return area + "/" + name


def home_path(area: str) -> str:
    """The executor's home, inside the run area."""
    return _inside(area, HOME_NAME)


def tmp_path(area: str) -> str:
    """The folder that is the executor's `/tmp`, inside the run area."""
    return _inside(area, TMP_NAME)


def statement_path(area: str) -> str:
    """The path inside the run area where the executor writes its statement."""
    return _inside(area, STATEMENT_NAME)


def read_check_path(area: str) -> str:
    """The path inside the run area of the file the reading check reads."""
    return _inside(area, READ_CHECK_NAME)


def instruction_path(area: str) -> str:
    """The path inside the run area where the instruction call's text is put."""
    return _inside(area, INSTRUCTION_NAME)


def standard_output_path(area: str) -> str:
    return _inside(area, STANDARD_OUTPUT_NAME)


def standard_error_path(area: str) -> str:
    return _inside(area, STANDARD_ERROR_NAME)


def folders_above(area: str, name: str) -> list[str] | None:
    """The run area and each folder below it that a name inside the area is reached through, whole
    paths, outermost first; None when `name` is not below the area (or has a `..`/`.` part).
    Shuttle looks at each of these before it reads or copies what is at `name`: the executor
    could replace any of them with a link while its box was running."""
    if not name.startswith(area + "/"):
        return None
    below = name[len(area) + 1 :].split("/")
    if any(part in ("", ".", "..") for part in below):
        return None
    found = [area]
    for part in below[:-1]:
        found.append(found[-1] + "/" + part)
    return found


def reached_plainly(looks: list[str], last: str) -> str:
    """What a name inside the run area is, given what looking at each folder above it (`looks`,
    from `folders_above`) found and what looking at the name itself found (`last`, as `look_at`
    says): `last` when every folder above is a real folder (so nothing on the way is a link), "missing"
    when one of them is not there, else "other" (a link, a file or an odd thing on the way: the
    name is not reached, and is never followed)."""
    for look in looks:
        if look == "missing":
            return "missing"
        if look != "folder":
            return "other"
    return last


def _refused(why: str) -> SetupPlan:
    return {"steps": [], "variables": {}, "problem": why}


def _name_problem(index: int, request: SetupRequest, field: str = "name") -> str | None:
    if not valid_name(request.get(field)):
        return (
            f"setup request {index + 1} ({request['action']}): {field} is not a name inside the "
            "run area (letters, digits, '.', '_' and '-', parts joined by '/', no '.' or '..' part)"
        )
    name = str(request.get(field))
    for kept in _KEPT_NAMES:
        if name == kept or _under(name, kept):
            return (
                f"setup request {index + 1}: the name {kept!r} and anything below it are "
                "kept for the instruction, the statement and the executor's output"
            )
    return None


class _Action:
    """What one setup action is: how its request is checked, and what it becomes.

    `role` picks the rule between requests the flow applies to it: a path made is made once; a
    path edited was made by an earlier request; a variable is passed once; a name left out applies
    to every copy that holds it.
    """

    role: Literal["makes", "edits", "passes", "leaves_out"]

    def shape_problem(self, index: int, request: SetupRequest) -> str | None:
        """Why the request's fields are not this action's, or None."""
        return _name_problem(index, request)

    def steps(self, request: SetupRequest, area: str, leave_out: Sequence[str]) -> list[SetupStep]:
        """What the shell does for it; `leave_out` is every name left out of any copy."""
        return []

    def variables(self, request: SetupRequest, area: str) -> dict[str, str]:
        """The variable it passes to the executor, by name."""
        return {}

    def required_source(self, request: SetupRequest) -> str | None:
        """The path outside the area that the run's set-up fails without, or None."""
        return None


def _folder_above(name: str, area: str) -> list[SetupStep]:
    above = name.rpartition("/")[0]
    return [{"do": "folder", "target": _inside(area, above)}] if above else []


class _Sourced(_Action):
    """A copy: a name made from an absolute source."""

    role = "makes"

    def shape_problem(self, index: int, request: SetupRequest) -> str | None:
        return _name_problem(index, request) or (
            None
            if valid_source(request.get("source"))
            else f"setup request {index + 1} ({request['action']}): source is not an absolute path"
        )


class _Copy(_Sourced):
    def shape_problem(self, index: int, request: SetupRequest) -> str | None:
        return (
            super().shape_problem(index, request)
            or (
                None
                if isinstance(request.get("optional", False), bool)
                else f"setup request {index + 1} (copy): optional is not true or false"
            )
            or (
                None
                if isinstance(request.get("follow", False), bool)
                else f"setup request {index + 1} (copy): follow is not true or false"
            )
        )

    def steps(self, request: SetupRequest, area: str, leave_out: Sequence[str]) -> list[SetupStep]:
        name = request["name"]
        copy: SetupStep = {
            "do": "copy",
            "source": request["source"],
            "target": _inside(area, name),
            "leave_out": _left_out_of(name, leave_out),
        }
        if request.get("optional"):
            copy["optional"] = True
        if request.get("follow"):
            copy["follow"] = True
        return [*_folder_above(name, area), copy]

    def required_source(self, request: SetupRequest) -> str | None:
        return None if request.get("optional") else request["source"]


class _LeaveOut(_Action):
    role = "leaves_out"


class _Write(_Action):
    role = "makes"

    def shape_problem(self, index: int, request: SetupRequest) -> str | None:
        return _name_problem(index, request) or (
            None
            if isinstance(request.get("text"), str)
            else f"setup request {index + 1} (write): text is missing"
        )

    def steps(self, request: SetupRequest, area: str, leave_out: Sequence[str]) -> list[SetupStep]:
        name = request["name"]
        write: SetupStep = {"do": "write", "target": _inside(area, name), "text": request["text"]}
        if request.get("check_after_run"):
            write["check_after_run"] = True
        return [*_folder_above(name, area), write]


class _Writable(_Action):
    role = "edits"

    def steps(self, request: SetupRequest, area: str, leave_out: Sequence[str]) -> list[SetupStep]:
        return [{"do": "writable", "target": _inside(area, request["name"])}]


class _Variable(_Action):
    role = "passes"

    def shape_problem(self, index: int, request: SetupRequest) -> str | None:
        name = request.get("variable")
        if (
            not isinstance(name, str)
            or not name
            or any(c not in fixed.ID_CHARACTERS for c in name)
            or name in _OWN_VARIABLES
            or name.startswith(_LOADER_PREFIX)
        ):
            return f"setup request {index + 1} (variable): the variable's name is not usable"
        if sum(field in request for field in ("value", "in_run_area", "from_file")) != 1:
            return f"setup request {index + 1} (variable): give exactly one of value, in_run_area and from_file"
        if "value" in request and not isinstance(request["value"], str):
            return f"setup request {index + 1} (variable): value is not text"
        if "from_file" in request and not valid_source(request["from_file"]):
            return f"setup request {index + 1} (variable): from_file is not an absolute path"
        if "in_run_area" in request:
            return _name_problem(index, request, "in_run_area")
        return None

    def variables(self, request: SetupRequest, area: str) -> dict[str, str]:
        if "from_file" in request:
            return {}
        value = request.get("value") or _inside(area, request.get("in_run_area", ""))
        return {request["variable"]: value}

    def steps(self, request: SetupRequest, area: str, leave_out: Sequence[str]) -> list[SetupStep]:
        if "from_file" not in request:
            return []
        return [
            {
                "do": "read_variable",
                "source": request["from_file"],
                "variable": request["variable"],
            }
        ]

    def required_source(self, request: SetupRequest) -> str | None:
        return request.get("from_file")


# From an action's name to its block. A new action also needs its name in `SetupAction` and its
# fields in `SetupRequest` (shapes.py), a step kind and a case in the shell's `match` only if it
# does something no step does, and a role only if it follows a rule no role has. A test fails
# for a name in `SetupAction` with no entry here.
ACTIONS: dict[SetupAction, _Action] = {
    "copy": _Copy(),
    "leave_out": _LeaveOut(),
    "write": _Write(),
    "writable": _Writable(),
    "variable": _Variable(),
}


def _shape_problem(index: int, request: object) -> str | None:
    """Why one request is not one of the actions, or None."""
    action = request.get("action") if isinstance(request, dict) else None
    if not isinstance(action, str) or action not in ACTIONS:
        return f"setup request {index + 1} is not one of: {', '.join(ACTIONS)}"
    return ACTIONS[cast(SetupAction, action)].shape_problem(index, cast(SetupRequest, request))


def _taken_problem(index: int, request: SetupRequest, made: dict[str, str]) -> str | None:
    """Why the name of a copy or write cannot be made now, or None."""
    if request["name"] in made:
        return f"setup request {index + 1}: {request['name']!r} is made twice"
    return None


def _writable_problem(index: int, request: SetupRequest, made: dict[str, str]) -> str | None:
    name = request["name"]
    if name in made or any(_under(name, e) for e, how in made.items() if how in _HOLDS_BELOW):
        return None
    return f"setup request {index + 1}: {name!r} was not made by an earlier request"


# What a made name holds below it: a copied folder, and the folders the area starts with.
_HOLDS_BELOW = ("copy", "folder")


def _left_out_of(target: str, leave_out: Sequence[str]) -> list[str]:
    return [name[len(target) + 1 :] for name in leave_out if _under(name, target)]


def _leave_out_problem(leave_out: Sequence[str], copies: Sequence[str]) -> str | None:
    for name in leave_out:
        if not any(_under(name, copy) for copy in copies):
            return f"{name!r} is left out, and no copy holds it"
    return None


def _is_made(name: str, made: dict[str, str]) -> bool:
    """Whether some request makes this name, or a path through it."""
    return any(
        name == n or _under(n, name) or (how in _HOLDS_BELOW and _under(name, n))
        for n, how in made.items()
    )


def _variable_path_problem(requests: Sequence[SetupRequest], made: dict[str, str]) -> str | None:
    for request in requests:
        name = request.get("in_run_area")
        if name is not None and not _is_made(name, made):
            return f"variable {request['variable']!r} names {name!r}, which no request makes"
    return None


def _one(
    index: int,
    request: SetupRequest,
    area: str,
    leave_out: Sequence[str],
    made: dict[str, str],
    steps: list[SetupStep],
    variables: dict[str, str],
) -> str | None:
    """The rules between requests, for one request whose own shape is already checked."""
    block = ACTIONS[request["action"]]
    if block.role == "passes":
        passed = block.variables(request, area)
        name = request["variable"]
        if name in variables or any(step.get("variable") == name for step in steps):
            return f"setup request {index + 1}: the variable is passed twice"
        variables.update(passed)
        steps.extend(block.steps(request, area, leave_out))
        return None
    if block.role == "edits":
        problem = _writable_problem(index, request, made)
    elif block.role == "makes":
        problem = _taken_problem(index, request, made)
    else:
        problem = None
    if problem:
        return problem
    if block.role == "makes":
        made[request["name"]] = request["action"]
    steps.extend(block.steps(request, area, leave_out))
    return None


def plan(area: str, requests: Sequence[SetupRequest]) -> SetupPlan:
    """The plan for `requests` in the run area at `area`, or the problem that refuses them all."""
    for index, request in enumerate(requests):
        problem = _shape_problem(index, request)
        if problem:
            return _refused(problem)
    leave_out = [r["name"] for r in requests if ACTIONS[r["action"]].role == "leaves_out"]
    steps: list[SetupStep] = [
        {"do": "folder", "target": home_path(area)},
        {"do": "folder", "target": tmp_path(area)},
    ]
    variables: dict[str, str] = {}
    made: dict[str, str] = {HOME_NAME: "folder", TMP_NAME: "folder"}
    for index, request in enumerate(requests):
        problem = _one(index, request, area, leave_out, made, steps, variables)
        if problem:
            return _refused(problem)
    problem = _leave_out_problem(leave_out, [n for n, how in made.items() if how == "copy"])
    problem = problem or _variable_path_problem(requests, made)
    return (
        _refused(problem) if problem else {"steps": steps, "variables": variables, "problem": None}
    )


def refusal(requests: Sequence[SetupRequest]) -> str | None:
    """Why the requests are refused, or None: the plan's own answer, needing no run area yet."""
    return plan("/area", requests)["problem"]


def followed_sources(requests: Sequence[SetupRequest]) -> list[str]:
    """The sources that are followed for copying or for reading a variable, so the check
    refuses a link that leads nowhere the same way the setup does."""
    return [
        r["from_file"] if r["action"] == "variable" else r["source"]
        for r in requests
        if (r["action"] == "copy" and r.get("follow"))
        or (r["action"] == "variable" and "from_file" in r)
    ]


def required_sources(requests: Sequence[SetupRequest]) -> list[str]:
    """The paths outside the area that the set-up of these requests fails without (a copy's source,
    unless the copy is optional), so a check can look for them before a run."""
    held = [ACTIONS[r["action"]].required_source(r) for r in requests if r["action"] in ACTIONS]
    return [source for source in held if source is not None]
