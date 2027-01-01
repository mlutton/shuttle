"""The scopes of one run: each begun, always stopped by name, seen empty, and why it ended read
from the scope.

This is the one place that makes the name of a scope tied to the run's part (the memory-cap
trial's scope is named in the world adapter, and carries no part), stops a scope and reads its
state.

A run makes one `Scopes` as soon as it has its identity (the request id and the run's part) and
keeps it in its state, so every scope the run makes is in one record. A site asks it to `begin` a scope of a kind
(and, for a gate, its position in the list) and is given an identifier; it never supplies a name.
What is run is handed to `start` as data: a `GateRun`, a `FreezeRun` or a `BoxCall`
(`shuttle.core.scope_runs`). The module builds the command of the scope from it with
`scope_command` and itself makes the calls that start it, a gate's and a box call's with
the means' `start_process` and a freeze's with its `freeze_folder`, each at the position it always had: the gate's
report is opened after the clock was read and before the start,
and a box call's report is the site's, opened before `start`. `start` takes no function. Two
things the module needs to read a scope afterwards are not asked of the site: whether it was
started with a memory cap is read from the `BoxCall`, and what its start report says from its kind
(a gate's own line, the box's status report, none for a freeze). The site waits in its own way and
asks `finish`, with the identifier, what the scope showed.

This module is the only holder of the means to start a scope (`ScopeMeans`): the command line
hands them to `scopes_for` once, and what the rest of the shell receives is a function that makes
a `Scopes`, never the means. The world's `Operations` has no start and no freeze.

The module returns facts and decides nothing: what an unconfirmed stop means, what a limit means
for a gate, a call or a freeze, and the wording of every result are the caller's. It names no
place and reads none.

`finish` stops only a scope this object began for this run. Anything else (an identifier of another
run's `Scopes`, a string, None, a stand-in) is a programming error, not a state of the world: it is
refused with `NotThisRunsScope` before any call is made to the world, so nothing is stopped. So is
using the calls out of order, with `OutOfOrder`: a second `begin` of one kind and position, a
second `start` of one scope, or a `start` after its `finish`. A run of the wrong kind for the
scope (a gate's run for a freeze's scope, a function, or any other value that is not a run of the
scope's kind) is refused with `WrongRun`, before any call is made to the world.
`finish` is safe to call twice: the first answer is kept, and the state read after the stop is kept
as soon as it is read, because a scope that failed is forgotten by that read and cannot be read
again.

A scope begun with a memory cap whose process has exited by itself is read, a bounded number of
times, until the manager has ended it before it is stopped, so that a kill for the cap is read as
that and not replaced by the success a stop gives. The module asks the process itself whether it
has exited (`poll`), so every site and the run's clean-up are treated alike. It is a read after
the process has ended, not monitoring during the run. An error from those reads never skips the
stop: the scope is stopped and read, and the error is raised after.

A scope that ended and was collected reads, to the service manager, the same as a name nothing
ever made. So `finish` also says whether anything showed that the thing started (`seen_to_start`):
the start report (what the kind's start line reads from the report), or a read of the unit
that found it loaded or active. With no such witness the reason the scope ended reads
`never_started`. A scope whose kind has no start report, whose report could not be read, or whose launch
is one command run to its end that returned (a freeze: its answer cannot tell git failing from a
scope never made) is not told it never started: a witness that was not looked for, or that cannot
be had, is not an absence. A launch of that kind that could not be started did not start.
"""

import contextlib
import dataclasses
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, overload

from shuttle.core import boundary, scope_names
from shuttle.core.scope_runs import BoxCall, FreezeRun, GateRun, scope_command
from shuttle.core.shapes import FreezeAnswer, Operations, Process, ScopeMeans


class ScopesFor(Protocol):
    """What the rest of the shell holds in place of the means: it makes the run's `Scopes`."""

    def __call__(self, request_id: str, run_part: str) -> "Scopes": ...


def scopes_for(world: Operations, means: ScopeMeans) -> ScopesFor:
    """Close over the means, so that the shell that makes a run's `Scopes` never holds them."""

    def make(request_id: str, run_part: str) -> Scopes:
        return Scopes(world, means, request_id, run_part)

    return make


class ScopeMisuse(Exception):
    """The module was used wrongly. It is a mistake in the program that asked, never a fact about
    the world, so it is not an `OSError` or a `ValueError` (which some sites treat as a start that
    failed) and no site is to swallow it. It is raised before the world is asked anything."""


