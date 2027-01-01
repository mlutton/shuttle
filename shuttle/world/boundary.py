"""The boundary's scope: the real set, through systemctl."""

import contextlib
import os
import signal
import subprocess
import uuid
from collections.abc import Mapping, Sequence

from shuttle.core.shapes import BoundaryOperations

# A systemctl that does not answer in this long is not answering.
_ANSWER_SECONDS = 30


def _systemctl(*arguments: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["systemctl", "--user", *arguments],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=_ANSWER_SECONDS,
        )
    except subprocess.SubprocessError as error:
        raise OSError(f"systemctl did not answer ({type(error).__name__})") from error


def show(unit: str, properties: Sequence[str]) -> Mapping[str, str]:
    done = _systemctl("show", "-p", ",".join(properties), "--", unit)
    if done.returncode != 0:
        raise OSError(f"systemctl show failed with status {done.returncode}")
    found: dict[str, str] = {}
    for line in done.stdout.splitlines():
        name, separator, value = line.partition("=")
        if separator:
            found[name] = value
    return found


def stop(unit: str) -> None:
    _systemctl("stop", "--", unit)  # a unit already gone is a stop that has nothing to do


def forget(unit: str) -> None:
    _systemctl("reset-failed", "--", unit)


def list_units(pattern: str) -> Mapping[str, str]:
    done = _systemctl("list-units", "--all", "--plain", "--no-legend", "--full", "--", pattern)
    if done.returncode != 0:
        raise OSError(f"systemctl list-units failed with status {done.returncode}")
    found: dict[str, str] = {}
    for line in done.stdout.splitlines():
        columns = line.split()  # unit, load, active, sub, description
        if len(columns) >= 3:
            found[columns[0]] = columns[2]
    return found


def resolve(path: str) -> str:
    return os.path.realpath(path)


# What the trial scope runs: it finds its own cgroup (the line of /proc/self/cgroup that starts
# with 0::, the only kind there is on the unified hierarchy) and prints the two files that say
# what the cgroup is held to. On a machine where the memory controller is not there for a user
# scope the files are missing, or say "max", whatever the scope was asked for.
_READ_THE_CAP = (
    'p=$(sed -n "s/^0:://p" /proc/self/cgroup) || exit 1; '
    'cat "/sys/fs/cgroup$p/memory.max" "/sys/fs/cgroup$p/memory.swap.max"'
)


# The same text as `SCOPE_TOOL_NO_EXPAND` in `shuttle/core/boundary.py`, which the world may not
# import; a test holds the two equal. It makes the `$p` and `$(...)` of the script above (what
# `_READ_THE_CAP` runs) the shell's own.
SCOPE_TOOL_NO_EXPAND = "--expand-environment=no"


def try_memory_cap(
    memory_max: int, swap_max: int, timeout: float = _ANSWER_SECONDS
) -> tuple[str, str]:
    unit = f"shuttle-probe-{uuid.uuid4().hex}"
    try:
        done = subprocess.run(
            [
                "systemd-run",
                "--user",
                "--scope",
                "--quiet",
                f"--unit={unit}",
                SCOPE_TOOL_NO_EXPAND,
                "-p",
                f"MemoryMax={memory_max}",
                "-p",
                f"MemorySwapMax={swap_max}",
                "--",
                "sh",
                "-c",
                _READ_THE_CAP,
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (subprocess.SubprocessError, UnicodeDecodeError) as error:
        raise OSError(f"the trial scope did not answer ({type(error).__name__})") from error
    finally:
        # On every path out nothing of this call is left: a scope still running (the tool was
        # killed after making it) is stopped, and a failed one stays loaded until it is reset.
        # Both are no-ops for a scope that is already gone.
        with contextlib.suppress(OSError):  # not answering: the caller is told by what follows
            stop(f"{unit}.scope")
        with contextlib.suppress(OSError):
            forget(f"{unit}.scope")
    lines = done.stdout.split()
    if done.returncode != 0 or len(lines) != 2:
        raise OSError(f"the trial scope could not read its limits (status {done.returncode})")
    return lines[0], lines[1]


def try_strict_box(arguments: Sequence[str], timeout: float = _ANSWER_SECONDS) -> int:
    # no pipe is kept open, so a process left holding one cannot hold the wait past its limit
    process = subprocess.Popen(
        ["bwrap", *arguments],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        return process.wait(timeout)
    except subprocess.TimeoutExpired as error:
        raise OSError(f"the trial box did not answer ({type(error).__name__})") from error
    finally:
        if process.returncode is None:
            # The whole group: --die-with-parent does not end what bwrap started on every machine.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()


BOUNDARY = BoundaryOperations(
    show=show,
    stop=stop,
    forget=forget,
    list_units=list_units,
    resolve=resolve,
    try_memory_cap=try_memory_cap,
    try_strict_box=try_strict_box,
)
