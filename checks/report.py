"""Render timing, outcomes and coverage as Markdown.

The standalone report runs timed_tests.py under coverage. The check supplies the records
from stage_tests.py and the coverage data from the same discoveries that decide its verdict.
Both use the same coverage settings with absolute paths so child processes can contribute.
Usage: report.py   (the standalone report; run from anywhere)
       report.py prepare <scratch>                   (the check: write the coverage settings)
       report.py render <scratch> <timed-out stage>  (the check: the stage is empty for none)
The report goes to standard output. Exit codes: 0 the report or its settings were produced;
1 the step failed, and standard output is then one line saying so and why.
"""

# These scripts read files and run tools; the ban on that is for the package, not for them.
# ruff: noqa: TID251

import io
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import tokenize
import tomllib
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from names import escape_name, fenced

COMMAND = "./checks/report.sh"
CHECK_COMMAND = "./checks/all.sh"
# As of 2026-11-26 the eight slowest tests are listed.
SLOWEST = 8
TEST_FOLDERS = ("by_value", "command", "boundary")
# The marker text is built so that this very line does not contain it: coverage's exclusion
# pattern is matched against source lines, so a line holding the text would be excluded.
MARKER = "#" + " not tested:"
# Scripts the tests also run from copies placed in temporary trees; that part is not counted
# against these files (the copies are outside the measured folders).
RUN_FROM_COPIES = (
    "checks/fixmode.py",
    "checks/guards.py",
    "checks/names.py",
    "checks/report.py",
    "checks/stage_tests.py",
    "checks/timed_tests.py",
)
COULD_NOT = "The test report could not be produced"
RUN_TIMEOUT_SECONDS = 600
COVERAGE_ENVIRONMENT = (
    "COVERAGE_PROCESS_START",
    "COVERAGE_PROCESS_CONFIG",
    "COVERAGE_FILE",
    "COVERAGE_RCFILE",
    "COVERAGE_CORE",
)


@dataclass(frozen=True)
class TestRecord:
    __test__ = False  # not a test case, whatever its name says to a test loader

    id: str
    seconds: float
    outcome: str  # passed, skipped, failed or error
    reason: str = ""
    module: str = ""


@dataclass(frozen=True)
class FileCoverage:
    path: str
    statements: int | None  # None: coverage could not analyse the file ("not measured")
    missing: tuple[int, ...]  # lines of statements never run, and not marked as untested
    excluded: tuple[int, ...]  # lines carrying a "not tested" marker (statements not counted)


@dataclass(frozen=True)
class Marker:
    path: str
    line: int
    reason: str


@dataclass(frozen=True)
class Facts:
    """Everything the report prints, gathered by one run."""

    commit: str
    command: str
    python: str
    coverage: str
    tests: tuple[TestRecord, ...]
    total_seconds: float
    was_successful: bool
    peak_self_kib: int
    peak_children_kib: int
    files: tuple[FileCoverage, ...]
    markers: tuple[Marker, ...]
    failures: tuple[str, ...] = ()
    marker_problems: tuple[str, ...] = ()
    wall_times: tuple[tuple[str, float], ...] = ()
    fixture_skips: tuple[str, ...] = ()


# ------------------------------------------------------------------ pure functions


def ranges(lines: list[int] | tuple[int, ...]) -> str:
    """[1, 2, 3, 7, 9, 10] as "1-3, 7, 9-10"."""
    out: list[str] = []
    ordered = sorted(set(lines))
    start = 0
    while start < len(ordered):
        end = start
        while end + 1 < len(ordered) and ordered[end + 1] == ordered[end] + 1:
            end += 1
        first, last = ordered[start], ordered[end]
        out.append(str(first) if first == last else f"{first}-{last}")
        start = end + 1
    return ", ".join(out)


def to_kib(value: int, platform: str) -> int:
    """ru_maxrss is in kibibytes on Linux and in bytes on macOS."""
    return value // 1024 if platform == "darwin" else value


