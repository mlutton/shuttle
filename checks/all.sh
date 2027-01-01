#!/bin/sh
# The one definition of "this change is sound". The pre-push hook and the hosted tests job
# take their verdict from this script.
#
# Runs, in order, and stops at the first stage that fails:
#   commits checks/commitmsgs.py: the commits this branch adds on top of its base carry no
#           session line, claude.ai link, email address other than a noreply one, or
#           home-folder path in their messages (commits already on the base are not checked;
#           the script's header says how the range is found and that a range that cannot be
#           worked out is a failure, as a missing tool is); and no such commit that changes
#           a file under tests/rehearsal/ also changes a file outside it (the failure names the
#           commit and says to split it)
#   lint    ruff check .
#   format  ruff format --check .
#   types   mypy (strict, over shuttle/ and checks/; see pyproject.toml)
#   tests   python -m unittest discover -s tests/by_value: the tests that start no real
#           process, under TESTS_SECONDS (below)
#   real    python -m unittest discover, over tests/command and tests/boundary concurrently
#           under one REAL_SECONDS budget. Both must pass. On failure, the two outputs go to
#           standard error in folder order. After TERM the stage gives both discoveries one
#           REAL_GRACE_SECONDS interval to exit before killing any that are still running.
#           The stage also runs under a file-size limit and an
#           address-space limit (below), which every process it starts inherits; the harness
#           of tests/rehearsal/real_run.py sets tighter ones for the command it starts.
# The tests and real stages run unittest through checks/stage_tests.py, which behaves as
# `python -m unittest` does and keeps the id of the running test in a private scratch file, so
# a stage that its budget ends can name the test it was in (below).
# SHUTTLE_CHECK_REPORT, when set and not empty, names a file for the run report (a relative
# path is taken from the repository's root): the first tests pass and both real discoveries then
# run under coverage. An earlier file there is removed first. Once the tests stage has started,
# the file ends up holding the report or one line saying why there is none. It is written on
# exit, so it can describe a failed run, and it never changes the lines on standard output or
# the exit code.
# The budgets, each written once below the header: TESTS_SECONDS keeps the logic tests fast;
# REAL_SECONDS ends a real-process test that never returns, and does not police speed.
# Every folder under tests/ that holds tests is in exactly one of the two (a test pins it);
# tests/rehearsal and tests/hostile hold helpers and tables, not tests.
# Prints one line per stage ("<stage>: passed" or "<stage>: failed"; a failed stage's
# own output goes to standard error), then, when every stage passed, a line with how many tests
# the tests and real stages ran, read from the "Ran N tests" and "skipped=K" lines unittest
# prints (a count of the same tests the report counts):
#   tests run: <N>, skipped: <K>
# or, when those lines are not in the output: "tests run: count not found in the test output";
# when only some are (the tests stage makes one unittest run and the real stage two), the line
# says the total is too low.
# When python3 (the interpreter above) is not Python 3.12, the tests stage runs a second time on
# 3.12, Shuttle's stated minimum, from a cached environment pinned to requirements-dev.txt (below):
# the hosted jobs run 3.12, and a failure that shows only there (an annotation evaluated when the
# function is defined, say) would otherwise first be seen after a push. This line comes after
# "real" and its run is not counted in the "tests run" line, which counts the first pass only:
#   tests on 3.12: passed   (or: failed)
# When the 3.12 environment has to be built or rebuilt, one line says so before that stage, on
# standard output (uv's own output, if it fails, goes to standard error):
#   python 3.12 environment: building it in <folder>
# The real stage is not repeated: the hosted jobs run it on 3.12, and a 3.12 installed under the
# home folder (where uv puts it on a machine without a system 3.12) makes the home folder visible in
# the box, so tests/boundary/test_reach.py cannot hold there.
# On 3.12 itself nothing runs twice and uv is not needed. Lint, format, types and commits judge
# the text, not an interpreter, and run once.
# Then a last line on standard output:
#   check: passed
#   check: failed: <stage>
# The format stage adds how to fix it: "check: failed: format; fix it with: ./checks/all.sh --fix"
# A tests or real stage that returns 124 says so, with its budget's number:
#   check: failed: tests (timed out after 45 seconds)
#   check: failed: real (timed out after 900 seconds)
#   check: failed: tests on 3.12 (timed out after 45 seconds)
# and, on standard error before that last line, the active test in each discovery that has
# a whole marker, in folder order. Each discovery has its own scratch file, which
# holds one whole line while a test runs and is empty before the first test, between two tests
# and while the tests are being found, and a line that is not whole (cut short, or holding a
# control character) is not read as an id:
#   active test: <the test's id, a control character shown as an escape>
#   active test: unknown (once when there are no whole markers)
# Only a tests or real stage that returns 124 says either; a stage that passes, fails for another
# reason (a failed test, a module that does not import) or has no budget (lint, format, types,
# commits) adds nothing.
#   check: could not run: <tool> is not installed (ruff, mypy or, for the tests, coverage); install the tools with: <command>
#   check: could not run: Python 3.12 is not available for the second tests pass: <why>; <what would fix it>
#   check: could not run: the real stage's <file-size|address-space> limit cannot be set, because this shell's own limit is lower; raise it (ulimit -f or -v) or start a shell without it
#
# ./checks/all.sh --fix applies what ruff can change mechanically and says what changed:
#   ruff check --fix --no-unsafe-fixes, then ruff format (checks/fixmode.py does the work).
# It adds no ignore comment, edits no configuration and only ruff touches files. It needs
# ruff only, not mypy. It prints one line per file changed ("changed: <path>", a name's
# control characters shown as escapes), a line "failed: <path>" for each file ruff could not
# parse or write, then a last line:
#   fix: changed <N> files ("1 file" for one); now run ./checks/all.sh
#   fix: nothing to change
#   fix: failed; ruff could not finish (its output is on standard error)
# (the same last line is printed, exit 1, when checks/fixmode.py cannot run at all: missing, or
# not parseable)
# It does not run types or tests and does not say the change is sound. Lint findings it
# cannot fix are left in place and shown on standard error; the check still fails on them.
#
# Exit codes:
#   0  every stage passed; or, with --fix, it finished (whether or not it changed anything)
#   1  a stage failed (the last line names it); or, with --fix, ruff could not finish
#      (a file it could not parse or write, or ruff ending abnormally)
#   2  the check could not run: a tool is missing, a limit of the real stage cannot be set, or the
#      Python 3.12 environment cannot be had (uv missing, no network, a build that failed)
#      (the last line names it and what to do)
#   3  the argument was not recognised (one line on standard error names the two forms)
#
# The 3.12 environment is ${XDG_CACHE_HOME:-$HOME/.cache}/shuttle-check/python312, made with
# uv from requirements-dev.txt and rebuilt whenever that file differs from the copy kept inside
# it (the copy is written last, so an interrupted build is rebuilt). The environment is shared by
# every tree and every check that runs at the same moment: a build or rebuild (not only the first)
# in one can break a second pass already running in another, and two trees whose requirements-dev.txt
# differ rebuild it in turn. The result is a false failure or exit 2, or at worst a pass on the other tree's pins.
#
# PYTHON names the interpreter that has the tools. By default checks/interpreter.sh picks this
# tree's .venv/bin/python, else the main working tree's (for a linked worktree), else python3. There are no retries: a failed stage stays failed.

