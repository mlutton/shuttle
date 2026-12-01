"""The scopes of one run: each begun, always stopped by name, seen empty, and why it ended read
from the scope.

This is the one place that makes the name of a scope tied to the run's part (the memory-cap
trial's scope is named in the world adapter, and carries no part), stops a scope and reads its
state.

A run makes one `Scopes` as soon as it has its identity (the request id and the run's part) and
keeps it in its state, so every scope the run makes is in one record. A site asks it to `begin` a scope of a kind
(and, for a gate, its position in the list) and is given an identifier; it never supplies a name.
What is run is handed to `start` as data: a `GateRun` or a `FreezeRun` (`shuttle.core.scope_runs`).
The module builds the command of the scope from it with `scope_command` and itself makes the
calls that start it, a gate's with `processes.start` and a freeze's with `git.freeze`, each at the
position it always had: the gate's report is opened and the freeze's place resolved after the
clock was read and before the start. Temporary, until the calls that start a tool in the box
(the instruction, setup and closing calls) are runs too: those sites still hand `start` a `launch`
function, given the scope's name, that builds the command and makes the start itself, and `begin`
still takes their `capped` and `start_reported` (the gate site passes `start_reported` too, for
the gate's own start line). `start` takes a function for the scopes of those calls only, never for
a gate's or a freeze's. The site waits in its own way and asks `finish`,
with the identifier, what the scope showed.

The module returns facts and decides nothing: what an unconfirmed stop means, what a limit means
for a gate, a call or a freeze, and the wording of every result are the caller's. It names no
place and reads none.

`finish` stops only a scope this object began for this run. Anything else (an identifier of another
run's `Scopes`, a string, None, a stand-in) is a programming error, not a state of the world: it is
refused with `NotThisRunsScope` before any call is made to the world, so nothing is stopped. So is
using the calls out of order, with `OutOfOrder`: a second `begin` of one kind and position, a
second `start` of one scope, or a `start` after its `finish`. A run of the wrong kind for the
scope (a gate's run for a freeze's scope, or any run for a scope of a kind that has none) is
refused with `WrongRun`, before any call is made to the world.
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
the start report (what a site's `start_reported` reads from the report), or a read of the unit
that found it loaded or active. With no such witness the reason the scope ended reads
`never_started`. A site that gave no way to tell, whose report could not be read, or whose launch
is one command run to its end that returned (a freeze: its answer cannot tell git failing from a
scope never made) is not told it never started: a witness that was not looked for, or that cannot
be had, is not an absence. A launch of that kind that could not be started did not start.
"""

import contextlib
import dataclasses
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, TypeVar, overload

from shuttle.core import boundary, scope_names
from shuttle.core.scope_runs import FreezeRun, GateRun, scope_command
from shuttle.core.shapes import FreezeAnswer, Operations, Process

T = TypeVar("T")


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
    """A run was handed to `start` that its scope's kind does not take: a gate's run is for a gate
    scope and a freeze's for a freeze scope or a setup freeze scope. Nor does a run come with
    `a_process`, which its type already says."""


