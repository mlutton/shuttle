"""The boundary: decisions about the scope and the box the executor runs in, and about the scopes
a gate and the closing freeze run in (they have no box), as pure functions.

The scope is a systemd user scope. It owns the time limit (its maximum runtime), the optional memory
cap and the grace between asking and killing (its stop timeout); it ends everything inside when
the time limit or the cap is passed or the grace runs out,
and the reason it ended can be read afterwards from its properties. The box is bubblewrap, started
inside the scope through `setsid`, so that the box call has a session of its own with no
controlling terminal. The box applies the executor's reach, which is hidden unless declared. Only
what the box binds in is there; the system folders and `/etc` are read-only, the run area is writable, and
so is the place unless the document says the executor may not change it, and the rest of the machine (the user's home folder, other checkouts, the user's
runtime folder with its systemd and D-Bus sockets, the real `/tmp`, the records) is not. The
reach limits what a lost or confused agent can do by mistake; it is not a security sandbox.
Nothing here touches the world: the shell reads the properties and gathers the paths, and acts on
these answers.
"""

import json
import math
from collections.abc import Mapping, Sequence
from typing import NotRequired, TypedDict

from shuttle.core import refusals, relay
from shuttle.core.shapes import Followed

# The limit's bounds, in seconds. The scope's timer takes whole microseconds, and a value that
# rounds to zero microseconds means "no maximum", so the shortest limit is one microsecond. The
# longest is far inside what the timer takes (a little over 1.8e13 seconds on systemd 262, shown
# by `systemd-run -p RuntimeMaxSec=...`); it stops a limit that is "none" in all but name.
SHORTEST_LIMIT_SECONDS = 1e-6
LONGEST_LIMIT_SECONDS = 10**9

# The memory cap's bounds, in bytes. The scope takes a whole number of bytes (the kernel rounds it
# down to a page, so a cap under one page is a cap nothing can run under). From 2**63 - 1 up the scope reads the
# number as "no cap at all", which would be a cap in name only, so the longest is far below that.
SHORTEST_MEMORY_LIMIT_BYTES = 1
LONGEST_MEMORY_LIMIT_BYTES = 2**62

# What a cap is paired with: no swap at all. With swap the cap only slows a program that goes over
# it, and the scope ends nothing; with none, going over it ends the run.
SWAP_WITH_A_CAP_BYTES = 0

# The cap the trial scope is asked to hold (the world's `try_memory_cap`): a number the kernel takes
# as it is (a whole number of pages), so what the cgroup reads back is exactly this.
TRIAL_MEMORY_BYTES = 64 * 1024 * 1024

# Seconds between asking everything in the scope to end and killing what is left: the scope's
# stop timeout, a fixed policy.
GRACE_SECONDS = 3

PROPERTIES = ("LoadState", "ActiveState", "Result")

# The variables the shell needs to reach the user's systemd. The executor does not get them
# unless the caller named them.
BUS_VARIABLES = ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")

# Why the scope ended.
TIMED_OUT = "timed_out"
OVER_ITS_MEMORY_CAP = "over_its_memory_cap"
ENDED = "ended"
NEVER_STARTED = "never_started"
CANNOT_TELL = "cannot_tell"

# A scope that is gone, or failed, has nothing left in it.
_SETTLED = ("inactive", "failed")
# What a scope that ended for any cause but its time limit, or an `oom-kill` with a cap
# (`why_ended`), reads as: it ended by itself, or by something other than execution.
_ENDED_RESULTS = ("success", "signal", "oom-kill", "exit-code", "core-dump")


def usable_time_limit(seconds: object) -> bool:
    """A finite number the scope's timer can take: at least one microsecond, at most the longest."""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return False
    try:
        value = float(seconds)
    except OverflowError:
        return False
    return math.isfinite(value) and SHORTEST_LIMIT_SECONDS <= value <= LONGEST_LIMIT_SECONDS


def usable_memory_limit(value: object) -> bool:
    """A whole number of bytes the scope can hold as a cap: at least one, at most the longest. A
    truth value is not a number, and a float, even a whole one, is not an int."""
    return type(value) is int and SHORTEST_MEMORY_LIMIT_BYTES <= value <= LONGEST_MEMORY_LIMIT_BYTES


def memory_cap_held(trial: tuple[str, str] | None) -> bool:
    """Whether a machine caps memory and swap for a user scope, from the trial scope's own cgroup
    (`try_memory_cap`): it reads back exactly the numbers the scope was asked to hold. None (the
    trial could not be made or read), "max" (no controller holds it) and any other text are not
    held: a machine that cannot be shown to cap is not taken to."""
    return trial == (str(TRIAL_MEMORY_BYTES), str(SWAP_WITH_A_CAP_BYTES))


def limit_microseconds(seconds: float) -> int:
    """The limit in whole microseconds, for the scope's timer. Never zero (zero means no maximum)."""
    return max(1, round(seconds * 1_000_000))


