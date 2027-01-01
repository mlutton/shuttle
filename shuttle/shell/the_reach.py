"""What the shell finds of the box's reach.

The record every box is built from, made before any executor, and the paths the executor driver's
check judges the program against are both found here, so the two are found the same way.
"""

from collections.abc import Mapping
from typing import Any

from shuttle.core import boundary, decisions, refusals
from shuttle.core import place as git_place
from shuttle.core import run_area as run_area_decisions
from shuttle.core.shapes import Operations, RecordedReach, Repository


def resolver_file(world: Operations) -> str | None:
    """The file `/etc/resolv.conf` leads to, when it leads to one that is there (the box shows
    what the core decides to; this is only the fact)."""
    target = world.boundary.resolve("/etc/resolv.conf")
    if world.files.exists(target) and not world.files.is_folder(target):
        return target
    return None


def account_folders(world: Operations) -> tuple[str, str | None]:
    """The user's runtime folder (the box hides it, with the systemd and D-Bus sockets in it)
    and home folder, resolved, as the system gives them for this user. Never from the caller's
    environment: a caller that misnames a variable must not be able to switch a refusal off."""
    home = world.identity.home_folder()
    return (
        world.boundary.resolve(world.identity.runtime_folder()),
        world.boundary.resolve(home) if home else None,
    )


def record(
    world: Operations,
    raw: Mapping[str, Any],
    repository: Repository,
    run_area: str,
    records_location: str,
) -> RecordedReach:
    """The paths every box of the run is built from, resolved once, before any executor exists."""
    seen = shown(world, raw, repository)
    if seen is None:
        raise RuntimeError("no place: the document was not checked")
    area = world.boundary.resolve(run_area)
    return {
        **seen,
        "area": area,
        "home": run_area_decisions.home_path(area),
        "tmp": run_area_decisions.tmp_path(area),
        "records": world.boundary.resolve(records_location),
        "strict_box": decisions.asks_strict_box(raw),
    }


def shown(
    world: Operations, raw: Mapping[str, Any], repository: Repository | None = None
) -> boundary.Shown | None:
    """The paths the document's reach shows, each resolved as the box binds it; None when the
    document names no place (the input check refuses it). A box is given the `repository`
    recorded before any executor; only a look made before one exists asks the place."""
    place = raw.get("place")
    if not isinstance(place, str):
        return None
    resolve = world.boundary.resolve
    resolved = resolve(place)
    if repository is None:
        environment = git_place.git_environment(world.environment.read_variable("PATH"))
        git_folders = world.git.git_folders(resolved, environment)
    else:
        git_folders = list(dict.fromkeys([repository["git_dir"], repository["common_dir"]]))
    return {
        "place": resolved,
        "references": [
            resolve(r["path"])
            for r in raw.get("references", [])
            if isinstance(r, dict) and isinstance(r.get("path"), str)
        ],
        "visible": [resolve(path) for path in refusals.visible_paths(raw.get("reach"))],
        "git_folders": git_folders,
        "resolver": resolver_file(world),
    }