def folder_of(test_id: str) -> str:
    return test_id.split(".")[0] if "." in test_id else "(other)"


def slowest(tests: tuple[TestRecord, ...], count: int = SLOWEST) -> list[TestRecord]:
    return sorted(tests, key=lambda t: (-t.seconds, t.id))[:count]


def time_per_folder(tests: tuple[TestRecord, ...]) -> list[tuple[str, int, float]]:
    """(folder, tests, seconds summed over its tests) for the known folders and any other."""
    return time_by(tests, lambda test: folder_of(test.id), TEST_FOLDERS)


def time_per_file(tests: tuple[TestRecord, ...]) -> list[tuple[str, int, float]]:
    return time_by(
        tests,
        lambda test: "tests/" + test.module.replace(".", "/") + ".py"
        if test.module
        else "(unknown file)",
    )


def time_by(
    tests: tuple[TestRecord, ...], group: Callable[[TestRecord], str], initial: tuple[str, ...] = ()
) -> list[tuple[str, int, float]]:
    totals = {label: (0, 0.0) for label in initial}
    for test in tests:
        label = group(test)
        count, seconds = totals.get(label, (0, 0.0))
        totals[label] = count + 1, seconds + test.seconds
    return [(label, count, seconds) for label, (count, seconds) in sorted(totals.items())]


def find_markers(path: str, source: str) -> tuple[list[Marker], list[str]]:
    """The not-tested marker comments in a file's source (comments only, never text in a
    string), and the problems with them: a marker with an empty reason, a near miss (the text
    without the colon) that coverage would not honour, and a line that holds the marker text
    outside a comment (coverage matches source lines, so it would exclude that line, and the
    list of markers would not show it). The excluded lines and the listed markers are thus
    the same set, or the problems say where they differ."""
    found: list[Marker] = []
    problems: list[str] = []
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, SyntaxError):
        return [], [f"{path}: could not be read for markers"]
    comment_lines = {
        t.start[0] for t in tokens if t.type == tokenize.COMMENT and MARKER in t.string
    }
    for number, text in enumerate(source.splitlines(), start=1):
        if MARKER in text and number not in comment_lines:
            problems.append(
                f"{path} line {number}: holds the marker text outside a comment, so coverage "
                "excludes it without it being listed"
            )
    for token in tokens:
        if token.type != tokenize.COMMENT:
            continue
        text = token.string
        line = token.start[0]
        if MARKER in text:
            reason = text.split(MARKER, 1)[1].strip()
            if reason:
                found.append(Marker(path, line, reason))
            else:
                problems.append(f"{path} line {line}: a '{MARKER}' marker with no reason")
        elif re.search(r"#\s*not[ _-]?tested\b", text, re.IGNORECASE):
            problems.append(
                f"{path} line {line}: not the marker form '{MARKER} <reason>' "
                "(coverage would not exclude it)"
            )
    return found, problems


def _toml_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    return _toml_string(str(value))


def _toml_string(text: str) -> str:
    """A TOML basic string: a quote, a backslash and the control characters (and DEL) escaped,
    everything else as it is (TOML is UTF-8; JSON's escapes would split a character outside the
    basic plane into two surrogates, which TOML refuses)."""
    escapes = {'"': '\\"', "\\": "\\\\"}
    return '"' + "".join(escapes.get(c) or _escape_control(c) for c in text) + '"'


def _escape_control(char: str) -> str:
    return f"\\u{ord(char):04x}" if ord(char) < 0x20 or ord(char) == 0x7F else char


def coverage_config(pyproject: dict[str, Any], root: str, data_file: str) -> str:
    """A TOML coverage configuration from the project's [tool.coverage] tables, with the
    source folders made absolute (child processes start in other folders) and the data file
    set to a place outside the tree."""
    tables = dict(pyproject.get("tool", {}).get("coverage", {}))
    run = dict(tables.get("run", {}))
    # Coverage substitutes environment variables after parsing TOML.
    run["source"] = [os.path.join(root, s).replace("$", "$$") for s in run.get("source", [])]
    run["data_file"] = data_file.replace("$", "$$")
    tables["run"] = run
    lines = []
    for table in sorted(tables):
        lines.append(f"[tool.coverage.{table}]")
        lines += [f"{key} = {_toml_value(value)}" for key, value in tables[table].items()]
        lines.append("")
    return "\n".join(lines)