def run_part_of(request_record: Mapping[str, object]) -> str:
    """The run's own part of its scope names, from its request record: the id in the record's
    header. A later command that finds a run's scopes reads it here and builds the names with
    `scope_names.scope_name`."""
    header = request_record["header"]
    if not isinstance(header, Mapping) or not isinstance(header.get("record_id"), str):
        raise ValueError("the request record has no record id")
    return str(header["record_id"])


def unit_of(name: str) -> str:
    return name + ".scope"


# The scope tool is told not to expand `$NAME`, `${NAME}` and `$$` in the command it is given, so
# the command reaches the scope byte for byte. The option exists from systemd 254; Shuttle needs
# that version or later. `%` and a backslash are not touched by the tool. The trial of the memory
# cap (`shuttle/world/boundary.py`, which may import only the shapes) carries the same text, and
# a test holds the two equal.
SCOPE_TOOL_NO_EXPAND = "--expand-environment=no"


class Shown(TypedDict):
    """The paths of the machine the box shows besides the system folders, each already resolved
    (absolute, no link, no `..`): what the shell found of one document's reach that exists before
    the run does. `resolver` is as in `Reach`."""

    place: str
    references: Sequence[str]
    visible: Sequence[str]
    git_folders: Sequence[str]
    resolver: str | None


class ProgramFacts(TypedDict):
    """What the shell found of the program a run needs, for `hidden_program`. `found_at` is where
    the caller's machine finds it (the absolute path of the name, a link not followed),
    `folder_leads_to` the folder of that path with links resolved and `resolves_to` the file the
    path leads to. All are None when it is not found. When the input checks refused the document
    (it has no reach to judge the program against) all but `found_at` and `resolves_to` are
    None. `shown` is also None when the document names no place to build it from. `records`, `runtime` and `home`
    are the resolved folders a listing may not touch (see `refusals.listing_problem`)."""

    found_at: str | None
    folder_leads_to: str | None
    resolves_to: str | None
    shown: Shown | None
    records: str | None
    runtime: str | None
    home: str | None
    relay_helpers: NotRequired[Mapping[str, "ProgramFacts"]]
    relay_area_root: NotRequired[str]


class Reach(Shown):
    """The paths of one run's reach, each already resolved (absolute, no link, no `..`).

    The box makes the system folders and `/etc` read-only; `visible`, `references` and
    `git_folders` are read-only, `area` is writable, and so is `place` unless `place_writable` is
    False. `home` and `tmp` are folders inside `area`: `tmp` is the executor's `/tmp` and `home` its `HOME`. `records` is
    hidden whatever else is bound.

    `git_folders` are the place's own git folder and the one it shares with the checkout it was
    made from, as the shell found them: for a linked working copy (the usual place) they are
    outside the place, and git cannot run without them. They are read-only so that the executor
    cannot change the repository's configuration, hooks or history. The place's `.git`, file or
    folder, is read-only too, so the executor cannot name another repository there. Nothing else of the repository the place was made from is shown. `resolver` is the file `/etc/resolv.conf` leads
    to, when there is one (see `_resolver_bind`).
    """

    area: str
    home: str
    tmp: str
    place_writable: bool
    records: str
    strict_box: bool  # the document asked for `box: "strict"` (`STRICT_BOX_OPTIONS`)


# What a strict box adds: a user namespace of its own, in which no further one can be made.
# bubblewrap fails before it executes the program when that did not take hold. The one list: the
# launch takes it from here, and so does the trial of a machine (`STRICT_BOX_TRIAL`).
STRICT_BOX_OPTIONS = ("--unshare-user", "--disable-userns", "--assert-userns-disabled")

# The arguments of the trial that says whether a machine can make a strict box. `true` is not
# found in a box with nothing bound, so the bind is needed; `--die-with-parent` leaves no child
# behind a `bwrap` killed at its time limit.
STRICT_BOX_TRIAL = (
    *STRICT_BOX_OPTIONS,
    "--die-with-parent",
    "--ro-bind",
    "/",
    "/",
    "--",
    "true",
)


def strict_box_held(trial_status: int | None) -> bool:
    """Whether the trial showed that this machine makes a strict box: it ended with status 0. None
    (it could not be run or did not answer) is not held: a machine that cannot be shown to lock a
    box is not taken to."""
    return trial_status == 0


# Where the system keeps its programs, libraries and configuration. `/usr` and `/etc` are
# bound as they are. The four others are links into `/usr` on most machines and folders of their
# own on some, and a "try" bind follows a link and is skipped where the name is not there, so one
# argument list serves each layout. (A link bound by name would lead nowhere inside the box.)
_SYSTEM_FOLDERS = ("/usr", "/etc")
_SYSTEM_LINKS = ("/bin", "/sbin", "/lib", "/lib64")


def place_is_writable(changes_to_place: bool | None) -> bool:
    """Whether the box leaves the place writable: it does unless the document said, for any
    driver, that the executor may not change it. A document that says nothing leaves it writable
    (the drivers that need the setting refuse a document without it)."""
    return changes_to_place is not False


