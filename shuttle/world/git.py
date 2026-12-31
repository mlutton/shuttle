"""The place's repository: the real set.

Every call is made with exactly the environment it is given and nothing from the caller's; the
shell builds it (shuttle.core.place.git_environment).
"""

import contextlib
import os
import re
import signal
import stat
import subprocess
import time
from collections.abc import Mapping, Sequence

from shuttle.core.shapes import (
    FreezeAnswer,
    GitOperations,
    LimitPassed,
    OpeningRead,
    PackageFacts,
    PlaceFacts,
)

_COMMIT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_HOOK_KEY = re.compile(rb"hook\.(?:(.*)\.)?[a-z][a-z0-9-]*", re.DOTALL)

_INDEX_ENTRY = re.compile(
    rb"([A-Za-z]) ([0-7]{6}) ([0-9a-f]{40}|[0-9a-f]{64}) [0-3]\t(.+)", re.DOTALL
)
_SUBMODULE_MODE = "160000"

# How long git is given to end after the stop signal before it is killed, and how long the group
# is waited for after the kill. Git removes its own lock file when it is stopped by the signal, and
# leaves it when it is killed; under the reftable backend a lock left behind blocks every later
# write of the repository, so the signal comes first.
_STOP_GRACE_SECONDS = 2.0
_POLL_SECONDS = 0.02