class NotThisRunsScope(ScopeMisuse):
    """A scope was asked for with something this run's `Scopes` did not issue."""


class OutOfOrder(ScopeMisuse):
    """A scope was begun twice, started twice, or started after it was finished: each leaves two
    things for one name, or an answer kept for a scope that is running."""


class WrongRun(ScopeMisuse):
    """A value was handed to `start` that its scope's kind does not take: a gate's run is for a gate
    scope, a freeze's for a freeze scope or a setup freeze scope and a box call's for an instruction,
    setup or closing scope. A function is no run, and no scope takes one."""


# The kind of scope each kind of run is started in.
_KINDS_OF = {
    GateRun: ("gate",),
    FreezeRun: ("freeze", "setup_freeze"),
    BoxCall: ("executor", "setup", "closing"),
}

# What each kind's start report says of the start, which `Ended.start_reported` then tells and
# which is a witness of it: a gate writes its own line, the box its status report; a freeze has no
# report, so it has none.
_START_REPORTED: dict[str, Callable[[str], bool]] = {
    "gate": boundary.gate_started,
    "executor": boundary.executor_started,
    "setup": boundary.executor_started,
    "closing": boundary.executor_started,
}


class ScopeId:
    """The identifier of one scope, handed out by the `Scopes` that began it and meaningful only to
    that object. It holds what was asked for (for messages) and nothing a caller could use to make
    another: the module knows an identifier by the object it handed out."""

    __slots__ = ("kind", "position")

    def __init__(self, kind: scope_names.ScopeKind, position: int | None) -> None:
        self.kind = kind
        self.position = position

    def __repr__(self) -> str:
        return f"ScopeId({self.kind!r}, {self.position!r})"


@dataclass(frozen=True)
class Ended:
    """What was seen of a scope after `finish`; no decision is held here."""

    start_reported: (
        bool | None
    )  # what the scope's report said of the start; None: the kind has no start report
    stop_sent: bool  # the stop by name was sent (the manager's answer to it is not a fact here)
    empty: bool  # the scope was seen settled; a state that could not be read is never empty
    why: str  # `boundary.why_ended` of the state read after the stop
    returncode: int | None  # the process's exit status when one was read, else None
    # from `start` to the end of `finish`; 0.0 when `start` was never called; None when the clock
    # could not be read (then `clock_error` holds why)
    seconds: float | None
    report: str  # what the process wrote to its report, read once; "" when there was none
    # What each read after the stop raised, of any type: the wait for the exit status, and the
    # read of the report. They are kept apart, each with its own error, so one failure never
    # replaces the other, and `finish` itself raises neither. What the stop's read showed is in
    # the other fields all the same; what was not read is None or "". What a failure means for
    # its step is the caller's to decide, with two rules that hold for the callers that look at
    # them: a late error that is not an `Exception` (an interrupt or an exit) is never dropped in
    # favour of an ordinary one, whichever read it came from (`late_read_error` gives it first),
    # and it is raised after what the stop's read showed has been written (the stop step), or
    # recorded as an unconfirmed stop by the caller's own guard (the clean-up, which raises it
    # before writing). A caller that is already handling another exception, in a `finally` or in
    # the gate's guard, lets that one go on and drops the late errors and the clock's. The gate and
    # the calls raise the clock's error where the clock was read for a duration, and a late read's
    # error before it; a caller that reads no duration ignores it.
    wait_error: BaseException | None
    report_error: BaseException | None
    # What the read of the clock for `seconds` raised, made after the answer above was complete,
    # so it never changes what the stop showed. It is a fact for the caller that uses `seconds`
    # (`the_seconds` raises it, and the gate raises it itself); the instruction call's stop step
    # and the run's clean-up never read the clock for a duration and do not look at it.
    clock_error: BaseException | None
    # Whether anything showed that the scope's thing started (see the module's docstring): True
    # or False when the module could look, None when it had no way to tell or could not read
    # what it looks at. When False, `why` is `never_started` unless the stop's read showed
    # something else (a limit, or a scope still there).
    seen_to_start: bool | None = None
    relay_mark: str | None = None

    @property
    def late_read_error(self) -> BaseException | None:
        """The failed read after the stop for a caller that treats the two alike: an interrupt or
        an exit from either read first (never an ordinary error before one), else the wait's
        error, else the report's."""
        for error in (self.wait_error, self.report_error):
            if error is not None and not isinstance(error, Exception):
                return error
        return self.wait_error if self.wait_error is not None else self.report_error

    def the_seconds(self) -> float:
        """`seconds`, for a caller that uses them: it raises the clock's error when the clock
        could not be read, where a read of it by the caller itself would have raised."""
        if self.seconds is None:
            raise self.clock_error if self.clock_error is not None else RuntimeError("no seconds")
        return self.seconds