def _depth(path: str) -> int:
    return path.count("/") if path != "/" else 0


def _dot_git(place: str) -> str:
    return place.rstrip("/") + "/.git"


def _reach_binds(reach: Reach) -> list[str]:
    """What binds the reach's own paths, in the order they must be given.

    A bind covers whatever an earlier one put at or below its destination, so a path must come
    after every path above it: a folder listed as visible can hold the place, a reference can be
    inside the place, and the place can be under the machine's temporary folder, which was bound
    over before any of them. Ordered by the depth of the destination, and for equal depth with the
    read-only ones first so a path that is both visible and the place is writable when the place is
    (a listing never makes anything read-only or writable that was not). A git folder inside the
    place is deeper, so it comes after it and is read-only inside a writable place; the same
    holds for the place's `.git`.
    """
    read_only = [*reach["visible"], *reach["references"], *reach["git_folders"]]
    read_only.append(_dot_git(reach["place"]))
    if not reach["place_writable"]:
        read_only.append(reach["place"])
    writable = [*_writable(reach), *_held_folders(reach, read_only)]
    wanted = [(path, 0, ["--ro-bind", path, path]) for path in dict.fromkeys(read_only)]
    wanted += [(path, 1, ["--bind", path, path]) for path in dict.fromkeys(writable)]
    wanted.sort(key=lambda item: (_depth(item[0]), item[1]))
    return [part for _, _, parts in wanted for part in parts]


def _inside(path: str, folder: str) -> bool:
    return refusals.inside_folder(path, folder)


def _held_folders(reach: Reach, read_only: Sequence[str]) -> list[str]:
    """The folders to bind over themselves so that the executor cannot rename or remove them: a
    mounted folder cannot be, and what a later box mounts is then still where it was recorded.

    A read-only path inside a writable folder ends the search, since nothing below it can be moved.
    One above the writable folder does not: the writable bind covers it.
    """
    held: list[str] = []
    for writable in _writable(reach):
        for path in (reach["tmp"], reach["area"], reach["records"], *read_only):
            way = _down_to(writable, path, read_only)
            held += [folder for folder in way if folder != path or path == reach["tmp"]]
    return held


def _down_to(folder: str, path: str, ends_at: Sequence[str]) -> list[str]:
    way: list[str] = []
    if path == folder or not _inside(path, folder):
        return way
    for name in path[len(folder) :].strip("/").split("/"):
        folder = folder.rstrip("/") + "/" + name
        if folder in ends_at:
            break
        way.append(folder)
    return way


# Never empty text, which means the working folder.
_PLAIN_PATH = "/usr/bin:/bin"


def host_path(path: str | None, followed: Mapping[str, Followed], place: str | None) -> str:
    """The PATH for what Shuttle starts outside the box: the caller's, without each entry that is
    empty or relative (it means the working folder or below it) and each that ends in the place
    or passes through it, where an executor could put a program. `followed` holds what following
    each absolute entry found; one that was not followed to its end is left out. `place` is resolved."""

    def usable(entry: str) -> bool:
        found = followed.get(entry)
        if not entry.startswith("/") or found is None or not found["complete"]:
            return False
        return place is None or not (
            _inside(found["end"], place) or refusals.passes_through(found, place)
        )

    kept = [entry for entry in (path or "").split(":") if usable(entry)]
    return ":".join(kept) or _PLAIN_PATH


def _writable(reach: Reach) -> list[str]:
    return [reach["area"], *([reach["place"]] if reach["place_writable"] else [])]


# The paths the box's own binds are made at: a file the shell found under one of these is already
# shown or replaced by those binds, so it is not bound again.
_BOX_OWN = ("/usr", "/etc", "/tmp", "/proc", "/dev")


def _resolver_target(resolver: str | None) -> str | None:
    if resolver is None or any(_inside(resolver, own) for own in _BOX_OWN):
        return None
    return resolver


def shown_paths(shown: Shown) -> list[str]:
    """Every path of the machine's own that the box shows the executor, as a folder or a file. Not
    the run area, which is made empty for the run and so holds no program that
    was found before it, and not the executor's own `/tmp`, `/dev` and `/proc`, which are not the
    machine's. A path is shown when it is one of these or inside one; this is the answer
    `box_arguments` gives in bind arguments (a test holds the two together)."""
    target = _resolver_target(shown["resolver"])
    return [
        *_SYSTEM_FOLDERS,
        *_SYSTEM_LINKS,
        *([target] if target else []),
        shown["place"],
        _dot_git(shown["place"]),
        *shown["references"],
        *shown["visible"],
        *shown["git_folders"],
    ]


def folder_of(path: str) -> str:
    return path.rsplit("/", 1)[0] or "/"


def _same_file_spelling(path: str) -> str:
    """A path without its extra leading slashes: the kernel reads `//bin` as `/bin`, and the box
    binds `/bin`, while text comparison would not."""
    return "/" + path.lstrip("/") if path.startswith("/") else path


