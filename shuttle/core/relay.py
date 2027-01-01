"""The endpoint setting and the command that starts its host listener."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from shuttle.core.shapes import Settings

Endpoint = tuple[str, int]
_HOST = r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}"
_PORT = r"(?:102[4-9]|10[3-9][0-9]|1[1-9][0-9]{2}|[2-9][0-9]{3}|[1-5][0-9]{4}|6[0-4][0-9]{3}|65[0-4][0-9]{2}|655[0-2][0-9]|6553[0-5])"
_ADDRESS = re.compile(rf"({_HOST}):({_PORT})")
PATTERN = rf"^{_ADDRESS.pattern}(?![\s\S])"
SOCKET = "endpoint.sock"
CONNECT_SECONDS = 5
# After one direction closes, `socat` drops what has not arrived from the other within half a
# second unless told to wait longer, and a server may answer long after its caller stopped
# sending. This is above any time limit, so the run's end is what ends the wait.
HALF_CLOSE_SECONDS = 10**9
READY_ATTEMPTS = 160
READY_PAUSE_SECONDS = 0.025


@dataclass(frozen=True)
class Relay:
    endpoint: Endpoint
    socat: str
    python: str
    setpriv: str


def parse(value: object) -> Endpoint | None:
    if not isinstance(value, str) or (match := _ADDRESS.fullmatch(value)) is None:
        return None
    host, port_text = match.groups()
    return host, int(port_text)


def endpoint(settings: Settings) -> Endpoint | None:
    return parse(settings.get("endpoint"))


def settings_refusal(settings: Settings) -> tuple[str, str] | None:
    if "endpoint" in settings and endpoint(settings) is None:
        return (
            "missing_setting",
            "setting 'endpoint' must be a host and TCP port from 1024 to 65535",
        )
    return None


def folder(area: str) -> str:
    return area + "/relay"


# Python's startup can coerce the locale and change the ignored signals.
EXEC_ENVIRONMENT = """
def original_environment():
    with open("/proc/self/environ", "rb") as stream:
        return dict(item.split(b"=", 1) for item in stream.read().split(b"\\0") if item)

def restore_exec_signals():
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
"""

_HOST_LAUNCHER = (
    """
import os
import signal
import subprocess
import sys
import time
"""
    + EXEC_ENVIRONMENT
    + """
def listening(pid, name):
    with open("/proc/net/unix", encoding="ascii", errors="replace") as table:
        next(table)
        sockets = set()
        for line in table:
            fields = line.split(maxsplit=7)
            if len(fields) == 8 and fields[3:6] == ["00010000", "0001", "01"]:
                if fields[7].rstrip("\\n") == name:
                    sockets.add(f"socket:[{fields[6]}]")
    if not sockets:
        return False
    try:
        with os.scandir(f"/proc/{pid}/fd") as descriptors:
            for descriptor in descriptors:
                try:
                    if os.readlink(descriptor.path) in sockets:
                        return True
                except FileNotFoundError:
                    continue
    except FileNotFoundError:
        return False
    return False

def launch():
    parent, folder, attempts, pause, sock, python, setpriv, guard, count, *args = sys.argv[1:]
    listener, box = args[: int(count)], args[int(count) :]
    if os.getppid() != int(parent):
        return
    child = subprocess.Popen(
        [setpriv, "--pdeathsig", "KILL", python, "-I", "-S", "-B", "-c", guard,
         str(os.getpid()), *listener],
        cwd=folder,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=original_environment(),
    )
    for _ in range(int(attempts)):
        if child.poll() is not None:
            return
        if listening(child.pid, sock):
            restore_exec_signals()
            os.execvpe(box[0], box, original_environment())
        time.sleep(float(pause))
    os._exit(1)

try:
    launch()
except BaseException:
    pass
os._exit(1)
"""
)


# The parent can die while the child is still installing its parent-death signal. The signal
# reaches the listener only, not the handler it forks for each connection, so a watcher ends the
# listener's whole process group when the box goes.
_HOST_LISTENER = (
    """
import os
import select
import signal
import sys
"""
    + EXEC_ENVIRONMENT
    + """
try:
    parent, *listener = sys.argv[1:]
    os.setsid()
    box = os.pidfd_open(int(parent))
    if os.getppid() == int(parent):
        if not os.fork():
            gone = select.poll()
            gone.register(box, select.POLLIN)
            gone.poll()
            os.killpg(0, signal.SIGKILL)
        restore_exec_signals()
        os.execve(listener[0], listener, original_environment())
except BaseException:
    pass
os._exit(1)
"""
)


def host_command(relay: Relay, area: str, parent_pid: int, box: Sequence[str]) -> list[str]:
    host, port = relay.endpoint
    listener = [
        relay.socat,
        "-t",
        str(HALF_CLOSE_SECONDS),
        f"UNIX-LISTEN:{SOCKET},fork",
        f"TCP4:{host}:{port},connect-timeout={CONNECT_SECONDS}",
    ]
    return [
        relay.setpriv,
        "--pdeathsig",
        "KILL",
        relay.python,
        "-I",
        "-S",
        "-B",
        "-c",
        _HOST_LAUNCHER,
        str(parent_pid),
        folder(area),
        str(READY_ATTEMPTS),
        str(READY_PAUSE_SECONDS),
        SOCKET,
        relay.python,
        relay.setpriv,
        _HOST_LISTENER,
        str(len(listener)),
        *listener,
        *box,
    ]


def box_listener(relay: Relay) -> tuple[str, ...]:
    _, port = relay.endpoint
    return (
        relay.socat,
        "-t",
        str(HALF_CLOSE_SECONDS),
        f"TCP4-LISTEN:{port},bind=127.0.0.1,reuseaddr,fork",
        f"UNIX-CONNECT:{SOCKET}",
    )