class Scopes:
    """The scopes of one run, made with the run's identity. Every name is made here, from the
    request id and the run's part, by `scope_names.scope_name`."""

    def __init__(
        self, world: Operations, means: ScopeMeans, request_id: str, run_part: str
    ) -> None:
        self._world = world
        self._means = means
        self._request_id = request_id
        self._run_part = run_part
        # Keyed by the identifier's own object, not by what it equals: a stand-in that compares
        # equal to an issued identifier is not one.
        self._issued: dict[int, tuple[ScopeId, _OneScope]] = {}
        self._names: set[str] = set()

    def begin(self, kind: scope_names.ScopeKind, *, position: int | None = None) -> ScopeId:
        """Make a scope of this run, of `kind` (and `position`, for a gate), and return its
        identifier. Nothing is asked of the world. Whether the scope is capped and what its start
        report says are the module's to know: the first from the run `start` is given, the second
        from `kind`. A kind or position `scope_name` refuses is a ValueError, and one this object
        already began is `OutOfOrder`."""
        name = scope_names.scope_name(kind, self._request_id, self._run_part, position)
        if name in self._names:
            raise OutOfOrder(
                f"a scope of kind {kind!r} and position {position!r} was already begun by this "
                "run; its identifier is the one `begin` gave"
            )
        self._names.add(name)
        identifier = ScopeId(kind, position)
        self._issued[id(identifier)] = (
            identifier,
            _OneScope(self._world, self._means, name, kind, _START_REPORTED.get(kind)),
        )
        return identifier

    @overload
    def start(self, scope: ScopeId, run: GateRun) -> Process: ...

    @overload
    def start(self, scope: ScopeId, run: BoxCall) -> Process: ...

    @overload
    def start(self, scope: ScopeId, run: FreezeRun) -> FreezeAnswer: ...

    def start(self, scope: ScopeId, run: Any) -> Any:
        """Start the thing the scope is for and return what the start gives.

        A `GateRun` starts the gate: the report is opened, the command built and `start_process`
        called. A `BoxCall` starts the tool in the box: the command is built and `start_process`
        called with the report, the environment and the files the site gave. Each returns the
        process, which the scope holds and `finish` waits for and reads the report of. A
        `FreezeRun` builds the command and calls `freeze_folder`, which returns
        only when the freeze is done: its answer is the caller's. That it returned is no witness of
        the start: what it returns cannot tell a command that failed from a scope that was never
        made. A value that is not a run of the kind of the scope, a function included, is
        `WrongRun`, before the world is asked anything.

        For a scope of kind `executor` the two reads of the clock that stamp its start are made
        here, after the clock was read for the scope and before anything is started, and are given
        by `start_times`.

        Whatever goes wrong in the start, a signal turned into an exception included, the scope
        is stopped by name and the exception goes on. If that stop or its read fails too, the
        scope reads as not seen empty from then on; the exception that goes on is the first."""
        one = self._of(scope)
        if type(run) not in _KINDS_OF or scope.kind not in _KINDS_OF[type(run)]:
            raise WrongRun(
                f"{run!r} is not a run for a scope of kind {scope.kind!r}; nothing was asked of "
                "the world"
            )
        return one.start(run)

    def start_times(self, scope: ScopeId) -> tuple[str | None, float | None]:
        """What the clock read when the executor's scope was started: its wall-clock stamp and its
        reading of the clock, each None when not read (the scope is not an executor's, was not
        started, or the clock failed before that read, whether the start went on or not). It asks
        the world nothing."""
        return self._of(scope).start_times()

    def finish(self, scope: ScopeId) -> Ended:
        """Stop the scope by name, read it, and say what was seen. A second call returns the
        first answer. A capped scope whose process has exited is read until it settles first, and
        an error from those reads is raised only after the stop. It does not raise for a failed
        read of the exit status or the report after the stop, whatever its type (see
        `Ended.late_read_error`). Anything but an identifier this object issued is refused
        (`NotThisRunsScope`) before the world is asked anything."""
        return self._of(scope).finish()

    def not_seen_empty(self, scope: ScopeId) -> bool:
        """Whether the scope was started and nothing has shown it empty: it is running or its
        state was not read after its stop (the stop or the read raised), or it was finished
        and read, and what was read did not show it settled. A scope never started has nothing
        in it. It is the fact for a site that is leaving by an exception, where `finish` gave no
        answer; it asks the world nothing."""
        return self._of(scope).not_seen_empty()

    def _of(self, scope: object) -> "_OneScope":
        # Found by the object's own address, which no other live object has: the identifiers
        # issued are held here, so none can be gone and its address given to a stand-in.
        held = self._issued.get(id(scope))
        if held is None:
            raise NotThisRunsScope(
                f"{scope!r} is not a scope this run began; nothing was stopped, and a scope is "
                "finished only with the identifier `begin` gave for it"
            )
        return held[1]