def hidden_program(program: ProgramFacts) -> tuple[str, str] | None:
    """(reason code, one line) when the box would not show the program the caller's machine
    found, else None; a program not found is not this check's to refuse.

    The box shows the file only when it shows both the path the machine found it at and the file
    that path leads to: a link in a hidden folder is not there, a link in a shown folder that
    leads into a hidden one leads nowhere, and a path that goes through a link in its folder is not
    a path the box has (it binds the real folder). Only that file is looked at, never an
    interpreter a script names or a library a program loads. A line never tells the caller to list
    a folder the reach check would refuse.
    """
    found, leads_to, shown = program["found_at"], program["resolves_to"], program["shown"]
    folder_real = program["folder_leads_to"]
    if found is None or leads_to is None or shown is None or folder_real is None:
        return None
    found, leads_to = _same_file_spelling(found), _same_file_spelling(leads_to)
    showing = shown_paths(shown)

    def is_shown(path: str) -> bool:
        return any(_inside(path, holder) for holder in showing)

    def make_visible(folder: str) -> str:
        if refusals.listing_problem(
            folder, program["records"], program["runtime"], program["home"]
        ):
            return (
                f"the folder {folder!r} cannot be listed under reach.visible (it is or holds "
                "what the box keeps hidden), so the program has to be in another folder"
            )
        return f"list {folder!r} under reach.visible to make it visible"

    folder = folder_of(found)
    if not is_shown(found) and folder_real == folder:
        advice = f"the program {found!r} is in the folder {folder!r}, which the box does not show; "
        line = advice + make_visible(folder)
    elif not is_shown(found):
        real_folder = folder_of(leads_to)
        needs = "" if is_shown(leads_to) else f"; {make_visible(real_folder)}"
        line = (
            f"the program {found!r} is found through a link in its folder, and the box has no "
            f"such path; it has the file only at its real path {leads_to!r}; name {leads_to!r} "
            f"as the command (or, for a command found through PATH, put {real_folder!r} in "
            f"PATH in place of {folder!r}){needs}"
        )
    elif not is_shown(leads_to):
        real_folder = folder_of(leads_to)
        line = (
            f"the program {found!r} is a link to {leads_to!r}, in the folder {real_folder!r}, "
            f"which the box does not show; {make_visible(real_folder)}"
        )
    else:
        return None
    return "program_not_visible", line


def relay_helper_refusal(
    name: str, program: ProgramFacts, temporary: str, area_prefix: str
) -> tuple[str, str] | None:
    real = program["resolves_to"]
    shown = program["shown"]
    if real is not None and shown is not None and _inside(real, shown["place"]):
        real = None
    if real is not None and _inside(real, temporary):
        child = real[len(temporary) :].lstrip("/").split("/", 1)[0]
        if child.startswith(area_prefix):
            real = None
    if program["found_at"] is None or real is None:
        return "tool_not_installed", f"the endpoint relay needs {name}; install it on the host PATH"
    if hidden_program(program):
        return "program_not_visible", f"the endpoint relay needs {name} in a folder the box shows"
    return None


def _resolver_bind(reach: Reach) -> list[str]:
    """The bind that makes name lookup work where `/etc/resolv.conf` is a link to a file outside
    `/etc`: the link would lead nowhere in the box, and a bind cannot be made onto a link, so the
    file it leads to is bound at its own path, as the link names it. Nothing is bound where the
    file is a plain one in `/etc`, is under `/usr` (shown already) or is under `/tmp` (which the
    executor's own would cover), or where there is no file. The rest of `/run` stays hidden."""
    target = _resolver_target(reach["resolver"])
    if target is None:
        return []
    return ["--ro-bind", target, target]


def _hidden_records(reach: Reach) -> list[str]:
    """The cover for the records folder when it sits inside a path the box binds in from the host
    where hiding by not binding it is not enough: an
    empty temporary filesystem over it. Elsewhere it is simply not bound."""
    holders = [
        *_SYSTEM_FOLDERS,
        reach["place"],
        reach["area"],
        *reach["git_folders"],
        *reach["references"],
        *reach["visible"],
    ]
    inside = any(refusals.inside_folder(reach["records"], holder) for holder in holders)
    return ["--tmpfs", reach["records"]] if inside else []


def box_arguments(reach: Reach, endpoint: bool = False) -> list[str]:
    """The bubblewrap arguments that give the executor its reach (the box), up to but not
    including its working directory and command."""
    socket_folder = relay.folder(reach["area"])
    return [
        *(STRICT_BOX_OPTIONS if reach["strict_box"] else ()),
        "--ro-bind",
        "/usr",
        "/usr",
        *[part for link in _SYSTEM_LINKS for part in ("--ro-bind-try", link, link)],
        "--ro-bind",
        "/etc",
        "/etc",
        *_resolver_bind(reach),
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        # The executor's own `/tmp`, bound before every path that may be under the real `/tmp`
        # (the place, the run area, a reference, a visible folder in a test, often): a later
        # bind over `/tmp` would hide each of them.
        "--bind",
        reach["tmp"],
        "/tmp",
        *_reach_binds(reach),
        *(["--ro-bind", socket_folder, socket_folder] if endpoint else []),
        *_hidden_records(reach),
        "--setenv",
        "HOME",
        reach["home"],
    ]


