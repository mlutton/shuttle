"""The limit on runs at once: the real set.

The two paths are fixed here, and nothing a caller passes (an argument, a document, a variable)
moves either: a caller that could move the slot folder could move the count.
"""

import errno
import fcntl
import os
import stat
import time
from typing import Literal

from shuttle.core.shapes import LimitsFacts, NotARegularFile, PoolOperations
from shuttle.world.files import handle_of

LIMITS_PATH = "/etc/shuttle/limits.json"
SLOTS_FOLDER = "/var/lib/shuttle/slots"

_MUTEX_TRY_SECONDS = 0.02
# The descriptor of every lock held here, by folder and name. Each is closed on exec, so a child
# that is started never keeps a lock alive.
_held: dict[tuple[str, str], int] = {}


def limits_path() -> str:
    return LIMITS_PATH


def slots_folder() -> str:
    return SLOTS_FOLDER


def _no_file(kind: Literal["missing", "unreadable", "not_regular"]) -> LimitsFacts:
    return {"kind": kind, "owner": -1, "mode": 0, "data": None}


def _up_to(descriptor: int, most: int) -> bytes | None:
    """All the bytes, or None when there are more than `most`."""
    data = b""
    while len(data) <= most:
        block = os.read(descriptor, most + 1 - len(data))
        if not block:
            return data
        data += block
    return None


def read_limits(path: str, most: int) -> LimitsFacts:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        return _no_file("missing")
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENXIO):  # a link, or a socket
            return _no_file("not_regular")
        return _no_file("unreadable")
    try:
        seen = os.fstat(descriptor)
        if not stat.S_ISREG(seen.st_mode):
            return _no_file("not_regular")
        data = _up_to(descriptor, most)
    except OSError:
        return _no_file("unreadable")
    finally:
        os.close(descriptor)
    return {"kind": "file", "owner": seen.st_uid, "mode": stat.S_IMODE(seen.st_mode), "data": data}


def _open(folder: str, name: str, make: bool) -> int:
    """The lock file `name` of the held folder, opened; with `make`, made owner-only when absent
    (whatever the umask says)."""
    within = handle_of(folder, name)
    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    if make:
        try:
            descriptor = os.open(name, flags | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=within)
        except FileExistsError:
            pass
        else:
            try:
                os.fchmod(descriptor, 0o600)
            except BaseException:
                os.close(descriptor)
                raise
            return descriptor
    try:
        descriptor = os.open(name, flags, dir_fd=within)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENXIO):  # a link, or a socket
            raise NotARegularFile(error.errno, "not a regular file", name) from error
        raise
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise NotARegularFile(errno.EINVAL, "not a regular file", name)
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _lock_now(descriptor: int) -> bool:
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def take_mutex(folder: str, name: str, seconds: float) -> bool:
    descriptor = _open(folder, name, True)
    try:
        give_up = time.monotonic() + seconds
        while not _lock_now(descriptor):
            if time.monotonic() >= give_up:
                os.close(descriptor)
                return False
            time.sleep(_MUTEX_TRY_SECONDS)
    except BaseException:
        os.close(descriptor)
        raise
    _held[folder, name] = descriptor
    return True


def try_slot(folder: str, name: str, make: bool) -> bool:
    if (folder, name) in _held:
        return False
    descriptor = _open(folder, name, make)
    try:
        locked = _lock_now(descriptor)
    except BaseException:
        os.close(descriptor)
        raise
    if not locked:
        os.close(descriptor)
        return False
    _held[folder, name] = descriptor
    return True


def write_slot(folder: str, name: str, data: bytes) -> None:
    try:
        descriptor = _held[folder, name]
    except KeyError:
        raise OSError(errno.EBADF, "slot is not held", name) from None
    os.ftruncate(descriptor, 0)
    written = 0
    while written < len(data):
        written += os.pwrite(descriptor, data[written:], written)


def let_go(folder: str, name: str) -> None:
    descriptor = _held.pop((folder, name), None)
    if descriptor is not None:
        os.close(descriptor)


POOLS = PoolOperations(
    limits_path=limits_path,
    slots_folder=slots_folder,
    read_limits=read_limits,
    take_mutex=take_mutex,
    try_slot=try_slot,
    write_slot=write_slot,
    let_go=let_go,
)