def normalize_coverage(data: dict[str, Any], root: str) -> list[FileCoverage]:
    """coverage.py's JSON report as one record per file, paths relative to root, in path order."""
    out = []
    for name, entry in data.get("files", {}).items():
        path = os.path.relpath(name, root) if os.path.isabs(name) else name
        out.append(
            FileCoverage(
                path.replace(os.sep, "/"),
                int(entry["summary"]["num_statements"]),
                tuple(entry.get("missing_lines", [])),
                tuple(entry.get("excluded_lines", [])),
            )
        )
    return sorted(out, key=lambda f: f.path)


def merge_rows(
    walked: list[str], measured: list[FileCoverage], analysed: dict[str, FileCoverage]
) -> tuple[FileCoverage, ...]:
    """One row per walked file, in path order: coverage's own record when it has one, else
    the analysis of the file (all its statements never run), else "not measured"."""
    have = {f.path: f for f in measured}
    return tuple(
        have.get(path) or analysed.get(path) or FileCoverage(path, None, (), ())
        for path in sorted(set(walked))
    )


def commit_text(facts: dict[str, str], local_sha: str, dirty: bool) -> str:
    """What the report says about the commit it describes, from the CI event's facts (empty
    on a local run) and the local checkout's. On a pull request run the code that ran is
    GitHub's merge of the pull request's head with its base, so both are named."""
    sha = re.compile(r"[0-9a-f]{7,64}")
    head, base = facts.get("head", ""), facts.get("base", "")
    if facts.get("event") == "pull_request" and sha.fullmatch(head) and sha.fullmatch(base):
        merge = facts.get("run", "")
        merged = f" (merge commit {merge})" if sha.fullmatch(merge) else ""
        return (
            f"{head}, the head of the pull request; this run was on GitHub's merge of it "
            f"with the base {base}{merged}"
        )
    if not sha.fullmatch(local_sha):
        return "unknown (not a git checkout)"
    return local_sha + (" with uncommitted changes" if dirty else "")


def event_facts(environ: dict[str, str]) -> dict[str, str]:
    """The pull request facts the workflow passes in as environment variables."""
    names = {
        "event": "REPORT_EVENT_NAME",
        "head": "REPORT_PR_HEAD_SHA",
        "base": "REPORT_PR_BASE_SHA",
        "run": "REPORT_RUN_SHA",
    }
    return {key: environ.get(name, "") for key, name in names.items()}


def log_line(facts: Facts) -> str:
    """One line for the job log (the report itself goes to the summary and the artifact)."""
    return (
        f"report: {len(facts.tests)} tests run in {facts.total_seconds:.3f} s under coverage "
        f"(Python {facts.python})"
    )


def step_failure(what: str, code: int, stdout: str, stderr: str) -> str:
    """Why a step failed: its name and the last line the tool itself printed."""
    lines = (stderr.strip() or stdout.strip()).splitlines()
    return f"{what} failed (exit {code}): {lines[-1] if lines else 'no output'}"


def percent(statements: int, missing: int) -> str:
    return "n/a" if statements == 0 else f"{100 * (statements - missing) / statements:.0f}%"


def _table(rows: list[tuple[str, ...]], header: tuple[str, ...]) -> list[str]:
    """Rows of columns as aligned text lines: the first column left-aligned, the middle ones
    (numbers) right-aligned, the last free text."""
    every = [header, *rows]
    widths = [max(len(r[i]) for r in every) for i in range(len(header) - 1)]
    lines = []
    for row in every:
        cells = [row[0].ljust(widths[0])]
        cells += [row[i].rjust(widths[i]) for i in range(1, len(header) - 1)]
        cells.append(row[-1])
        lines.append("  ".join(cells).rstrip())
    return lines