def _memory_cap_properties(memory_limit_bytes: int | None) -> list[str]:
    """The scope's properties for a memory cap, none when there is no cap. Memory and swap are
    held together: a cap with swap left open only slows a program that goes over it."""
    if memory_limit_bytes is None:
        return []
    return [
        "-p",
        f"MemoryMax={memory_limit_bytes}",
        "-p",
        f"MemorySwapMax={SWAP_WITH_A_CAP_BYTES}",
    ]


RELAY_LAUNCH_FAILED = "the boundary or endpoint relay could not start; the executor did not run"
_BOX_NOT_LOCKED = "the box could not be locked"


def relay_launch_failed_line(strict: bool) -> str:
    """The one line for a launch through the relay that never executed the program. A strict box
    that bubblewrap could not lock reads the same from here, so it is named as a cause too."""
    return (
        f"{RELAY_LAUNCH_FAILED}; {_BOX_NOT_LOCKED}, or another step failed"
        if strict
        else (RELAY_LAUNCH_FAILED)
    )


_READY_MARK = "ready\n"
_NOT_EXECUTED_MARK = "not-executed\n"

# The listener must be reparented before the tool takes over the launcher. Close the mark
# before forking again so neither the intermediate child nor any relay handler can keep it.
_BOX_LAUNCHER = (
    """
import errno
import os
import signal
import sys
import time
"""
    + relay.EXEC_ENVIRONMENT
    + """
def start_listener(mark, folder, listener):
    child = os.fork()
    if child:
        return child
    try:
        os.close(mark)
        if os.fork():
            os._exit(0)
        os.chdir(folder)
        with open("/dev/null", "r+b", buffering=0) as null:
            for fd in (0, 1, 2):
                os.dup2(null.fileno(), fd)
        restore_exec_signals()
        os.execve(listener[0], listener, original_environment())
    except BaseException:
        os._exit(1)

def listening(port):
    with open("/proc/net/tcp", encoding="ascii") as table:
        next(table)
        for row in table:
            fields = row.split()
            if fields[1] == f"0100007F:{port:04X}" and fields[3] == "0A":
                return True
    return False

def wait_for_listener(child, port, attempts, pause):
    for _ in range(attempts):
        if child and os.waitpid(child, os.WNOHANG)[0]:
            child = None
        if child is None and listening(port):
            return True
        time.sleep(pause)
    return False

def execute(tool, environment):
    # As execvp does it, so a bare name and a file with no "#!" line run as they do under
    # bubblewrap alone. It returns only when nothing could be executed.
    name = tool[0]
    folders = [None] if "/" in name else os.get_exec_path(environment)
    for folder in folders:
        path = name if folder is None else os.path.join(folder or ".", name)
        try:
            os.execve(path, tool, environment)
        except OSError as error:
            if error.errno == errno.ENOEXEC:
                os.execve("/bin/sh", ["/bin/sh", path, *tool[1:]], environment)
            if error.errno not in (errno.ENOENT, errno.ENOTDIR, errno.EACCES):
                return

def launch():
    fd, folder, port, attempts, pause, ready, failed, count, *rest = sys.argv[1:]
    listener, tool = rest[: int(count)], rest[int(count) :]
    mark = int(fd)
    os.set_inheritable(mark, False)
    child = start_listener(mark, folder, listener)
    if not wait_for_listener(child, int(port), int(attempts), float(pause)):
        return
    environment = original_environment()
    restore_exec_signals()
    os.write(mark, ready.encode("ascii"))
    try:
        execute(tool, environment)
    except OSError:
        pass
    os.write(mark, failed.encode("ascii"))
    os._exit(127)

try:
    launch()
except BaseException:
    pass
os._exit(1)
"""
)


def relay_launch(report: str, mark: str) -> str:
    """Only a recognized mark from a box that was forked is evidence of execution."""
    if executor_started(report):
        if mark == _READY_MARK:
            return "ok"
        if mark == _READY_MARK + _NOT_EXECUTED_MARK:
            return "program_not_started"
    return "failed"


def relay_result(cause: str, report: str, mark: str, status: int | None) -> tuple[str, int | None]:
    """The status is the launcher's own until the mark says the program was executed, so it is not
    handed on without that. A run that did not end by itself is not read as a failed launch, as
    without a relay."""
    launch = relay_launch(report, mark)
    program_status = status if launch == "ok" else None
    return (launch if cause == "exited" else "ok"), program_status


