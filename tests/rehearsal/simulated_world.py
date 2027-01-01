"""A world held in memory, to pass in where the real operations would be.

`SimulatedWorld().operations` is an `Operations` (shuttle.core.shapes) whose functions act on
dictionaries and a clock that does not move. Nothing here touches the real disk, a real process,
the real boundary or real time.

It can fail any operation at any point, so a fault that would need a full disk, a process that
will not end or a signal at an awkward moment is a line in a test:

    world.will_raise("files.link", OSError("injected"))            # the first call raises
    world.will_raise("files.write_new", OSError("full"), nth=2)    # the second call raises
    world.will_stop_half_way("files.write_new")                    # half the text is there, then it raises
    world.will_stop_half_way("files.write_new", how="unflushed")   # all of it, never flushed, then it raises
    world.program("tool", hangs=True, survives_stop=True)          # a boundary that will not empty
    world.on_call("processes.poll", nth=3, do=lambda: world.deliver("SIGINT"))  # a signal, there

It is held to the real operations by the contract cases in contract.py.
"""

import dataclasses
import datetime
import fnmatch
import hashlib
import json
import os
import posixpath
import re
import signal

from shuttle.core import boundary, shapes
from shuttle.core import place as place_decisions
from shuttle.core.shapes import (
    BoundaryOperations,
    ClockOperations,
    EnvironmentOperations,
    FileOperations,
    FreezeAnswer,
    GitOperations,
    IdentityOperations,
    LimitPassed,
    LimitsOperations,
    NotARegularFile,
    Operations,
    PackageFacts,
    PlaceFacts,
    PoolOperations,
    ProcessOperations,
    ScopeMeans,
    SignalOperations,
)
from shuttle.shell import scoped_run

# The scope tool's own option, written out here and not read from the code under test, so a wrong
# text in the code is refused by this stand-in as the real tool would refuse it.
THE_REAL_TOOLS_OPTION = "--expand-environment=no"

HANDLED = ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT", "SIGUSR1", "SIGUSR2", "SIGALRM")
EPOCH = datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)


class _Child:
    def __init__(self, argv, behaviour, unit):
        self.argv = list(argv)
        self.behaviour = behaviour
        self.unit = unit
        self.returncode = None
        self.report = ""
        self.input = b""  # what it was given on its standard input


_GONE = {"LoadState": "not-found", "ActiveState": "inactive", "Result": "success"}
_STILL_THERE = {"LoadState": "loaded", "ActiveState": "active", "Result": "success"}
_TIMED_OUT = {"LoadState": "loaded", "ActiveState": "failed", "Result": "timeout"}
_OOM_KILLED = {"LoadState": "loaded", "ActiveState": "failed", "Result": "oom-kill"}
HELD_READ_LIMIT = 1 << 16  # the most a look at a held name reads
HELD_OPERATIONS = (
    "hold_folder",
    "look_in_held",
    "remove_in_held",
    "release_held",
    "hold_walked_folder",
    "names_in_held",
    "read_in_held",
)
FOUND_IN = "/usr/bin/"  # where a program registered by a bare name is found
PACKAGE = "/opt/shuttle-src/shuttle"  # where the simulated world says Shuttle's package is
WAITS_BEFORE_GIVING_UP = 1000  # a wait that would never end is a failure of the test
LIMITS_PATH = "/etc/shuttle/limits.json"
SLOTS_FOLDER = "/var/lib/shuttle/slots"
POOLS = ("codex", "claude", "local")


def limits_text(
    runs_at_once=1, typical_run_seconds=1200, retry_spread_seconds=0, pace_margin_percent=None
):
    """A limits file with the same figures for every pool; a margin only when one is given."""
    figures = {
        "runs_at_once": runs_at_once,
        "typical_run_seconds": typical_run_seconds,
        "retry_spread_seconds": retry_spread_seconds,
    }
    if pace_margin_percent is not None:
        figures["pace_margin_percent"] = pace_margin_percent
    return json.dumps({"format_version": 1, "pools": {pool: figures for pool in POOLS}})


def _shipped(name):
    """A file shipped with the package, as the real world holds it."""
    folder = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    path = os.path.join(folder, "shuttle", "data", name)
    with open(path, "rb") as f:
        return path, f.read()


class _NotWhole(Exception):
    pass


class _SimulatedLook:
    def __init__(self, world, place, names, most_entries, most_bytes, judge):
        self.world, self.place, self.names, self.judge = world, place, names, judge
        self.most_entries, self.left = most_entries, most_bytes
        self.entries, self.linked, self.links, self.followed = {}, {}, [], set()

    def run(self):
        try:
            if self.place not in self.world.folders:
                raise _NotWhole
            self.walk("", frozenset(), frozenset())
            self.follow_links()
        except _NotWhole:
            return {"whole": False, "entries": {}, "linked": {}}
        linked = {path: sorted(found) for path, found in self.linked.items()}
        return {"whole": True, "entries": self.entries, "linked": linked}

    def at(self, path):
        return f"{self.place}/{path}" if path else self.place

    def children(self, folder):
        world, prefix = self.world, folder.rstrip("/") + "/"
        every = world.folders | set(world.files) | set(world.links) | world.special | world.dangling
        return sorted({p[len(prefix) :].split("/")[0] for p in every if p.startswith(prefix)})

    def kind(self, where):
        world = self.world
        if where in world.links or where in world.dangling:
            return "link"
        if where in world.special:
            return "other"
        # a name with files below it and no entry of its own is a folder too
        return "file" if where in world.files else "folder"

    def record(self, path):
        if path in self.entries:
            return
        where = self.at(path)
        kind, digest = self.kind(where), ""
        if kind == "file":
            if where in self.world.unreadable:
                raise _NotWhole
            data = bytes(self.world.files[where])
            if len(data) > self.left:
                raise _NotWhole
            self.left -= len(data)
            digest = hashlib.sha256(data).hexdigest()
            digest += " x" if self.world.modes.get(where, 0o644) & 0o111 else ""
        elif kind == "link":
            digest = self.world.links.get(where, "")
        elif kind == "other":
            digest = "special"
        self.entries[path] = (kind, digest)
        if len(self.entries) > self.most_entries:
            raise _NotWhole

    def walk(self, start, names, linked):
        pending = [(start, names)]
        while pending:
            path, under = pending.pop()
            if self.at(path) in self.world.unreadable:
                raise _NotWhole
            for name in self.children(self.at(path)):
                below = f"{path}/{name}" if path else name
                if below != ".git":
                    self.entry(name, below, under, linked, pending)

    def entry(self, name, path, under, linked, pending):
        kind = self.kind(self.at(path))
        own = under | self.names.intersection((name,))
        if own or linked:
            self.record(path)
            if linked:
                self.linked.setdefault(path, set()).update(linked)
            if kind == "link" and self.at(path) in self.world.links:
                self.links.append((path, own | linked))
        if kind == "folder":
            pending.append((path, own))

    def follow_links(self):
        world = self.world
        while self.links:
            path, names = self.links.pop()
            seen = world._followed(self.at(path))
            end = seen["end"]
            there = (
                end in world.folders
                or end in world.files
                or end in world.links
                or end in world.special
            )
            verdict, target = self.judge(self.place, end, seen["complete"], there)
            if verdict == "unknown":
                raise _NotWhole
            if verdict != "look":
                continue
            new = frozenset(n for n in names if (target, n) not in self.followed)
            if not new:
                continue
            self.followed.update((target, n) for n in new)
            if not target:
                self.walk("", frozenset(), new)
                continue
            above, _, name = target.rpartition("/")
            under = frozenset(above.split("/")) & self.names
            pending = []
            self.entry(name, target, under, new, pending)
            for folder, own in pending:
                self.walk(folder, own, new)