def render_coverage(files: tuple[FileCoverage, ...]) -> list[str]:
    rows: list[tuple[str, ...]] = [
        (
            escape_name(f.path),
            "not measured" if f.statements is None else str(f.statements),
            "" if f.statements is None else str(len(f.missing)),
            "" if f.statements is None else percent(f.statements, len(f.missing)),
            ranges(f.missing),
        )
        for f in files
    ]
    total = sum(f.statements or 0 for f in files)
    never = sum(len(f.missing) for f in files)
    rows.append(("total", str(total), str(never), percent(total, never), ""))
    return _table(rows, ("file", "statements", "never run", "run", "lines never run"))


def describe_outcomes(tests: tuple[TestRecord, ...]) -> str:
    kinds = {"passed": 0, "skipped": 0, "failed": 0, "error": 0}
    for test in tests:
        kinds[test.outcome] = kinds.get(test.outcome, 0) + 1
    return (
        f"{len(tests)} run: {kinds['passed']} passed, {kinds['skipped']} skipped, "
        f"{kinds['failed']} failed, {kinds['error']} errors"
    )


def render_report(facts: Facts) -> str:
    """The whole report as Markdown. Every name, reason and path goes into a fenced block,
    escaped to one line each, so none can close the block or start markup."""
    peak = max(facts.peak_self_kib, facts.peak_children_kib)
    skipped = [
        f"{escape_name(t.id)}: {escape_name(t.reason)}"
        for t in facts.tests
        if t.outcome == "skipped"
    ] + [escape_name(skip) for skip in facts.fixture_skips]
    slow = [f"{t.seconds:8.3f} s  {escape_name(t.id)}" for t in slowest(facts.tests)]
    folders = [
        f"{shown:<10}{count:>5} tests{seconds:>10.3f} s" if count else f"{shown:<10}none yet"
        for shown, count, seconds in (
            (escape_name(name), count, seconds)
            for name, count, seconds in time_per_folder(facts.tests)
        )
    ]
    copies = [f.path for f in facts.files if f.path in RUN_FROM_COPIES]
    introduction = "Generated by this run, never checked in. Nothing fails on a number here."
    if facts.command == COMMAND:
        introduction += (
            " The suite ran under coverage.py, which slows it, so times and memory are larger "
            "than a plain `./checks/all.sh` run's."
        )
    times = (
        [
            f"- {escape_name(label)} wall time: {seconds:.3f} s."
            for label, seconds in facts.wall_times
        ]
        if facts.wall_times
        else [f"- Total time: {facts.total_seconds:.3f} s (wall time of the suite run)."]
    )
    out = [
        "## Test report for this run",
        "",
        f"Commit: {escape_name(facts.commit)}. Command: `{facts.command}`. "
        f"Python {escape_name(facts.python)}; coverage.py {escape_name(facts.coverage)}.",
        "",
        introduction,
        "",
        "### Tests",
        "",
        f"- {describe_outcomes(facts.tests)}.",
        *times,
        f"- Peak memory: {peak / 1024:.1f} MiB, the largest resident size any one process of "
        f"the run reached (`resource.getrusage`: the test process itself "
        f"{facts.peak_self_kib / 1024:.1f} MiB, the largest process it started and waited for "
        f"{facts.peak_children_kib / 1024:.1f} MiB). It is not the total over all processes, "
        "and it includes coverage's own overhead.",
        "",
    ]
    if facts.failures:
        out += ["Tests that did not pass:", "", fenced([escape_name(f) for f in facts.failures])]
    out += ["Skipped, with the reason given:", ""]
    out += [fenced(skipped)] if skipped else ["None skipped.", ""]
    out += [f"### The {SLOWEST} slowest tests", ""]
    out += [fenced(slow)] if slow else ["No tests ran.", ""]
    out += [
        "### Time per test folder",
        "",
        "Summed over the tests in each folder.",
        "",
        fenced(folders),
        "### Time per test file",
        "",
        fenced(
            _table(
                [
                    (escape_name(label), str(count), f"{seconds:.3f} s")
                    for label, count, seconds in time_per_file(facts.tests)
                ],
                ("file", "tests", "seconds"),
            )
        ),
        "### Coverage",
        "",
        "Statements per Python file, the statements never run and their line ranges. "
        "Child processes the tests start are measured, except those started with an "
        "environment of their own. Statements on a line marked deliberately untested are "
        "left out of the counts and listed below. The percentage is for orientation only. "
        "Every Python file under the measured folders has a row; a file coverage has no data "
        "for shows all its statements as never run.",
        "",
        fenced(render_coverage(facts.files)),
        f"Totals are for Python {escape_name(facts.python)}; statement counts differ between "
        "Python versions, so a local report and a hosted one are not to be compared number "
        "for number.",
        "",
    ]
    if copies:
        out += [
            "These files are also run from copies placed in temporary trees, and that part is "
            "not counted against them, so their rows understate how much is exercised: "
            + ", ".join(f"`{escape_name(c)}`" for c in copies)
            + ".",
            "",
        ]
    out += ["### Deliberately untested", ""]
    if facts.marker_problems:
        out += [
            "**The excluded lines and the marker list do not agree:**",
            "",
            fenced([escape_name(p) for p in facts.marker_problems]),
        ]
    if facts.markers:
        out += [
            f"Lines marked `{MARKER} <reason>`:",
            "",
            fenced(
                [f"{escape_name(m.path)}:{m.line}  {escape_name(m.reason)}" for m in facts.markers]
            ),
        ]
    else:
        out += [f"No line carries a `{MARKER} <reason>` marker.", ""]
    return "\n".join(out)