TESTS_SECONDS=45
REAL_SECONDS=900
REAL_GRACE_SECONDS=10
REPORT_SECONDS=120
# Limits of the real stage, set once so no test has to ask: a time limit does not stop a test
# that reads a device without end from filling memory (the machine's out-of-memory killer ended a
# whole session that way). They sit above what any test raises a harness limit to. `ulimit -f`
# counts 512-byte blocks and `-v` kilobytes in sh.
REAL_FILE_BLOCKS=262144
REAL_ADDRESS_KB=3145728

# A request belongs to the check, so neither tools nor tests inherit it.
report_destination=${SHUTTLE_CHECK_REPORT:-}
unset SHUTTLE_CHECK_REPORT

mode=check
[ "$#" -eq 1 ] && [ "$1" = --fix ] && mode=fix
if [ "$#" -gt 0 ] && [ "$mode" = check ]; then
    echo "usage: ./checks/all.sh   or   ./checks/all.sh --fix" >&2
    exit 3
fi

root=$(cd "$(dirname "$0")/.." && pwd) || exit 2
cd "$root" || exit 2

# Clear a stale report before any tool or stage can fail. The request stays when that fails:
# a file that can be written but not removed is then overwritten. rm's own line names the path.
if [ "$mode" = check ] && [ -n "$report_destination" ]; then
    rm -f -- "$report_destination" ||
        echo "check: an earlier report could not be removed; do not read it as this run's" >&2
