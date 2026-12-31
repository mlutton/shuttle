"""Looking at the place the document names: the one place the shell gathers its facts."""

from collections.abc import Callable, Mapping

from shuttle.core import place
from shuttle.core.shapes import (
    Document,
    GitOperations,
    LookedPlace,
    Operations,
    PlaceFacts,
    Repository,
)


def reference_write_environment(
    git: GitOperations,
    repository: Repository,
    environment: Mapping[str, str],
    seconds_left: Callable[[], float],
) -> dict[str, str]:
    """Both git folders can bring different settings into view, so both contribute names."""
    where = repository["work_tree"]
    names = git.configured_hooks(where, environment, seconds_left())
    common = {**environment, "GIT_DIR": repository["common_dir"]}
    names_from_common = git.configured_hooks(where, common, seconds_left())
    return place.without_hooks(environment, names + names_from_common)


def _nothing_read(exists: bool, is_checkout: bool) -> PlaceFacts:
    """The facts of a place of which no commit and no file was read."""
    return {
        "exists": exists,
        "is_checkout": is_checkout,
        "head": None,
        "unclean": [],
        "nested": [],
        "filtered": [],
        "attributes_missing": [],
        "submodule_entries": [],
        "tracked_paths": [],
    }


def look(world: Operations, raw: Document) -> LookedPlace | None:
    """The place's facts, or None when the document names no place that can be looked at.

    The path is made absolute, with links resolved, as the box binds it. Looking changes
    nothing in the place, not even its index; git is given nothing of the caller's configuration.
    A repository that could be moved from inside the place is found first, and nothing more is
    asked of it: reading its commits or its files could run what is written there.
    """
    path = raw.get("place")
    if not isinstance(path, str) or not place.usable_place(path):
        return None
    at = world.boundary.resolve(path)
    environment = place.git_environment(world.environment.read_variable("PATH"))
    try:
        git_link = world.files.look_at(f"{at.rstrip('/')}/.git")[0] == "link"
    except OSError:  # the place is not a folder, or cannot be entered: git is not asked
        facts = _nothing_read(exists=world.files.is_folder(at), is_checkout=False)
        return {**facts, "at": at, "git_link": False, "git_folders": []}
    git_folders = [] if git_link else world.git.git_folders(at, environment)
    if place.movable_repository(at, git_link, git_folders):
        facts = _nothing_read(exists=True, is_checkout=True)
    else:
        facts = world.git.look_at_place(at, environment, place.PLAIN_MODES)
    return {**facts, "at": at, "git_link": git_link, "git_folders": git_folders}
