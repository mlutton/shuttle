"""Files, by name: the real set."""

import contextlib
import errno
import fcntl
import hashlib
import os
import shutil
import stat
import tempfile
from collections.abc import Callable, Iterator, Sequence
from typing import BinaryIO

from shuttle.core.shapes import FileOperations, Followed, NotARegularFile, ToolFolderLook

_BLOCK = 1 << 20
# The most links the kernel follows in one path.
_MOST_LINKS = 40


def follow(path: str) -> Followed:
    links: list[str] = []
    up_from: list[str] = []
    here, complete = "/", True
    try:
        rest = (path if path.startswith("/") else os.path.join(os.getcwd(), path)).split("/")
    except OSError:  # the working folder is gone
        return {"links": links, "up_from": up_from, "end": path, "complete": False}
    while rest:
        name = rest.pop(0)
        if name in ("", "."):
            continue
        if name == "..":
            up_from.append(here)
            here = os.path.dirname(here)
            continue
        there = os.path.join(here, name)
        try:
            if not stat.S_ISLNK(os.lstat(there).st_mode):
                here = there
                continue
            links.append(there)
            target = os.readlink(there)
        except (FileNotFoundError, NotADirectoryError):
            here = there
            continue
        except (OSError, ValueError):
            here, complete = there, False
            continue
        if len(links) > _MOST_LINKS:
            complete = False
            break
        if target.startswith("/"):
            here = "/"
        rest[:0] = target.split("/")
    return {"links": links, "up_from": up_from, "end": here, "complete": complete}


def _must_be_regular(mode: int, path: str) -> None:
    if stat.S_ISDIR(mode):
        raise IsADirectoryError(errno.EISDIR, "is a folder", path)
    if not stat.S_ISREG(mode):
        raise NotARegularFile(errno.EINVAL, "not a regular file", path)


def _open_regular(path: str, follow: bool, buffering: int = -1) -> tuple[BinaryIO, int]:
    """The file opened for reading, and its size now. Looks first (so a device is not opened),
    opens without waiting (so a pipe nobody writes does not block), without following a link
    unless `follow`, and looks again at what was opened: a name swapped in between is caught."""
    _must_be_regular((os.stat if follow else os.lstat)(path).st_mode, path)
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | (0 if follow else os.O_NOFOLLOW)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENXIO):  # a link met, a socket or a pipe nobody holds
            raise NotARegularFile(error.errno, "not a regular file", path) from error
        raise
    try:
        seen = os.fstat(descriptor)
        _must_be_regular(seen.st_mode, path)
        return os.fdopen(descriptor, "rb", buffering=buffering), seen.st_size
    except BaseException:
        os.close(descriptor)
        raise


def read(path: str) -> bytes:
    source, _ = _open_regular(path, follow=True)
    with source:
        return source.read()


def read_bounded(path: str, limit: int, follow: bool) -> bytes:
    source, _ = _open_regular(path, follow, buffering=0)
    data = bytearray()
    with source:
        while len(data) < limit:
            chunk = source.read(limit - len(data))
            if not chunk:
                break
            data.extend(chunk)
    return bytes(data)


def _lines(source: BinaryIO, limit: int) -> Iterator[tuple[bytes, bool]]:
    with source:
        while True:
            chunk = source.readline(limit + 1)  # memory is bounded by the limit, not by the file
            if not chunk:
                return
            if len(chunk) <= limit or chunk.endswith(b"\n"):
                yield chunk.removesuffix(b"\n"), False
                continue
            yield chunk[:limit], True
            while chunk and not chunk.endswith(b"\n"):  # skip the rest of the line in blocks
                chunk = source.readline(_BLOCK)


def read_lines(path: str, limit: int, follow: bool = True) -> Iterator[tuple[bytes, bool]]:
    source, _ = _open_regular(path, follow=follow)
    return _lines(source, limit)


