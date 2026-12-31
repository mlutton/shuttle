"""The place: a linked working copy of the caller's repository, as pure decisions.

Looking at the place and freezing it are done through the world's git operations
(shuttle.core.shapes.GitOperations); what is found, and what to make of it, is decided here.

The place's `.git` is where git looks for the repository, and an executor can write the place.
So the git folders are found once, before any executor, and every later git call and box is
given them; a place whose git folder could be moved from inside the place is refused.

Every git call Shuttle makes is given exactly the environment built here, so it reads nothing of
the caller's: not their global or system configuration, hooks, signing settings, identity,
editor, ignore file or attributes, and never asks a question. A git call fetches nothing: an
object the repository lacks is one git cannot read. Settings written in the place's
own repository configuration are overridden the same way (git reads configuration passed through
`GIT_CONFIG_COUNT` last).
"""

import json
import re
from collections.abc import Mapping, Sequence

from shuttle.core import boundary, pairs, refusals
from shuttle.core.refusals import Found
from shuttle.core.shapes import (
    FreezeAnswer,
    LookedPlace,
    OpeningFileId,
    OpeningRead,
    PackageFacts,
    Pair,
    Repository,
    StepResult,
)

_INPUT = "input_check"

# Settings that are the same for every call. A pair is (name, value).
_FIXED_SETTINGS = (
    ("core.hooksPath", "/dev/null"),
    ("core.fsmonitor", "false"),
    ("core.untrackedCache", "false"),
    ("core.autocrlf", "false"),
    ("core.safecrlf", "false"),
    ("core.excludesFile", "/dev/null"),
    ("core.attributesFile", "/dev/null"),
    ("commit.gpgsign", "false"),
    ("tag.gpgsign", "false"),
    ("gc.auto", "0"),
    ("maintenance.auto", "false"),
    # a listing of the index with nothing wrong writes nothing to standard error
    ("advice.sparseIndexExpanded", "false"),
)

NEUTRAL_NAME = "Shuttle"
# The neutral author and committer: a name, no address and a fixed date, so the same files give
# the same commit.
_NEUTRAL_DATE = "946684800 +0000"

REGULAR_MODES = ("100644", "100755")
# The modes of an index entry that is a file or a link. A place whose index holds an entry of any
# other mode is refused.
PLAIN_MODES = (*REGULAR_MODES, "120000")

# How many names an explanation of what is unclean lists.
_NAMES_SHOWN = 3


def git_environment(path: str | None, repository: Repository | None = None) -> dict[str, str]:
    """The whole environment of a git call: PATH (so git is found) and what makes the call
    independent of the caller's configuration, with the neutral identity. With `repository`,
    git is told where the repository and its working tree are and never asks the place."""
    environment = {} if path is None else {"PATH": path}
    environment.update(
        {
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ATTR_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_OPTIONAL_LOCKS": "0",  # looking never rewrites the caller's index
            "GIT_NO_LAZY_FETCH": "1",
            # no transport at all, which holds for a git that does not know the variable above
            "GIT_ALLOW_PROTOCOL": "",
            "GIT_EDITOR": ":",
            "GIT_ASKPASS": ":",
            "GIT_CONFIG_COUNT": str(len(_FIXED_SETTINGS)),
            "GIT_AUTHOR_NAME": NEUTRAL_NAME,
            "GIT_AUTHOR_EMAIL": "",
            "GIT_AUTHOR_DATE": _NEUTRAL_DATE,
            "GIT_COMMITTER_NAME": NEUTRAL_NAME,
            "GIT_COMMITTER_EMAIL": "",
            "GIT_COMMITTER_DATE": _NEUTRAL_DATE,
            "LC_ALL": "C",
        }
    )
    for number, (name, value) in enumerate(_FIXED_SETTINGS):
        environment[f"GIT_CONFIG_KEY_{number}"] = name
        environment[f"GIT_CONFIG_VALUE_{number}"] = value
    if repository is not None:
        environment["GIT_DIR"] = repository["git_dir"]
        environment["GIT_COMMON_DIR"] = repository["common_dir"]
        environment["GIT_WORK_TREE"] = repository["work_tree"]
    return environment


def without_hooks(environment: Mapping[str, str], names: Sequence[str]) -> dict[str, str]:
    """Switch off each named hook, preserving the given settings and the names verbatim."""
    result = dict(environment)
    if not names:
        return result
    start = int(environment["GIT_CONFIG_COUNT"])
    distinct = dict.fromkeys(names)
    for number, name in enumerate(distinct, start):
        result[f"GIT_CONFIG_KEY_{number}"] = f"hook.{name}.enabled"
        result[f"GIT_CONFIG_VALUE_{number}"] = "false"
    result["GIT_CONFIG_COUNT"] = str(start + len(distinct))
    return result