class _OneScope:
    """One scope of the run: made with its name by `Scopes.begin`, started by `start`, ended by
    `finish`. Its name does not leave this module."""

    def __init__(
        self,
        world: Operations,
        means: ScopeMeans,
        name: str,
        kind: scope_names.ScopeKind,
        start_reported: Callable[[str], bool] | None,
    ) -> None:
        self._world = world
        self._means = means
        self._name = name
        self._kind = kind
        self._started_at: str | None = None  # the executor's stamp, read at its start
        self._clock_start: float | None = None
        self._process: Any = None
        self._relay = False
        self._capped = False  # set by `start` from a box call's memory limit
        self._start_reported = start_reported
        self._a_process: bool | None = None  # whether the run is a process; None before `start`
        self._launch_returned = False
        self._seen_to_exist = False  # a read found the unit loaded or active
        self._began_at: float | None = None
        self._started = False
        self._looked = False  # the state after the stop has been read (or could not be)
        self._properties: Mapping[str, str] | None = None
        self._stop_sent = False
        self._ended: Ended | None = None

    def start(self, run: GateRun | BoxCall | FreezeRun) -> Any:
        if self._started or self._looked or self._ended is not None:
            raise OutOfOrder(
                "the scope was already started or finished; a scope is started once, and not "
                "after it was finished"
            )
        self._started = True
        self._a_process = not isinstance(run, FreezeRun)  # a freeze returns when it is done
        self._relay = isinstance(run, BoxCall) and run.endpoint is not None
        self._capped = isinstance(run, BoxCall) and run.memory_limit_bytes is not None
        self._began_at = self._world.clock.now()
        try:
            if self._kind == "executor":
                self._started_at = self._world.clock.timestamp()
                self._clock_start = self._world.clock.now()
            launched = self._launch(run)
        except BaseException:
            try:
                self._stop_and_read()
            except Exception:
                # a failure of the stop itself must not hide the one being handled, and a
                # scope that could not be read is never later read as empty
                self._properties, self._looked = None, True
            raise
        self._launch_returned = True
        if self._a_process:
            self._process = launched
        return launched

    def start_times(self) -> tuple[str | None, float | None]:
        return self._started_at, self._clock_start

    def _launch(self, run: GateRun | BoxCall | FreezeRun) -> Any:
        """The world calls that start the thing, in the order the sites made them. A box call's
        report was opened by its site."""
        world = self._world
        if isinstance(run, GateRun):
            report = world.processes.open_report()
            argv = scope_command(self._name, dataclasses.replace(run, report=report))
            return self._means.start_process(argv, run.environment, report)
        if isinstance(run, FreezeRun):
            argv = scope_command(self._name, run)
            return self._means.freeze_folder(argv, run.environment, run.opening_file_record)
        argv = scope_command(self._name, run)
        return self._means.start_process(
            argv, run.environment, run.report, run.input_from, run.output_to, run.error_to
        )

    def finish(self) -> Ended:
        if self._ended is not None:
            return self._ended
        if not self._looked:
            before_the_stop = self._settle_when_it_exited()
            self._stop_and_read()
            if before_the_stop is not None:
                raise before_the_stop  # the stop is not skipped for it: raised after
        self._ended = self._answer()
        return self._ended

    def not_seen_empty(self) -> bool:
        if self._ended is not None:
            return not self._ended.empty
        if self._looked:
            return not boundary.scope_is_empty(self._properties)
        return self._started

    def _answer(self) -> Ended:
        world, process = self._world, self._process
        code, wait_error, report_error, report = None, None, None, ""
        mark = "" if self._relay else None
        if process is not None:
            # two reads, each kept or failed on its own: a failed wait for the status does not
            # take the report with it (a gate's answer needs it), and each failure is handed back
            # as its own
            try:
                code = world.processes.wait(process, boundary.GRACE_SECONDS)
            except BaseException as error:  # handed back, never dropped: see `Ended`
                wait_error = error
            try:
                report = world.processes.read_report(process)  # once; it closes the report
            except BaseException as error:  # handed back, never dropped: see `Ended`
                report_error = error
        if process is not None and self._relay:
            try:
                mark = world.processes.read_relay_mark(process)
            except BaseException as error:
                if report_error is None:
                    report_error = error
        properties = self._properties
        seconds: float | None = 0.0
        clock_error: BaseException | None = None
        if self._began_at is not None:
            try:  # after the reads above, and apart from them: the answer is made whatever it does
                seconds = world.clock.now() - self._began_at
            except BaseException as error:  # handed back, never dropped: see `Ended`
                seconds, clock_error = None, error
        seen_to_start = self._seen_to_start(report, report_error)
        return Ended(
            None if self._start_reported is None else self._reported(report),
            self._stop_sent,
            boundary.scope_is_empty(properties),
            boundary.why_ended(properties, self._capped, seen_to_start is not False),
            code,
            seconds,
            report,
            wait_error,
            report_error,
            clock_error,
            seen_to_start,
            mark,
        )

    def _seen_to_start(self, report: str, report_error: BaseException | None) -> bool | None:
        """Whether anything showed the start; None when the module has no way to tell, or could
        not look (the report was not read), so it claims nothing either way.

        A command run to its end that returned (a freeze) shows nothing: what it returns cannot
        tell a command that failed from a scope that was never made, so it is "no way to tell"
        unless a read found the unit. One that could not be started did not start. A report that
        says nothing is read as no start, which holds for the box's status report; a gate's line
        is written by a shell, and a gate that ran but could not write it reads the same, so a
        gate's absent line is no proof (the gate is failed either way)."""
        if self._seen_to_exist:
            return True
        if self._start_reported is not None and report_error is None:
            return self._reported(report)
        if self._a_process is False and not self._launch_returned:
            return False  # the command could not be started
        return None

    def _settle_when_it_exited(self) -> BaseException | None:
        """For a capped scope whose process has exited (by itself: nothing here has stopped it),
        read it until it settles; what that raised, of any type, is handed back so the stop is
        still made."""
        if not self._capped or self._process is None:
            return None
        try:
            if self._world.processes.poll(self._process) is not None:
                self._let_it_settle()
        except BaseException as error:
            return error
        return None

    def _reported(self, report: str | None) -> bool:
        return self._start_reported is not None and self._start_reported(report or "")

    def _let_it_settle(self) -> None:
        """Read the scope until it has ended or the bound is reached; nothing is changed. The
        manager ends a scope itself when its last process has gone, with the kill for a cap as
        its result."""
        unit = boundary.unit_of(self._name)
        for _ in range(boundary.SETTLE_READS):
            try:
                properties = self._world.boundary.show(unit, boundary.PROPERTIES)
            except OSError:
                return
            self._seen_to_exist = self._seen_to_exist or boundary.shows_a_start(properties)
            if boundary.scope_is_empty(properties):
                return

    def _stop_and_read(self) -> None:
        """Stop by name and read the state, which is kept at once: a failed unit is forgotten
        after the read, and a later read would find it gone and call it ended."""
        world, unit = self._world, boundary.unit_of(self._name)
        self._stop_sent = True
        with contextlib.suppress(OSError):
            world.boundary.stop(unit)
        try:
            properties = world.boundary.show(unit, boundary.PROPERTIES)
        except OSError:
            self._properties, self._looked = None, True
            return
        self._properties, self._looked = properties, True
        self._seen_to_exist = self._seen_to_exist or boundary.shows_a_start(properties)
        if properties.get("ActiveState") == "failed":
            with contextlib.suppress(OSError):
                world.boundary.forget(unit)
