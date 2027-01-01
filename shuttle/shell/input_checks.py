"""The input checks that need facts from the world: kinds, references, the statement location,
the reach.

Each fact is gathered here and handed to a pure check in shuttle.core.refusals; this module decides
nothing. `run_input_checks` returns every check's answer, in order, for the run (which records the
first) and for the check form (which lists them all).
"""

import hashlib
from typing import Any

from shuttle.core import boundary, delivery, place, refusals
from shuttle.core.refusals import Found
from shuttle.core.shapes import Document, LookedPlace, Operations, VisibleLook
from shuttle.shell import kinds, the_paths, the_place, the_reach


def _found_references(world: Operations, references: list[Document]) -> dict[str, dict[str, Any]]:
    """The hash and size of each reference's file, {"folder": True} for a folder; a reference
    that cannot be read is left out."""
    found: dict[str, dict[str, Any]] = {}
    for reference in references:
        try:
            data = world.files.read(reference["path"])
        except IsADirectoryError:
            found[reference["name"]] = {"folder": True}
            continue
        except OSError:
            continue
        found[reference["name"]] = {"hash": hashlib.sha256(data).hexdigest(), "size": len(data)}
    return found


def _kind_checks(world: Operations, raw: Document) -> list[Found | None]:
    try:
        known = kinds.read_kinds(world)
    except OSError:
        return [
            {
                "reason": "unknown_kind",
                "step": "input_check",
                "problem": "the files that list the kinds could not be read; reinstall Shuttle",
            }
        ]
    location = raw.get("statement_location")
    occupied = location is not None and world.files.exists(location)
    # Resolved through links and `..`, the way the place is, so no spelling reaches the records.
    in_records = location is not None and refusals.inside_folder(
        world.boundary.resolve(location), world.boundary.resolve(raw["records_location"])
    )
    return [
        refusals.check_kind(raw["kind"], known),
        refusals.check_statement_location(
            known.get(raw["kind"], False), location, occupied, in_records
        ),
        refusals.check_statement_shape(known.get(raw["kind"], False), "statement_shape" in raw),
    ]


def _expects_a_statement(world: Operations, raw: Document) -> bool:
    """Whether the kind expects a statement; False when the kinds cannot be read (the kind
    check says so)."""
    try:
        return kinds.read_kinds(world).get(raw["kind"], False)
    except OSError:
        return False


def _look_at_visible(world: Operations, raw: Document) -> dict[str, VisibleLook]:
    """Each folder the reach lists as visible that has a path to look at: whether it is there,
    whether it is a folder, and where it resolves to."""
    found: dict[str, VisibleLook] = {}
    for path in refusals.visible_paths(raw.get("reach")):
        if path.startswith("/") and "\0" not in path:
            found[path] = {
                "exists": world.files.exists(path),
                "folder": world.files.is_folder(path),
                "resolved": world.boundary.resolve(path),
                "followed": world.files.follow(path),
            }
    return found


def _memory_cap_check(world: Operations, raw: Document) -> Found | None:
    """Asks the machine only when the document names a cap; a document without one runs as it
    always did and starts no trial scope. A trial that cannot be made or read is a machine that
    cannot be shown to cap."""
    named = "memory_limit_bytes" in raw
    held = False
    if named:
        try:
            held = boundary.memory_cap_held(
                world.boundary.try_memory_cap(
                    boundary.TRIAL_MEMORY_BYTES, boundary.SWAP_WITH_A_CAP_BYTES
                )
            )
        except OSError:
            held = False
    return refusals.check_memory_cap(named, held)


def _strict_box_check(world: Operations, raw: Document) -> Found | None:
    """Asks the machine only when the document asks for a strict box. A trial that cannot be run
    or does not answer is a machine that cannot be shown to make one."""
    asked = raw.get("box") == "strict"
    held = False
    if asked:
        try:
            held = boundary.strict_box_held(
                world.boundary.try_strict_box(boundary.STRICT_BOX_TRIAL)
            )
        except OSError:
            held = False
    return refusals.check_strict_box(asked, held)


def _freeze_reference_check(
    world: Operations, raw: Document, looked: LookedPlace | None
) -> Found | None:
    """The refusal when the repository holds the closing reference of this request id. Asked only
    when the place check has nothing to say against the place, so a refused place gets no git
    call beyond today's."""
    if looked is None:
        return None
    environment = place.git_environment(world.environment.read_variable("PATH"))
    there = world.git.freeze_reference_there(
        looked["at"], environment, place.freeze_reference(raw["request_id"])
    )
    return place.check_freeze_reference(raw["request_id"], there)


def _destination_check(
    world: Operations, raw: Document, looked: LookedPlace | None
) -> Found | None:
    """The start refusals for the destination (`delivery.start_refusal`). The repository is asked
    only when the look found the commit the run opens on, which is when the place check has
    nothing to say against the place; before the opening fingerprint there is no recorded
    repository, so the place folder is asked, as `the_place.look` does."""
    destination = delivery.destination_of(raw)
    if destination["kind"] == "none" or looked is None or not looked["head"]:
        return None
    environment = place.git_environment(world.environment.read_variable("PATH"))
    return delivery.start_refusal(
        destination,
        raw["request_id"],
        looked["head"],
        world.git.branch_tips(looked["at"], environment, None),
        world.git.checked_out_branches(looked["at"], environment),
        world.git.symbolic_branches(
            looked["at"], environment, delivery.names_to_ask(destination, raw["request_id"])
        ),
    )


def run_input_checks(world: Operations, raw: Document) -> list[Found | None]:
    references = raw.get("references", [])
    runtime, home = the_reach.account_folders(world)
    looked = the_place.look(world, raw)
    return [
        *_kind_checks(world, raw),
        refusals.check_instruction(
            raw.get("instruction"), raw.get("instruction_hash"), _expects_a_statement(world, raw)
        ),
        refusals.check_references(references, _found_references(world, references)),
        refusals.check_reach(
            raw.get("reach"),
            _look_at_visible(world, raw),
            world.boundary.resolve(raw["records_location"]),
            runtime,
            home,
            the_paths.resolved_place(world, raw),
        ),
        place_refusal := place.check_place(raw.get("place"), looked),
        None if place_refusal else _freeze_reference_check(world, raw, looked),
        None if place_refusal else _destination_check(world, raw, looked),
        _memory_cap_check(world, raw),
        _strict_box_check(world, raw),
    ]