def movable_repository(at: str, git_link: bool, git_folders: Sequence[str]) -> bool:
    """Whether something an executor can write decides where the repository of the place at `at`
    is: its `.git` is a link, or a git folder lies in the place anywhere but at or under `.git`
    (the box makes `.git` read-only, which does not stop a folder above a deeper one being
    renamed). `at` and the folders are resolved."""
    own = at.rstrip("/") + "/.git"
    return git_link or any(
        refusals.inside_folder(folder, at) and not refusals.inside_folder(folder, own)
        for folder in git_folders
    )


def recorded_repository(facts: LookedPlace) -> Repository:
    """What a run keeps of a place that may be run on: git names the place's own git folder
    first and the shared one last, and the same folder is named once."""
    return {
        "git_dir": facts["git_folders"][0],
        "common_dir": facts["git_folders"][-1],
        "work_tree": facts["at"],
    }


def usable_place(place: object) -> bool:
    """A place that can be looked at: text, not empty, and a path (no NUL)."""
    return isinstance(place, str) and bool(place) and "\0" not in place


def _shown(names: list[str]) -> str:
    listed = ", ".join(
        repr(name) if name else "the top of the place" for name in names[:_NAMES_SHOWN]
    )
    more = len(names) - _NAMES_SHOWN
    return listed + (f" and {more} more" if more > 0 else "")


class _TrackedFolder:
    __slots__ = ("children", "end", "entries", "first_path")

    def __init__(self, first_path: str, end: int) -> None:
        self.first_path = first_path
        self.end = end
        self.children: dict[str, _TrackedFolder] = {}
        self.entries: set[str] = set()


def git_shaped_folders(paths: Sequence[str]) -> list[str]:
    """The folders, the top as "", whose tracked entries are shaped like a git folder.

    Names only, with letter case folded over whole paths: git takes such a folder of ordinary
    tracked files for a repository and runs what its configuration names, and a case-folding
    filesystem merges names that differ in case. It refuses more than git takes (no content or
    mode is read), which a rename cures."""
    top = _TrackedFolder("", 0)
    folders = [top]
    for path in paths:
        folder, end = top, 0
        for name, folded in zip(path.split("/"), path.casefold().split("/"), strict=True):
            if folded in ("head", "objects", "refs", "commondir"):
                folder.entries.add(folded)
            end += len(name)
            if end == len(path):
                break
            if folded not in folder.children:
                # Keep the first spelling without copying a prefix at every depth.
                child = _TrackedFolder(path, end)
                folder.children[folded] = child
                folders.append(child)
            folder = folder.children[folded]
            end += 1
    return sorted(
        folder.first_path[: folder.end]
        for folder in folders
        if {"head", "commondir"} <= folder.entries or {"head", "objects", "refs"} <= folder.entries
    )


def check_place(place: object, facts: LookedPlace | None) -> Found | None:
    """The refusal for what looking at the place found, or None when the place may be run on.

    `facts` is None when the place could not be looked at (no usable path given). A nested
    repository is named before the unclean state it also causes (git lists it as a new file).
    """
    if facts is None or not usable_place(place) or not facts["exists"]:
        if place is None:
            return _refused(
                "place_missing",
                "the document has no place; give the path of a linked working copy of the "
                "repository",
            )
        return _refused(
            "place_missing",
            f"the place {place!r} is not a folder that is there; give the path of a linked "
            "working copy of the repository",
        )
    if movable_repository(facts["at"], facts["git_link"], facts["git_folders"]):
        return _refused(
            "place_not_a_git_checkout",
            f"the place {place!r} has a .git that is a link, or a git folder inside it other than "
            ".git; make a linked working copy with git worktree add, whose .git is a file",
        )
    if not facts["is_checkout"] or not facts["head"]:
        return _refused(
            "place_not_a_git_checkout",
            f"the place {place!r} is not the top of a git working copy with a commit; give a "
            "checkout made for this run (for instance with git worktree add)",
        )
    if not facts["git_folders"]:
        return _refused(
            "place_not_a_git_checkout",
            f"git cannot name the git folders of the place {place!r}; make a linked working copy "
            "with git worktree add",
        )
    return _contents_refusal(place, facts)