def exists(path: str) -> bool:
    return os.path.lexists(path)


def is_folder(path: str) -> bool:
    return os.path.isdir(path)


def write_new(path: str, text: str) -> None:
    with open(path, "x", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


def link(existing: str, new: str) -> None:
    os.link(existing, new)


def _create(new: str, mode: int | None) -> BinaryIO:
    """A new file for writing; with `mode`, made with no wider permission bits than those, at
    creation (the umask can narrow them and nothing widens them), so there is no moment it is
    more readable."""
    if mode is None:
        return open(new, "xb")  # noqa: SIM115
    descriptor = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, mode)
    return os.fdopen(descriptor, "wb")


def _fill(source: BinaryIO, size: int, new: str, mode: int | None = None) -> None:
    """Copy at most `size` bytes: a file still being appended to cannot make the copy endless."""
    with _create(new, mode) as target:
        left = size
        while left > 0:
            block = source.read(min(_BLOCK, left))
            if not block:
                break
            target.write(block)
            left -= len(block)
        target.flush()
        os.fsync(target.fileno())


def _copy(existing: str, new: str, mode: int | None) -> None:
    source, size = _open_regular(existing, follow=False)
    with source:
        try:
            _fill(source, size, new, mode)
        except FileExistsError:  # the name is another's: leave it
            raise
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(new)
            raise


def copy(existing: str, new: str) -> None:
    _copy(existing, new, None)


def copy_private(existing: str, new: str) -> None:
    _copy(existing, new, 0o600)


def hash_of(path: str) -> str:
    digest = hashlib.sha256()
    source, _ = _open_regular(path, follow=True)
    with source:
        for block in iter(lambda: source.read(_BLOCK), b""):
            digest.update(block)
    return digest.hexdigest()


def remove(path: str) -> None:
    os.unlink(path)


def usable_folder(path: str) -> bool:
    return os.path.isdir(path) and os.access(path, os.W_OK | os.X_OK)


def temporary_folder() -> str:
    return os.path.realpath(os.environ.get("TMPDIR") or tempfile.gettempdir())


def make_private_folder(path: str) -> None:
    os.mkdir(path, 0o700)


