"""Looking at the place the document names: the one place the shell gathers its facts."""

from shuttle.core import place
from shuttle.core.shapes import Document, LookedPlace, Operations, PlaceFacts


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
    git_link = world.files.look_at(f"{at.rstrip('/')}/.git")[0] == "link"
    git_folders = [] if git_link else world.git.git_folders(at, environment)
    facts: PlaceFacts
    if place.movable_repository(at, git_link, git_folders):
        facts = {
            "exists": True,
            "is_checkout": True,
            "head": None,
            "unclean": [],
            "nested": [],
            "filtered": [],
        }
    else:
        facts = world.git.look_at_place(at, environment)
    return {**facts, "at": at, "git_link": git_link, "git_folders": git_folders}