def _contents_refusal(place: object, facts: LookedPlace) -> Found | None:
    if facts["filtered"]:
        return _refused(
            "place_has_filter_attribute",
            f"the place {place!r} has files with a filter attribute, for instance "
            f"{facts['filtered'][0]!r}; filter drivers are not supported and never run; remove "
            "the attribute from the repository",
        )
    if facts["attributes_missing"]:
        return _refused(
            "place_attributes_not_readable",
            f"the place {place!r} was not run on: git can read no object for "
            f"{_shown(facts['attributes_missing'])}, which the place tracks, so whether a file "
            "has a filter attribute could not be established",
        )
    if facts["submodule_entries"]:
        return _refused(
            "place_has_nested_repository",
            f"the place {place!r} has a submodule entry at {_shown(facts['submodule_entries'])}; "
            "submodules are not supported; remove the entry from the index, remove any "
            "repository at that path, and commit",
        )
    shaped = git_shaped_folders(facts["tracked_paths"])
    if shaped:
        return _refused(
            "place_has_nested_repository",
            f"the place {place!r} has a tracked folder shaped like a git folder at "
            f"{_shown(shaped)}; rename or remove one of its entries and commit",
        )
    if facts["nested"]:
        return _refused(
            "place_has_nested_repository",
            f"the place {place!r} holds a repository of its own at {_shown(facts['nested'])}; "
            "remove it from the place",
        )
    if facts["unclean"]:
        return _refused(
            "place_has_uncommitted_changes",
            f"the place {place!r} has uncommitted or new unignored files: "
            f"{_shown(facts['unclean'])}; commit them, remove them or ignore them",
        )
    return None


def _refused(reason: str, problem: str) -> Found:
    return {"reason": reason, "step": _INPUT, "problem": problem}


_COMMIT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def opening_result(refusal: Found | None, facts: LookedPlace | None, seconds: float) -> StepResult:
    """The opening fingerprint step's result: the place's own commit, taken after the checkout
    was confirmed clean. A place that is not clean now has no fingerprint."""
    if refusal or facts is None or facts["head"] is None:
        return {"ok": False, "duration_seconds": seconds}
    return {"ok": True, "fingerprint": facts["head"], "duration_seconds": seconds}


def opening_files(read: OpeningRead) -> list[OpeningFileId]:
    """Each index entry with the id of its bytes on disk, or None where no file was asked.

    Raises ValueError when git did not answer once for each file asked."""
    if len(read.ids) != len(read.paths):
        first = len(read.ids)
        named = "tracked files"
        if first < len(read.paths):
            named = f"tracked file {read.paths[first].decode('utf-8', 'backslashreplace')!r}"
        raise ValueError(f"{named}: bytes cannot be read (another count of answers than asked)")
    raw = dict(zip(read.paths, read.ids, strict=True))
    return [(path, tag, mode, oid, raw.get(path)) for tag, mode, oid, path in read.entries]


def opening_file_record(files: Sequence[OpeningFileId]) -> bytes:
    return b"".join(
        raw.encode("ascii") + b" " + path + b"\0"
        for path, tag, mode, indexed, raw in files
        if tag == "H" and mode in REGULAR_MODES and raw is not None and raw != indexed
    )


def package_commit(facts: PackageFacts) -> str | None:
    """The commit Shuttle's own code is at, or None when it cannot be told: only a checkout whose
    top is the folder above the package, that tracks it and holds no change, says which code is
    running. Anything that keeps git from seeing a change, or would run a command to see it,
    leaves the answer untold."""
    told = (
        facts["top_is_parent"]
        and facts["tracked"]
        and not facts["marked"]
        and not facts["submodules"]
        and not facts["filtered"]
        and not facts["attributes_missing"]
        and facts["changed"] is False
    )
    return facts["head"] if told else None


def own_commits(
    stop_confirmed: bool, tips_before: Sequence[str] | None, beyond: int | None
) -> Pair:
    """The receipt's `tool_made_own_commits`, from what Shuttle saw of the place itself and never
    from the tool's output or the command it was given.

    `tips_before` are the commits the place's references and checkout led to before the executor
    started and `beyond` is how many commits the place reaches now that they did not, counted
    after the executor's boundary was seen empty and before Shuttle's own closing freeze (which
    is made to a reference of Shuttle's, left out of both). A commit made on any branch or
    reference counts; a reference moved or deleted without a new commit does not. "Cannot tell"
    only when any of the three is not known: the boundary was not seen empty, or git could not be
    read at either end."""
    if not stop_confirmed or tips_before is None or beyond is None:
        return pairs.cannot_tell()
    return pairs.value(beyond > 0)