def _relay_box_command(
    argv: Sequence[str], reach: Reach, endpoint: relay.Relay, mark_fd: int
) -> list[str]:
    return [
        "/usr/bin/python3",
        "-I",
        "-S",
        "-B",
        "-c",
        _BOX_LAUNCHER,
        str(mark_fd),
        relay.folder(reach["area"]),
        str(endpoint.endpoint[1]),
        str(relay.READY_ATTEMPTS),
        str(relay.READY_PAUSE_SECONDS),
        _READY_MARK,
        _NOT_EXECUTED_MARK,
        str(len(relay.box_listener(endpoint))),
        *relay.box_listener(endpoint),
        *argv,
    ]


def launch_argv(
    name: str,
    limit_seconds: float,
    argv: Sequence[str],
    environment_names: Sequence[str],
    reach: Reach,
    report_fd: int,
    memory_limit_bytes: int | None = None,
    box_path: str | None = None,
    endpoint: relay.Relay | None = None,
    mark_fd: int | None = None,
    parent_pid: int | None = None,
) -> list[str]:
    """The command that starts `argv` in the boundary.

    A scope with the limit and the grace (and, when the document names one, the memory cap, held
    with no swap so that going over it ends the run: `why_ended` reads that), around `setsid`,
    which gives the box call a session of its own with no controlling terminal, around bubblewrap
    with its own process space that dies with its parent and the reach `box_arguments` gives it.
    Inside, the program has another session again, so its process group holds only processes of
    its box. The variables the shell needed to
    reach systemd are taken out of the executor's environment unless the caller named them.
    Bubblewrap's status report goes to the descriptor `report_fd`, which says whether the
    executor was ever forked (see `executor_started`) and whether the program ended
    (`executor_ended`). The executor starts in the place, with `box_path` as its PATH: the
    caller's own, which the scope's tool, `setsid` and bubblewrap are not started with
    (`host_path`).
    """
    left_out = [v for v in BUS_VARIABLES if v not in environment_names]
    scope = [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        f"--unit={name}",
        SCOPE_TOOL_NO_EXPAND,
        "-p",
        f"RuntimeMaxSec={limit_microseconds(limit_seconds)}us",
        "-p",
        f"TimeoutStopSec={GRACE_SECONDS}s",
        *_memory_cap_properties(memory_limit_bytes),
        "--",
        # `setsid` execs in place, which keeps `--die-with-parent` holding, only while it does not
        # lead a process group. A child of Shuttle does not
        # (`test_a_started_child_is_in_the_callers_session_and_process_group`,
        # tests/rehearsal/contract.py).
        "setsid",
    ]
    box = [
        "bwrap",
        "--unshare-pid",
        "--die-with-parent",
        # the program leaves bubblewrap's process group, so its signal to group 0 stays in the box
        "--new-session",
        "--json-status-fd",
        str(report_fd),
        *(["--unshare-net"] if endpoint is not None else []),
        *box_arguments(reach, endpoint is not None),
        *([] if box_path is None else ["--setenv", "PATH", box_path]),
        *[part for variable in left_out for part in ("--unsetenv", variable)],
        "--chdir",
        reach["place"],
        "--",
    ]
    if endpoint is None:
        return [*scope, *box, *argv]
    if mark_fd is None or parent_pid is None:
        raise ValueError("a relay launch requires a mark descriptor and a parent process")
    box += _relay_box_command(argv, reach, endpoint, mark_fd)
    return [*scope, *relay.host_command(endpoint, reach["area"], parent_pid, box)]


def shows_a_start(properties: Mapping[str, str] | None) -> bool:
    """Whether one read of a scope shows that the unit existed: it was loaded or active. A scope
    that ended and was collected reads as not found, inactive and a success, the same as a name
    nothing ever made, so a read that shows neither is not evidence either way."""
    return properties is not None and (
        properties.get("LoadState") == "loaded" or properties.get("ActiveState") == "active"
    )


def why_ended(
    properties: Mapping[str, str] | None, capped: bool = False, witnessed: bool = True
) -> str:
    """Why the scope ended, from its properties after it was stopped: "timed_out",
    "over_its_memory_cap", "ended", "never_started" or "cannot_tell". None means the properties
    could not be read. `capped` says the scope was started with a memory cap. `witnessed` says
    something showed that the scope's thing started (a start report, or a read that found the unit
    loaded or active: `shows_a_start`); a caller that has no way to tell passes True.

    Only the scope's own timer reads as "timed_out", and only the scope's own result "oom-kill"
    on a scope that was given a cap reads as "over_its_memory_cap": the program's exit, bubblewrap's
    report and its status are not looked at, so a program that was never reported running reads as
    it did. A scope with no cap that reads "oom-kill" is the machine itself out of memory, and
    reads as "ended". A scope that is still running, or that ended for a reason this does not
    know, is "cannot_tell": the ending is never a guess.

    A scope that ended and was collected reads the same as one that never existed, so what is
    seen of the scope cannot tell them apart: with no witness of a start it is "never_started",
    where a witnessed one that then vanished is "ended". A reason that is a limit, or a failed
    unit, is a witness in itself and is never read as never started.
    """
    if properties is None or properties.get("ActiveState") not in _SETTLED:
        return CANNOT_TELL
    result = properties.get("Result")
    if result == "timeout":
        return TIMED_OUT
    if result == "oom-kill" and capped:
        return OVER_ITS_MEMORY_CAP
    if result in _ENDED_RESULTS:
        return ENDED if witnessed or shows_a_start(properties) else NEVER_STARTED
    return CANNOT_TELL