def make_folders(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def _copy_folder(existing: str, new: str, left_out: frozenset[str], below: str) -> None:
    os.mkdir(new)
    with os.scandir(existing) as entries:
        found = sorted(entries, key=lambda entry: entry.name)
    for entry in found:
        name = below + entry.name
        if name in left_out or entry.is_symlink():
            continue
        target = os.path.join(new, entry.name)
        if entry.is_dir(follow_symlinks=False):
            _copy_folder(entry.path, target, left_out, name + "/")
        elif entry.is_file(follow_symlinks=False):
            copy(entry.path, target)


def copy_path(existing: str, new: str, left_out: Sequence[str]) -> None:
    if not os.path.isdir(existing) or os.path.islink(existing):
        copy(existing, new)
        return
    if os.path.lexists(new):
        raise FileExistsError(errno.EEXIST, "name is there", new)
    try:
        _copy_folder(existing, new, frozenset(left_out), "")
    except BaseException:
        shutil.rmtree(new, ignore_errors=True)
        raise


def _add_owner_write(path: str, mode: int) -> None:
    os.chmod(path, mode | stat.S_IWUSR | (stat.S_IXUSR if stat.S_ISDIR(mode) else 0))


def make_writable(path: str) -> None:
    mode = os.lstat(path).st_mode
    if stat.S_ISLNK(mode):
        raise NotARegularFile(errno.EINVAL, "a link is not followed", path)
    _add_owner_write(path, stat.S_IMODE(mode))
    for folder, names, files in os.walk(path):
        for name in [*names, *files]:
            below = os.path.join(folder, name)
            seen = os.lstat(below).st_mode
            if not stat.S_ISLNK(seen):
                _add_owner_write(below, stat.S_IMODE(seen))


def remove_tree(path: str) -> None:
    if os.path.islink(path) or not os.path.isdir(path):
        os.lstat(path)  # FileNotFoundError when nothing is there
        raise NotADirectoryError(errno.ENOTDIR, "not a folder", path)
    for folder, names, _ in os.walk(path):
        for name in [".", *names]:
            below = os.path.join(folder, name)
            if not os.path.islink(below):
                os.chmod(below, stat.S_IMODE(os.lstat(below).st_mode) | stat.S_IRWXU)
    shutil.rmtree(path)


def list_names(folder: str, prefix: str) -> list[str]:
    return sorted(name for name in os.listdir(folder) if name.startswith(prefix))


def look_at(path: str) -> tuple[str, bool]:
    try:
        seen = os.lstat(path)
    except FileNotFoundError:
        return "missing", False
    mode = seen.st_mode
    kind = (
        "file"
        if stat.S_ISREG(mode)
        else "folder"
        if stat.S_ISDIR(mode)
        else "link"
        if stat.S_ISLNK(mode)
        else "other"
    )
    return kind, seen.st_uid == os.geteuid()


def identity(path: str) -> str | None:
    """What tells one file from another, and the same file before and after a change to it: the
    device, inode, mode, size, modification time and change time (the last two in nanoseconds) of
    what the name leads to. A change time moves with every write, rename over it, change of
    mode or owner and link made or removed, and cannot be put back."""
    try:
        seen = os.stat(path)
    except (OSError, ValueError):
        return None
    if not stat.S_ISREG(seen.st_mode):
        return None
    return (
        f"{seen.st_dev}:{seen.st_ino}:{seen.st_mode:o}:{seen.st_size}:"
        f"{seen.st_mtime_ns}:{seen.st_ctime_ns}"
    )


# The descriptor of every lock this process holds, by the name of its file. A descriptor opened
# with `O_CLOEXEC` is not inherited by a child that is started, so a child never keeps a lock alive.
_held: dict[str, int] = {}
_LOCK_TRIES = 5


def _is_the_file_at(descriptor: int, path: str) -> bool:
    """Whether the name still leads to the very file the descriptor holds (a lock taken on a file
    that was removed meanwhile protects nothing)."""
    try:
        named = os.lstat(path)
    except FileNotFoundError:
        return False
    seen = os.fstat(descriptor)
    return stat.S_ISREG(named.st_mode) and (named.st_dev, named.st_ino) == (
        seen.st_dev,
        seen.st_ino,
    )


def _nothing() -> None:
    """The default `between`: does nothing."""


def make_lock(path: str, between: Callable[[], None] = _nothing) -> None:
    """`create_lock`, with `between` called in the gap after the file is opened and before it is
    locked, which is where a sweep may lock and remove it; only a test gives it a function, to be
    in that gap at a chosen moment without relying on a race."""
    flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
    for _ in range(_LOCK_TRIES):
        descriptor = os.open(path, flags, 0o600)
        try:
            between()
            # This waits only while a sweep holds the file for a look; the sweep then removes it
            # (no area is beside it yet), so the name is checked again and the file made again.
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            if _is_the_file_at(descriptor, path):
                _held[path] = descriptor
                return
        except BaseException:
            os.close(descriptor)
            with contextlib.suppress(OSError):
                os.unlink(path)
            raise
        os.close(descriptor)
    raise OSError(errno.EAGAIN, "the lock file was removed each time it was made", path)


def create_lock(path: str) -> None:
    make_lock(path)


def take_lock(path: str, between: Callable[[], None] = _nothing) -> bool:
    """`try_lock`, with `between` called after the file is opened and before it is locked and
    checked against the name; only a test gives it a function (see `make_lock`)."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENXIO):  # a link met, a pipe nobody holds
            raise NotARegularFile(error.errno, "not a regular file", path) from error
        raise
    try:
        _must_be_regular(os.fstat(descriptor).st_mode, path)
        between()
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(descriptor)
            return False
        if not _is_the_file_at(descriptor, path):
            raise FileNotFoundError(errno.ENOENT, "the name no longer leads to this file", path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(descriptor)
        raise
    _held[path] = descriptor
    return True


def try_lock(path: str) -> bool:
    return take_lock(path)


def release_lock(path: str, remove: bool) -> None:
    descriptor = _held.pop(path, None)
    try:
        if remove:
            os.unlink(path)  # while the lock is still held
    finally:
        if descriptor is not None:
            os.close(descriptor)


# The handle of every folder this process holds, by the name it was taken at. Opened without
# following a link at its name and closed on exec, so a child never inherits it.
_folders: dict[str, int] = {}
_HELD_READ_LIMIT = 1 << 16


def hold_folder(path: str) -> None:
    if path in _folders:
        raise FileExistsError(errno.EEXIST, "folder is held already", path)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        _folders[path] = os.open(path, flags)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):  # a link, or not a folder
            raise NotADirectoryError(error.errno, "not a folder", path) from error
        raise


def handle_of(path: str, name: str) -> int:
    """The handle of the held folder, once `name` is one name in a folder."""
    if not name or name in (".", "..") or "/" in name or "\0" in name:
        raise ValueError("not one name in a folder")
    try:
        return _folders[path]
    except KeyError:
        raise OSError(errno.EBADF, "folder is not held", path) from None


def _kind_of(mode: int) -> str:
    return (
        "file"
        if stat.S_ISREG(mode)
        else "folder"
        if stat.S_ISDIR(mode)
        else "link"
        if stat.S_ISLNK(mode)
        else "other"
    )


def look_in_held(path: str, name: str) -> tuple[str, bytes | None]:
    folder = handle_of(path, name)
    try:
        seen = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return "missing", None
    kind = _kind_of(seen.st_mode)
    if kind != "file":
        return kind, None
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        descriptor = os.open(name, flags, dir_fd=folder)
    except FileNotFoundError:
        return "missing", None
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENXIO):  # swapped for a link or a pipe meanwhile
            return "other", None
        raise
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (
            seen.st_dev,
            seen.st_ino,
        ):
            return "other", None
        return "file", os.read(descriptor, _HELD_READ_LIMIT)
    finally:
        os.close(descriptor)


class _NotWhole(Exception):
    """A look that cannot be made whole: a bound passed, or a link that cannot be resolved."""


def _open_walked(path: str) -> int:
    """A descriptor of the folder at an absolute path, opened one name at a time from the root with
    no link followed at any name."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    descriptor = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for name in (part for part in path.split("/") if part):
            below = os.open(name, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = below
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


class _Look:
    """One look at the tool folders of a place; `found` is what has been recorded so far."""

    def __init__(
        self,
        place: str,
        names: Sequence[str],
        most_entries: int,
        most_bytes: int,
        judge: Callable[[str, str, bool, bool], tuple[str, str]],
    ) -> None:
        self.place, self.names, self.judge = place, frozenset(names), judge
        self.most_entries, self.left = most_entries, most_bytes
        self.entries: dict[str, tuple[str, str]] = {}
        self.linked: dict[str, set[str]] = {}
        self.links: list[tuple[str, frozenset[str]]] = []  # a link met under a name, to follow
        self.followed: set[tuple[str, str]] = set()  # a target and a name it was looked at for
        self.root = _open_walked(place)

    def folder(self, path: str) -> int:
        """A descriptor of the folder `path` below the place, no link followed at any name."""
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        descriptor = os.dup(self.root)
        try:
            for name in (part for part in path.split("/") if part):
                below = os.open(name, flags, dir_fd=descriptor)
                os.close(descriptor)
                descriptor = below
        except BaseException:
            os.close(descriptor)
            raise
        return descriptor

    def content(self, folder: int, name: str, seen: os.stat_result) -> str:
        """The hash of a regular file, and whether it may be run."""
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        descriptor = os.open(name, flags, dir_fd=folder)
        try:
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (
                seen.st_dev,
                seen.st_ino,
            ):
                raise _NotWhole
            data = _read_whole(descriptor, self.left)
        finally:
            os.close(descriptor)
        if data is None:
            raise _NotWhole
        self.left -= len(data)
        runs = " x" if opened.st_mode & 0o111 else ""
        return hashlib.sha256(data).hexdigest() + runs

    def record(self, folder: int, name: str, path: str, seen: os.stat_result) -> None:
        if path in self.entries:  # each target once
            return
        mode = seen.st_mode
        if stat.S_ISREG(mode):
            entry = ("file", self.content(folder, name, seen))
        elif stat.S_ISLNK(mode):
            entry = ("link", os.readlink(name, dir_fd=folder))
        elif stat.S_ISDIR(mode):
            entry = ("folder", "")
        else:
            entry = ("other", str(stat.S_IFMT(mode)))
        self.entries[path] = entry
        if len(self.entries) > self.most_entries:
            raise _NotWhole

    def walk(self, start: str, names: frozenset[str], linked: frozenset[str]) -> None:
        """Every entry below the folder `start`, recording those under a folder name (`names` are
        those on the way to `start`) and, through a link, those `linked` counts for."""
        pending = [(start, names)]
        while pending:
            path, under = pending.pop()
            self.listed(path, under, linked, pending)

    def listed(
        self,
        path: str,
        under: frozenset[str],
        linked: frozenset[str],
        pending: list[tuple[str, frozenset[str]]],
    ) -> None:
        """Every entry of the one folder `path`; the folders among them are added to `pending`."""
        folder = self.folder(path)
        try:
            for name in sorted(os.listdir(folder)):
                below = f"{path}/{name}" if path else name
                if below != ".git":  # only the place's own: a deeper one is `path/.git`
                    self.entry(folder, name, below, under, linked, pending)
        finally:
            os.close(folder)

    def entry(
        self,
        folder: int,
        name: str,
        path: str,
        under: frozenset[str],
        linked: frozenset[str],
        pending: list[tuple[str, frozenset[str]]],
    ) -> None:
        seen = os.stat(name, dir_fd=folder, follow_symlinks=False)
        own = under | self.names.intersection((name,))
        if own or linked:
            self.record(folder, name, path, seen)
            if linked:
                self.linked.setdefault(path, set()).update(linked)
            if stat.S_ISLNK(seen.st_mode):
                self.links.append((path, own | linked))
        if stat.S_ISDIR(seen.st_mode):
            pending.append((path, own))

    def follow_links(self) -> None:
        while self.links:
            path, names = self.links.pop()
            seen = follow(f"{self.place.rstrip('/')}/{path}")
            there = False
            if seen["complete"]:
                try:
                    os.lstat(seen["end"])
                    there = True
                except (FileNotFoundError, NotADirectoryError):
                    pass
            verdict, target = self.judge(self.place, seen["end"], seen["complete"], there)
            if verdict == "unknown":
                raise _NotWhole
            if verdict != "look":
                continue
            new = frozenset(name for name in names if (target, name) not in self.followed)
            if new:
                self.followed.update((target, name) for name in new)
                self.look_at_target(target, new)

    def look_at_target(self, target: str, names: frozenset[str]) -> None:
        if not target:
            self.walk("", frozenset(), names)
            return
        above, _, name = target.rpartition("/")
        folder = self.folder(above)
        try:
            under = frozenset(target.split("/")) & self.names
            pending: list[tuple[str, frozenset[str]]] = []
            self.entry(folder, name, target, under, names, pending)
        finally:
            os.close(folder)
        for path, own in pending:
            self.walk(path, own, names)


def look_tool_folders(
    place: str,
    names: Sequence[str],
    most_entries: int,
    most_bytes: int,
    judge: Callable[[str, str, bool, bool], tuple[str, str]],
) -> ToolFolderLook:
    look = None
    try:
        look = _Look(place, names, most_entries, most_bytes, judge)
        look.walk("", frozenset(), frozenset())
        look.follow_links()
    except (_NotWhole, OSError, ValueError):
        return {"whole": False, "entries": {}, "linked": {}}
    finally:
        if look is not None:
            os.close(look.root)
    return {
        "whole": True,
        "entries": look.entries,
        "linked": {path: sorted(found) for path, found in look.linked.items()},
    }


def hold_walked_folder(path: str) -> None:
    """Hold the folder at an absolute path, walked one name at a time from the root with no link
    followed at any name: a link at any of them is a refusal, not only at the last."""
    if path in _folders:
        raise FileExistsError(errno.EEXIST, "folder is held already", path)
    if not path.startswith("/") or "\0" in path or any(n in (".", "..") for n in path.split("/")):
        raise ValueError("an absolute path with no . or .. in it is needed")
    try:
        _folders[path] = _open_walked(path)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):  # a link, or not a folder
            raise NotADirectoryError(error.errno, "not a folder", path) from error
        raise


def names_in_held(path: str) -> list[str]:
    try:
        folder = _folders[path]
    except KeyError:
        raise OSError(errno.EBADF, "folder is not held", path) from None
    return sorted(os.listdir(folder))


def _read_whole(descriptor: int, limit: int) -> bytes | None:
    """All the bytes of a regular file, or None when there are more than `limit`."""
    blocks: list[bytes] = []
    left = limit + 1
    while left > 0:
        block = os.read(descriptor, min(_BLOCK, left))
        if not block:
            return b"".join(blocks)
        blocks.append(block)
        left -= len(block)
    return None


def read_in_held(path: str, name: str, limit: int) -> tuple[str, bytes | None]:
    folder = handle_of(path, name)
    try:
        seen = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return "missing", None
    if not stat.S_ISREG(seen.st_mode):
        return "other", None
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        descriptor = os.open(name, flags, dir_fd=folder)
    except FileNotFoundError:
        return "missing", None
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENXIO):  # swapped for a link or a pipe meanwhile
            return "other", None
        raise
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (
            seen.st_dev,
            seen.st_ino,
        ):
            return "other", None
        data = _read_whole(descriptor, limit)
        return ("too_big", None) if data is None else ("file", data)
    finally:
        os.close(descriptor)