# The closing freeze. The place's files as they are, whatever the place's own history says, go
# into one commit made to a reference of Shuttle's own: a temporary index (never the place's own)
# is filled from the opening commit, then from every file in the place that the place's ignore
# rules do not exclude, and written as a tree. A tree equal to the opening commit's is the
# opening commit itself (nothing changed, no commit and no reference made); any other is committed
# with the opening commit as its parent, under the neutral identity of `git_environment`.
#
# No command from any configuration runs. Shuttle switches off each hook a configuration names
# before writing a reference. A filter driver (`filter.<name>.clean`, `.smudge`,
# `.process`) can only be defined in a configuration file, and git reads the configuration of
# the repository it works in. So the files are added in a repository made empty for the purpose:
# a scratch git directory, with no configuration of its own, whose working tree is the place and
# whose object directory is the place's (so the objects land where the commit needs them). No
# driver is defined there, whatever the place's own configuration, the executor's changes to it
# or the user's and the system's configuration say (those are not read: see `git_environment`),
# so an attribute naming a driver does nothing. A regular file with a differing added entry
# keeps the opening object's id if the bytes on disk match that object or
# the bytes it had at the start. It keeps the added mode. The raw ids that differed at the start
# arrive on standard input.
# `info/attributes` and `info/exclude` are copied in, so the ignore and attribute rules are the
# place's as before. The hook name listing (`config`) runs in the place's repository before the
# script. In the script, only `symbolic-ref` and `update-ref` work there; afterwards the
# commit's paths are listed there (`ls-tree`, which runs no filter).
# `symbolic-ref` asks whether a link is at the reference's name, because a git may read a link to
# a missing branch as absent and replace it, which `update-ref` alone would not refuse.
# The script is given the repository recorded before any executor in `GIT_DIR`,
# `GIT_COMMON_DIR` and `GIT_WORK_TREE`. Everything it takes from that repository is read while
# they are set; they are unset before the scratch repository is made, since `git init` would
# take them for the repository to make.
# A folder git cannot enter is a warning and not an error, so it is turned into a failure here,
# as an unreadable file is. A scope holds the script to its limit. The script is given the
# place, the opening commit, the reference and the message
# as arguments, never pasted into the text of the script. It ends by printing `done`.
FREEZE_SCRIPT = (
    "unset "
    + " ".join(boundary.BUS_VARIABLES)
    + r"""
set -e
cd -- "$1"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
objects=$(git rev-parse --path-format=absolute --git-path objects)
format=$(git rev-parse --show-object-format)
common=$(git rev-parse --path-format=absolute --git-common-dir)
attributes=$(git rev-parse --path-format=absolute --git-path info/attributes)
exclude=$(git rev-parse --path-format=absolute --git-path info/exclude)
unset GIT_DIR GIT_COMMON_DIR GIT_WORK_TREE
git init -q --template= --object-format="$format" "$scratch/git"
mkdir "$scratch/git/.git/info"
if [ -f "$attributes" ]; then cp -- "$attributes" "$scratch/git/.git/info/attributes"; fi
if [ -f "$exclude" ]; then cp -- "$exclude" "$scratch/git/.git/info/exclude"; fi
export GIT_DIR="$scratch/git/.git" GIT_WORK_TREE="$1" GIT_OBJECT_DIRECTORY="$objects"
export GIT_INDEX_FILE="$scratch/index"
git read-tree "$2"
git add -A 2> "$scratch/warnings"
if grep -q "^warning: could not open directory" "$scratch/warnings"; then exit 1; fi
# Python, not shell: git's names are NUL-delimited bytes, in any encoding.
"${5:-python3}" -I -S -B - "$2" "$scratch" 3<&0 <<'SHUTTLE_COMPARE'
import os
import subprocess
import sys

opening, scratch = sys.argv[1:]


def git(*args, data=None):
    result = subprocess.run(["git", *args], input=data, capture_output=True)
    if result.returncode:
        sys.exit(f"git {args[0]} failed with status {result.returncode}")
    return result.stdout


def hash_paths(paths, *options):
    # The batch protocol accepts C strings. Encode its delimiters without splitting paths.
    names = b"".join(
        b'"' + path.replace(b"\\", b"\\\\").replace(b'"', b'\\"').replace(b"\n", b"\\n") + b'"\n'
        for path in paths
    )
    return git("hash-object", *options, "--no-filters", "--stdin-paths", data=names).splitlines()


with os.fdopen(3, "rb") as given:
    start = {}
    for record in given.read().split(b"\0")[:-1]:
        oid, _, path = record.partition(b" ")
        start[path] = oid

diff = git("diff-index", "--cached", "--no-renames", "--raw", "--no-abbrev", "-z", opening)
fields = diff.split(b"\0")[:-1]
regular = (b"100644", b"100755")
candidates = []
for header, path in zip(fields[::2], fields[1::2], strict=True):
    old_mode, mode, oid, _, _ = header[1:].split()
    if old_mode in regular and mode in regular:
        candidates.append((path, mode, oid))

if candidates:
    kept = []
    for (path, mode, oid), raw in zip(
        candidates, hash_paths(path for path, _, _ in candidates), strict=True
    ):
        if raw == oid or raw == start.get(path):
            kept.append((path, mode, oid, raw))

    if kept:
        objects = git("cat-file", "--batch-check", data=b"".join(
            oid + b"\n" for _, _, oid, _ in kept
        ))
        repair = []
        for (path, _, oid, raw), line in zip(kept, objects.splitlines(), strict=True):
            found, kind, *_ = line.split()
            if found != oid or kind not in (b"blob", b"missing"):
                sys.exit("git cat-file did not identify an opening blob")
            if kind == b"missing":
                if raw == oid:
                    repair.append(path)
                else:
                    # The opening commit already names this object.
                    open(os.path.join(scratch, "missing-ok"), "wb").close()
        if repair:
            hash_paths(repair, "-w")
        git("update-index", "--info-only", "-z", "--index-info", data=b"".join(
            mode + b" " + oid + b"\t" + path + b"\0" for path, mode, oid, _ in kept
        ))
SHUTTLE_COMPARE
if [ -f "$scratch/missing-ok" ]; then
    tree=$(git write-tree --missing-ok)
else
    tree=$(git write-tree)
fi
commit=$2
if [ "$tree" != "$(git rev-parse "$2^{tree}")" ]; then
    commit=$(git commit-tree "$tree" -p "$2" -m "$4")
    (
        unset GIT_WORK_TREE GIT_OBJECT_DIRECTORY GIT_INDEX_FILE
        export GIT_DIR=$common
        status=0
        git symbolic-ref -q "$3" > /dev/null || status=$?
        [ "$status" = 1 ] || exit 1
        git update-ref --no-deref "$3" "$commit" ""
    )
fi
git diff-tree -r -z --no-renames --name-only --diff-filter=A "$2" "$tree" > "$scratch/added"
git diff-tree -r -z --no-renames --name-only --diff-filter=MT "$2" "$tree" > "$scratch/changed"
git diff-tree -r -z --no-renames --name-only --diff-filter=D "$2" "$tree" > "$scratch/deleted"
echo "commit $commit"
echo "added $(tr -cd '\0' < "$scratch/added" | wc -c)"
echo "changed $(tr -cd '\0' < "$scratch/changed" | wc -c)"
echo "deleted $(tr -cd '\0' < "$scratch/deleted" | wc -c)"
echo done
"""
)


