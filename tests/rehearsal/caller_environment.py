"""Build the environment passed to Shuttle by a process test."""

from collections.abc import Mapping
from os import pathsep

# The two bus settings locate the existing systemd user manager from a disposable home.
# Coverage uses its process config to start measurement again after exec.
RUNTIME_NAMES = ("PATH", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "COVERAGE_PROCESS_CONFIG")


def caller_environment(
    launcher: Mapping[str, str],
    home: str,
    temporary: str,
    path_first: str | None = None,
    overrides: Mapping[str, str] | None = None,
) -> dict[str, str]:
    child = {name: launcher[name] for name in RUNTIME_NAMES if name in launcher}
    child.update(HOME=home, TMPDIR=temporary)
    if path_first:
        path = child.get("PATH")
        child["PATH"] = pathsep.join((path_first, path)) if path else path_first
    if overrides is not None:
        child.update(overrides)
    return child