fi

if [ -z "${PYTHON:-}" ]; then
    unusable="check: could not run: checks/interpreter.sh is missing or unusable; set PYTHON or restore the file"
    [ -f checks/interpreter.sh ] || { echo "$unusable"; exit 2; }
    . checks/interpreter.sh
    command -v choose_python >/dev/null 2>&1 || { echo "$unusable"; exit 2; }
    PYTHON=$(choose_python "$root")
    : "${PYTHON:=python3}"
fi

INSTALL="python3 -m pip install -r requirements-dev.txt"
tools="ruff mypy coverage"
[ "$mode" = fix ] && tools=ruff
for tool in $tools; do
    if ! "$PYTHON" -m "$tool" --version >/dev/null 2>&1; then
        echo "check: could not run: $tool is not installed; install the tools with: $INSTALL"
        exit 2
    fi
done

if [ "$mode" = fix ]; then
    out=$("$PYTHON" checks/fixmode.py)
    code=$?
    # The only deciding here: no "fix:" last line, or an exit code other than 0 or 1, means failure.
    case "$code:$(printf '%s\n' "$out" | tail -n 1)" in
        [01]:"fix: "*) ;;
        *)
            [ -n "$out" ] && printf '%s\n' "$out"
            echo "fix: failed; ruff could not finish (its output is on standard error)"
            exit 1
            ;;
    esac
    printf '%s\n' "$out"
    exit "$code"
fi

# A limit this shell may not raise would end the real stage as if a test had failed; no test ran.
unsettable="the real stage's %s limit cannot be set, because this shell's own limit is lower; raise it (ulimit %s) or start a shell without it"
(ulimit -f "$REAL_FILE_BLOCKS") 2>/dev/null || {
    printf "check: could not run: $unsettable\n" "file-size" "-f"
    exit 2
}
(ulimit -v "$REAL_ADDRESS_KB") 2>/dev/null || {
    printf "check: could not run: $unsettable\n" "address-space" "-v"
    exit 2
}

output=$(mktemp) || exit 2
marker=
boundary_output=
boundary_marker=
ran=0
skipped=0
counted=no
incomplete=no
report_scratch=
report_started=no
report_timed_out=
coverage_ready=no

finish() {
    # This trap also runs when stage exits. Its status must stay the check's status.
    if [ "$report_started" = yes ]; then
        failure= failure_line=
        if [ "$coverage_ready" = yes ]; then
            # A hard stop bounds a renderer that ignores TERM. Stage verdicts are already set.
            timeout -s KILL "$REPORT_SECONDS" "$PYTHON" checks/report.py render \
                "$report_scratch" "$report_timed_out" \
                >"$report_scratch/report.md"
            case "$?" in
                0) [ -s "$report_scratch/report.md" ] || failure="the renderer produced no output" ;;
                1) IFS= read -r line <"$report_scratch/report.md"
                   case "$line" in
                       "The test report could not be produced: "*) failure_line=$line ;;
                       *) failure="the renderer failed" ;;
                   esac ;;
                124|137) failure="rendering exceeded $REPORT_SECONDS seconds" ;;
                *) failure="the renderer failed" ;;
            esac
        else
            failure="coverage settings could not be prepared"
        fi
        if [ -n "$failure" ]; then
            failure_line="The test report could not be produced: $failure; see standard error."
        fi
        if [ -n "${failure_line:-}" ]; then
            printf '%s\n' "$failure_line" >&2
            printf '%s\n' "$failure_line" >"$report_destination"
        else
            cat "$report_scratch/report.md" >"$report_destination"
        fi
    fi
    [ -z "$report_scratch" ] || rm -r -- "$report_scratch"
    rm -f "$output" "$marker" "$boundary_output" "$boundary_marker"
}
trap finish EXIT