def failure_line(reason: str) -> str:
    """The one line that stands in for a report that could not be produced."""
    one = escape_name(reason.strip().splitlines()[-1] if reason.strip() else "unknown cause")
    return f"{COULD_NOT}: {one}; see the job log."


# --------------------------------------------------------------------- the runner


@dataclass(frozen=True)
class Discovery:
    tests: tuple[TestRecord, ...]
    seconds: float
    successful: bool
    peak_self_kib: int
    peak_children_kib: int
    failures: tuple[str, ...]
    skips: tuple[str, ...]


def read_records(records: dict[str, str], *, check: bool) -> dict[str, Discovery]:
    discoveries = {}
    for label in TEST_FOLDERS if check else ("suite",):
        if label not in records:
            raise ReportError(f"missing records for {label}")
        try:
            discoveries[label] = decode_records(json.loads(records[label]))
        except (ValueError, TypeError, KeyError, OverflowError) as error:
            raise ReportError(f"unrecognised records for {label}") from error
    return discoveries


def decode_records(data: Any) -> Discovery:
    if not isinstance(data, dict) or data.keys() != {
        "tests",
        "fixtures",
        "total_seconds",
        "was_successful",
        "text",
        "platform",
        "maxrss_self",
        "maxrss_children",
    }:
        raise ValueError("record fields")
    if (
        type(data["was_successful"]) is not bool
        or not isinstance(data["platform"], str)
        or not isinstance(data["text"], str)
        or any(
            type(data[key]) is not int or data[key] < 0
            for key in ("maxrss_self", "maxrss_children")
        )
    ):
        raise ValueError("discovery fields")
    if not isinstance(data["tests"], list) or not isinstance(data["fixtures"], list):
        raise ValueError("record lists")
    tests = []
    failures = []
    skips: list[str] = []
    for entry in data["tests"]:
        entry = record_entry(entry, {"module", "seconds"}, ("passed", "skipped", "failed", "error"))
        if not isinstance(entry["module"], str):
            raise ValueError("test module")
        test = TestRecord(
            entry["id"],
            checked_seconds(entry["seconds"]),
            entry["outcome"],
            entry["reason"],
            entry["module"],
        )
        tests.append(test)
        if test.outcome in ("failed", "error"):
            failures.append(f"{test.id} ({test.outcome})")
    for entry in data["fixtures"]:
        entry = record_entry(entry, set(), ("error", "skipped"))
        line = f"{entry['id']}: {entry['reason']}"
        (failures if entry["outcome"] == "error" else skips).append(line)
    return Discovery(
        tuple(tests),
        checked_seconds(data["total_seconds"]),
        data["was_successful"],
        to_kib(data["maxrss_self"], data["platform"]),
        to_kib(data["maxrss_children"], data["platform"]),
        tuple(failures),
        tuple(skips),
    )