def remove_in_held(path: str, name: str) -> bool:
    folder = handle_of(path, name)
    try:
        seen = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(seen.st_mode):
        return False
    os.unlink(name, dir_fd=folder)
    return True


def release_held(path: str) -> None:
    descriptor = _folders.pop(path, None)
    if descriptor is not None:
        os.close(descriptor)


FILES = FileOperations(
    follow=follow,
    look_tool_folders=look_tool_folders,
    read=read,
    read_bounded=read_bounded,
    read_lines=read_lines,
    exists=exists,
    is_folder=is_folder,
    write_new=write_new,
    link=link,
    copy=copy,
    copy_private=copy_private,
    hash=hash_of,
    remove=remove,
    usable_folder=usable_folder,
    temporary_folder=temporary_folder,
    make_private_folder=make_private_folder,
    make_folders=make_folders,
    copy_path=copy_path,
    make_writable=make_writable,
    remove_tree=remove_tree,
    create_lock=create_lock,
    try_lock=try_lock,
    release_lock=release_lock,
    list_names=list_names,
    look_at=look_at,
    identity=identity,
    hold_folder=hold_folder,
    look_in_held=look_in_held,
    hold_walked_folder=hold_walked_folder,
    names_in_held=names_in_held,
    read_in_held=read_in_held,
    remove_in_held=remove_in_held,
    release_held=release_held,
)
