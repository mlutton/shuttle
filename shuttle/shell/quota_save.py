"""Keep the reading from a paced run under the same mutex as admission."""

from shuttle.core import pools, quota
from shuttle.core.shapes import ExecutorDriverGroup, Operations, RunState

_NO_READING = {
    "unpaced": "no weekly window is configured for the driver",
    "stop": "the stop was not confirmed",
    "window": "the driver did not report the expected weekly window",
    "level": "the driver did not report a usable quota level",
    "reset": "the driver did not report a usable reset time",
}


def read_saved(
    world: Operations, folder: str, name: str, names: list[str]
) -> tuple[str, bytes | None]:
    if name not in names:
        return "missing", None
    # A file of more than the limit comes back as "too_big" with no bytes, so the gate refuses it.
    return world.files.read_in_held(folder, name, quota.MOST_QUOTA_BYTES)


def _write(world: Operations, folder: str, name: str, reading: quota.Reading) -> str | None:
    try:
        data = quota.render(reading)
    except ValueError:
        return "the quota reading could not be rendered"
    if not world.pools.try_slot(folder, name, True):
        return "the quota file is locked"
    try:
        world.pools.write_slot(folder, name, data)
    finally:
        world.pools.let_go(folder, name)
    return None


def _save(
    world: Operations, pool: str, reading: quota.Reading, now: int, window_minutes: int
) -> str | None:
    folder, mutex = world.pools.slots_folder(), pools.mutex_name(pool)
    world.files.hold_folder(folder)
    try:
        if not world.pools.take_mutex(folder, mutex, pools.MUTEX_SECONDS):
            return "the pool mutex could not be taken"
        try:
            name = quota.file_name(pool)
            names = world.files.names_in_held(folder)
            kind, data = read_saved(world, folder, name, names)
            saved = quota.parse(data) if kind == "file" and data is not None else None
            return _write(world, folder, name, quota.merge(saved, reading, now, window_minutes))
        finally:
            world.pools.let_go(folder, mutex)
    finally:
        world.files.release_held(folder)


def save(state: RunState, group: ExecutorDriverGroup) -> None:
    pace = state.get("pool_pace")
    if pace is None:
        return
    world = state["world"]
    pool, margin, window_minutes = pace
    try:
        now = world.clock.epoch_seconds()
        reading, reason = quota.from_driver(group, state["facts"], margin, window_minutes, now)
        problem = (
            _save(world, pool, reading, now, window_minutes)
            if reading is not None
            else _NO_READING.get(reason or "", "the driver gave no usable quota reading")
        )
    except Exception as error:  # whatever goes wrong here must not change the run's ending
        problem = f"accessing the pool's quota failed ({type(error).__name__})"
    if problem is not None:
        state["err"].write(f"the quota reading for pool {pool} was not saved: {problem}\n")