def scope_is_empty(properties: Mapping[str, str] | None) -> bool:
    """Whether the scope is seen empty: it is gone or failed. Unreadable is not empty."""
    return properties is not None and properties.get("ActiveState") in _SETTLED


def cause_of_end(wait: str | None, scope_end: str) -> str:
    """The cause that ended the wait, refined by why the scope ended.

    The wait ends when the executor exits, or a signal or a stop record is seen. When it ended
    by the executor going away, the scope says whether that was a limit, and which. A scope never
    seen to start whose process went away reads as "exited", which is true of the process: that
    the executor never started is for the caller to decide from the report (`launch_failed`).
    """
    if wait != "exited":
        return wait or CANNOT_TELL
    if scope_end == TIMED_OUT:
        return "time_limit"
    if scope_end == OVER_ITS_MEMORY_CAP:
        return "memory_limit"
    if scope_end in (ENDED, NEVER_STARTED):
        return "exited"
    return CANNOT_TELL


def _report_members(report: str, name: str) -> list[object]:
    """The values of the member `name` in the objects of bubblewrap's status report, one JSON object
    per line. Lines that are not JSON objects, and members and objects not known, are ignored."""
    found: list[object] = []
    for line in report.splitlines():
        try:
            parsed = json.loads(line)
        except (ValueError, RecursionError):  # not JSON, or nested too deep to read
            continue
        if isinstance(parsed, dict) and name in parsed:
            found.append(parsed[name])
    return found


def executor_started(report: str) -> bool:
    """Whether bubblewrap's status report says the box was made and the executor forked.

    Once bubblewrap has made the box and forked the process that will become the executor, a line
    with a "child-pid" member (a positive whole number) is written. That is before the program is
    executed, so it does not say the program started: see `program_not_started`.
    """
    return any(type(pid) is int and pid > 0 for pid in _report_members(report, "child-pid"))


def executor_ended(report: str) -> bool:
    """Whether bubblewrap's status report holds the executor's end: a line with an "exit-code"
    member (a whole number).

    Bubblewrap writes it when the program it executed ends, and only then: it keeps a pipe that
    closes when the program is executed (its own `setup_finished_pipe`, in every version from
    0.6.2 on that this was checked against) and writes the line only when the pipe was closed that
    way. A program the kernel could not execute and `execvp` could not hand to the shell either
    (the file or the interpreter its first line names is missing or not in the box) ends
    bubblewrap itself with status 1 and no such line, as does a failure of bubblewrap's own
    set-up after the fork. A program that was executed and ended with any code, 126 and 127
    included, has the line with that code; so has a file `execvp` runs through the shell (an ELF
    for another architecture, no `#!` line, a `#!` line whose interpreter path the kernel cuts),
    which ends as its own exit.
    """
    return any(type(code) is int for code in _report_members(report, "exit-code"))


def launch_failed(cause: str, report: str) -> bool:
    """Whether the boundary never started the executor: the scope was seen to end by itself and
    bubblewrap never reported the executor forked.

    That reads the same whether a tool was missing, `systemd-run` could not make the scope or
    `bwrap` could not make the box. A time limit, a memory limit, a signal, or a cause that cannot be told is
    not read as a failed launch: the timer may end the scope before it reports, and a failed
    launch is never a guess.
    """
    return cause == "exited" and not executor_started(report)


# How many times a capped run's scope is read, one read straight after another, before it is
# stopped: the manager that is told of the kernel's kill ends the scope as `oom-kill`, and a stop
# that arrives first ends it as a success. Bounded, so a scope that really is still running (a
# stray process) is stopped after the reads, never waited on.
SETTLE_READS = 50

# What bubblewrap itself ends with when it fails: its own error exit, never the program's.
BUBBLEWRAP_FAILURE_STATUS = 1


def program_not_started(cause: str, report: str, returncode: int | None) -> bool:
    """Whether the program was never reported running, after the executor was reported forked.
    Two causes give this report: the program could not be executed, or bubblewrap failed making
    the box after the fork; the report does not say which.

    Nothing here reads the program's exit code: a program that was executed has its end reported,
    whatever the code. What is not told this way is a program that did start and then failed by
    itself in a way that looks the same from inside (the dynamic loader failing on a missing
    library exits 127 as the program, after the execution). A bubblewrap ended by a signal or by
    another status was ended from outside, which says nothing of the program: not a guess.
    """
    return (
        cause == "exited"
        and executor_started(report)
        and not executor_ended(report)
        and returncode == BUBBLEWRAP_FAILURE_STATUS
    )


