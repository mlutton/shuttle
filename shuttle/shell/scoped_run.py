"""A thing run in a scope of its own: begun, always stopped by name, seen empty, and why it ended
read from the scope.

This is the one place that stops a scope and reads its state. A caller builds the command
with the argv builders of `shuttle.core.boundary` (and the box's reach, as data, where it has a
box), starts it through `begin`, waits in its own way and asks `finish` what the scope showed.
The module returns facts and decides nothing: what an unconfirmed stop means, what a limit means
for a gate, a call or a freeze, and the wording of every result are the caller's. It names no
place and reads none.

`finish` is safe to call twice: the first answer is kept, and the state read after the stop is
kept as soon as it is read, because a scope that failed is forgotten by that read and cannot be
read again.
"""

import contextlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, TypeVar

from shuttle.core import boundary
from shuttle.core.shapes import Operations

T = TypeVar("T")


@dataclass(frozen=True)
class Ended:
    """What was seen of a scope after `finish`; no decision is held here."""

    start_reported: bool | None  # what the scope's report said of the start; None: no reader given
    stop_sent: bool  # the stop by name was sent (the manager's answer to it is not a fact here)
    empty: bool  # the scope was seen settled; a state that could not be read is never empty
    why: str  # `boundary.why_ended` of the state read after the stop
    returncode: int | None  # the process's exit status when one was read, else None
    seconds: float  # from the making of the Scope to the end of `finish`
    report: str  # what the process wrote to its report, read once; "" when there was none


class Scope:
    """One scope: made with its name, started by `begin` (or `begin_blocking`), ended by `finish`."""

    def __init__(
        self,
        world: Operations,
        name: str,
        *,
        capped: bool = False,
        start_reported: Callable[[str], bool] | None = None,
        # TEMPORARY SWITCH, to be removed: it preserves what a gate does today. A gate's scope is
        # stopped only when its report says it started, because a start that was not reported
        # may not have made a scope of this run (the name could be another's); the commit that
        # added it (b072a8f) gives that as its reason. Every other site stops always. The
        # switch also holds back the stop `begin` makes after a failed start, since a start that
        # failed reported nothing. Removing it makes the stop unconditional.
        stop_only_if_the_start_was_reported: bool = False,
        # TEMPORARY SWITCH, to be removed: it preserves what the instruction call does today.
        # Only the instruction call reads a capped scope until it settles before stopping it
        # (so a stop cannot replace the manager's verdict on a kill with a success); the setup
        # and closing calls are capped too and do not, and no reason is recorded for that.
        # Removing it makes every capped scope settle.
        settle_a_capped_scope: bool = False,
        process: Any = None,
    ) -> None:
        """`capped`: the scope was started with a memory cap (`why_ended` reads that).
        `start_reported`: says whether the report text shows the start; needed by the switch.
        `process`: the process of a scope some earlier step began (see `finish`)."""
        if stop_only_if_the_start_was_reported and start_reported is None:
            raise ValueError("a stop that waits for the start's report needs a reader of it")
        self._world = world
        self.name = name
        self.process = process
        self._capped = capped
        self._start_reported = start_reported
        self._only_if_reported = stop_only_if_the_start_was_reported
        self._settle = settle_a_capped_scope
        self._made_at = world.clock.now()
        self._looked = False  # the state after the stop has been read (or could not be)
        self._properties: Mapping[str, str] | None = None
        self._stop_sent = False
        self._ended: Ended | None = None

    def begin(self, launch: Callable[[int], T]) -> T:
        """Start a process that reports on a descriptor `launch` is given, and return what
        `launch` returns: the process, which `process` then holds.

        Whatever goes wrong between the start and the hand-back, a signal turned into an
        exception included, the scope is stopped by name and the exception goes on."""
        report = self._world.processes.open_report()
        launched = self._begun(lambda: launch(report))
        self.process = launched
        return launched

    def begin_blocking(self, launch: Callable[[], T]) -> T:
        """Run one operation that returns only when the thing in the scope is done (it has no
        process to wait on and no report) and return its answer; stopped as `begin` stops."""
        return self._begun(launch)

    def _begun(self, launch: Callable[[], T]) -> T:
        try:
            return launch()
        except BaseException:
            if not self._only_if_reported:
                # a failure of the stop itself must not hide the one being handled
                with contextlib.suppress(Exception):
                    self._stop_and_read()
            raise

    def finish(self, *, exited_by_itself: bool = False) -> Ended:
        """Stop the scope by name, read it, and say what was seen. A second call returns the
        first answer. `exited_by_itself`: the caller's wait saw the process exit (rather than a
        signal), which is when a capped scope is settled first."""
        if self._ended is not None:
            return self._ended
        world, process = self._world, self.process
        report: str | None = None
        if self._only_if_reported:
            report = "" if process is None else world.processes.read_report(process)
        if not self._looked and not (self._only_if_reported and not self._reported(report)):
            if self._settle and self._capped and exited_by_itself:
                self._let_it_settle()
            self._stop_and_read()
        code = None
        if process is not None:
            code = world.processes.wait(process, boundary.GRACE_SECONDS)
            if report is None:
                report = world.processes.read_report(process)  # once; it closes the report
        report = report or ""
        properties = self._properties
        self._ended = Ended(
            None if self._start_reported is None else self._reported(report),
            self._stop_sent,
            boundary.scope_is_empty(properties),
            boundary.why_ended(properties, self._capped),
            code,
            world.clock.now() - self._made_at,
            report,
        )
        return self._ended

    def _reported(self, report: str | None) -> bool:
        return self._start_reported is not None and self._start_reported(report or "")

    def _let_it_settle(self) -> None:
        """Read the scope until it has ended or the bound is reached; nothing is changed. The
        manager ends a scope itself when its last process has gone, with the kill for a cap as
        its result."""
        unit = boundary.unit_of(self.name)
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
        world, unit = self._world, boundary.unit_of(self.name)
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
