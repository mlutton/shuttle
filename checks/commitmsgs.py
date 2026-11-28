"""Refuses a branch whose commit messages hold text that must not be public.

Usage: commitmsgs.py   (run by checks/all.sh, from the project's root)
The commits checked are the ones the branch adds on top of its base: `git log <base>..<head>`.
Commits already on the base are never looked at. Where the range comes from:
  COMMIT_CHECK_REPO  the folder of the git repository (default: the current folder); the
                     pre-push hook sets it, because it runs the check in a copy that has no .git
  COMMIT_CHECK_HEAD  the tip of the branch (default: HEAD); the hosted job sets it to the pull
                     request's own head, not to the merge commit the hosting service builds
  COMMIT_CHECK_BASE  the base (default: origin/main, else main); the hosted job sets it to the
                     pull request's target
Output: one line per offending commit, "commit <short hash>: <rule>[, <rule>]", never the text
that broke the rule. If the range cannot be worked out (no repository, a base that is not there,
a shallow clone that does not reach the base) the one line says so and that is a failure, the way
a missing tool is: a check that cannot look must not read as one that looked and found nothing.
Exit codes: 0 nothing refused; 1 a commit refused, or the range could not be worked out.
"""

# These scripts read files and run tools; the ban on that is for the package, not for them.
# ruff: noqa: TID251

import os
import re
import subprocess
import sys

# The one place the patterns live. A rule is a name and a pattern; the email rule also has an
# exception, below.
SESSION_LINE = (
    "Claude-Session line",
    re.compile(r"^[ \t]*Claude-Session:", re.IGNORECASE | re.MULTILINE),
)
CLAUDE_LINK = ("claude.ai link", re.compile(r"claude\.ai/", re.IGNORECASE))
EMAIL = (
    "email address",
    # The last label is letters only and ends the address, so a version pin ("tool@1.2.3",
    # "actions/checkout@v4.1.0") is not one; "host:path" after it makes it an ssh address
    # ("git@host.com:org/repo.git"), not one either.
    re.compile(
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?![\w-])(?!:[\w~./-])"
    ),
)
HOME_PATH = (
    "home-folder path",
    # Not after a word character, dot, slash or hyphen, so "docs/home/x/y" is not one; the name
    # must start like a name, so the placeholder "/home/<name>/" is not one.
    re.compile(r"(?<![\w./-])/(?:home|Users)/[A-Za-z0-9_][\w.-]*"),
)
ALLOWED_EMAIL_ENDINGS = ("@users.noreply.github.com",)
ALLOWED_EMAILS = ("noreply@anthropic.com",)
SHORT_HASH = 7


def _is_allowed_email(address: str) -> bool:
    lowered = address.lower()
    return lowered in ALLOWED_EMAILS or lowered.endswith(ALLOWED_EMAIL_ENDINGS)


def broken_rules(message: str) -> list[str]:
    """The names of the rules the message breaks, each once, in a fixed order."""
    broken = []
    for name, pattern in (SESSION_LINE, CLAUDE_LINK):
        if pattern.search(message):
            broken.append(name)
    if any(not _is_allowed_email(found) for found in EMAIL[1].findall(message)):
        broken.append(EMAIL[0])
    if HOME_PATH[1].search(message):
        broken.append(HOME_PATH[0])
    return broken


def refusals(commits: list[tuple[str, str]]) -> list[str]:
    """One line per commit (hash, message) that breaks a rule. A line names the commit and the
    rules and quotes nothing from the message."""
    lines = []
    for commit, message in commits:
        broken = broken_rules(message)
        if broken:
            lines.append(f"commit {commit[:SHORT_HASH]}: {', '.join(broken)}")
    return lines


def parse_log(raw: bytes) -> list[tuple[str, str]]:
    """The output of `git log -z --format=%H%n%B`: records of hash, newline, message."""
    records = raw.decode("utf-8", errors="replace").split("\0")
    pairs = []
    for record in records:
        commit, _, message = record.strip("\n").partition("\n")
        if commit:
            pairs.append((commit, message))
    return pairs


class RangeError(Exception):
    """The commits the branch adds could not be worked out; the text is the reason, in a line."""


def _git(repo: str, *args: str) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(["git", "-C", repo, *args], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RangeError(f"git could not be run ({type(error).__name__})") from error


def _exists(repo: str, revision: str) -> bool:
    return _git(repo, "rev-parse", "--verify", "--quiet", f"{revision}^{{commit}}").returncode == 0


def added_commits(repo: str, base: str | None, head: str) -> list[tuple[str, str]]:
    if _git(repo, "rev-parse", "--git-dir").returncode != 0:
        raise RangeError("there is no git repository to read the commits from")
    if not _exists(repo, head):
        raise RangeError("the branch's head commit is not in this clone")
    candidates = [base] if base else ["origin/main", "main"]
    found = next((c for c in candidates if c and _exists(repo, c)), None)
    if found is None:
        raise RangeError(
            f"the base ({' or '.join(c for c in candidates if c)}) is not in this clone"
        )
    shallow = _git(repo, "rev-parse", "--is-shallow-repository").stdout.strip() == b"true"
    if shallow and _git(repo, "merge-base", found, head).returncode != 0:
        # A shallow history cut above the base would list the base's own commits as the branch's.
        raise RangeError("this clone is shallow and does not reach where the branch left the base")
    log = _git(repo, "log", "-z", "--format=%H%n%B", f"{found}..{head}")
    if log.returncode != 0:
        raise RangeError("git could not list the commits between the base and the branch")
    return parse_log(log.stdout)


def main() -> int:
    repo = os.environ.get("COMMIT_CHECK_REPO") or "."
    head = os.environ.get("COMMIT_CHECK_HEAD") or "HEAD"
    base = os.environ.get("COMMIT_CHECK_BASE") or None
    try:
        commits = added_commits(repo, base, head)
    except RangeError as error:
        print(
            f"commit messages: not checked, the commits this branch adds cannot be worked out: {error}"
        )
        return 1
    lines = refusals(commits)
    for line in lines:
        print(line)
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main())