def memory_limit_line(limit_bytes: int | None) -> str:
    """The one line for the caller when the scope's result was the kernel ending a process under a
    memory cap: the cap as the document gave it, in bytes. Exceeding the cap does this, and so
    does a shortage on the whole machine during a capped run, which the scope's result does not
    tell apart, so the line says both. A missing number is only a safeguard: the ending exists
    only for a run that had a cap."""
    held = "the memory cap" if limit_bytes is None else f"the memory cap of {limit_bytes} bytes"
    return (
        f"the run was ended when the kernel ended a process in it under {held} "
        "(memory_limit_bytes in the document), which exceeding the cap does and a shortage on the "
        "whole machine during a capped run does too; the cap holds memory and swap together, and "
        "files written to memory-backed storage count"
    )


def program_not_started_line(program: str | None, strict: bool = False) -> str:
    """The one line for the caller when the program was never reported running: what was
    observed, and what to look at (the report does not say which one failed). A strict box that
    could not be locked reads the same, so a strict run's line names it too."""
    which = "the program" if program is None else f"the program {program!r}"
    locked = f"{_BOX_NOT_LOCKED}, or " if strict else ""
    return (
        f"the box was started and {which} was never reported as running; either it could not be "
        "executed (the program, or the interpreter its first line names, is missing, not "
        "executable, or in a folder the box does not show: a folder is shown only when listed "
        f"under reach.visible), or {locked}the box could not be made (a folder the document lists, "
        "or the place, is gone); check that "
        "each of those exists and can be run or read"
    )


# What each site that runs a scope calls its box in the one sentence below. The keys are the
# entries the receipt's anomalies list can name (`fixed.ANOMALY_CALLS`).
_SITE_WORDS = {
    "gate": "a gate's boundary",
    "setup": "the setup call's boundary",
    "setup_freeze": "the boundary of the freeze after the setup call",
    "instruction": "the instruction call's boundary",
    "freeze": "the closing freeze's boundary",
    "closing": "the closing call's boundary",
}


def not_seen_empty_line(site: str, error: str | None = None) -> str:
    """The one sentence that says a box was not seen empty, for every site that runs a scope.
    `site` is one of the keys of the table above; `error` names the kind of error that was raised
    while the scope was stopped or looked at, when that is why it was not seen. An unknown site is
    a KeyError: the sites are a closed set."""
    cause = "" if error is None else f" ({error} was raised while it was stopped or looked at)"
    return f"{_SITE_WORDS[site]} was not seen empty{cause}; the place is not to be trusted"


def wait_cause(child_exited: bool, stop_cause: str | None) -> str | None:
    """What ends the wait, or None to keep waiting. `stop_cause` is why the run is to stop, `signal`
    or `stop_record` (`shuttle.core.stop.cause`), or None. An exit that is already there wins over
    a stop."""
    if child_exited:
        return "exited"
    return stop_cause or None


# A gate has no box: it runs in a scope of its own, with its limit on the scope,
# started through this one line of shell. The line says on the report descriptor that the gate's
# command is about to start (the scope's own tool exits with status 1 when it cannot make the
# scope, which a gate would read as its "no"), takes the variables that reached the user's systemd
# out of the gate's environment, and becomes the gate's command, so the status the shell sees is
# the gate's own.
GATE_STARTED = "started"
GATE_SCRIPT = f'echo {GATE_STARTED} >&"$1"; shift; unset {" ".join(BUS_VARIABLES)}; exec "$@"'


def scoped_argv(name: str, limit_seconds: float, argv: Sequence[str]) -> list[str]:
    """The command that starts `argv` in a scope of its own, named `name`, with the limit as the
    scope's maximum runtime and the grace between asking and killing."""
    return [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        f"--unit={name}",
        SCOPE_TOOL_NO_EXPAND,
        "-p",
        f"RuntimeMaxSec={limit_microseconds(limit_seconds)}us",
        "-p",
        f"TimeoutStopSec={GRACE_SECONDS}s",
        "--",
        *argv,
    ]


def gate_argv(name: str, limit_seconds: float, argv: Sequence[str], report_fd: int) -> list[str]:
    """The command that starts the gate `argv` in a scope of its own with its limit on the scope
    and the grace between asking and killing; `report_fd` is where it says it started."""
    return scoped_argv(name, limit_seconds, ["sh", "-c", GATE_SCRIPT, "sh", str(report_fd), *argv])


def gate_started(report: str) -> bool:
    """Whether the gate's report says its scope was made and its command was about to start."""
    return GATE_STARTED in report.split()


def gate_answer(report: str, why: str, returncode: int | None) -> str:
    """A gate's answer: "yes", "no" or "failed", from what it reported, why its scope ended
    (`why_ended`, read after the scope was stopped) and the status its process ended with.

    Only a gate that said it started, whose scope was seen settled and did not end by its limit,
    and that ended with a status (not a signal) answers by that status; any other ending is failed.
    """
    started = gate_started(report)
    exit_code = returncode if returncode is not None and returncode >= 0 else None
    return refusals.gate_answer(started, exit_code, why != ENDED)
