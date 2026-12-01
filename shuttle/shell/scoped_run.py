"""The scopes of one run: each begun, always stopped by name, seen empty, and why it ended read
from the scope.

This is the one place that makes the name of a scope tied to the run's part (the memory-cap
trial's scope is named in the world adapter, and carries no part), stops a scope and reads its
state.

A run makes one `Scopes` as soon as it has its identity (the request id and the run's part) and
keeps it in its state, so every scope the run makes is in one record. A site asks it to `begin` a scope of a kind
(and, for a gate, its position in the list) and is given an identifier; it never supplies a name.
The command of the scope is built with the argv builders of `shuttle.core` inside the `launch` the
site hands to `start`, which is given the scope's name for that. The site waits in its own way and
asks `finish`, with the identifier, what the scope showed.

The module returns facts and decides nothing: what an unconfirmed stop means, what a limit means
for a gate, a call or a freeze, and the wording of every result are the caller's. It names no
place and reads none.

`finish` stops only a scope this object began for this run. Anything else (an identifier of another
run's `Scopes`, a string, None, a stand-in) is a programming error, not a state of the world: it is
refused with `NotThisRunsScope` before any call is made to the world, so nothing is stopped. So is
using the calls out of order, with `OutOfOrder`: a second `begin` of one kind and position, a
second `start` of one scope, or a `start` after its `finish`.
`finish` is safe to call twice: the first answer is kept, and the state read after the stop is kept
as soon as it is read, because a scope that failed is forgotten by that read and cannot be read
again.
"""

import contextlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, TypeVar

from shuttle.core import boundary, scope_names
from shuttle.core.shapes import Operations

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
    # replaces the other. What the stop's read showed is in the other fields all the same; what
    # was not read is None or "". What a failure means for its step is the caller's to decide,
    # but a caller that looks at one error must not drop one that is not an `Exception` (an
    # interrupt or an exit), whichever read it came from: `late_read_error` gives it first.
    # It raises it, after it has written what the stop's read showed. The one case that stays
    # by design: a caller that makes its `finish` in a `finally`, with another exception already
    # on its way, lets that one go on and drops the late error.
    wait_error: BaseException | None
    report_error: BaseException | None
    # What the read of the clock for `seconds` raised, made after the answer above was complete,
    # so it never changes what the stop showed. It is a fact for the caller that uses `seconds`
    # (`the_seconds` raises it); a caller that does not use them (the instruction call's stop step,
    # the run's clean-up, which never read the clock) does not look at it.
    clock_error: BaseException | None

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
        # TEMPORARY SWITCH, to be removed: it preserves what the instruction call does today.
        # Only the instruction call reads a capped scope until it settles before stopping it
        # (so a stop cannot replace the manager's verdict on a kill with a success); the setup
        # and closing calls are capped too and do not, and no reason is recorded for that. Every
        # caller that waits and is capped passes `exited_by_itself` to `finish` (the setup, closing
        # and instruction calls; a gate is never capped), so removing the switch makes those
        # settle and nothing else differs. The run's clean-up does not know how the process
        # ended and passes nothing: a capped scope that only the clean-up finishes is not settled,
        # with or without the switch.
        settle_a_capped_scope: bool = False,
    ) -> ScopeId:
        """Make a scope of this run, of `kind` (and `position`, for a gate), and return its
        identifier. Nothing is asked of the world. `capped`: the scope will be started with a
        memory cap (`why_ended` reads that). `start_reported`: says whether the report text shows
        the start, which `Ended.start_reported` then tells (the caller decides what a start that
        was not reported means). A kind or position `scope_name` refuses is a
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
                capped,
                start_reported,
                settle_a_capped_scope,
            ),
        )
        return identifier

    def start(self, scope: ScopeId, launch: Callable[[str], T], *, a_process: bool = True) -> T:
        """Run `launch`, which is given the scope's name and starts the thing, and return what it
        returns. With `a_process` that is the process, which the scope then holds and `finish`
        waits for and reads the report of (the caller opens the report: a failure to open it is
        the caller's, before anything started). Without it `launch` is one operation that returns
        only when the thing is done, and its answer is the caller's.

        Whatever goes wrong inside `launch`, a signal turned into an exception included, the
        scope is stopped by name and the exception goes on. If that stop or its read fails too, the scope reads as not seen empty from then
        on; the exception that goes on is the first."""
        return self._of(scope).start(launch, a_process)

    def finish(self, scope: ScopeId, *, exited_by_itself: bool = False) -> Ended:
        """Stop the scope by name, read it, and say what was seen. A second call returns the
        first answer. `exited_by_itself`: the caller's wait saw the process exit (rather than a
        signal), which is when a capped scope is settled first. It does not raise for a failed read
        of the exit status or the report after the stop, whatever its type (see
        `Ended.late_read_error`). Anything but an identifier this object issued is refused
        (`NotThisRunsScope`) before the world is asked anything."""
        return self._of(scope).finish(exited_by_itself)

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
        capped: bool,
        start_reported: Callable[[str], bool] | None,
        settle: bool,
    ) -> None:
        self._world = world
        self._name = name
        self._process: Any = None
        self._capped = capped
        self._start_reported = start_reported
        self._settle = settle
        self._began_at: float | None = None
        self._started = False
        self._looked = False  # the state after the stop has been read (or could not be)
        self._properties: Mapping[str, str] | None = None
        self._stop_sent = False
        self._ended: Ended | None = None

    def start(self, launch: Callable[[str], T], a_process: bool) -> T:
        if self._started or self._looked or self._ended is not None:
            raise OutOfOrder(
                "the scope was already started or finished; a scope is started once, and not "
                "after it was finished"
            )
        self._started = True
        self._began_at = self._world.clock.now()
        try:
            launched = launch(self._name)
        except BaseException:
            try:
                self._stop_and_read()
            except Exception:
                # a failure of the stop itself must not hide the one being handled, and a
                # scope that could not be read is never later read as empty
                self._properties, self._looked = None, True
            raise
        if a_process:
            self._process = launched
        return launched

    def finish(self, exited_by_itself: bool) -> Ended:
        if self._ended is not None:
            return self._ended
        world, process = self._world, self._process
        if not self._looked:
            if self._settle and self._capped and exited_by_itself:
                self._let_it_settle()
            self._stop_and_read()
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
        self._ended = Ended(
            None if self._start_reported is None else self._reported(report),
            self._stop_sent,
            boundary.scope_is_empty(properties),
            boundary.why_ended(properties, self._capped),
            code,
            seconds,
            report,
            wait_error,
            report_error,
            clock_error,
        )
        return self._ended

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
        if properties.get("ActiveState") == "failed":
            with contextlib.suppress(OSError):
                world.boundary.forget(unit)