def freeze_reference(request_id: str) -> str:
    """The reference the closing commit is made to: Shuttle's own, one per run."""
    return f"refs/shuttle/freeze/{request_id}"


def check_freeze_reference(request_id: str, exists: bool) -> Found | None:
    """The refusal when the repository already holds the closing reference of this request id, or
    None. The freeze would otherwise move a reference an earlier run made, which its caller uses
    as the next place. The reason's name says "branch"; it is in the published list of reasons,
    and the delivery branch has the same reason (`delivery.start_refusal`)."""
    if not exists:
        return None
    return _refused(
        "request_id_branch_exists",
        f"the reference {freeze_reference(request_id)} is already in the repository of the "
        "place, left by an earlier run with this request id, and the closing freeze never moves "
        "a reference; send the request again with a new request id",
    )


def freeze_message(request_id: str, thread: str, round_number: int) -> str:
    """The closing commit's message: one fixed line, then the request id, the thread and the round,
    each on a line of its own. Every value is written with `json.dumps`, so a value cannot add a
    line or a field of its own."""
    return "\n".join(
        (
            "shuttle: the files of the place at the end of a request",
            f"request: {json.dumps(request_id)}",
            f"thread: {json.dumps(thread)}",
            f"round: {json.dumps(round_number)}",
        )
    )