# The descriptor the tests and real stages hold the marker on. It is written as 9 in the
# redirections below (the shell cannot take it from a variable there); a test holds that they
# agree.
MARKER_FD=9

# A test is named only from a whole line: a process killed mid-write can leave a cut line, and a
# control character or a NUL in it could forge output, so such a file prints nothing.
current_test() {
    [ -f "$1" ] || return 0
    total=$(LC_ALL=C wc -c <"$1")
    shown=$(LC_ALL=C tr -d '[:cntrl:]' <"$1" | LC_ALL=C wc -c)
    [ "$((total - shown))" -eq 1 ] && [ "$(tail -c 1 "$1" | wc -l)" -eq 1 ] ||
        return 0
    head -n 1 "$1"
}

# A timed-out stage can name several tests, but needs just one fallback.
active_test_lines() {
    named=no
    for id do
        [ -n "$id" ] || continue
        printf 'active test: %s\n' "$id"
        named=yes
    done
    [ "$named" = yes ] || echo "active test: unknown"
}

# Each discovery must supply its own count, even when another discovery supplied one.
count_tests() {
    found=0
    for n in $(sed -n 's/^Ran \([0-9][0-9]*\) tests\{0,1\} in .*/\1/p' "$1"); do
        ran=$((ran + n))
        counted=yes
        found=$((found + 1))
    done
    [ "$found" -eq 1 ] || incomplete=yes
    for n in $(sed -n 's/^OK (.*skipped=\([0-9][0-9]*\).*/\1/p' "$1"); do
        skipped=$((skipped + n))
    done
}

stage() {
    name=$1
    budget=$2
    shift 2
    # $on is empty for the first pass and " on 3.12" for the second, whose run is not counted.
    label="$name$on"
    case "$name" in
        tests)
            marker=$(mktemp) || exit 2
            if [ -z "$on" ] && [ -n "$report_destination" ]; then
                report_started=yes
            fi
            if [ -n "$records" ]; then
                (unset COVERAGE_CORE COVERAGE_FILE COVERAGE_RCFILE COVERAGE_PROCESS_START COVERAGE_PROCESS_CONFIG
                 export SHUTTLE_CHECK_RECORDS="$records"
                 exec "$@") >"$output" 2>&1 9<>"$marker"
            else
                "$@" >"$output" 2>&1 9<>"$marker"
            fi
            code=$?
            ;;
        real)
            marker=$(mktemp) || exit 2
            boundary_marker=$(mktemp) || exit 2
            boundary_output=$(mktemp) || exit 2
            "$@" "$output" "$marker" "$boundary_output" "$boundary_marker"
            code=$?
            ;;
        *)
            "$@" >"$output" 2>&1
            code=$?
            ;;
    esac
    if [ "$code" -eq 0 ]; then
        echo "$label: passed"
        if [ -z "$on" ]; then
            case "$name" in
                tests) count_tests "$output" ;;
                real) count_tests "$output"; count_tests "$boundary_output" ;;
            esac
        fi
        rm -f "$marker" "$boundary_output" "$boundary_marker"
        marker= boundary_output= boundary_marker=
        return 0
    fi
    echo "$label: failed"
    cat "$output" >&2
    [ "$name" != real ] || cat "$boundary_output" >&2
    case "$name" in
        format) echo "check: failed: format; fix it with: ./checks/all.sh --fix" ;;
        tests | real)
            if [ "$code" -eq 124 ]; then
                [ -n "$on" ] || report_timed_out=$name
                active_test_lines "$(current_test "$marker")" "$(current_test "$boundary_marker")" >&2
                echo "check: failed: $label (timed out after $budget seconds)"
            else
                echo "check: failed: $label"
            fi
            ;;
        *) echo "check: failed: $label" ;;
    esac
    exit 1
}