def _group_alive(process: subprocess.Popen[bytes]) -> bool:
    """Whether any process of the group the call started is still there. The leader is reaped
    first, so it does not count once it has ended; a member that cannot be signalled is not one
    this can stop, and reads as gone."""
    process.poll()
    try:
        os.killpg(process.pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _signal_group(process: subprocess.Popen[bytes], number: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, number)  # an error: the group is gone, or holds nothing to signal


def _wait_for_group(process: subprocess.Popen[bytes]) -> bool:
    end = time.monotonic() + _STOP_GRACE_SECONDS
    while _group_alive(process):
        if time.monotonic() >= end:
            return False
        time.sleep(_POLL_SECONDS)
    return True


def _stop_group(process: subprocess.Popen[bytes]) -> bool:
    """Stop git and whatever it started in its group: the stop signal, a grace, then the kill.
    True when nothing of the group is left; False when it is still there after the kill."""
    if not _group_alive(process):
        return True
    _signal_group(process, signal.SIGTERM)
    if _wait_for_group(process):
        return True
    _signal_group(process, signal.SIGKILL)
    return _wait_for_group(process)


def _run(
    command: Sequence[str],
    environment: Mapping[str, str],
    deadline: float | None,
    given: bytes | None,
    stderr: int,
) -> subprocess.CompletedProcess[bytes]:
    """Run git. With a deadline (a `time.monotonic` value) the process starts in a session of its
    own and is waited for, its output pipe included, until the deadline; past it the group is
    stopped (the stop signal, a grace, the kill, then a wait of one more grace for it to end) and
    LimitPassed is raised. Any other error while waiting stops the group too and goes up as it
    is. With no deadline git is run without a bound."""
    if deadline is None:
        return subprocess.run(
            list(command),
            env=dict(environment),
            input=given,
            stdin=None if given is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=stderr,
        )
    if deadline - time.monotonic() <= 0:
        raise LimitPassed("no time left to start git")
    process = subprocess.Popen(
        list(command),
        env=dict(environment),
        stdin=subprocess.PIPE if given is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=stderr,
        start_new_session=True,
    )
    stopped = False
    try:
        try:
            out, err = process.communicate(given, timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            ended = _stop_group(process)
            stopped = True
            if not ended:
                raise LimitPassed("git passed its limit and was not stopped") from None
            raise LimitPassed("git passed its limit and was stopped") from None
        return subprocess.CompletedProcess(list(command), process.returncode, out, err)
    finally:
        if not stopped:  # a group that was stopped once is not waited for twice
            _stop_group(process)
        for pipe in (process.stdin, process.stdout, process.stderr):
            if pipe is not None:
                pipe.close()


def _deadline(seconds: float | None) -> float | None:
    return None if seconds is None else time.monotonic() + seconds


def _git(
    place: str,
    environment: Mapping[str, str],
    *arguments: str,
    given: bytes | None = None,
    deadline: float | None = None,
) -> subprocess.CompletedProcess[bytes]:
    return _run(["git", "-C", place, *arguments], environment, deadline, given, subprocess.DEVNULL)


def _nested_repositories(place: str) -> list[str]:
    """Folders below the top of the place that hold a `.git` (a folder or a file), whether or
    not git ignores them. Links are not followed and a repository found is not entered."""

    def refuse(error: OSError) -> None:
        raise error

    found: list[str] = []
    for folder, names, files in os.walk(place, onerror=refuse):
        if folder == place:
            names[:] = [name for name in names if name != ".git"]
            continue
        if ".git" in names or ".git" in files:
            found.append(os.path.relpath(folder, place))
            names.clear()
    return found


def _filtered_paths(place: str, environment: Mapping[str, str]) -> list[str]:
    """Tracked paths that carry a `filter` attribute (set, unset or given a value), by every
    source git reads attributes from. Reading attributes runs no command."""
    listed = _git(place, environment, "ls-files", "-z")
    if listed.returncode != 0:
        raise OSError(f"git ls-files failed with status {listed.returncode}")
    if not listed.stdout:
        return []
    asked = _git(place, environment, "check-attr", "-z", "--stdin", "filter", given=listed.stdout)
    if asked.returncode != 0:
        raise OSError(f"git check-attr failed with status {asked.returncode}")
    fields = asked.stdout.split(b"\0")
    triples = zip(fields[0::3], fields[2::3], strict=False)
    return sorted({os.fsdecode(path) for path, value in triples if value != b"unspecified"})


def _index_entries(place: str, environment: Mapping[str, str]) -> list[tuple[str, str, str, str]]:
    listed = _index_listing(place, environment)
    return [(tag, mode, named, os.fsdecode(path)) for tag, mode, named, path in listed]


def _index_listing(place: str, environment: Mapping[str, str]) -> list[tuple[str, str, str, bytes]]:
    """Each entry of the index: its tag (`H` for an ordinary one), mode, object id and path.
    A path is git's own bytes: text does not give them back under every encoding.
    Git leaves out the entries below a tree it cannot read and still exits 0, so any word on
    standard error is an error, a harmless warning included: a listing that may be short is not
    one to decide on. Any other shape of entry is an error, never a guess."""
    listed = _run(
        ["git", "-C", place, "ls-files", "-v", "-s", "-z"],
        environment,
        None,
        None,
        subprocess.PIPE,
    )
    if listed.returncode != 0:
        raise OSError(f"git ls-files failed with status {listed.returncode}")
    if listed.stderr:
        raise OSError("git ls-files reported a problem with the index")
    entries = []
    for entry in listed.stdout.split(b"\0"):
        if entry:
            found = _INDEX_ENTRY.fullmatch(entry)
            if found is None:
                raise OSError("git ls-files gave an entry of an unexpected shape")
            tag, mode, named = (os.fsdecode(part) for part in found.groups()[:3])
            entries.append((tag, mode, named, found[4]))
    return entries


def opening_file_ids(
    place: str, environment: Mapping[str, str], regular_modes: Sequence[str]
) -> OpeningRead:
    """One git process hashes all the files, however many there are."""
    try:
        entries = _index_listing(place, environment)
    except OSError as error:
        raise OSError(f"tracked files could not be listed ({error.strerror or error})") from None
    paths: list[bytes] = []
    for _, mode, _, path in entries:
        if mode not in regular_modes:
            continue
        full = os.path.join(os.fsencode(place), path)
        try:
            parent = os.path.dirname(full)
            if os.path.realpath(parent) == parent and stat.S_ISREG(os.lstat(full).st_mode):
                paths.append(path)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            raise OSError(f"tracked file {os.fsdecode(path)!r}: bytes cannot be read") from None

    ids = _hash_paths(place, environment, paths) if paths else []
    return OpeningRead(entries, paths, ids)


def _hash_paths(place: str, environment: Mapping[str, str], paths: list[bytes]) -> list[str]:
    # The batch protocol accepts C strings. These escapes preserve whole filesystem names.
    names = b"".join(
        b'"' + path.replace(b"\\", b"\\\\").replace(b'"', b'\\"').replace(b"\n", b"\\n") + b'"\n'
        for path in paths
    )
    try:
        done = _git(place, environment, "hash-object", "--no-filters", "--stdin-paths", given=names)
    except OSError:
        raise OSError(
            "tracked files: bytes cannot be read (git hash-object could not run)"
        ) from None
    ids = done.stdout.decode("ascii", "replace").splitlines()
    if done.returncode:
        # git answers in order, so the first name with no answer is the one it could not read
        named = "tracked files"
        if len(ids) < len(paths):
            named = f"tracked file {os.fsdecode(paths[len(ids)])!r}"
        raise OSError(f"{named}: bytes cannot be read (git hash-object)")
    if not all(_COMMIT_ID.fullmatch(oid) for oid in ids):
        raise OSError("tracked files: bytes cannot be read (git hash-object gave no object id)")
    return ids


def _attributes_missing(
    place: str, environment: Mapping[str, str], entries: Sequence[tuple[str, str, str, str]]
) -> list[str]:
    """The tracked `.gitattributes` files git can read no object for, each once. Asked of the
    index and not of the working files: git reads attributes from the object wherever it does not
    take them from the file, and reads a missing one as no attributes. A submodule entry of the
    name is not an attribute file."""
    asked = [
        (named, path)
        for _, mode, named, path in entries
        if mode != _SUBMODULE_MODE and path.rsplit("/", 1)[-1] == ".gitattributes"
    ]
    if not asked:
        return []
    given = "".join(f"{named}\n" for named, _ in asked).encode()
    answered = _git(place, environment, "cat-file", "--batch-check=%(objecttype)", given=given)
    if answered.returncode != 0:
        raise OSError(f"git cat-file failed with status {answered.returncode}")
    lines = os.fsdecode(answered.stdout).split("\n")
    if lines.pop() != "" or len(lines) != len(asked):
        raise OSError("git cat-file gave another count of answers than asked")
    missing: list[str] = []
    for (named, path), line in zip(asked, lines, strict=True):
        if line == f"{named} missing":
            missing.append(path)
        elif line != "blob":
            raise OSError("git cat-file gave an answer of an unexpected kind")
    return list(dict.fromkeys(missing))


def look_at_place(
    place: str, environment: Mapping[str, str], plain_modes: Sequence[str]
) -> PlaceFacts:
    missing: PlaceFacts = {
        "exists": False,
        "is_checkout": False,
        "head": None,
        "unclean": [],
        "nested": [],
        "filtered": [],
        "attributes_missing": [],
        "submodule_entries": [],
        "tracked_paths": [],
    }
    if not os.path.isdir(place):
        return missing
    top = _git(place, environment, "rev-parse", "--show-toplevel")
    if top.returncode != 0 or os.path.realpath(os.fsdecode(top.stdout.rstrip(b"\n"))) != (
        os.path.realpath(place)
    ):
        return {**missing, "exists": True}
    commit = _git(place, environment, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    text = os.fsdecode(commit.stdout).strip()
    head = text if commit.returncode == 0 and _COMMIT_ID.fullmatch(text) else None
    if head is None:
        return {**missing, "exists": True, "is_checkout": True}
    # before the status: comparing a file with a driver's attribute would run the driver
    filtered = _filtered_paths(place, environment)
    if filtered:
        return {
            "exists": True,
            "is_checkout": True,
            "head": head,
            "unclean": [],
            "nested": [],
            "filtered": filtered,
            "attributes_missing": [],
            "submodule_entries": [],
            "tracked_paths": [],
        }
    index = _index_entries(place, environment)
    attributes_missing = _attributes_missing(place, environment, index)
    if attributes_missing:
        return {
            "exists": True,
            "is_checkout": True,
            "head": head,
            "unclean": [],
            "nested": [],
            "filtered": [],
            "attributes_missing": attributes_missing,
            "submodule_entries": [],
            "tracked_paths": [],
        }
    # before the status: comparing a submodule with its entry reads the repository at its path
    submodule_entries = list(
        dict.fromkeys(path for _, mode, _, path in index if mode not in plain_modes)
    )
    if submodule_entries:
        return {
            "exists": True,
            "is_checkout": True,
            "head": head,
            "unclean": [],
            "nested": [],
            "filtered": [],
            "attributes_missing": [],
            "submodule_entries": submodule_entries,
            "tracked_paths": [],
        }
    status = _git(
        place,
        environment,
        "status",
        "--porcelain=v1",
        "-z",
        "--untracked-files=normal",
        "--no-renames",
    )
    if status.returncode != 0:
        raise OSError(f"git status failed with status {status.returncode}")
    entries = [os.fsdecode(entry[3:]) for entry in status.stdout.split(b"\0") if entry]
    return {
        "exists": True,
        "is_checkout": True,
        "head": head,
        "unclean": entries,
        "nested": _nested_repositories(place),
        "filtered": [],
        "attributes_missing": [],
        "submodule_entries": [],
        "tracked_paths": list(dict.fromkeys(path for _, _, _, path in index)),
    }


def commit_paths(place: str, environment: Mapping[str, str], commit: str) -> list[str]:
    if not _COMMIT_ID.fullmatch(commit):
        raise ValueError("not a commit id")
    kind = _git(place, environment, "cat-file", "-t", commit)
    if kind.returncode != 0 or kind.stdout != b"commit\n":
        raise OSError("git could not find a commit at that id")
    listed = _git(place, environment, "ls-tree", "-r", "-z", "--full-tree", "--name-only", commit)
    if listed.returncode != 0:
        raise OSError(f"git ls-tree failed with status {listed.returncode}")
    return [os.fsdecode(path) for path in listed.stdout.split(b"\0") if path]


def look_at_package(folder: str, environment: Mapping[str, str]) -> PackageFacts:
    facts: PackageFacts = {
        "top_is_parent": False,
        "tracked": False,
        "head": None,
        "marked": False,
        "submodules": False,
        "filtered": False,
        "attributes_missing": False,
        "changed": None,
    }
    parent, name = os.path.split(folder)
    top = _git(parent, environment, "rev-parse", "--show-toplevel")
    if top.returncode != 0 or os.path.realpath(os.fsdecode(top.stdout.rstrip(b"\n"))) != (
        os.path.realpath(parent)
    ):
        return facts
    facts["top_is_parent"] = True
    commit = _git(parent, environment, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    text = os.fsdecode(commit.stdout).strip()
    if commit.returncode == 0 and _COMMIT_ID.fullmatch(text):
        facts["head"] = text
    index = _index_entries(parent, environment)
    wanted = f"{name}/__init__.py"
    facts["tracked"] = any(path == wanted for _, _, _, path in index)
    facts["marked"] = any(tag != "H" for tag, _, _, _ in index)
    facts["submodules"] = any(mode == _SUBMODULE_MODE for _, mode, _, _ in index)
    # before the status: comparing a file with a driver's attribute would run the driver, and
    # a submodule's own filters are not seen from here
    facts["filtered"] = bool(_filtered_paths(parent, environment))
    if facts["head"] is None or facts["marked"] or facts["submodules"] or facts["filtered"]:
        return facts
    facts["attributes_missing"] = bool(_attributes_missing(parent, environment, index))
    if facts["attributes_missing"]:
        return facts
    status = _git(parent, environment, "status", "--porcelain=v1", "-z", "--untracked-files=normal")
    if status.returncode != 0:
        raise OSError(f"git status failed with status {status.returncode}")
    facts["changed"] = bool(status.stdout)
    return facts


def git_folders(place: str, environment: Mapping[str, str]) -> list[str]:
    found: list[str] = []
    for option in ("--git-dir", "--git-common-dir"):
        done = _git(place, environment, "rev-parse", "--path-format=absolute", option)
        if done.returncode != 0 or not done.stdout.endswith(b"\n"):
            return []
        # one name and its line end: the name may hold a line end itself, so it is cut by one
        found.append(os.path.realpath(os.fsdecode(done.stdout[:-1])))
    return list(dict.fromkeys(found))


def ref_tips(place: str, environment: Mapping[str, str]) -> list[str]:
    """Where every reference of the place leads, as commits, and where the checkout is.

    A tag is followed to the commit it names (`%(*objectname)` follows a chain of tags to the
    end); one that ends at a tree or a file holds no history and is left out. Shuttle's own
    references (the closing freeze's) are left out, so its commit is never one the tool made.
    Any other answer than the one asked for is an error, never a guess."""
    listed = _git(
        place,
        environment,
        "for-each-ref",
        "--format=%(refname)%09%(objecttype)%09%(*objecttype)%09%(objectname)%09%(*objectname)",
    )
    if listed.returncode != 0:
        raise OSError(f"git for-each-ref failed with status {listed.returncode}")
    tips: list[str] = []
    for line in os.fsdecode(listed.stdout).splitlines():
        fields = line.split("\t")
        if len(fields) != 5:
            raise OSError("git for-each-ref gave a line of an unexpected shape")
        if fields[0].startswith("refs/shuttle/"):
            continue
        _, kind, peeled_kind, named, peeled = fields
        found = named if kind == "commit" else peeled if peeled_kind == "commit" else None
        if found is not None:
            if not _COMMIT_ID.fullmatch(found):
                raise OSError("git for-each-ref gave an id that is not a commit id")
            tips.append(found)
    head = _git(place, environment, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    text = os.fsdecode(head.stdout).strip()
    if head.returncode != 0 or not _COMMIT_ID.fullmatch(text):
        raise OSError("the checkout has no commit")
    return list(dict.fromkeys([*tips, text]))


def commits_beyond(place: str, environment: Mapping[str, str], tips: Sequence[str]) -> int:
    """How many commits the place's references and checkout reach that `tips` do not. The tips
    reach git on its standard input, so any number of them fit."""
    if not all(_COMMIT_ID.fullmatch(tip) for tip in tips):
        raise ValueError("a tip is not a commit id")
    counted = _git(
        place,
        environment,
        "rev-list",
        "--count",
        "--exclude=refs/shuttle/*",
        "--all",
        "HEAD",
        "--stdin",
        given="".join(f"^{tip}\n" for tip in tips).encode(),
    )
    text = os.fsdecode(counted.stdout).strip()
    if counted.returncode != 0 or not (text.isascii() and text.isdigit()):
        raise OSError(f"git rev-list failed with status {counted.returncode}")
    return int(text)


def _branch_lines(
    place: str, environment: Mapping[str, str], deadline: float | None
) -> list[tuple[str, str, str]]:
    """Each branch with the commit it leads to and the branch it is a link to (empty for an
    ordinary one). A tab ends a name, which cannot hold a control character. Git skips a broken
    reference with a warning and still exits 0, so any word on standard error is an error: a
    list that may be missing a branch is not one to decide on. Any other shape of answer is an
    error, never a guess."""
    listed = _run(
        [
            "git",
            "-C",
            place,
            "for-each-ref",
            "--format=%(refname)%09%(objecttype)%09%(objectname)%09%(symref)",
            "refs/heads/",
        ],
        environment,
        deadline,
        None,
        subprocess.PIPE,
    )
    if listed.returncode != 0:
        raise OSError(f"git for-each-ref failed with status {listed.returncode}")
    if listed.stderr:
        raise OSError("git for-each-ref reported a problem with a reference")
    found: list[tuple[str, str, str]] = []
    for line in os.fsdecode(listed.stdout).splitlines():
        fields = line.split("\t")
        if len(fields) != 4 or not fields[0].startswith("refs/heads/"):
            raise OSError("git for-each-ref gave a line of an unexpected shape")
        _, kind, named, symref = fields
        if kind != "commit" or not _COMMIT_ID.fullmatch(named):
            raise OSError("git for-each-ref gave a branch that does not lead to a commit")
        found.append((fields[0][len("refs/heads/") :], named, symref))
    return found


def branch_tips(
    place: str, environment: Mapping[str, str], seconds: float | None
) -> dict[str, str]:
    lines = _branch_lines(place, environment, _deadline(seconds))
    return {name: commit for name, commit, _ in lines}


def configured_hooks(
    place: str, environment: Mapping[str, str], seconds: float | None
) -> list[str]:
    """Read NUL-terminated hook keys. A section and variable alone have no name; a subsection
    between them is the name, even if empty. Preserve the subsection's bytes for git."""
    listed = _git(
        place,
        environment,
        "config",
        "-z",
        "--name-only",
        "--get-regexp",
        r"^hook\.",
        deadline=_deadline(seconds),
    )
    if listed.returncode == 1:
        return []
    if listed.returncode != 0:
        raise OSError(f"git config failed with status {listed.returncode}")
    keys = listed.stdout.split(b"\0")
    if len(keys) < 2 or keys.pop() != b"":
        raise OSError("git config gave a listing of an unexpected shape")
    names = []
    for key in keys:
        matched = _HOOK_KEY.fullmatch(key)
        if matched is None:
            raise OSError("git config gave a key of an unexpected shape")
        if matched[1] is not None:
            names.append(os.fsdecode(matched[1]))
    return names


def symbolic_branches(
    place: str, environment: Mapping[str, str], names: Sequence[str]
) -> list[str]:
    """Which of the named branches are links to another branch, one that leads nowhere included:
    a listing leaves a dangling link out without a word, so each name is asked about. Each name
    is put after `refs/heads/`, so it cannot be read as an option; one with a control character
    or a leading dash is refused before git is asked."""
    found: list[str] = []
    for name in names:
        if not name or name.startswith("-") or any(c < " " or c == "\x7f" for c in name):
            raise ValueError("not a branch name to ask about")
        asked = _git(place, environment, "symbolic-ref", "-q", f"refs/heads/{name}")
        if asked.returncode == 0:
            found.append(name)
        elif asked.returncode != 1:  # 1 is "not a link": any other answer is no answer
            raise OSError(f"git symbolic-ref failed with status {asked.returncode}")
    return found


def checked_out_branches(place: str, environment: Mapping[str, str]) -> list[str]:
    """The branches checked out in any working copy of the repository. The list is read with
    `-z`, so a path with a line end in it cannot add a line; an entry git marks prunable is a
    working copy that is gone from disk and holds nothing."""
    listed = _git(place, environment, "worktree", "list", "--porcelain", "-z")
    if listed.returncode != 0:
        raise OSError(f"git worktree list failed with status {listed.returncode}")
    found: list[str] = []
    entry: list[bytes] = []
    for field in [*listed.stdout.split(b"\0"), b""]:
        if field:
            entry.append(field)
            continue
        if entry and not any(line.split(b" ")[0] == b"prunable" for line in entry):
            found.extend(
                os.fsdecode(line[len(b"branch refs/heads/") :])
                for line in entry
                if line.startswith(b"branch refs/heads/")
            )
        entry = []
    return list(dict.fromkeys(found))


def update_ref(
    place: str,
    environment: Mapping[str, str],
    reference: str,
    new: str,
    old: str,
    seconds: float | None,
) -> None:
    if not reference.startswith("refs/heads/") or not _COMMIT_ID.fullmatch(new):
        raise ValueError("not a branch reference and a commit id")
    if old and not _COMMIT_ID.fullmatch(old):
        raise ValueError("the old value is neither a commit id nor empty")
    # `update-ref --no-deref` never writes through a link, but it replaces one with a plain
    # branch when the old value matches what the link leads to; a link is refused instead.
    deadline = _deadline(seconds)  # one deadline for both git calls
    link = _git(place, environment, "symbolic-ref", "-q", reference, deadline=deadline)
    if link.returncode != 1:
        raise OSError(f"{reference[:80]!r} is a link to another branch, or git could not say")
    done = _git(
        place, environment, "update-ref", "--no-deref", reference, new, old, deadline=deadline
    )
    if done.returncode != 0:
        raise OSError(f"git did not write {reference[:80]!r} (status {done.returncode})")


def freeze_reference_there(place: str, environment: Mapping[str, str], reference: str) -> bool:
    """Whether the exact reference, or one below its name, is in the repository (a place linked
    from it asks the repository's common folder). `rev-parse --verify --quiet` exits 0 for a
    reference that is there, loose or packed, even one naming an object that is not (`show-ref`
    errors on that one), and 1 for one that is not; `for-each-ref` adds what is below the name
    and never matches a longer name (`r-10` for `r-1`). Any other exit is no answer. A reference
    git cannot read (garbage), and a link to a branch that is not there, read absent here and
    are stopped by the freeze; a link to a branch that is there reads as there and is refused at
    the start."""
    if not reference.startswith("refs/shuttle/freeze/") or any(c < " " for c in reference):
        raise ValueError("not a closing reference to ask about")
    found = _git(place, environment, "rev-parse", "--verify", "--quiet", reference)
    if found.returncode == 0:
        return True
    if found.returncode != 1:
        raise OSError(f"git rev-parse failed with status {found.returncode}")
    listed = _git(place, environment, "for-each-ref", "--format=%(refname)", reference)
    if listed.returncode != 0:
        raise OSError(f"git for-each-ref failed with status {listed.returncode}")
    return bool(listed.stdout.strip())


def freeze(
    command: Sequence[str], environment: Mapping[str, str], record: bytes = b""
) -> FreezeAnswer:
    done = subprocess.run(
        list(command),
        env=dict(environment),
        input=record,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    return FreezeAnswer(done.returncode, done.stdout)


GIT = GitOperations(
    look_at_place=look_at_place,
    opening_file_ids=opening_file_ids,
    git_folders=git_folders,
    ref_tips=ref_tips,
    commits_beyond=commits_beyond,
    commit_paths=commit_paths,
    look_at_package=look_at_package,
    freeze_reference_there=freeze_reference_there,
    branch_tips=branch_tips,
    configured_hooks=configured_hooks,
    checked_out_branches=checked_out_branches,
    symbolic_branches=symbolic_branches,
    update_ref=update_ref,
)