class SimulatedWorld:
    def __init__(self, host="sim-host", environment=None):
        self.t = 0.0  # seconds on the simulated clock, which does not move
        self.host = host
        self.account_home = "/home/sim-user"  # the account's home folder; None for no home
        self.runtime = "/run/user/1000"  # the user's runtime folder, whatever the variables say
        self.variables = dict(environment or {})
        self.folders = set()
        self.dangling = set()  # names that lead nowhere
        self.links = {}  # name -> the name it leads to (which may be missing)
        self.special = set()  # names of named pipes, devices and sockets: not regular files
        self.files = {}  # name -> bytearray; a linked name shares the bytearray
        self.programs = {}  # command -> behaviour
        self.next_starts = {}  # command -> behaviours for its later starts, in order
        self.started_programs = []  # the program of each start, in order
        self.started = []  # (argv, environment) of every start
        self.children = []  # every child started
        self.strays = []  # the argv of each child started outside the scope module
        self.counts = {}  # operation -> number of calls so far
        self.log = []  # (operation, arguments, time) of every call, in order
        self._plan = []
        self._hooks = []
        self.units = {}  # unit name -> its properties; a unit not here is gone
        self._waits = 0
        self._reports = 0
        self._handlers = []
        self._ids = 0
        self._random_parts = 0
        self.abandoned = []  # the functions whose limit passed, kept until `release_abandoned`
        self.held = set()  # folders this process holds a handle on
        self.unreadable = set()  # folders and files that cannot be read
        self.locks_held = set()  # lock files this process holds
        self.locked_elsewhere = set()  # lock files another process holds
        self.foreign = set()  # names another user owns
        self.read_only = set()  # names the owner may not write
        self.modes = {}  # the permission bits of a file made owner-only; any other file is 0o644
        self.owners = {}  # the user number that owns a file; any other file is this user's
        self.identity_changes = {}  # path -> how many times the file there was changed in place
        self.identity_unreadable = set()  # paths whose identity cannot be read
        self.memory_cap = (
            "held"  # what a trial scope's cgroup shows: "held", "ignored" or "unreadable"
        )
        self.strict_box = (
            "held"  # what the trial of a strict box does: "held", "refused" or "silent"
        )
        self.freeze_inputs: list[bytes] = []
        self.opening_raw_ids: dict[str, str | None] = {}
        self.opening_ids_short = False
        self.the_freeze = None  # None, "fails" (git ends with an error) or "times_out" (the limit)
        self.refs = {}  # reference -> commit, as the freeze made them
        self.commits = {}  # commit -> {"files": name to bytes, "parent": commit or None}
        self.places = {}  # place -> {"head": commit, "committed": {name: bytes}, "nested": [names]}
        self.package = PACKAGE  # no checkout is there unless a test makes one above it
        self.operations = Operations(
            files=FileOperations(
                read=self._read,
                read_lines=self._read_lines,
                read_bounded=self._read_bounded,
                exists=self._exists,
                write_new=self._write_new,
                link=self._link,
                copy=self._copy,
                copy_private=self._copy_private,
                hash=self._hash,
                remove=self._remove,
                usable_folder=self._usable_folder,
                is_folder=self._is_folder,
                temporary_folder=self._temporary_folder,
                make_private_folder=self._make_private_folder,
                make_folders=self._make_folders,
                copy_path=self._copy_path,
                make_writable=self._make_writable,
                remove_tree=self._remove_tree,
                create_lock=self._create_lock,
                try_lock=self._try_lock,
                release_lock=self._release_lock,
                list_names=self._list_names,
                look_at=self._look_at,
                # wired as soon as the operations have it (the harness comes first in a change
                # that adds it, and passes without it)
                **(
                    {"identity": self._identity}
                    if "identity" in {field.name for field in dataclasses.fields(FileOperations)}
                    else {}
                ),
                # held folders: wired as soon as the operations have them (the harness comes
                # first in a change that adds them, and passes without them)
                **{
                    name: getattr(self, "_" + name)
                    for name in HELD_OPERATIONS
                    if name in {field.name for field in dataclasses.fields(FileOperations)}
                },
                **(
                    {"follow": self._follow}
                    if "follow" in {f.name for f in dataclasses.fields(FileOperations)}
                    else {}
                ),
                **(
                    {"look_tool_folders": self._look_tool_folders}
                    if "look_tool_folders" in {f.name for f in dataclasses.fields(FileOperations)}
                    else {}
                ),
            ),
            processes=ProcessOperations(
                find_program=self._find_program,
                poll=self._poll,
                wait=self._wait_for_exit,
                open_report=self._open_report,
                read_report=self._read_report,
                # wired as soon as the operations have it (the harness comes first in a change
                # that adds it, and passes without it)
                **(
                    {"unscoped_children": self._unscoped_children}
                    if "unscoped_children"
                    in {f.name for f in dataclasses.fields(ProcessOperations)}
                    else {}
                ),
                **{
                    name: getattr(self, "_" + name)
                    for name in ("open_relay_report", "read_relay_mark")
                    if name in {f.name for f in dataclasses.fields(ProcessOperations)}
                },
            ),
            boundary=BoundaryOperations(
                show=self._show,
                stop=self._stop,
                forget=self._forget,
                list_units=self._list_units,
                resolve=self._resolve,
                try_memory_cap=self._try_memory_cap,
                try_strict_box=self._try_strict_box,
            ),
            clock=ClockOperations(
                now=self._now,
                timestamp=self._timestamp,
                epoch_seconds=self._epoch_seconds,
                sleep=self._sleep,
            ),
            limits=LimitsOperations(gated=self._gated, within=self._within),
            pools=PoolOperations(
                limits_path=self._limits_path,
                slots_folder=self._slots_folder,
                read_limits=self._read_limits,
                take_mutex=self._take_mutex,
                try_slot=self._try_slot,
                write_slot=self._write_slot,
                let_go=self._let_go,
            ),
            signals=SignalOperations(install=self._install, name_of=self._name_of),
            environment=EnvironmentOperations(
                read_variable=self._read_variable,
                **(
                    {"use_path": self._use_path}
                    if "use_path" in {f.name for f in dataclasses.fields(EnvironmentOperations)}
                    else {}
                ),
            ),
            identity=IdentityOperations(
                host_name=self._host_name,
                new_id=self._new_id,
                random_part=self._random_part,
                home_folder=self._home_folder,
                runtime_folder=self._runtime_folder,
                # conditional, as `look_at_package` below: this file also loads without the field
                **(
                    {"package_folder": self._package_folder}
                    if "package_folder" in {f.name for f in dataclasses.fields(IdentityOperations)}
                    else {}
                ),
                **(
                    {"interpreter": self._interpreter}
                    if "interpreter" in {f.name for f in dataclasses.fields(IdentityOperations)}
                    else {}
                ),
            ),
            git=GitOperations(
                look_at_place=self._look_at_place,
                **(
                    {"opening_file_ids": self._opening_file_ids}
                    if "opening_file_ids" in {f.name for f in dataclasses.fields(GitOperations)}
                    else {}
                ),
                git_folders=self._git_folders,
                ref_tips=self._ref_tips,
                commits_beyond=self._commits_beyond,
                **(
                    {"commit_paths": self._commit_paths}
                    if "commit_paths" in {f.name for f in dataclasses.fields(GitOperations)}
                    else {}
                ),
                **(
                    {"freeze_reference_there": self._freeze_reference_there}
                    if "freeze_reference_there"
                    in {f.name for f in dataclasses.fields(GitOperations)}
                    else {}
                ),
                **(
                    {"look_at_package": self._look_at_package}
                    if "look_at_package" in {f.name for f in dataclasses.fields(GitOperations)}
                    else {}
                ),
                **(
                    {"configured_hooks": self._configured_hooks}
                    if "configured_hooks" in {f.name for f in dataclasses.fields(GitOperations)}
                    else {}
                ),
                **(
                    {
                        "branch_tips": self._branch_tips,
                        "checked_out_branches": self._checked_out_branches,
                        "symbolic_branches": self._symbolic_branches,
                        **(
                            {"update_ref": self._update_ref}
                            if "update_ref" in {f.name for f in dataclasses.fields(GitOperations)}
                            else {}
                        ),
                    }
                    if "branch_tips" in {f.name for f in dataclasses.fields(GitOperations)}
                    else {}
                ),
            ),
        )
        # held apart from the operations, as the real world holds them; the run is handed them
        # through `scopes_for`
        self.means = ScopeMeans(start_process=self._start, freeze_folder=self._freeze)

    @property
    def scopes_for(self):
        """What `run.run` and `check_form.check` are given in place of the means."""
        return scoped_run.scopes_for(self.operations, self.means)

    # ------------------------------------------------------------ setting the scene

    def make_folder(self, path):
        """The folder and every folder above it; returns the path."""
        above = path
        while above:
            self.folders.add(above)
            above = above.rpartition("/")[0]
        return path

    def put_file(self, path, text):
        data = text if isinstance(text, bytes) else text.encode("utf-8")
        self.files[path] = bytearray(data)

    def put_shipped_data(self):
        """The data files shipped with the package, which a run reads (the kinds)."""
        folder = os.path.join(os.path.dirname(_shipped("statement_schema.json")[0]))
        for name in sorted(os.listdir(folder)):
            path, data = _shipped(name)
            self.files[path] = bytearray(data)

    def make_place(self, path, files=None, nested=()):
        """A linked working copy at `path` whose commit holds `files` (name to text or bytes),
        all of them in the folder as committed. `nested` names folders that hold a repository."""
        self.make_folder(path)
        committed = {}
        for name, text in (files or {}).items():
            data = text if isinstance(text, bytes) else text.encode("utf-8")
            self.files[f"{path}/{name}"] = bytearray(data)
            self.make_folder(f"{path}/{name}".rpartition("/")[0])
            committed[name] = data
        head = self._commit(committed, None)
        self.places[path] = {
            "head": head,
            "committed": committed,
            "nested": list(nested),
            "filtered": [],
            "submodule_entries": [],
        }
        return head

    def _commit(self, files, parent):
        """Make a commit of `files` (name to bytes) and keep what it holds."""
        commit = hashlib.sha1(repr((parent, sorted(files.items()))).encode()).hexdigest()
        self.commits[commit] = {"files": dict(files), "parent": parent}
        return commit

    def commit_everything(self, path):
        """The place's own history moves: its files as they are now are committed on its branch."""
        held = self.places[path]
        held["committed"] = self._in_place(path)
        held["committed"].update(
            (name, held["head"].encode()) for name in held["submodule_entries"]
        )
        held["head"] = self._commit(held["committed"], held["head"])
        return held["head"]

    def commit_on_branch(self, path, branch):
        """A commit made on a branch of the place that is not checked out (a new branch starts at
        the checked-out commit); the files and the checkout are as they were."""
        held = self.places[path]
        refs = held.setdefault("refs", {})
        here = refs.get(branch, held["head"])
        refs[branch] = self._commit({**held["committed"], f"on-{branch}": b"made"}, here)
        return refs[branch]

    def point_branch_at(self, path, branch, commit):
        """A branch moved to a commit that is already there, or made at it."""
        self.places[path].setdefault("refs", {})[branch] = commit

    def delete_branch(self, path, branch):
        del self.places[path].setdefault("refs", {})[branch]

    def put_a_name_that_leads_nowhere(self, path):
        self.dangling.add(path)

    def put_link(self, path, leads_to):
        self.links[path] = leads_to

    def put_pipe(self, path):
        self.special.add(path)

    def put_device(self, path):
        self.special.add(path)

    def put_lock_held_elsewhere(self, path):
        """A lock file another process holds, as a Shuttle that is alive does. The file is made."""
        self.put_file(path, "")
        self.locked_elsewhere.add(path)

    def put_limits(self, text=None, owner=0, mode=0o644):
        """A limits file at the fixed path, root's unless said; `limits_text()` unless given."""
        self.make_folder(LIMITS_PATH.rpartition("/")[0])
        self.put_file(LIMITS_PATH, limits_text() if text is None else text)
        self.owners[LIMITS_PATH] = owner
        self.modes[LIMITS_PATH] = mode

    def make_slot_folder(self):
        return self.make_folder(SLOTS_FOLDER)

    def put_held_slot(self, name, content=""):
        """A slot another process holds, with these bytes in it."""
        self.make_slot_folder()
        path = f"{SLOTS_FOLDER}/{name}"
        self.put_lock_held_elsewhere(path)
        self.put_file(path, content)

    def put_foreign(self, path):
        """The name is owned by another user."""
        self.foreign.add(path)

    def put_unit(self, name, state):
        """A scope unit, loaded, in this active state ("active", "inactive", "failed", ...)."""
        self.units[name] = {"LoadState": "loaded", "ActiveState": state, "Result": "success"}

    def text_of(self, path):
        return bytes(self.files[path]).decode("utf-8")

    def names_in(self, folder):
        prefix = folder + "/"
        return sorted(n[len(prefix) :] for n in self.files if n.startswith(prefix))

    def program(
        self,
        command,
        hangs=False,
        times_out=False,
        survives_stop=False,
        exit_code=0,
        creates=(),
        fails_to_start=False,
        report=None,
        output="",
        error="",
        writes=None,
        cannot_exec=False,
        oom_kills=False,
        responds=None,
        scope_never_made=False,
    ):
        """Say what starting `command` in the boundary makes: a child that exits at once with
        `exit_code`; or, with `hangs`, one that runs until the boundary is stopped; or, with
        `times_out`, one the boundary's timer ends (its scope fails with the result "timeout")
        the first time it is looked at. With `survives_stop` stopping the boundary does nothing.
        The child creates the named files as it starts. A child started in the boundary reports
        that it started, unless `fails_to_start` (the boundary's own tool exits with `exit_code`
        before the executor runs). A child that exits reports its end with `exit_code`. With
        `cannot_exec` the box is started and reports the executor forked, and the program is never
        reported running: the boundary's tool ends with status 1 and no end line, as the real
        bubblewrap does both when the program cannot be executed and when it fails making the box
        after the fork. `cannot_exec` refuses a non-zero `exit_code`, `hangs`, `times_out`,
        `oom_kills` and `survives_stop`, because such a program never runs. With `oom_kills` the
        kernel ends the program in the scope the first time it is looked at and the scope fails
        with the result "oom-kill", as it does for a scope with a memory cap that is exceeded and
        for a machine out of memory alike: the scope's result is all there is, so the simulation
        does not say which. The box's tool is ended too, and reports no end for the program; with
        a non-zero `exit_code` it saw the program killed first and ended as that number. With
        `scope_never_made` the scope's tool ends with `exit_code` having made no scope: no unit is
        ever there to look at, nothing is reported and no file is written (`fails_to_start`
        reports nothing too, but its scope is made and the tool's files are written); it refuses a child that hangs, times out, is killed or cannot exec,
        because there is no scope for it to be in. `report` is the text a child writes
        to the report it was given.
        `output` is the text it writes to its standard output when that is a file it was given
        (`output_to`), `error` the same for its standard error (`error_to`); `writes` maps names to the text of files it makes as it starts. `responds` is a function of what the child was given on its standard input (text) and its arguments, which answers with more of the same (`output`, `error`, `writes`), made as it starts: a tool whose answer depends on the text it was sent (a run's setup call, which names the values it will check)."""
        assert not scope_never_made or not (
            hangs or times_out or oom_kills or survives_stop or cannot_exec
        ), "scope_never_made says nothing else: there is no scope for the child to be in"
        assert not cannot_exec or (
            exit_code == 0 and not (hangs or times_out or oom_kills or survives_stop)
        ), "cannot_exec says nothing else: the program never runs, so no exit code and no hang"
        self.programs[command] = {
            "hangs": hangs or times_out or oom_kills or survives_stop,
            "times_out": times_out,
            "oom_kills": oom_kills,
            "survives_stop": survives_stop,
            "exit_code": exit_code,
            "creates": tuple(creates),
            "fails_to_start": fails_to_start,
            "cannot_exec": cannot_exec,
            "report": report,
            "output": output,
            "error": error,
            "writes": dict(writes or {}),
            "responds": responds,
            "scope_never_made": scope_never_made,
        }

    def program_next(self, command, **behaviour):
        """What a later start of `command` does, once: the arguments are those of `program`. The
        first start does what `program` said; each start after it takes the next behaviour given
        here, and one started when none is left does what `program` said. It is how a tool called
        twice (a run's instruction call and its closing call) behaves differently the second
        time."""
        keep = self.programs.get(command)
        self.program(command, **behaviour)
        queued = self.programs[command]
        if keep is not None:
            self.programs[command] = keep
        self.next_starts.setdefault(command, []).append(queued)

    # ------------------------------------------------------------ making things fail

    def will_raise(self, operation, error, nth=1):
        """The `nth` call to `operation` (every call if None) raises `error` and does nothing."""
        self._plan.append((operation, nth, "raise", error))

    def will_pass_limit(self, nth=1):
        """The `nth` call to `limits.within` (every call if None) reports "limit passed": its
        function is not run now but kept, and runs only when `release_abandoned` is called."""
        self._plan.append(("limits.within", nth, "limit_passed", None))

    def release_abandoned(self):
        """Run each function whose limit passed, as a late finish would, and give back the errors
        they raised (an abandoned function may raise, and its caller is long gone)."""
        errors = []
        while self.abandoned:
            function = self.abandoned.pop(0)
            try:
                function()
            except BaseException as error:
                errors.append(error)
        return errors

    def will_stop_half_way(self, operation="files.write_new", nth=1, how="half"):
        """The `nth` call to a file write leaves part of the text under the name and raises
        OSError: how="half" leaves half of it, how="unflushed" all of it (written, never flushed)."""
        assert operation == "files.write_new" and how in ("half", "unflushed")
        self._plan.append((operation, nth, how, OSError(f"injected: stopped {how}")))

    def start_outside_the_scope(self, argv):
        """A child of the process that the scope module did not start, as code that reached a
        way to start a process would make one. It runs until `end_the_strays`."""
        self.strays.append(list(argv))

    def end_the_strays(self):
        self.strays.clear()

    def on_call(self, operation, do, nth=1):
        """Run `do` just before the `nth` call to `operation` (every call if None) acts."""
        self._hooks.append((operation, nth, do))

    def deliver(self, name):
        """A signal arrives now: the handler installed last is called with its name.

        Returns whether a handler caught it. False means the signal's default action would have
        applied to the real command (it would have died), which a test can assert never happens.
        """
        if self._handlers and name in HANDLED:  # the real handlers are for these signals only
            self._handlers[-1](name)
            return True
        return False

    def have_previous_handler(self, handler):
        """Something was installed before the run's own handler (for the contract's restore case)."""
        self._handlers.append(handler)

    def every_child_has_ended(self):
        return all(self._status(child) is not None for child in self.children)

    def calls(self, operation):
        return [(args, t) for op, args, t in self.log if op == operation]

    # ------------------------------------------------------------ the operations

    def _enter(self, operation, *arguments):
        number = self.counts[operation] = self.counts.get(operation, 0) + 1
        self.log.append((operation, arguments, self.t))
        for op, nth, do in list(self._hooks):
            if op == operation and nth in (None, number):
                do()
        for op, nth, kind, error in self._plan:
            if op == operation and nth in (None, number):
                if kind == "raise":
                    raise error
                return kind, error
        return None, None

    def _parent_exists(self, path):
        parent = path.rpartition("/")[0]
        return parent == "" or parent in self.folders

    def _look(self, path, follow):
        """What the name holds, as the real world looks: "file", "folder", "special" (a pipe, a
        device, a socket) or "link" (when not following); FileNotFoundError when nothing is
        there, or a followed link leads nowhere."""
        for _ in range(40):
            if path in self.dangling:
                if follow:
                    break
                return "link", path
            if path in self.links:
                if not follow:
                    return "link", path
                path = self.links[path]
                continue
            if path in self.files:
                return "file", path
            if path in self.folders:
                return "folder", path
            if path in self.special:
                return "special", path
            break
        raise FileNotFoundError(path)

    def _regular(self, path, follow):
        """The name of the regular file behind `path`; what the real world raises otherwise."""
        kind, name = self._look(path, follow)
        if kind == "folder":
            raise IsADirectoryError(path)
        if kind != "file":
            raise NotARegularFile(path)
        return name

    def _read(self, path):
        self._enter("files.read", path)
        return bytes(self.files[self._regular(path, True)])

    def _read_bounded(self, path, limit, follow):
        self._enter("files.read_bounded", path, limit, follow)
        return bytes(self.files[self._regular(path, follow)][:limit])

    def _read_lines(self, path, limit, follow=True):
        self._enter("files.read_lines", path, limit)
        data = bytes(self.files[self._regular(path, follow)])
        lines = data.split(b"\n")
        if lines[-1] == b"":
            lines.pop()  # the file ended with a line end, or is empty
        return iter([(line[:limit], len(line) > limit) for line in lines])

    def _exists(self, path):
        self._enter("files.exists", path)
        return self._taken(path)

    def _taken(self, path):
        return (
            path in self.files
            or path in self.folders
            or path in self.dangling
            or path in self.links
            or path in self.special
        )

    def _is_folder(self, path):
        self._enter("files.is_folder", path)
        return path in self.folders or self.links.get(path) in self.folders

    def _usable_folder(self, path):
        self._enter("files.usable_folder", path)
        return path in self.folders

    def _write_new(self, path, text):
        how, error = self._enter("files.write_new", path, text)
        if not self._parent_exists(path):
            raise FileNotFoundError(path)
        if self._taken(path):
            raise FileExistsError(path)
        self.files[path] = bytearray()
        data = text.encode("utf-8")  # a lone surrogate raises here, after the file is made
        if how == "half":
            self.files[path] += data[: len(data) // 2]
            raise error
        self.files[path] += data
        if how == "unflushed":
            raise error

    def _link(self, existing, new):
        self._enter("files.link", existing, new)
        if existing in self.folders:
            raise PermissionError(existing)
        if existing not in self.files or not self._parent_exists(new):
            raise FileNotFoundError(existing)
        if self._taken(new):
            raise FileExistsError(new)
        self.files[new] = self.files[existing]

    def _copy(self, existing, new):
        self._enter("files.copy", existing, new)
        source = self._regular(existing, False)
        if not self._parent_exists(new):
            raise FileNotFoundError(existing)
        if self._taken(new):
            raise FileExistsError(new)
        self.files[new] = bytearray(self.files[source])  # its own bytes, not a shared name

    def _copy_private(self, existing, new):
        self._enter("files.copy_private", existing, new)
        source = self._regular(existing, False)
        if not self._parent_exists(new):
            raise FileNotFoundError(existing)
        if self._taken(new):
            raise FileExistsError(new)
        self.files[new] = bytearray(self.files[source])
        self.modes[new] = 0o600

    def mode_of(self, path):
        return self.modes.get(path, 0o644)

    def _hash(self, path):
        self._enter("files.hash", path)
        return hashlib.sha256(bytes(self.files[self._regular(path, True)])).hexdigest()

    def _remove(self, path):
        self._enter("files.remove", path)
        if path in self.folders:
            raise IsADirectoryError(path)
        for names in (self.dangling, self.special):
            if path in names:
                names.remove(path)
                return
        if path in self.links:
            del self.links[path]
            return
        if path not in self.files:
            raise FileNotFoundError(path)
        del self.files[path]

    def _temporary_folder(self):
        self._enter("files.temporary_folder")
        return self.make_folder("/tmp")

    def _make_private_folder(self, path):
        self._enter("files.make_private_folder", path)
        if not self._parent_exists(path):
            raise FileNotFoundError(path)
        if self._taken(path):
            raise FileExistsError(path)
        self.folders.add(path)

    def _create_lock(self, path):
        self._enter("files.create_lock", path)
        if not self._parent_exists(path):
            raise FileNotFoundError(path)
        if self._taken(path):
            raise FileExistsError(path)
        self.files[path] = bytearray()
        self.locks_held.add(path)

    def _try_lock(self, path):
        self._enter("files.try_lock", path)
        self._regular(path, False)
        if path in self.locks_held or path in self.locked_elsewhere:
            return False
        self.locks_held.add(path)
        return True

    def _release_lock(self, path, remove):
        self._enter("files.release_lock", path, remove)
        if remove:
            self._regular(path, False)
            del self.files[path]
        self.locks_held.discard(path)

    def _list_names(self, folder, prefix):
        self._enter("files.list_names", folder, prefix)
        return self._names_in(folder, prefix)

    def _names_in(self, folder, prefix):
        if folder not in self.folders:
            if self._taken(folder):
                raise NotADirectoryError(folder)
            raise FileNotFoundError(folder)
        held = [*self.files, *self.folders, *self.links, *self.dangling, *self.special]
        below = folder + "/"
        return sorted(
            {
                name[len(below) :]
                for name in held
                if name.startswith(below + prefix) and "/" not in name[len(below) :]
            }
        )

    def _hold_folder(self, path):
        self._enter("files.hold_folder", path)
        if path in self.held:
            raise FileExistsError(path)
        if path in self.links or path in self.dangling:
            raise NotADirectoryError(path)  # a link is never followed
        if path not in self.folders:
            if self._taken(path):
                raise NotADirectoryError(path)
            raise FileNotFoundError(path)
        self.held.add(path)

    def _held_name(self, path, name):
        if path not in self.held:
            raise OSError(f"{path} is not held")
        if not name or "/" in name or name in (".", "..") or "\0" in name:
            raise ValueError("not one name in a folder")
        return f"{path}/{name}"

    def _look_in_held(self, path, name):
        self._enter("files.look_in_held", path, name)
        where = self._held_name(path, name)
        try:
            kind, _ = self._look(where, False)
        except FileNotFoundError:
            return "missing", None
        if kind != "file":
            return {"special": "other"}.get(kind, kind), None
        return "file", bytes(self.files[where])[:HELD_READ_LIMIT]

    def _remove_in_held(self, path, name):
        self._enter("files.remove_in_held", path, name)
        where = self._held_name(path, name)
        try:
            kind, _ = self._look(where, False)
        except FileNotFoundError:
            return False
        if kind != "file":
            return False
        del self.files[where]
        return True

    def _hold_walked_folder(self, path):
        self._enter("files.hold_walked_folder", path)
        names = path.split("/")
        if not path.startswith("/") or "." in names or ".." in names:
            raise ValueError("an absolute path with no . or .. in it is needed")
        if path in self.held:
            raise FileExistsError(path)
        parts = [name for name in names if name]
        for count in range(1, len(parts) + 1):  # every name of the walk, the last included
            here = "/" + "/".join(parts[:count])
            if here in self.links or here in self.dangling:
                raise NotADirectoryError(here)  # a link is never followed, at any name
            if here not in self.folders:
                if self._taken(here):
                    raise NotADirectoryError(here)
                raise FileNotFoundError(here)
        self.held.add(path)

    def _names_in_held(self, path):
        self._enter("files.names_in_held", path)
        if path not in self.held:
            raise OSError(f"{path} is not held")
        return self._names_in(path, "")

    def _read_in_held(self, path, name, limit):
        self._enter("files.read_in_held", path, name, limit)
        where = self._held_name(path, name)
        try:
            kind, _ = self._look(where, False)
        except FileNotFoundError:
            return "missing", None
        if kind != "file":
            return "other", None
        data = bytes(self.files[where])
        return ("too_big", None) if len(data) > limit else ("file", data)

    def _release_held(self, path):
        self._enter("files.release_held", path)
        self.held.discard(path)

    def _look_at(self, path):
        self._enter("files.look_at", path)
        try:
            kind, _ = self._look(path, False)
        except FileNotFoundError:
            return "missing", False
        return {"special": "other"}.get(kind, kind), path not in self.foreign

    def change_file_in_place(self, path):
        """The file `path` leads to is rewritten in place (its identity differs), as when a program
        is replaced by another file that is given its name and times back."""
        ends = self._leads_to(path)
        self.identity_changes[ends] = self.identity_changes.get(ends, 0) + 1

    def make_identity_unreadable(self, path):
        """The identity of the file `path` leads to can no longer be read (it is still there)."""
        self.identity_unreadable.add(self._leads_to(path))

    def _leads_to(self, path):
        """The name `path` ends at once every link on it is followed, without a call being logged."""
        for _ in range(40):
            if path not in self.links:
                break
            path = self.links[path]
        return path

    def _identity(self, path):
        self._enter("files.identity", path)
        ends = self._leads_to(path)
        if ends in self.identity_unreadable:
            return None
        if ends in self.files:
            held = hashlib.sha256(bytes(self.files[ends])).hexdigest()
        elif self._command_of(ends) is not None:
            held = ""
        else:
            return None
        return f"sim:{ends}:{self.identity_changes.get(ends, 0)}:{held}"

    def _make_folders(self, path):
        self._enter("files.make_folders", path)
        if path in self.files or path in self.links or path in self.special:
            raise FileExistsError(path)
        self.make_folder(path)

    def _below(self, path):
        """Every name held strictly below a folder, of any kind."""
        prefix = path + "/"
        held = [*self.files, *self.folders, *self.links, *self.dangling, *self.special]
        return sorted({name for name in held if name.startswith(prefix)})

    def _copy_path(self, existing, new, left_out):
        self._enter("files.copy_path", existing, new, tuple(left_out))
        kind, _ = self._look(existing, False)
        if kind == "link" or kind == "special":
            raise NotARegularFile(existing)
        if not self._parent_exists(new):
            raise FileNotFoundError(existing)
        if self._taken(new):
            raise FileExistsError(new)
        if kind == "file":
            self.files[new] = bytearray(self.files[existing])
            return
        left = [f"{existing}/{name}" for name in left_out]
        self.folders.add(new)
        for name in self._below(existing):
            if any(name == gone or name.startswith(gone + "/") for gone in left):
                continue
            target = new + name[len(existing) :]
            if name in self.files:
                self.files[target] = bytearray(self.files[name])
            elif name in self.folders:
                self.folders.add(target)

    def _make_writable(self, path):
        self._enter("files.make_writable", path)
        kind, _ = self._look(path, False)
        if kind == "link":
            raise NotARegularFile(path)
        self.read_only -= {path, *self._below(path)}

    def _remove_tree(self, path):
        self._enter("files.remove_tree", path)
        kind, _ = self._look(path, False)
        if kind != "folder":
            raise NotADirectoryError(path)
        for name in [*self._below(path), path]:
            self.files.pop(name, None)
            self.folders.discard(name)
            self.links.pop(name, None)
            self.dangling.discard(name)
            self.special.discard(name)

    def _follow(self, path):
        self._enter("files.follow", path)
        return self._followed(path)

    def _followed(self, path):
        links, up_from, here = [], [], "/"
        rest = path.split("/")
        complete = True
        while rest:
            name = rest.pop(0)
            if name in ("", "."):
                continue
            if name == "..":
                up_from.append(here)
                here = posixpath.dirname(here)
                continue
            there = posixpath.join(here, name)
            if there not in self.links:
                here = there
                continue
            links.append(there)
            if len(links) > 40:
                complete = False
                break
            here = "/"
            rest[:0] = self.links[there].split("/")
        return {"links": links, "up_from": up_from, "end": here, "complete": complete}

    def _look_tool_folders(self, place, names, most_entries, most_bytes, judge):
        """The tool folders of a place, as the real world looks at them: the same entries, bounds,
        links and refusals, over the simulated names."""
        self._enter("files.look_tool_folders", place, tuple(names), most_entries, most_bytes)
        look = _SimulatedLook(self, place, frozenset(names), most_entries, most_bytes, judge)
        return look.run()

    def _find_program(self, command, path=None):
        self._enter("processes.find_program", command)
        if command not in self.programs:
            return None
        return command if command.startswith("/") else FOUND_IN + command

    def _command_of(self, started):
        """The registered program a start names: by the name it was registered under, or by the
        path `find_program` gave for it. None when neither."""
        if started in self.programs:
            return started
        name = started.removeprefix(FOUND_IN)
        return name if name != started and name in self.programs else None

    def _open_report(self):
        self._enter("processes.open_report")
        self._reports += 1
        return 2 + self._reports

    def _open_relay_report(self):
        self._enter("processes.open_relay_report")
        self._reports += 2
        return self._reports + 1, self._reports + 2, 42

    def _read_relay_mark(self, child):
        self._enter("processes.read_relay_mark")
        return ""

    @staticmethod
    def _after_the_scope_tool(argv):
        """The command a `systemd-run` command starts, as given. The real tool expands `$` in
        it unless told not to, so a command without the option is refused here: this stand-in
        cannot drift back to a tool that changes what it is given."""
        argv = list(argv)
        before = argv[: argv.index("--")]
        assert THE_REAL_TOOLS_OPTION in before, (
            f"the scope tool is not told {THE_REAL_TOOLS_OPTION}: {before}"
        )
        return argv[argv.index("--") + 1 :]

    def _what_runs(self, argv):
        """(the program and its arguments, the scope's unit or None, whether it is a gate)."""
        if not argv or argv[0] != "systemd-run":
            return list(argv), None, False
        unit = next(p.split("=", 1)[1] for p in argv if p.startswith("--unit=")) + ".scope"
        inside = self._after_the_scope_tool(argv)
        if inside[:3] == ["sh", "-c", boundary.GATE_SCRIPT]:  # sh, its report descriptor, the gate
            return inside[5:], unit, True
        if inside[:1] == ["setsid"]:
            inside = inside[1:]
        if inside[:1] == ["bwrap"]:  # the box, then the executor
            return inside[inside.index("--") + 1 :], unit, False
        return inside, unit, False

    def _check_output_name(self, output_to, error_to=None):
        for name in (output_to, error_to):
            if name is not None:
                if self._taken(name) or (name == error_to == output_to):
                    raise FileExistsError(name)
                if not self._parent_exists(name):
                    raise FileNotFoundError(name)

    def _make_files(self, behaviour, output_to, error_to=None):
        """What a child leaves as it starts: the files it creates and its standard output. A child
        whose scope was never made ran nothing and leaves nothing."""
        if behaviour["scope_never_made"]:
            return
        for name in behaviour["creates"]:
            self.files[name] = bytearray(b"1")
        for name, text in behaviour["writes"].items():
            self.files[name] = bytearray(text.encode("utf-8"))
        if output_to is not None:
            self.files[output_to] = bytearray(behaviour["output"].encode("utf-8"))
        if error_to is not None:
            self.files[error_to] = bytearray(behaviour["error"].encode("utf-8"))

    @staticmethod
    def _answered(behaviour, given, executor):
        """The behaviour with what a `responds` function says of what the child was given."""
        if behaviour.get("responds") is None:
            return behaviour
        return {**behaviour, **behaviour["responds"](given.decode("utf-8"), executor)}

    def _start(
        self, argv, environment, report=None, input_from=None, output_to=None, error_to=None
    ):
        self._enter("processes.start", list(argv), dict(environment), input_from)
        given = b"" if input_from is None else self.files[self._regular(input_from, True)]
        self._check_output_name(output_to, error_to)
        if any("\0" in part for part in argv):
            raise ValueError("embedded null byte")
        executor, unit, gate = self._what_runs(argv)
        command = self._command_of(executor[0]) if executor else None
        if command is None:
            raise FileNotFoundError(executor[0] if executor else "")
        queue = self.next_starts.get(command)
        again = command in self.started_programs
        behaviour = queue.pop(0) if queue and again else self.programs[command]
        behaviour = self._answered(behaviour, given, executor)
        self.started_programs.append(command)
        self._make_files(behaviour, output_to, error_to)
        self.started.append((list(argv), dict(environment)))
        child = _Child(executor, behaviour, unit)
        child.input = bytes(given)
        if not behaviour["hangs"]:
            child.returncode = 1 if behaviour["cannot_exec"] else behaviour["exit_code"]
        if report is not None:
            if gate:
                failed = behaviour["fails_to_start"] or behaviour["scope_never_made"]
                child.report = "" if failed else boundary.GATE_STARTED + "\n"
            elif behaviour["report"] is not None:
                child.report = behaviour["report"]
            elif not (behaviour["fails_to_start"] or behaviour["scope_never_made"]):
                child.report = '{"child-pid": 2}\n'
                if not behaviour["hangs"] and not behaviour["cannot_exec"]:
                    child.report += f'{{"exit-code": {behaviour["exit_code"]}}}\n'
        if unit and not behaviour["scope_never_made"]:
            self.units[unit] = dict(_STILL_THERE)
        self.children.append(child)
        return child

    def _unscoped_children(self):
        self._enter("processes.unscoped_children")
        return [" ".join(argv) for argv in self.strays]

    def _read_report(self, child):
        self._enter("processes.read_report", child.argv)
        return child.report

    def _status(self, child):
        return child.returncode

    def _poll(self, child):
        self._enter("processes.poll", child.argv)
        return self._status_after_the_timer(child)

    def _status_after_the_timer(self, child):
        if child.returncode is None and child.behaviour["times_out"]:
            child.returncode = -signal.SIGTERM
            self.units[child.unit] = dict(_TIMED_OUT)
        if child.returncode is None and child.behaviour["oom_kills"]:
            # The box is ended with the scope, or (with a non-zero `exit_code`) saw the kill first
            # and ended as the kill's number.
            child.returncode = child.behaviour["exit_code"] or -signal.SIGTERM
            self.units[child.unit] = dict(_OOM_KILLED)
        return self._status(child)

    def _wait_for_exit(self, child, seconds):
        self._enter("processes.wait", child.argv, seconds)
        self._waits += 1
        assert self._waits < WAITS_BEFORE_GIVING_UP, "the run would wait forever"
        return self._status_after_the_timer(child)

    def _show(self, unit, properties):
        self._enter("boundary.show", unit, tuple(properties))
        held = self.units.get(unit, _GONE)
        return {name: held[name] for name in properties if name in held}

    def _stop(self, unit):
        self._enter("boundary.stop", unit)
        for child in self.children:
            if child.unit == unit and not child.behaviour["survives_stop"]:
                if child.returncode is None:
                    child.returncode = -signal.SIGTERM
                if self.units.get(unit, _GONE)["ActiveState"] == "active":
                    self.units.pop(unit, None)

    def _list_units(self, pattern):
        self._enter("boundary.list_units", pattern)
        return {
            unit: held["ActiveState"]
            for unit, held in sorted(self.units.items())
            if fnmatch.fnmatchcase(unit, pattern)
        }

    def _forget(self, unit):
        self._enter("boundary.forget", unit)
        if self.units.get(unit, _GONE)["ActiveState"] == "failed":
            self.units.pop(unit, None)

    def _try_memory_cap(self, memory_max, swap_max):
        """A machine that holds the cap shows the numbers it was asked for; one whose user scopes
        cannot be capped shows "max" ("ignored": the files are there and say nothing caps) or
        raises OSError ("unreadable": a scope that could not be made or whose files are missing)."""
        self._enter("boundary.try_memory_cap", memory_max, swap_max)
        if self.memory_cap == "unreadable":
            raise OSError("the trial scope could not read its limits")
        if self.memory_cap == "ignored":
            return "max", "max"
        return str(memory_max), str(swap_max)

    def _try_strict_box(self, arguments):
        """A machine that can make a strict box ends the trial with 0; one that cannot ends it with
        another status ("refused") or does not answer ("silent", OSError)."""
        self._enter("boundary.try_strict_box", tuple(arguments))
        if self.strict_box == "silent":
            raise OSError("the trial box did not answer")
        return 1 if self.strict_box == "refused" else 0

    def _resolve(self, path):
        self._enter("boundary.resolve", path)
        for _ in range(40):
            if path not in self.links:
                break
            path = self.links[path]
        return path

    def _in_place(self, place):
        """The files of a place as they are now: name to bytes."""
        prefix = place + "/"
        files = {
            name[len(prefix) :]: bytes(data)
            for name, data in self.files.items()
            if name.startswith(prefix)
        }
        files.update(
            (name[len(prefix) :], os.fsencode(target))
            for name, target in self.links.items()
            if name.startswith(prefix)
        )
        return files

    def _opening_file_ids(self, place, environment, regular_modes):
        self._enter("git.opening_file_ids", place, dict(environment))
        if place not in self.places:
            raise OSError("tracked files could not be listed")
        entries, paths, ids = [], [], []
        for name, data in self.places[place]["committed"].items():
            indexed = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
            entries.append(("H", "100644", indexed, name.encode()))
            current = self.files.get(f"{place}/{name}")
            if current is None:
                continue
            raw = hashlib.sha1(f"blob {len(current)}\0".encode() + current).hexdigest()
            paths.append(name.encode())
            ids.append(self.opening_raw_ids.get(name, raw))
        if self.opening_ids_short:
            ids = ids[:-1]
        return shapes.OpeningRead(entries, paths, ids)

    def _look_at_place(self, place, environment, plain_modes):
        self._enter("git.look_at_place", place, dict(environment))
        nothing = {
            "is_checkout": False,
            "head": None,
            "unclean": [],
            "nested": [],
            "filtered": [],
            "submodule_entries": [],
            "tracked_paths": [],
            # conditional: this file also loads before the facts have the field
            **(
                {"attributes_missing": []}
                if "attributes_missing" in PlaceFacts.__annotations__
                else {}
            ),
        }
        if place not in self.folders:
            return {"exists": False, **nothing}
        held = self.places.get(place)
        if held is None:
            return {"exists": True, **nothing}
        if held.get("filtered"):
            return {
                **nothing,
                "exists": True,
                "is_checkout": True,
                "head": held["head"],
                "filtered": sorted(held["filtered"]),
            }
        if held.get("attributes_missing"):
            return {
                **nothing,
                "exists": True,
                "is_checkout": True,
                "head": held["head"],
                "attributes_missing": sorted(held["attributes_missing"]),
            }
        if held.get("submodule_entries"):
            return {
                **nothing,
                "exists": True,
                "is_checkout": True,
                "head": held["head"],
                "submodule_entries": sorted(held["submodule_entries"]),
            }
        now, committed = self._in_place(place), held["committed"]
        unclean = sorted(
            name for name in {*now, *committed} if now.get(name) != committed.get(name)
        )
        return {
            "exists": True,
            "is_checkout": True,
            "head": held["head"],
            "unclean": unclean,
            "nested": [  # a repository inside another is not entered
                name
                for name in held["nested"]
                if not any(name.startswith(other + "/") for other in held["nested"])
            ],
            "filtered": [],
            "submodule_entries": [],
            "tracked_paths": sorted(committed),
            **({"attributes_missing": []} if "attributes_missing" in nothing else {}),
        }

    def _interpreter(self):
        self._enter("identity.interpreter")
        return "/usr/bin/python3"

    def _package_folder(self):
        self._enter("identity.package_folder")
        return self.package

    def _look_at_package(self, folder, environment):
        """A package is in a checkout when the folder above it is a place. A place may be marked
        `marked` (a path git was told not to look at), `submodules`, `filtered` or
        `attributes_missing`: git is not asked whether anything changed in one."""
        self._enter("git.look_at_package", folder, dict(environment))
        facts = {
            "top_is_parent": False,
            "tracked": False,
            "head": None,
            "marked": False,
            "submodules": False,
            "filtered": False,
            "changed": None,
            **(
                {"attributes_missing": False}
                if "attributes_missing" in PackageFacts.__annotations__
                else {}
            ),
        }
        top, _, name = folder.rpartition("/")
        held = self.places.get(top)
        if held is None:
            return facts
        facts["top_is_parent"] = True
        facts["head"] = held["head"]
        facts["tracked"] = f"{name}/__init__.py" in held["committed"]
        for key in ("marked", "submodules", "filtered", "attributes_missing"):
            if key in facts:
                facts[key] = bool(held.get(key))
        if not any(
            facts.get(key) for key in ("marked", "submodules", "filtered", "attributes_missing")
        ):
            facts["changed"] = self._in_place(top) != held["committed"]
        return facts

    def _git_folders(self, place, environment):
        self._enter("git.git_folders", place, dict(environment))
        held = self.places.get(place)
        if held is None:
            return []
        return list(held.get("git_folders", [f"{place}/.git"]))

    def _reachable(self, starts):
        found, pending = set(), list(starts)
        while pending:
            commit = pending.pop()
            if commit is not None and commit not in found:
                found.add(commit)
                pending.append(self.commits[commit]["parent"])
        return found

    def _ref_tips(self, place, environment):
        """The commits the place's branches lead to, and the checked-out one. A place marked
        `refs_unreadable` is one git cannot answer for."""
        self._enter("git.ref_tips", place, dict(environment))
        held = self.places.get(place)
        if held is None or held.get("refs_unreadable"):
            raise OSError("git cannot list the references")
        return list(dict.fromkeys([*held.get("refs", {}).values(), held["head"]]))

    def _freeze_reference_there(self, place, environment, reference):
        """Whether the reference, or one below its name, is in the repository: the world's `refs`,
        which the freeze writes (a reference is not held per place, as the real one is held per
        repository). A place marked `refs_unreadable` is one git cannot answer for."""
        self._enter("git.freeze_reference_there", place, dict(environment), reference)
        held = self.places.get(place)
        if held is None or held.get("refs_unreadable"):
            raise OSError("git cannot say whether the reference is there")
        return any(name == reference or name.startswith(f"{reference}/") for name in self.refs)

    def _configured_hooks(self, place, environment, seconds):
        """Names supplied by the scene for the git folder being read."""
        self._enter("git.configured_hooks", place, dict(environment), seconds)
        by_folder = self.places.get(place, {}).get("configured_hooks", {})
        return list(by_folder.get(environment.get("GIT_DIR"), ()))

    def _branch_tips(self, place, environment, seconds):
        """Each branch of the place and its commit: the place's `refs`, as the scene set them. A
        place marked `refs_unreadable` is one git cannot answer for. `seconds` is recorded in the
        call and nothing more: the world keeps no time for git, a test makes it raise."""
        self._enter("git.branch_tips", place, dict(environment), seconds)
        held = self.places.get(place)
        if held is None or held.get("refs_unreadable"):
            raise OSError("git cannot list the branches")
        return dict(held.get("refs", {}))

    def _checked_out_branches(self, place, environment):
        """The branches checked out in working copies of the place's repository: the place's
        `checked_out`, as the scene set it (none by default)."""
        self._enter("git.checked_out_branches", place, dict(environment))
        held = self.places.get(place)
        if held is None or held.get("refs_unreadable"):
            raise OSError("git cannot list the working copies")
        return list(held.get("checked_out", []))

    def _symbolic_branches(self, place, environment, names):
        """Which of the named branches are links to another, one that leads nowhere included: the
        place's `symbolic`, as the scene set it (none by default)."""
        self._enter("git.symbolic_branches", place, dict(environment), list(names))
        held = self.places.get(place)
        if held is None or held.get("refs_unreadable"):
            raise OSError("git cannot list the branches")
        return [name for name in names if name in held.get("symbolic", [])]

    def _update_ref(self, place, environment, reference, new, old, seconds):
        """The one write of delivery: the place's `refs`, with the old value checked as git checks
        it (the empty value means the branch must not be there). A branch that cannot be made
        beside one that is there (`shuttle` and `shuttle/r-1`) is refused, as git refuses it; the
        place may be marked `write_fails`, as a repository git cannot write to. `seconds` is
        recorded in the call and nothing more."""
        self._enter("git.update_ref", place, dict(environment), reference, new, old, seconds)
        if not reference.startswith("refs/heads/") or not re.fullmatch(
            r"[0-9a-f]{40}|[0-9a-f]{64}", new
        ):
            raise ValueError("not a branch reference and a commit id")
        if old and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", old):
            raise ValueError("the old value is neither a commit id nor empty")
        held = self.places.get(place)
        if held is None or held.get("write_fails"):
            raise OSError("git cannot write the reference")
        branch = reference[len("refs/heads/") :]
        if branch in held.get("symbolic", []):
            raise OSError("the reference is a link to another")
        refs = held.setdefault("refs", {})
        if (old or None) != refs.get(branch):
            raise OSError("the reference is not what it was expected to be")
        if any(
            branch.startswith(f"{other}/") or other.startswith(f"{branch}/")
            for other in refs
            if other != branch
        ):
            raise OSError("git cannot make this reference beside one that is there")
        refs[branch] = new

    def _commits_beyond(self, place, environment, tips):
        self._enter("git.commits_beyond", place, dict(environment), list(tips))
        held = self.places.get(place)
        if held is None or held.get("refs_unreadable") or any(t not in self.commits for t in tips):
            raise OSError("git cannot count the commits")
        reached = self._reachable([*held.get("refs", {}).values(), held["head"]])
        return len(reached - self._reachable(tips))

    def _commit_paths(self, place, environment, commit):
        self._enter("git.commit_paths", place, dict(environment), commit)
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
            raise ValueError("not a commit id")
        if place not in self.places or commit not in self.commits:
            raise OSError("git could not find a commit at that id")
        return sorted(self.commits[commit]["files"])

    def _freeze(self, command, environment, record=b""):
        """Run the freeze's command: the scope's tool around the freeze script. The files of the
        place now are what is frozen; what the real script prints is printed."""
        self._enter("git.freeze", list(command), dict(environment))
        self.freeze_inputs.append(record)
        if not command or command[0] != "systemd-run":
            raise FileNotFoundError(command[0] if command else "")
        unit = next(p.split("=", 1)[1] for p in command if p.startswith("--unit=")) + ".scope"
        inside = self._after_the_scope_tool(command)
        assert inside[:3] == ["sh", "-c", place_decisions.FREEZE_SCRIPT], inside
        place, opening = inside[4], inside[5]
        if self.the_freeze == "times_out":
            self.units[unit] = dict(_TIMED_OUT)
            return FreezeAnswer(-signal.SIGTERM, b"")
        held, was = self.places.get(place), self.commits.get(opening)
        if self.the_freeze == "fails" or held is None or was is None:
            return FreezeAnswer(128, b"")
        now, committed = self._in_place(place), was["files"]
        if now == committed:
            commit = opening
        else:
            commit = self._commit(now, opening)
            # create-only, as the script's `update-ref --no-deref <reference> <commit> ""` is
            if any(n == inside[6] or n.startswith(f"{inside[6]}/") for n in self.refs):
                return FreezeAnswer(128, b"")
            self.refs[inside[6]] = commit
        counts = (
            len([n for n in now if n not in committed]),
            len([n for n in now if n in committed and now[n] != committed[n]]),
            len([n for n in committed if n not in now]),
        )
        text = (
            f"commit {commit}\nadded {counts[0]}\nchanged {counts[1]}\ndeleted {counts[2]}\ndone\n"
        )
        return FreezeAnswer(0, text.encode())

    def _limits_path(self):
        self._enter("pools.limits_path")
        return LIMITS_PATH

    def _slots_folder(self):
        self._enter("pools.slots_folder")
        return SLOTS_FOLDER

    def _read_limits(self, path, most):
        self._enter("pools.read_limits", path, most)

        def no_file(kind):
            return {"kind": kind, "owner": -1, "mode": 0, "data": None}

        above = path.rpartition("/")[0]
        if above in self.files:
            return no_file("unreadable")  # the path goes through a file
        try:
            kind, _ = self._look(path, False)
        except FileNotFoundError:
            return no_file("missing")
        if kind != "file":
            return no_file("not_regular")
        data = bytes(self.files[path])
        return {
            "kind": "file",
            "owner": self.owners.get(path, os.getuid()),
            "mode": self.mode_of(path),
            "data": None if len(data) > most else data,
        }

    def _lock_file(self, folder, name, make):
        """The lock file's own name, made owner-only when absent and `make`."""
        where = self._held_name(folder, name)
        try:
            kind, _ = self._look(where, False)
        except FileNotFoundError:
            if not make:
                raise
            self.files[where] = bytearray()
            self.modes[where] = 0o600
            return where
        if kind == "folder":
            raise IsADirectoryError(where)
        if kind != "file":
            raise NotARegularFile(where)
        return where

    def _taken_by_another_or_us(self, where):
        return where in self.locks_held or where in self.locked_elsewhere

    def _take_mutex(self, folder, name, seconds):
        self._enter("pools.take_mutex", folder, name, seconds)
        where = self._lock_file(folder, name, True)
        if self._taken_by_another_or_us(where):
            return False  # no time passes here, so the wait is over at once
        self.locks_held.add(where)
        return True

    def _try_slot(self, folder, name, make):
        self._enter("pools.try_slot", folder, name, make)
        where = self._lock_file(folder, name, make)
        if self._taken_by_another_or_us(where):
            return False
        self.locks_held.add(where)
        return True

    def _write_slot(self, folder, name, data):
        self._enter("pools.write_slot", folder, name, data)
        where = f"{folder}/{name}"
        if where not in self.locks_held:
            raise OSError(f"{where} is not held")
        self.files[where] = bytearray(data)

    def _let_go(self, folder, name):
        self._enter("pools.let_go", folder, name)
        self.locks_held.discard(f"{folder}/{name}")

    def _epoch_seconds(self):
        self._enter("clock.epoch_seconds")
        return int(EPOCH.timestamp()) + int(self.t)

    def _now(self):
        self._enter("clock.now")
        return self.t

    def _sleep(self, seconds):
        # A sleep takes no real time: the simulated clock moves by the seconds slept, so a loop
        # that waits on it ends, and a test counts its looks.
        self._enter("clock.sleep", seconds)
        self.t += seconds

    def _timestamp(self):
        self._enter("clock.timestamp")
        return (EPOCH + datetime.timedelta(seconds=self.t)).isoformat(timespec="milliseconds")

    def _install(self, on_signal):
        self._enter("signals.install")
        self._handlers.append(on_signal)
        installed = on_signal

        def restore():
            if installed in self._handlers:
                self._handlers.remove(installed)

        return restore

    def _name_of(self, number):
        self._enter("signals.name_of", number)
        try:
            return signal.Signals(number).name
        except ValueError:
            return None

    def _use_path(self, path):
        self._enter("environment.use_path", path)
        self.variables["PATH"] = path

    def _read_variable(self, name):
        self._enter("environment.read_variable", name)
        return self.variables.get(name)

    def _host_name(self):
        self._enter("identity.host_name")
        return self.host

    def _gated(self, world, closed):
        self._enter("limits.gated")

        def guard(operation):
            if not callable(operation):
                return operation

            def guarded(*arguments, **keywords):
                if closed():
                    raise LimitPassed("the limit of this phase has passed")
                return operation(*arguments, **keywords)

            return guarded

        return Operations(
            **{
                group.name: type(getattr(world, group.name))(
                    **{
                        f.name: guard(getattr(getattr(world, group.name), f.name))
                        for f in dataclasses.fields(getattr(world, group.name))
                    }
                )
                for group in dataclasses.fields(world)
            }
        )

    def _within(self, seconds, function):
        kind, _ = self._enter("limits.within", seconds)
        if kind == "limit_passed":
            self.abandoned.append(function)
            return False, None
        return True, function()

    def _random_part(self):
        self._enter("identity.random_part")
        self._random_parts += 1
        return f"{self._random_parts:07x}"

    def _home_folder(self):
        self._enter("identity.home_folder")
        return self.account_home

    def _runtime_folder(self):
        self._enter("identity.runtime_folder")
        return self.runtime

    def _new_id(self):
        self._enter("identity.new_id")
        self._ids += 1
        return f"{self._ids:032x}"