on=
stage commits 0 "$PYTHON" checks/commitmsgs.py
stage lint 0 "$PYTHON" -m ruff check .
stage format 0 "$PYTHON" -m ruff format --check .
stage types 0 "$PYTHON" -m mypy
# As of 2026-12-11 the by-value tests take 11 to 13 seconds on a quiet developer's machine and
# have taken 34 on a busy one. TESTS_SECONDS sits above both, though a heavy enough load can
# still pass it; it catches a suite grown several times over or a long wait that crept back in.
# The real-process stage grows with every test added, and the hosted runner is slower than
# a developer's machine. The limit exists to end a test that never returns, so keep it well above
# a normal run of the stage: raise it when one comes near it, and do not lower it to make the stage
# faster.
# Raising it must stay well inside the hosted tests job's own limit (.github/workflows/tests.yml),
# or a hang would end as a job timeout with no stage line.
# The two folders run in one command, so the one budget covers both.
if [ -n "$report_destination" ]; then
    report_scratch=$(mktemp -d)
    # Coverage subprocesses can change directory before saving their data.
    case "$report_scratch" in
        /*|"") ;;
        *) report_scratch="$root/$report_scratch" ;;
    esac
    if [ -n "$report_scratch" ] &&
        timeout -s KILL "$REPORT_SECONDS" "$PYTHON" checks/report.py prepare "$report_scratch" >&2 &&
        [ -s "$report_scratch/coverage.toml" ]
    then
        coverage_ready=yes
    fi
fi
# A function so the folder is named once, for the test that checks stage membership.
tests_stage() {
    records=
    if [ -z "$on" ] && [ "$coverage_ready" = yes ]; then
        set -- "$1" -m coverage run "--rcfile=$report_scratch/coverage.toml"
        records="$report_scratch/by_value.json"
    fi
    stage tests "$TESTS_SECONDS" timeout "$TESTS_SECONDS" "$@" checks/stage_tests.py "$MARKER_FD" unittest discover -s tests/by_value -t tests
}
tests_stage "$PYTHON"
real_supervisor='
scratch=$1
shift
exec_discovery() {
    discovery=$1
    shift
    if [ -n "$scratch" ]; then
        unset COVERAGE_CORE COVERAGE_FILE COVERAGE_RCFILE COVERAGE_PROCESS_START COVERAGE_PROCESS_CONFIG
        export SHUTTLE_CHECK_RECORDS="$scratch/$discovery.json"
        exec "$0" -m coverage run "--rcfile=$scratch/coverage.toml" "$@"
    fi
    exec "$0" "$@"
}
# The trap drains both children itself, so TERM between two waits cannot start
# a plain wait after the budget. Foreground sleeps leave no timer to cancel.
end_real() {
    trap "" TERM
    elapsed=0
    while kill -0 "$command_pid" 2>/dev/null || kill -0 "$boundary_pid" 2>/dev/null; do
        if [ "$elapsed" -ge "$grace" ]; then
            for pid in "$command_pid" "$boundary_pid"; do
                kill -0 "$pid" 2>/dev/null && kill -KILL "$pid" 2>/dev/null
            done
            break
        fi
        sleep 1
        elapsed=$((elapsed + 1))
    done
    # Both have ended before the stage reads their files. TERM is ignored here, so a second
    # one cannot cut this wait short.
    wait "$command_pid" "$boundary_pid"
    # Not 124: timeout gives that itself when the budget ended, and a TERM from anyone else is
    # not a timeout.
    exit 1
}
run_real() {
    ulimit -f "$1" && ulimit -v "$2" || exit 1
    grace=$4
    # Defer draining until both PIDs have been captured.
    ended=no
    trap "ended=yes" TERM
    (exec_command "$3") >"$5" 2>&1 9<>"$6" &
    command_pid=$!
    (exec_boundary "$3") >"$7" 2>&1 9<>"$8" &
    boundary_pid=$!
    trap end_real TERM
    if [ "$ended" = yes ]; then
        kill -TERM "$command_pid" "$boundary_pid" 2>/dev/null
        end_real
    fi
    wait "$command_pid"
    command_code=$?
    wait "$boundary_pid"
    boundary_code=$?
    case "$command_code:$boundary_code" in
        0:0) exit 0 ;;
        124:*|*:124) exit 124 ;;
        *) exit 1 ;;
    esac
}
'
check_coverage=
[ "$coverage_ready" = no ] || check_coverage=$report_scratch
stage real "$REAL_SECONDS" timeout "$REAL_SECONDS" sh -c "$real_supervisor"' \
    exec_command() { exec_discovery command checks/stage_tests.py "$1" unittest discover -s tests/command -t tests; }; \
    exec_boundary() { exec_discovery boundary checks/stage_tests.py "$1" unittest discover -s tests/boundary -t tests; }; \
    run_real "$@"' "$PYTHON" "$check_coverage" "$REAL_FILE_BLOCKS" "$REAL_ADDRESS_KB" "$MARKER_FD" "$REAL_GRACE_SECONDS"

# The second pass, on Python 3.12. Every failure to get 3.12 is a refusal, never a skip.
no312() {
    echo "check: could not run: Python 3.12 is not available for the second tests pass: $1"
    exit 2
}
# Prints "major.minor" of the interpreter named by $1.
minor_of() {
    "$1" -c 'import sys; print("%d.%d" % sys.version_info[:2])'
}
mine=$(minor_of "$PYTHON") || no312 "could not tell which Python version $PYTHON is; set PYTHON to a working interpreter"
if [ "$mine" != 3.12 ]; then
    cache=${XDG_CACHE_HOME:-}
    [ -n "$cache" ] || { [ -n "${HOME:-}" ] && cache=$HOME/.cache; }
    [ -n "$cache" ] || no312 "no cache folder to keep its environment in; set XDG_CACHE_HOME or HOME"
    py312_home="$cache/shuttle-check/python312"
    if ! cmp -s requirements-dev.txt "$py312_home/requirements-dev.txt" 2>/dev/null; then
        command -v uv >/dev/null 2>&1 ||
            no312 "uv is not installed, and python3 is $mine; install uv (https://docs.astral.sh/uv/) or run the check with a Python 3.12 as python3"
        echo "python 3.12 environment: building it in $py312_home"
        { mkdir -p "$cache/shuttle-check" &&
            uv venv --quiet --clear --python 3.12 "$py312_home" &&
            uv pip install --quiet --python "$py312_home/bin/python" -r requirements-dev.txt &&
            cp requirements-dev.txt "$py312_home/requirements-dev.txt"; } >&2 ||
            no312 "building the environment in $py312_home failed (uv's output is above; it needs network access to fetch Python 3.12 and the pinned tools); fix that and run the check again"
    fi
    [ "$(minor_of "$py312_home/bin/python" 2>/dev/null)" = 3.12 ] ||
        no312 "$py312_home does not hold a working Python 3.12; remove that folder and run the check again"
    on=" on 3.12"
    tests_stage "$py312_home/bin/python"
fi
if [ "$counted" = yes ]; then
    if [ "$incomplete" = yes ]; then
        echo "tests run: $ran, skipped: $skipped (a test run's count was not found in its output, so the total is too low)"
    else
        echo "tests run: $ran, skipped: $skipped"
    fi
else
    echo "tests run: count not found in the test output"
fi
echo "check: passed"