# The kind of scope each kind of run is started in.
_KINDS_OF = {GateRun: ("gate",), FreezeRun: ("freeze", "setup_freeze")}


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

    start_reported: bool | None  # what the scope's report said of the start; None: no reader given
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

    def __init__(self, world: Operations, request_id: str, run_part: str) -> None:
        self._world = world
        self._request_id = request_id
        self._run_part = run_part
        # Keyed by the identifier's own object, not by what it equals: a stand-in that compares
        # equal to an issued identifier is not one.
        self._issued: dict[int, tuple[ScopeId, _OneScope]] = {}
        self._names: set[str] = set()

    def begin(
        self,
        kind: scope_names.ScopeKind,
        *,
        position: int | None = None,
        capped: bool = False,
        start_reported: Callable[[str], bool] | None = None,
    ) -> ScopeId:
        """Make a scope of this run, of `kind` (and `position`, for a gate), and return its
        identifier. Nothing is asked of the world. `capped`: the scope will be started with a
        memory cap (`why_ended` reads that, and a capped scope whose process exited by itself is
        settled before the stop). `start_reported`: says whether the report text shows the start,
        which `Ended.start_reported` then tells and which is a witness of the start (the caller
        decides what a start that was not reported means). A kind or position `scope_name` refuses is a
        ValueError, and one this object already began is `OutOfOrder`."""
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
            _OneScope(
                self._world,
                name,
                kind,
                capped,
                start_reported,
            ),
        )
        return identifier

    @overload
    def start(self, scope: ScopeId, run: GateRun) -> Process: ...

    @overload
    def start(self, scope: ScopeId, run: FreezeRun) -> FreezeAnswer: ...

    @overload
    def start(self, scope: ScopeId, run: Callable[[str], T], *, a_process: bool = True) -> T: ...

    def start(self, scope: ScopeId, run: Any, *, a_process: bool | None = None) -> Any:
        """Start the thing the scope is for and return what the start gives.

        A `GateRun` starts the gate: the report is opened, the command built and `processes.start`
        called, and the process is returned, which the scope holds and `finish` waits for and
        reads the report of. A `FreezeRun` resolves the place, builds the command and calls
        `git.freeze`, which returns only when the freeze is done: its answer is the caller's.
        That it returned is no witness of the start: what it returns cannot tell a command that
        failed from a scope that was never made. A run whose kind the scope does not take is
        `WrongRun`, before the world is asked anything.

        Temporary, until the calls that start a tool in the box are runs: for the scope of one of
        those calls (kinds `executor`, `setup` and `closing`) a function (`launch`) is given the
        scope's name, starts the thing and returns what it returns. For a gate's, a freeze's or a
        setup freeze's scope a function is `WrongRun`, as is any other value that is not a run.
        With `a_process` (the default) the function returns the process (the caller opens the
        report: a failure to open it is the caller's, before anything started); without it the
        function is one operation that returns only when the thing is done. `a_process` is for a function only, a run being its own word on it.

        For a scope of kind `executor` the two reads of the clock that stamp its start are made
        here, after the clock was read for the scope and before anything is started, and are given
        by `start_times`.

        Whatever goes wrong in the start, a signal turned into an exception included, the scope
        is stopped by name and the exception goes on. If that stop or its read fails too, the
        scope reads as not seen empty from then on; the exception that goes on is the first."""
        one = self._of(scope)
        if isinstance(run, GateRun | FreezeRun):
            if type(run) not in _KINDS_OF or scope.kind not in _KINDS_OF[type(run)]:
                raise WrongRun(
                    f"{type(run).__name__} is not run in a scope of kind {scope.kind!r}; nothing "
                    "was asked of the world"
                )
            if a_process is not None:
                raise WrongRun(f"{type(run).__name__} says by its type whether it is a process")
        elif not callable(run):
            raise WrongRun(f"{run!r} is not a run, and not a function to start one with")
        elif scope.kind in ("gate", "freeze", "setup_freeze"):
            raise WrongRun(
                f"a scope of kind {scope.kind!r} is started with its run, not with a function; "
                "nothing was asked of the world"
            )
        return one.start(run, True if a_process is None else a_process)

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
        name: str,
        kind: scope_names.ScopeKind,
        capped: bool,
        start_reported: Callable[[str], bool] | None,
    ) -> None:
        self._world = world
        self._name = name
        self._kind = kind
        self._started_at: str | None = None  # the executor's stamp, read at its start
        self._clock_start: float | None = None
        self._process: Any = None
        self._capped = capped
        self._start_reported = start_reported
        self._a_process: bool | None = None  # what `start` was told; None before it
        self._launch_returned = False
        self._seen_to_exist = False  # a read found the unit loaded or active
        self._began_at: float | None = None
        self._started = False
        self._looked = False  # the state after the stop has been read (or could not be)
        self._properties: Mapping[str, str] | None = None
        self._stop_sent = False
        self._ended: Ended | None = None

    def start(self, run: Any, a_process: bool) -> Any:
        if self._started or self._looked or self._ended is not None:
            raise OutOfOrder(
                "the scope was already started or finished; a scope is started once, and not "
                "after it was finished"
            )
        self._started = True
        self._a_process = a_process
        if isinstance(run, FreezeRun):
            self._a_process = False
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

    def _launch(self, run: Any) -> Any:
        """The world calls that start the thing, in the order the sites made them: the gate's
        report is opened and the freeze's place resolved here, after the clock was read."""
        world = self._world
        if isinstance(run, GateRun):
            report = world.processes.open_report()
            argv = scope_command(self._name, dataclasses.replace(run, report=report))
            return world.processes.start(argv, run.environment, report)
        if isinstance(run, FreezeRun):
            resolved = world.boundary.resolve(run.place)
            argv = scope_command(self._name, dataclasses.replace(run, place=resolved))
            return world.git.freeze(argv, run.environment)
        return run(self._name)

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