def record_entry(entry: Any, extra: set[str], outcomes: tuple[str, ...]) -> dict[str, Any]:
    if (
        not isinstance(entry, dict)
        or entry.keys() != {"id", "outcome", "reason"} | extra
        or not isinstance(entry["id"], str)
        or not isinstance(entry["reason"], str)
        or entry["outcome"] not in outcomes
    ):
        raise ValueError("test record fields")
    return entry


def checked_seconds(value: Any) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("seconds")
    return float(value)


def _run(args: list[str], root: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=RUN_TIMEOUT_SECONDS,
    )


class ReportError(Exception):
    """A step failed; the message says which and what the tool itself said last."""


def _must(done: subprocess.CompletedProcess[str], what: str) -> None:
    if done.returncode != 0:
        sys.stderr.write(done.stdout + done.stderr)
        raise ReportError(step_failure(what, done.returncode, done.stdout, done.stderr))


def walked_files(root: str, sources: list[str]) -> list[str]:
    """Every .py file under the measured folders, as paths relative to root with "/"
    separators. No folder is skipped by name (the same rule as the rule test's walk)."""
    found = [
        os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")
        for source in sources
        for folder, _, names in os.walk(os.path.join(root, source))
        for name in names
        if name.endswith(".py")
    ]
    return sorted(found)


def analyse_unmeasured(rc: str, root: str, paths: list[str]) -> dict[str, FileCoverage]:
    """Coverage's own count of the statements of files it has no data for (all never run)."""
    import coverage  # imported here: only the runner needs it

    cov = coverage.Coverage(config_file=rc)
    cov.load()
    out = {}
    for path in paths:
        try:
            _, statements, excluded, missing, _ = cov.analysis2(os.path.join(root, path))
        except coverage.CoverageException:
            continue  # shown as "not measured"
        out[path] = FileCoverage(path, len(statements), tuple(missing), tuple(excluded))
    return out


def source_markers(root: str, paths: list[str]) -> tuple[list[Marker], list[str]]:
    found: list[Marker] = []
    problems: list[str] = []
    for path in paths:
        full = os.path.join(root, path)
        try:
            with open(full, encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as error:
            problems.append(f"{path}: {error}")
            continue
        markers, bad = find_markers(path, text)
        found += markers
        problems += bad
    return found, problems


def git_commit(root: str) -> str:
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True
        ).stdout.strip()
    except OSError:
        return commit_text(event_facts(dict(os.environ)), "", False)
    return commit_text(event_facts(dict(os.environ)), sha, bool(dirty))


def pyproject_sources(pyproject: dict[str, Any]) -> list[str]:
    return [
        str(s)
        for s in pyproject.get("tool", {}).get("coverage", {}).get("run", {}).get("source", [])
    ]


def prepare(root: str, scratch: str) -> None:
    with open(os.path.join(root, "pyproject.toml"), "rb") as source:
        pyproject = tomllib.load(source)
    os.mkdir(os.path.join(scratch, "data"))
    with open(os.path.join(scratch, "coverage.toml"), "w", encoding="utf-8") as config:
        config.write(coverage_config(pyproject, root, os.path.join(scratch, "data", ".coverage")))


