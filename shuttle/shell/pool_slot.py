"""Take a pool slot: a run whose driver is in a pool starts only while the pool has room.

It comes before the gates, so nothing has been started when it refuses. The count is taken under
the pool's mutex, so two runs cannot both see the last free slot. A slot a run takes is never let
go here: it is held until the process ends. The check form makes the same look and keeps nothing.
Shuttle never makes the slot folder and never removes a file in it.
"""

from shuttle.core import pools, quota
from shuttle.core.refusals import Found
from shuttle.core.shapes import Operations, RunState
from shuttle.shell import quota_save, the_driver

# The most read of a slot: longer content is not the form a start is written in.
_SLOT_BYTES = 64

# (the refusal, or None when the run may start; the seconds to wait when the refusal has one)
Look = tuple[Found | None, int | None]


def _seen(world: Operations, folder: str, name: str) -> tuple[bool, bytes | None]:
    """(whether the slot's lock is taken, its content when it is and can be read)."""
    if world.pools.try_slot(folder, name, False):
        world.pools.let_go(folder, name)
        return False, None
    try:
        return True, world.files.read_in_held(folder, name, _SLOT_BYTES)[1]
    except OSError:
        return True, None


def _held_slots(
    world: Operations, folder: str, pool: str, names: list[str], now: int
) -> tuple[dict[int, int], Found | None]:
    """Each locked slot of the pool, its number to its holder's start; or the refusal."""
    looks = {}
    for number in pools.slot_numbers(pool, names):
        name = pools.slot_name(pool, number)
        try:
            looks[number] = _seen(world, folder, name)
        except OSError as error:
            return {}, pools.file_unusable(pool, folder, name, type(error).__name__)
    return pools.held_slots(looks, now), None


def _take(world: Operations, folder: str, pool: str, number: int, now: int) -> Found | None:
    name = pools.slot_name(pool, number)
    try:
        if not world.pools.try_slot(folder, name, True):
            return pools.file_unusable(pool, folder, name, "another holds it")
    except OSError as error:
        return pools.file_unusable(pool, folder, name, type(error).__name__)
    try:
        world.pools.write_slot(folder, name, pools.slot_content(now))
    except OSError as error:
        world.pools.let_go(folder, name)
        return pools.file_unusable(pool, folder, name, type(error).__name__)
    return None


def _under_the_mutex(
    world: Operations,
    folder: str,
    pool: str,
    limit: pools.Limit,
    window_minutes: int | None,
    keep: bool,
) -> Look:
    now = world.clock.epoch_seconds()
    try:
        names = world.files.names_in_held(folder)
    except OSError as error:
        return pools.folder_unusable(pool, folder, type(error).__name__), None
    if limit.pace_margin_percent is not None and window_minutes is not None:
        try:
            kind, data = quota_save.read_saved(world, folder, quota.file_name(pool), names)
        except OSError:
            kind, data = "unreadable", None
        refusal, wait = quota.verdict(
            pool,
            limit,
            window_minutes,
            kind=kind,
            data=data,
            now=now,
            fresh_id=world.identity.new_id(),
            folder=folder,
            id_used=keep,
        )
        if refusal is not None:
            return refusal, wait
    held, refusal = _held_slots(world, folder, pool, names, now)
    if refusal is not None:
        return refusal, None
    number = pools.number_to_take(held, limit)
    if number is None:
        wait = pools.wait_seconds(held, limit, now, world.identity.new_id())
        path = world.pools.limits_path()
        return pools.full(pool, limit, len(held), wait, path, keep), wait
    return _take(world, folder, pool, number, now) if keep else None, None


def _in_the_folder(
    world: Operations,
    folder: str,
    pool: str,
    limit: pools.Limit,
    window_minutes: int | None,
    keep: bool,
) -> Look:
    mutex = pools.mutex_name(pool)
    try:
        had = world.pools.take_mutex(folder, mutex, pools.MUTEX_SECONDS)
    except OSError as error:
        return pools.file_unusable(pool, folder, mutex, type(error).__name__), None
    if not had:
        return pools.mutex_not_had(pool, folder, mutex), None
    try:
        return _under_the_mutex(world, folder, pool, limit, window_minutes, keep)
    finally:
        world.pools.let_go(folder, mutex)


def look(state: RunState, keep: bool) -> Look:
    """Whether the document's run may start now. With `keep`, a run: its slot is taken and held.
    Without it, the check form: nothing is kept and no slot file is made."""
    world = state["world"]
    driver = the_driver.of(state["raw"])
    pool = driver.POOL
    if pool is None:
        return None, None
    path = world.pools.limits_path()
    facts = world.pools.read_limits(path, pools.MOST_LIMITS_BYTES)
    limit, refusal = pools.judge_limits(facts, pool, path)
    if limit is None:
        return refusal, None
    if limit.runs_at_once == 0:  # the limits file alone says so: the folder is not looked at
        return pools.full(pool, limit, 0, None, path, keep), None
    folder = world.pools.slots_folder()
    try:
        world.files.hold_folder(folder)
    except OSError as error:
        return pools.folder_unusable(pool, folder, type(error).__name__), None
    window_minutes = driver.QUOTA_WINDOW_MINUTES
    try:
        refusal, wait = _in_the_folder(world, folder, pool, limit, window_minutes, keep)
    finally:
        world.files.release_held(folder)
    margin = limit.pace_margin_percent
    if keep and refusal is None and margin is not None and window_minutes is not None:
        state["pool_pace"] = pool, margin, window_minutes
    return refusal, wait


def step(state: RunState) -> None:
    refusal, wait = look(state, keep=True)
    if refusal is None:
        return
    state["facts"]["pool"] = refusal["reason"]
    state["problems"]["pool"] = refusal["problem"]
    if wait is not None:
        state["retry_after_seconds"] = wait