def freeze_argv(
    scope: str,
    limit_seconds: float,
    place: str,
    opening: str,
    request_id: str,
    thread: str,
    round_number: int,
    interpreter: str = "python3",
) -> list[str]:
    """The command that runs the freeze in a scope of its own with the limit on the scope.

    Raises ValueError for an opening commit that is not a commit id (it is passed on to git, and
    must never read as an option)."""
    if not _COMMIT_ID.fullmatch(opening):
        raise ValueError("the opening fingerprint is not a commit id")
    return boundary.scoped_argv(
        scope,
        limit_seconds,
        [
            "sh",
            "-c",
            FREEZE_SCRIPT,
            "sh",
            place,
            opening,
            freeze_reference(request_id),
            freeze_message(request_id, thread, round_number),
            interpreter,
        ],
    )


def freeze_time_left(limit_seconds: float, elapsed_seconds: float) -> float:
    """The seconds left to list configured hook names, with zero meaning the limit has passed."""
    return max(0.0, limit_seconds - elapsed_seconds)


def freeze_hook_read_failed(timed_out: bool, elapsed_seconds: float) -> StepResult:
    why = (
        "it ran out of its limit"
        if timed_out
        else "the names of configured hooks could not be read"
    )
    return {"ok": False, "duration_seconds": elapsed_seconds, "problem": _failure(why)}


def _count(value: str) -> int | None:
    return int(value) if value.isascii() and value.isdigit() else None


def parse_freeze_output(output: bytes) -> tuple[str, int, int, int] | None:
    """(commit, files added, changed, deleted) from what the script printed, or None when it is
    not exactly what the script prints on success (which ends with the line `done`)."""
    lines = output.decode("utf-8", errors="replace").split("\n")
    if lines[-2:] != ["done", ""] or len(lines) != 6:
        return None
    parts = [line.partition(" ") for line in lines[:4]]
    if [head for head, _, _ in parts] != ["commit", "added", "changed", "deleted"]:
        return None
    commit = parts[0][2]
    numbers = [_count(rest.strip()) for _, _, rest in parts[1:]]
    if not _COMMIT_ID.fullmatch(commit) or None in numbers:
        return None
    added, changed, deleted = (n for n in numbers if n is not None)
    return commit, added, changed, deleted


def closing_result(answer: FreezeAnswer | None, why_ended: str, seconds: float) -> StepResult:
    """The closing freeze step's result, from how the freeze's scope ended (`why_ended` is
    boundary.why_ended, read after the scope was stopped) and what the command said. Anything
    short of a full answer from a scope seen to end by itself is a failed freeze with no
    fingerprint and no counts."""
    failed: StepResult = {"ok": False, "duration_seconds": seconds}
    if answer is None:
        failed["problem"] = _failure("its command could not be started")
    elif why_ended == boundary.TIMED_OUT:
        failed["problem"] = _failure("it ran out of its limit")
    elif why_ended == boundary.NEVER_STARTED:
        failed["problem"] = _failure("its scope was never started")
    elif why_ended != boundary.ENDED:
        failed["problem"] = _failure("its scope could not be seen to end")
    elif answer.status != 0:
        failed["problem"] = _failure(f"git ended with status {answer.status}")
    elif (parsed := parse_freeze_output(answer.output)) is None:
        failed["problem"] = _failure("it did not give the answer it gives when it is done")
    else:
        commit, added, changed, deleted = parsed
        return {
            "ok": True,
            "fingerprint": commit,
            "files_added": added,
            "files_changed": changed,
            "files_deleted": deleted,
            "duration_seconds": seconds,
        }
    return failed


def checked_closing_result(result: StepResult, paths: Sequence[str] | None) -> StepResult:
    if paths is None:
        return {
            "ok": False,
            "duration_seconds": result["duration_seconds"],
            "problem": "the commit could not be listed; no closing fingerprint is given",
        }
    shaped = git_shaped_folders(paths)
    if not shaped:
        return result
    return {
        "ok": False,
        "duration_seconds": result["duration_seconds"],
        "problem": f"the commit holds a tracked folder shaped like a git folder at {_shown(shaped)}; "
        "no closing fingerprint is given",
        "git_shaped_folders": shaped,
    }


def _failure(why: str) -> str:
    return (
        f"the closing freeze failed ({why}); the files of the place were not frozen, so there is "
        "no closing fingerprint; the opening fingerprint stands and the place is left as found"
    )