def gather(root: str, scratch: str, *, check: bool = False, timed_out: str = "") -> Facts:
    rc = os.path.join(scratch, "coverage.toml")
    env = {k: v for k, v in os.environ.items() if k not in COVERAGE_ENVIRONMENT}
    py = sys.executable
    if not check:
        prepare(root, scratch)
        timed = os.path.join(root, "checks", "timed_tests.py")
        timing = os.path.join(scratch, "suite.json")
        _must(
            _run([py, "-m", "coverage", "run", f"--rcfile={rc}", timed, timing], root, env),
            "the run",
        )
    records = {}
    for label in TEST_FOLDERS if check else ("suite",):
        try:
            with open(os.path.join(scratch, label + ".json"), encoding="utf-8") as stream:
                records[label] = stream.read()
        except FileNotFoundError:
            continue
        except UnicodeError as error:
            raise ReportError(f"unrecognised records for {label}") from error
        except OSError as error:
            raise ReportError(f"could not read records for {label}: {error.strerror}") from error
    discoveries = read_records(records, check=check)
    # A discovery can finish writing records before coverage has finished saving its data.
    if timed_out:
        raise ReportError(f"coverage data may be incomplete after the {timed_out} stage timed out")
    with open(os.path.join(root, "pyproject.toml"), "rb") as source:
        pyproject = tomllib.load(source)
    _must(_run([py, "-m", "coverage", "combine", f"--rcfile={rc}"], root, env), "combine")
    out = os.path.join(scratch, "coverage.json")
    _must(_run([py, "-m", "coverage", "json", f"--rcfile={rc}", "-o", out], root, env), "json")
    version = _run([py, "-m", "coverage", "--version"], root, env).stdout.split()
    with open(out, encoding="utf-8") as coverage_file:
        measured = normalize_coverage(json.load(coverage_file), root)
    walked = walked_files(root, [s for s in pyproject_sources(pyproject)])
    have = {f.path for f in measured}
    analysed = analyse_unmeasured(rc, root, [w for w in walked if w not in have])
    files = merge_rows(walked, measured, analysed)
    markers, problems = source_markers(root, [f.path for f in files])
    runs = discoveries.values()
    return Facts(
        commit=git_commit(root),
        command=CHECK_COMMAND if check else COMMAND,
        python=sys.version.split()[0],
        coverage=version[2] if len(version) > 2 else "unknown",
        tests=tuple(test for run in runs for test in run.tests),
        total_seconds=sum(run.seconds for run in runs),
        was_successful=all(run.successful for run in runs),
        peak_self_kib=max(run.peak_self_kib for run in runs),
        peak_children_kib=max(run.peak_children_kib for run in runs),
        files=files,
        markers=tuple(markers),
        marker_problems=tuple(problems),
        failures=tuple(failure for run in runs for failure in run.failures),
        wall_times=tuple((label, run.seconds) for label, run in discoveries.items())
        if check
        else (),
        fixture_skips=tuple(skip for run in runs for skip in run.skips),
    )


def run() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with tempfile.TemporaryDirectory() as scratch:
        facts = gather(root, scratch)
    sys.stdout.write(render_report(facts))
    sys.stderr.write(log_line(facts) + "\n")
    return 0


def main(arguments: tuple[str, ...] = ()) -> int:
    try:
        match arguments:
            case ["prepare", scratch]:
                prepare(os.getcwd(), scratch)
                return 0
            case ["render", scratch, timed_out] if timed_out in ("", "tests", "real"):
                sys.stdout.write(
                    render_report(gather(os.getcwd(), scratch, check=True, timed_out=timed_out))
                )
                return 0
            case ():
                return run()
            case _:
                raise ReportError("unrecognised report arguments")
    except ReportError as error:  # a step failed; its own message says which
        print(failure_line(str(error)))
        return 1
    except Exception as error:  # an empty report must never pass for one
        traceback.print_exc()
        print(failure_line(f"{type(error).__name__}: {error}"))
        return 1


if __name__ == "__main__":
    sys.exit(main(tuple(sys.argv[1:])))
