"""The check script, run for real: its exit code and its last line.

The script's tools are replaced by a stand-in Python (the PYTHON variable) that
passes or fails the stage it is told to, so these tests do not run the real suite.
"""

import concurrent.futures
import contextlib
import itertools
import json
import os
import re
import resource
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(REPO, "checks", "all.sh")
STAGE_TESTS = os.path.join(REPO, "checks", "stage_tests.py")
INTERPRETER = os.path.join(REPO, "checks", "interpreter.sh")
FILE_BLOCKS = 262144  # the limits the script sets on its real stage, as `ulimit -f` and `-v` count
ADDRESS_KB = 3145728
# The id the stand-in publishes for a test that stalls, and the line the script then prints.
STALLED_ID = "command.test_example.Example.test_stall"
STALLED_LINE = f"active test: {STALLED_ID}"
BOUNDARY_LINE = "active test: boundary.test_example.Example.test_stall"
UNKNOWN_LINE = "active test: unknown"
MARKER_FD = "9"  # the descriptor the script names, `MARKER_FD` in checks/all.sh
FIX_FAILED = "fix: failed; ruff could not finish (its output is on standard error)"

STAND_IN = """#!/bin/sh
# Stand-in for python3. FAIL_STAGE is commits, lint, format, types, tests or real; MISSING is ruff, mypy or coverage.
# STAND_IN_VERSION is the "major.minor" it says it is (3.12 by default, so the check makes no second pass).
# FAIL_FOLDER is command or boundary: with FAIL_STAGE=real only that discovery fails (both when unset).
# A tests or real discovery is called as the script calls it, "checks/stage_tests.py <descriptor> unittest
# discover ...", and, as the runner would for a test that stalls, writes MARKER_TEXT (printf %b; one whole
# line naming command.test_example.Example.test_stall when unset) to that descriptor just before it fails.
# RENDEZVOUS (first or second) makes two stand-ins in two checks meet through the FIFOs FIFO_A and FIFO_B
# after they wrote their marker and before either fails. DESCRIPTOR_LOG gets each discovery's descriptor
# number, the mode and the path of the file on it.
coverage=plain
case "$1:$2:$3" in
  -m:coverage:run) coverage=covered; shift 4 ;;
esac
case "$1" in *stage_tests.py) marker_fd=$2 ;; esac
case "$*" in
  "-m ruff --version")  [ "$MISSING" = ruff ] && { echo "No module named ruff" >&2; exit 1; }; exit 0 ;;
  "-m mypy --version")  [ "$MISSING" = mypy ] && { echo "No module named mypy" >&2; exit 1; }; exit 0 ;;
  "-m coverage --version")  [ "$MISSING" = coverage ] && { echo "No module named coverage" >&2; exit 1; }; exit 0 ;;
  "checks/report.py prepare "*)
    case "$REPORT_PREPARE_FAIL" in
      error) exit 1 ;;
      empty) exit 0 ;;
    esac
    echo config > "$3/coverage.toml"
    exit 0 ;;
  "checks/report.py render "*)
    case "$REPORT_RENDER" in
      fail) echo partial; exit 7 ;;
      hang) trap '' TERM; exec sleep 60 ;;
    esac
    for discovery in by_value command boundary; do
      if [ ! -s "$3/$discovery.json" ]; then
        echo "The test report could not be produced: missing records for $discovery"
        exit 1
      fi
    done
    if [ -n "$4" ]; then
      echo "The test report could not be produced: coverage data may be incomplete after the $4 stage timed out"
      exit 1
    fi
    echo "complete report"
    exit 0 ;;
  *commitmsgs.py)       stage=commits ;;
  "-m ruff check"*)     stage=lint ;;
  "-m ruff format"*)    stage=format ;;
  "-m mypy"*)           stage=types ;;
  *"unittest discover -s tests/by_value"*)  stage=tests; ran=3; skipped=1 ;;
  *"unittest discover -s tests/command"*)   stage=real; folder=command; ran=1; skipped=0 ;;
  *"unittest discover -s tests/boundary"*)  stage=real; folder=boundary; ran=2; skipped=2 ;;
  "-c "*)               echo "${STAND_IN_VERSION:-3.12}"; exit 0 ;;
  *fixmode.py)          echo "fix: stand-in"; exit "${FIX_EXIT:-0}" ;;
  *) echo "unexpected call: $*" >&2; exit 99 ;;
esac
if [ -n "$REPORT_CALLS" ]; then
  printf '%s %s %s %s\n' "${folder:-$stage}" "$coverage"\\
    "${SHUTTLE_CHECK_REPORT-unset}" "${SHUTTLE_CHECK_RECORDS##*/}" >> "$REPORT_CALLS"
fi
if [ -n "$SHUTTLE_CHECK_RECORDS" ] && { [ "${FAIL_CODE:-1}" != 124 ] || [ "$FAIL_STAGE" != "$stage" ] || [ -n "$REPORT_WHOLE_TIMEOUT" ]; }; then
  echo "whole records" > "$SHUTTLE_CHECK_RECORDS"
fi
if [ "$folder" = command ] && [ -n "$BOUNDARY_READY" ]; then
  timeout 30 sh -c 'read -r ready < "$1"' sh "$BOUNDARY_READY" || exit 98
fi
[ -z "$folder" ] || echo "$folder: discovery output"
if [ "$folder" = boundary ] && [ -n "$BOUNDARY_READY" ]; then
  timeout 30 sh -c 'echo ready > "$1"' sh "$BOUNDARY_READY"
fi
[ -n "$LIMITS_FILE" ] && echo "$stage: file blocks $(ulimit -f), address kilobytes $(ulimit -v)" >> "$LIMITS_FILE"
echo "$stage: tool output"
if [ -n "$ran" ] && [ -z "$NO_COUNT" ] && [ "$stage:$ran" != "$NO_COUNT_FOR" ]; then
  echo "Ran $ran test$([ "$ran" -ne 1 ] && echo s) in 0.001s"; echo
  if [ "$skipped" -eq 0 ]; then echo OK; else echo "OK (skipped=$skipped)"; fi
fi
[ -n "$DESCRIPTOR_LOG" ] && [ -n "$marker_fd" ] &&
  echo "$stage $marker_fd $(stat -L -c '%a' "/proc/self/fd/$marker_fd") $(readlink "/proc/self/fd/$marker_fd")" >> "$DESCRIPTOR_LOG"
[ -n "$TERM_SENDER" ] && [ "$TERM_SENDER" = "$folder" ] && kill -TERM "$PPID"
case "$folder" in
  command) folder_code=$COMMAND_CODE ;;
  boundary) folder_code=$BOUNDARY_CODE ;;
esac
if [ -n "$BUDGET_CASE" ] && [ "$stage" = real ]; then
  eval 'printf "%s\\n" "$folder.test_example.Example.test_stall" >&'"$marker_fd"
  case "$BUDGET_CASE:$folder" in
    ignore_command:command|ignore_boundary:boundary) trap '' TERM; exec sleep 60 ;;
    ignore_command:boundary) trap 'sleep 1; echo late line; exit 0' TERM; sleep 60 ;;
    *) exec sleep 60 ;;
  esac
fi
if [ -n "$folder_code" ] ||
   { [ "$FAIL_STAGE" = "$stage" ] && { [ -z "$FAIL_FOLDER" ] || [ "$FAIL_FOLDER" = "$folder" ]; }; }; then
  if [ -n "$marker_fd" ]; then
    if [ -n "${MARKER_TEXT+set}" ]; then text=$MARKER_TEXT; else text="${folder:-command}.test_example.Example.test_stall\\n"; fi
    eval 'printf "%b" "$text" >&'"$marker_fd"
  fi
  case "$folder:$RENDEZVOUS" in
    command:first) : > "$FIFO_A"; : < "$FIFO_B" ;;
    command:second) : < "$FIFO_A"; : > "$FIFO_B" ;;
  esac
  exit "${folder_code:-${FAIL_CODE:-1}}"
fi
exit 0
"""


def outer_limit_is_lower(which, kilobytes):
    """Whether this process's own hard limit is below what the script sets, so the script
    would refuse to run."""
    hard = resource.getrlimit(which)[1]
    return hard != resource.RLIM_INFINITY and hard < kilobytes * 1024


def skip_when_the_script_would_refuse(case):
    if outer_limit_is_lower(resource.RLIMIT_AS, ADDRESS_KB) or outer_limit_is_lower(
        resource.RLIMIT_FSIZE, FILE_BLOCKS // 2
    ):
        case.skipTest("this shell's own limit is below the script's; the script refuses to run")


class CheckScriptTest(unittest.TestCase):
    def setUp(self):
        skip_when_the_script_would_refuse(self)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.stand_in = os.path.join(folder.name, "python")
        with open(self.stand_in, "w") as f:
            f.write(STAND_IN)
        os.chmod(self.stand_in, os.stat(self.stand_in).st_mode | stat.S_IXUSR)

    def check(self, **env):
        return self.check_args(**env)

    def check_args(self, *args, cwd=REPO, **env):
        full = {"PATH": os.environ["PATH"], "PYTHON": self.stand_in, **env}
        return subprocess.run(
            [SCRIPT, *args], capture_output=True, text=True, env=full, cwd=cwd, timeout=60
        )

    def last_line(self, result):
        return result.stdout.rstrip("\n").split("\n")[-1]

    def active_tests(self, result):
        return [line for line in result.stderr.splitlines() if line.startswith("active test:")]

    def test_all_stages_passing_exits_0_with_one_line_per_stage(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "commits: passed",
                "lint: passed",
                "format: passed",
                "types: passed",
                "tests: passed",
                "real: passed",
                "tests run: 6, skipped: 3",
                "check: passed",
            ],
        )

    def test_report_paths_and_failures_preserve_the_check_verdict(self):
        refusal = "The test report could not be produced: "
        rows = (
            ("passing", {}, "complete report"),
            ("failed tests", {"FAIL_STAGE": "tests"}, refusal + "missing records for command"),
            ("failed real", {"FAIL_STAGE": "real"}, "complete report"),
            (
                "timed out",
                {"FAIL_STAGE": "real", "FAIL_CODE": "124"},
                refusal + "missing records for command",
            ),
            (
                "timed out after recording",
                {"FAIL_STAGE": "real", "FAIL_CODE": "124", "REPORT_WHOLE_TIMEOUT": "1"},
                refusal + "coverage data may be incomplete after the real stage timed out",
            ),
            ("bad setup", {"REPORT_PREPARE_FAIL": "error"}, refusal + "coverage settings"),
            ("setup exits early", {"REPORT_PREPARE_FAIL": "empty"}, refusal + "coverage settings"),
            ("bad render", {"REPORT_RENDER": "fail"}, refusal + "the renderer failed"),
            ("unwritable", {}, None),
        )
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        scratch = os.path.join(work.name, "scratch")
        os.mkdir(scratch)
        for label, env, expected in rows:
            with self.subTest(label=label):
                destination = os.path.join(work.name, "report.md")
                if expected is None:
                    destination = os.path.join(work.name, "missing", "report.md")
                plain = self.check(TMPDIR=scratch, **env)
                result = self.check(
                    cwd=work.name,
                    TMPDIR=scratch,
                    SHUTTLE_CHECK_REPORT=os.path.relpath(destination, REPO),
                    **env,
                )
                self.assertEqual(
                    (result.stdout, result.returncode), (plain.stdout, plain.returncode)
                )
                self.assertEqual(os.listdir(scratch), [])
                if expected is None:
                    self.assertIn("report.md", result.stderr)
                    continue
                self.assertTrue(os.path.isfile(destination), result.stderr)
                with open(destination) as stream:
                    lines = stream.read().splitlines()
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(lines[0].startswith(expected), lines)
                os.remove(destination)

    def test_a_report_is_removed_even_when_the_check_fails_at_lint(self):
        with tempfile.TemporaryDirectory() as work:
            destination = os.path.join(work, "report.md")
            with open(destination, "w") as stream:
                stream.write("earlier report")
            result = self.check(SHUTTLE_CHECK_REPORT=destination, FAIL_STAGE="lint")
            self.assertEqual(self.last_line(result), "check: failed: lint")
            self.assertFalse(os.path.exists(destination))

    def test_unchanged_behaviour_fix_and_argument_refusal_leave_existing_file_alone(self):
        with tempfile.TemporaryDirectory() as work:
            destination = os.path.join(work, "report.md")
            with open(destination, "w") as stream:
                stream.write("earlier report")
            for argument, code in (("--fix", 0), ("unknown", 3)):
                result = self.check_args(argument, SHUTTLE_CHECK_REPORT=destination)
                self.assertEqual(result.returncode, code)
                with open(destination) as stream:
                    self.assertEqual(stream.read(), "earlier report")

    def test_empty_report_request_and_a_stale_destination_that_cannot_be_removed(self):
        with tempfile.TemporaryDirectory() as work:
            plain = self.check()
            for destination in ("", work):
                result = self.check(SHUTTLE_CHECK_REPORT=destination)
                self.assertEqual(
                    (result.stdout, result.returncode), (plain.stdout, plain.returncode)
                )
                if destination:
                    self.assertIn(work, result.stderr)
                else:
                    self.assertEqual(result.stderr, plain.stderr)
                self.assertEqual(os.listdir(work), [])

    def test_an_earlier_report_that_cannot_be_removed_is_said_and_then_overwritten(self):
        if os.geteuid() == 0:
            self.skipTest("root removes a file from a folder it may not write")
        with tempfile.TemporaryDirectory() as work:
            held = os.path.join(work, "held")
            os.mkdir(held)
            destination = os.path.join(held, "report.md")
            with open(destination, "w") as stream:
                stream.write("earlier report")
            os.chmod(held, 0o500)
            try:
                result = self.check(SHUTTLE_CHECK_REPORT=destination)
            finally:
                os.chmod(held, 0o700)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("an earlier report could not be removed", result.stderr)
            with open(destination) as stream:
                self.assertEqual(stream.read(), "complete report\n")

    def test_a_renderer_ignoring_term_is_killed_and_leaves_a_failure_line(self):
        with tempfile.TemporaryDirectory() as work:
            scratch = os.path.join(work, "scratch")
            os.mkdir(scratch)
            scripts = os.path.join(work, "checks")
            os.mkdir(scripts)
            script = os.path.join(scripts, "all.sh")
            with open(SCRIPT) as original, open(script, "w") as copy:
                copy.write(original.read().replace("REPORT_SECONDS=120", "REPORT_SECONDS=1"))
            destination = os.path.join(work, "report.md")
            env = {"PATH": os.environ["PATH"], "PYTHON": self.stand_in, "TMPDIR": scratch}
            plain = subprocess.run(
                ["sh", script], env=env, capture_output=True, text=True, timeout=10
            )
            try:
                result = subprocess.run(
                    ["sh", script],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    env={**env, "SHUTTLE_CHECK_REPORT": destination, "REPORT_RENDER": "hang"},
                )
            except subprocess.TimeoutExpired:
                self.fail("the renderer outlived its report budget")
            self.assertEqual((result.stdout, result.returncode), (plain.stdout, plain.returncode))
            self.assertTrue(os.path.isfile(destination), result.stderr)
            with open(destination) as stream:
                self.assertEqual(
                    stream.read().splitlines(),
                    [
                        "The test report could not be produced: rendering exceeded 1 seconds; see standard error."
                    ],
                )
            self.assertEqual(os.listdir(scratch), [])

    def test_the_count_line_says_so_when_the_test_output_holds_no_count(self):
        result = self.check(NO_COUNT="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines()[-2:],
            ["tests run: count not found in the test output", "check: passed"],
        )

    def test_a_run_whose_count_is_missing_is_said_to_leave_the_total_too_low(self):
        for left_out in ("tests:3", "real:2"):
            with self.subTest(left_out=left_out):
                result = self.check(NO_COUNT_FOR=left_out)
                self.assertEqual(result.returncode, 0, result.stderr)
                count = result.stdout.splitlines()[-2]
                self.assertRegex(count, r"^tests run: \d+, skipped: \d+ \(.*total is too low\)$")

    def test_a_failed_run_prints_no_count_line(self):
        self.assertNotIn("tests run", self.check(FAIL_STAGE="real").stdout)

    def test_a_failing_stage_exits_1_and_the_last_line_names_it(self):
        for stage in ("commits", "lint", "format", "types", "tests", "real"):
            with self.subTest(stage=stage):
                result = self.check(FAIL_STAGE=stage)
                self.assertEqual(result.returncode, 1)
                self.assertTrue(
                    self.last_line(result).startswith(f"check: failed: {stage}"),
                    self.last_line(result),
                )
                self.assertIn(f"{stage}: tool output", result.stderr)

    def test_a_failing_format_stage_names_the_command_that_fixes_it(self):
        last = self.last_line(self.check(FAIL_STAGE="format"))
        self.assertEqual(last, "check: failed: format; fix it with: ./checks/all.sh --fix")

    def test_a_tests_stage_ended_by_its_budget_says_it_timed_out(self):
        result = self.check(FAIL_STAGE="tests", FAIL_CODE="124")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            self.last_line(result), "check: failed: tests (timed out after 45 seconds)"
        )
        self.assertEqual(self.active_tests(result), [STALLED_LINE])

    def test_a_tests_stage_that_fails_for_another_reason_does_not_say_timed_out(self):
        result = self.check(FAIL_STAGE="tests", FAIL_CODE="3")
        self.assertEqual(self.last_line(result), "check: failed: tests")
        self.assertEqual(self.active_tests(result), [])

    def test_a_real_stage_ended_by_its_budget_says_it_timed_out(self):
        result = self.check(FAIL_STAGE="real", FAIL_CODE="124")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            self.last_line(result), "check: failed: real (timed out after 900 seconds)"
        )
        self.assertEqual(self.active_tests(result), [STALLED_LINE, BOUNDARY_LINE])

    def test_a_real_stage_that_fails_for_another_reason_does_not_say_timed_out(self):
        result = self.check(FAIL_STAGE="real", FAIL_CODE="3")
        self.assertEqual(self.last_line(result), "check: failed: real")
        self.assertEqual(self.active_tests(result), [])

    def test_unchanged_behaviour_a_real_timeout_with_one_whole_marker_names_one_test(self):
        for folder, line in (("command", STALLED_LINE), ("boundary", BOUNDARY_LINE)):
            with self.subTest(folder=folder):
                result = self.check(FAIL_STAGE="real", FAIL_CODE="124", FAIL_FOLDER=folder)
                self.assertEqual(
                    self.last_line(result), "check: failed: real (timed out after 900 seconds)"
                )
                self.assertEqual(self.active_tests(result), [line])

    def test_the_name_is_printed_once_on_standard_error_and_never_on_standard_output(self):
        result = self.check(FAIL_STAGE="tests", FAIL_CODE="124")
        self.assertEqual(result.stderr.count(STALLED_LINE), 1)
        self.assertNotIn("active test", result.stdout)

    def test_unchanged_behaviour_no_whole_marker_is_reported_as_unknown(self):
        records = {
            "no record": "",
            "an empty line": r"\n",
            "cut short": "command.test_example.Exa",
            "two lines": r"command.test_a.A.test_a\ncommand.test_b.B.test_b\n",
            "a line and the start of another": r"command.test_a.A.test_a\ncommand.te",
            "a control character": r"command.test_a.A\0001test_a\n",
            "an escape character": r"command.test_a.A\0033[2Jtest_a\n",
            "a NUL": r"command.test_a.A\0000test_a\n",
            "a carriage return": r"command.test_a.A.test_a\r\n",
        }
        for what, text in records.items():
            with self.subTest(what=what):
                result = self.check(FAIL_STAGE="real", FAIL_CODE="124", MARKER_TEXT=text)
                self.assertEqual(self.active_tests(result), [UNKNOWN_LINE])
                self.assertEqual(
                    self.last_line(result), "check: failed: real (timed out after 900 seconds)"
                )

    def test_the_header_and_the_checks_guide_quote_the_lines_the_script_prints(self):
        with open(SCRIPT) as f:
            header = f.read().split("\nTESTS_SECONDS=", 1)[0]
        with open(os.path.join(REPO, "docs", "checks.md")) as f:
            guide = f.read()
        printed = self.active_tests(self.check(FAIL_STAGE="tests", FAIL_CODE="124", MARKER_TEXT=""))
        self.assertEqual(printed, [UNKNOWN_LINE])
        for text in (UNKNOWN_LINE, "active test: <"):
            with self.subTest(text=text):
                self.assertIn(text, header)
                self.assertIn(text, guide)

    def test_a_whole_line_with_spaces_and_brackets_is_named_whole(self):
        text = "command.test_a.A.test_a (x=[1, 2], y='z')"
        result = self.check(FAIL_STAGE="tests", FAIL_CODE="124", MARKER_TEXT=text + r"\n")
        self.assertEqual(self.active_tests(result), [f"active test: {text}"])

    def test_unchanged_behaviour_a_stage_that_ends_any_other_way_adds_no_line_even_with_a_record_in_the_marker(
        self,
    ):
        cases = (
            ("tests", "1"),  # a failed test or a discovery that could not import
            ("tests", "2"),
            ("tests", "5"),  # no test ran
            ("tests", "137"),  # killed
            ("real", "1"),
            ("real", "5"),
            ("real", "125"),
        )
        for stage, code in cases:
            with self.subTest(stage=stage, code=code):
                result = self.check(FAIL_STAGE=stage, FAIL_CODE=code)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(self.active_tests(result), [])

    def test_unchanged_behaviour_a_stage_without_a_budget_that_exits_124_adds_no_line(self):
        for stage in ("commits", "lint", "format", "types"):
            with self.subTest(stage=stage):
                result = self.check(FAIL_STAGE=stage, FAIL_CODE="124")
                self.assertEqual(self.last_line(result).startswith(f"check: failed: {stage}"), True)
                self.assertNotIn("timed out", result.stdout)
                self.assertEqual(self.active_tests(result), [])

    def test_unchanged_behaviour_a_passing_check_adds_no_line(self):
        self.assertEqual(self.active_tests(self.check(MARKER_TEXT="x.y\\n")), [])

    def test_unchanged_behaviour_a_term_that_is_not_the_budgets_is_not_a_timeout(self):
        # The discovery signals its parent, the shell that waits for both under the budget.
        for folder in ("command", "boundary"):
            with self.subTest(folder=folder):
                result = self.check(TERM_SENDER=folder)
                self.assertEqual(result.returncode, 1, result)
                self.assertEqual(self.last_line(result), "check: failed: real")
                self.assertEqual(self.active_tests(result), [])

    def boundary_ready(self):
        fifo = os.path.join(os.path.dirname(self.stand_in), "boundary-ready")
        os.mkfifo(fifo)
        return fifo

    def test_command_can_wait_for_boundary_and_both_pass(self):
        result = self.check(BOUNDARY_READY=self.boundary_ready())
        self.assertEqual(result.returncode, 0, result)
        self.assertIn("real: passed", result.stdout.splitlines())

    def test_real_verdict_table_and_both_outputs_in_folder_order(self):
        cases = (
            ("both pass on the base", 0, 0, "check: passed"),
            ("boundary failure alone holds on the base", 0, 1, "check: failed: real"),
            ("command failure", 1, 0, "check: failed: real"),
            ("both fail", 5, 137, "check: failed: real"),
            ("cannot execute", 126, 127, "check: failed: real"),
            ("signal exit", 139, 0, "check: failed: real"),
            ("command 124 takes precedence", 124, 5, "timed out"),
            ("boundary 124 takes precedence", 137, 124, "timed out"),
        )
        fifo = self.boundary_ready()
        for label, command, boundary, last in cases:
            with self.subTest(label=label):
                ordered_writes = "" if label.endswith("on the base") else fifo
                result = self.check(
                    COMMAND_CODE=str(command),
                    BOUNDARY_CODE=str(boundary),
                    BOUNDARY_READY=ordered_writes,
                )
                expected = (
                    "check: failed: real (timed out after 900 seconds)"
                    if last == "timed out"
                    else last
                )
                self.assertEqual(self.last_line(result), expected, result)
                self.assertEqual(result.returncode, int(bool(command or boundary)))
                if command or boundary:
                    lines = [
                        line
                        for line in result.stderr.splitlines()
                        if line.endswith(": discovery output")
                    ]
                    self.assertEqual(
                        lines, ["command: discovery output", "boundary: discovery output"]
                    )
                    self.assertNotIn("discovery output", result.stdout)
                if last != "timed out":
                    self.assertEqual(self.active_tests(result), [])

    def test_each_timed_stage_is_given_its_own_private_marker_on_the_descriptor_it_names(self):
        record = os.path.join(os.path.dirname(self.stand_in), "descriptors")
        result = self.check(DESCRIPTOR_LOG=record)
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(record) as f:
            rows = [line.split() for line in f]
        self.assertEqual([row[0] for row in rows], ["tests", "real", "real"])
        for row in rows:
            self.assertEqual(row[1:3], [MARKER_FD, "600"], row)
        self.assertEqual(len({row[3] for row in rows}), 3, "one marker for each discovery")

    def test_unchanged_behaviour_no_marker_is_left_behind_whether_a_stage_passes_or_ends_by_its_budget(
        self,
    ):
        for env in ({}, {"FAIL_STAGE": "tests", "FAIL_CODE": "124"}, {"FAIL_STAGE": "real"}):
            with self.subTest(env=env), tempfile.TemporaryDirectory() as scratch:
                self.check(TMPDIR=scratch, **env)
                self.assertEqual(os.listdir(scratch), [])

    def test_two_checks_at_once_each_name_their_own_test(self):
        with tempfile.TemporaryDirectory() as scratch:
            for fifo in ("a", "b"):
                os.mkfifo(os.path.join(scratch, fifo))
            shared = {
                "FAIL_STAGE": "real",
                "FAIL_FOLDER": "command",
                "FAIL_CODE": "124",
                "TMPDIR": scratch,
                "FIFO_A": os.path.join(scratch, "a"),
                "FIFO_B": os.path.join(scratch, "b"),
            }
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                first = pool.submit(
                    self.check, RENDEZVOUS="first", MARKER_TEXT=r"one.A.test_one\n", **shared
                )
                second = pool.submit(
                    self.check, RENDEZVOUS="second", MARKER_TEXT=r"two.B.test_two\n", **shared
                )
                results = (first.result(), second.result())
            self.assertEqual(self.active_tests(results[0]), ["active test: one.A.test_one"])
            self.assertEqual(self.active_tests(results[1]), ["active test: two.B.test_two"])
            self.assertEqual([name for name in os.listdir(scratch) if name not in ("a", "b")], [])

    def test_the_real_stage_runs_under_a_file_size_limit_and_an_address_space_limit(self):
        record = os.path.join(os.path.dirname(self.stand_in), "limits")
        result = self.check(LIMITS_FILE=record)
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(record) as f:
            lines = f.read().splitlines()
        limits = f"file blocks {FILE_BLOCKS}, address kilobytes {ADDRESS_KB}"
        self.assertEqual(
            [line for line in lines if line.startswith("real:")],
            [f"real: {limits}", f"real: {limits}"],
        )

    def budget_processes(self, tag):
        entry = f"CHECK_RUN_TAG={tag}".encode()
        for pid in os.listdir("/proc"):
            if not pid.isdecimal():
                continue
            try:
                environment = Path(f"/proc/{pid}/environ").read_bytes()
            except OSError:
                # Other users' processes and processes that exited during the scan.
                continue
            if entry in environment.split(b"\0"):
                yield int(pid)

    def kill_budget_processes(self, tag):
        for pid in self.budget_processes(tag):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)

    def run_to_real_budget(self, budget_case, grace):
        if not os.path.isfile("/proc/self/environ"):
            self.skipTest("/proc process environments are unavailable")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(self.kill_budget_processes, folder.name)
        scratch = os.path.join(folder.name, "scratch")
        os.mkdir(scratch)
        copy = os.path.join(folder.name, "all.sh")
        with open(SCRIPT) as stream:
            source, budget_count = re.subn(
                r"^REAL_SECONDS=900$", "REAL_SECONDS=5", stream.read(), flags=re.M
            )
        self.assertEqual(budget_count, 1)
        source, grace_count = re.subn(
            r"^REAL_GRACE_SECONDS=10$", f"REAL_GRACE_SECONDS={grace}", source, flags=re.M
        )
        with open(copy, "w") as stream:
            stream.write(source)
        env = {
            "PATH": os.environ["PATH"],
            "PYTHON": self.stand_in,
            "TMPDIR": scratch,
            "CHECK_RUN_TAG": folder.name,
            "BUDGET_CASE": budget_case,
        }
        try:
            result = subprocess.run(
                ["sh", copy], env=env, capture_output=True, text=True, timeout=20
            )
        except subprocess.TimeoutExpired:
            self.fail("the check did not return or close its output after the real-stage budget")
        self.assertEqual(result.returncode, 1, result)
        self.assertEqual(self.last_line(result), "check: failed: real (timed out after 5 seconds)")
        if budget_case != "both_end":
            self.assertIn("command: discovery output", result.stderr)
            self.assertIn("boundary: discovery output", result.stderr)
        self.assertEqual(list(self.budget_processes(folder.name)), [])
        self.assertEqual(os.listdir(scratch), [])
        return result, grace_count

    def test_budget_kills_command_and_keeps_boundary_output_written_during_grace(self):
        result, grace_count = self.run_to_real_budget("ignore_command", 3)
        self.assertEqual(self.active_tests(result), [STALLED_LINE, BOUNDARY_LINE])
        expected = ["command: discovery output", "boundary: discovery output", "late line"]
        self.assertEqual(
            [line for line in result.stderr.splitlines() if line in expected], expected
        )
        self.assertEqual(grace_count, 1)

    def test_unchanged_behaviour_a_budget_that_stops_both_discoveries_leaves_no_timer(self):
        self.run_to_real_budget("both_end", 600)

    def test_budget_kills_boundary_even_when_command_exits_on_term(self):
        _, grace_count = self.run_to_real_budget("ignore_boundary", 3)
        self.assertEqual(grace_count, 1)

    def test_a_limit_the_shell_will_not_raise_is_could_not_run_naming_the_limit_and_the_fix(self):
        lowered = {
            "address-space": (resource.RLIMIT_AS, ADDRESS_KB * 1024 // 2, "-v"),
            "file-size": (resource.RLIMIT_FSIZE, FILE_BLOCKS * 512 // 2, "-f"),
        }
        for name, (which, size, option) in lowered.items():
            with self.subTest(limit=name):
                result = subprocess.run(
                    [SCRIPT],
                    capture_output=True,
                    text=True,
                    env={"PATH": os.environ["PATH"], "PYTHON": self.stand_in},
                    cwd=REPO,
                    timeout=60,
                    preexec_fn=lambda which=which, size=size: resource.setrlimit(
                        which, (size, size)
                    ),
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(
                    self.last_line(result),
                    f"check: could not run: the real stage's {name} limit cannot be set, because "
                    f"this shell's own limit is lower; raise it (ulimit {option}) or start a "
                    "shell without it",
                )
                self.assertNotIn("real:", result.stdout)

    def test_a_failing_stage_stops_the_later_stages(self):
        result = self.check(FAIL_STAGE="lint")
        self.assertEqual(
            result.stdout.splitlines(), ["commits: passed", "lint: failed", "check: failed: lint"]
        )

    def test_a_failing_commits_stage_runs_first_and_stops_everything_after_it(self):
        result = self.check(FAIL_STAGE="commits")
        self.assertEqual(result.stdout.splitlines(), ["commits: failed", "check: failed: commits"])

    def test_a_missing_tool_exits_2_and_names_the_tool_and_the_install_command(self):
        for tool in ("ruff", "mypy", "coverage"):
            with self.subTest(tool=tool):
                result = self.check(MISSING=tool)
                self.assertEqual(result.returncode, 2)
                last = self.last_line(result)
                self.assertTrue(last.startswith("check: could not run: "), last)
                self.assertIn(tool, last)
                self.assertIn("python3 -m pip install -r requirements-dev.txt", last)

    def test_fix_mode_needs_ruff_only_so_a_missing_mypy_does_not_stop_it(self):
        result = self.check_args("--fix", MISSING="mypy")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "fix: stand-in\n")

    def test_fix_mode_does_not_need_coverage_either(self):
        result = self.check_args("--fix", MISSING="coverage")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_helper_that_dies_by_signal_after_its_last_line_still_gives_a_documented_code(self):
        for code in (139, 2):
            with self.subTest(code=code):
                result = self.check_args("--fix", FIX_EXIT=str(code))
                self.assertEqual(result.returncode, 1)
                self.assertEqual(self.last_line(result), FIX_FAILED)

    def test_fix_mode_without_ruff_could_not_run_exit_2(self):
        result = self.check_args("--fix", MISSING="ruff")
        self.assertEqual(result.returncode, 2)
        self.assertTrue(self.last_line(result).startswith("check: could not run: ruff"))

    def test_a_missing_tool_runs_no_stage(self):
        result = self.check(MISSING="mypy")
        self.assertNotIn("passed", result.stdout)


UV = """#!/bin/sh
# Stand-in for uv: logs each call; "venv" makes the environment's python from STAND_IN_312.
echo "$*" >> "$UV_LOG"
[ -n "$UV_FAIL" ] && { echo "uv: no network" >&2; exit 1; }
case "$1" in
  venv) for last; do :; done; mkdir -p "$last/bin" && cp "$STAND_IN_312" "$last/bin/python" ;;
esac
exit 0
"""

# Tools the script itself uses, linked into a folder that has no uv.
SCRIPT_TOOLS = [
    "sh",
    "cmp",
    "cp",
    "mkdir",
    "timeout",
    "mktemp",
    "sed",
    "tail",
    "cat",
    "rm",
    "dirname",
    "basename",
    "wc",
    "tr",
    "head",
    "sleep",
]


class SecondPassTest(unittest.TestCase):
    """The tests run again on Python 3.12 when python3 is newer; nothing runs twice on 3.12."""

    def setUp(self):
        skip_when_the_script_would_refuse(self)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        # What the stand-in says when asked, per interpreter: the first is "python3" (3.14),
        # the second is the one in the cached environment (3.12, and its failures are its own).
        self.newer = self.script("newer", STAND_IN)
        self.py312 = self.script("py312", self.as_312(STAND_IN, "3.12"))
        self.cache = os.path.join(self.root, "cache")
        self.home = os.path.join(self.cache, "shuttle-check", "python312")
        self.uv_log = os.path.join(self.root, "uv.log")
        self.with_uv = os.path.join(self.root, "with_uv")
        os.mkdir(self.with_uv)
        self.script_in(self.with_uv, "uv", UV)
        self.without_uv = os.path.join(self.root, "without_uv")
        os.mkdir(self.without_uv)
        for tool in SCRIPT_TOOLS:
            os.symlink(shutil.which(tool), os.path.join(self.without_uv, tool))

    def as_312(self, text, version):
        """The stand-in as the cached environment's python: its own failures, its own version."""
        return text.replace("FAIL_STAGE", "FAIL_STAGE_312").replace(
            "${STAND_IN_VERSION:-3.12}", version
        )

    def script(self, name, text):
        return self.script_in(self.root, name, text)

    def script_in(self, folder, name, text):
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)
        return path

    def environment(self, requirements=None):
        """Make the cached environment as a finished build leaves it."""
        os.makedirs(os.path.join(self.home, "bin"))
        shutil.copy(self.py312, os.path.join(self.home, "bin", "python"))
        if requirements is None:
            requirements = os.path.join(REPO, "requirements-dev.txt")
        shutil.copy(requirements, os.path.join(self.home, "requirements-dev.txt"))

    def check(self, uv=True, **env):
        folder = self.with_uv if uv else self.without_uv
        full = {
            "PATH": folder + os.pathsep + (os.environ["PATH"] if uv else ""),
            "PYTHON": self.newer,
            "STAND_IN_VERSION": "3.14",
            "XDG_CACHE_HOME": self.cache,
            "UV_LOG": self.uv_log,
            "STAND_IN_312": self.py312,
            **env,
        }
        return subprocess.run(
            [SCRIPT], capture_output=True, text=True, env=full, cwd=REPO, timeout=60
        )

    def uv_calls(self):
        if not os.path.exists(self.uv_log):
            return []
        with open(self.uv_log) as f:
            return f.read().splitlines()

    def last_line(self, result):
        return result.stdout.rstrip("\n").split("\n")[-1]

    def test_a_newer_python_runs_the_tests_stage_again_on_3_12_from_the_cached_environment(
        self,
    ):
        self.environment()
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "commits: passed",
                "lint: passed",
                "format: passed",
                "types: passed",
                "tests: passed",
                "real: passed",
                "tests on 3.12: passed",
                "tests run: 6, skipped: 3",
                "check: passed",
            ],
        )

    def test_coverage_only_wraps_the_three_first_pass_discoveries(self):
        self.environment()
        calls = os.path.join(self.root, "calls")
        destination = os.path.join(self.root, "report.md")
        plain = self.check(REPORT_CALLS=calls)
        self.assertFalse(os.path.exists(destination))
        with open(calls) as stream:
            plain_calls = stream.read().splitlines()
        os.remove(calls)
        covered = self.check(REPORT_CALLS=calls, SHUTTLE_CHECK_REPORT=destination)
        self.assertEqual((covered.stdout, covered.returncode), (plain.stdout, plain.returncode))
        with open(calls) as stream:
            covered_calls = stream.read().splitlines()
        self.assertCountEqual(
            plain_calls,
            [
                f"{label} plain unset "
                for label in (
                    "commits",
                    "lint",
                    "format",
                    "types",
                    "tests",
                    "command",
                    "boundary",
                    "tests",
                )
            ],
        )
        self.assertCountEqual(
            covered_calls,
            [
                "commits plain unset ",
                "lint plain unset ",
                "format plain unset ",
                "types plain unset ",
                "tests covered unset by_value.json",
                "tests plain unset ",
                "command covered unset command.json",
                "boundary covered unset boundary.json",
            ],
        )
        self.assertTrue(os.path.isfile(destination), covered.stderr)

    def test_unchanged_behaviour_a_warm_environment_does_not_call_uv(self):
        self.environment()
        self.check()
        self.assertEqual(self.uv_calls(), [])

    def test_a_failure_only_on_3_12_fails_the_check_naming_that_pass(self):
        self.environment()
        result = self.check(FAIL_STAGE_312="tests")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.last_line(result), "check: failed: tests on 3.12")
        self.assertIn("tests on 3.12: failed", result.stdout)
        self.assertIn("tests: tool output", result.stderr)

    def test_the_3_12_pass_has_the_same_time_budget(self):
        self.environment()
        result = self.check(FAIL_STAGE_312="tests", FAIL_CODE="124")
        self.assertEqual(
            self.last_line(result), "check: failed: tests on 3.12 (timed out after 45 seconds)"
        )
        self.assertEqual(
            [line for line in result.stderr.splitlines() if line.startswith("active test:")],
            [STALLED_LINE],
        )

    def test_unchanged_behaviour_a_failure_on_the_newer_python_stops_before_the_3_12_pass(self):
        self.environment()
        result = self.check(FAIL_STAGE="tests")
        self.assertEqual(self.last_line(result), "check: failed: tests")
        self.assertNotIn("3.12", result.stdout)

    def test_the_real_stage_is_not_repeated_on_3_12(self):
        self.environment()
        record = os.path.join(self.root, "limits")
        result = self.check(LIMITS_FILE=record, FAIL_STAGE_312="real")
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(record) as f:
            stages = [line.split(":")[0] for line in f.read().splitlines()]
        self.assertEqual(stages.count("tests"), 2)
        self.assertEqual(stages.count("real"), 2)

    def test_unchanged_behaviour_on_3_12_itself_nothing_runs_twice_and_uv_is_not_needed(self):
        record = os.path.join(self.root, "limits")
        result = self.check(uv=False, STAND_IN_VERSION="3.12", LIMITS_FILE=record)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("3.12", result.stdout)
        with open(record) as f:
            stages = [line.split(":")[0] for line in f.read().splitlines()]
        self.assertEqual(stages.count("tests"), 1)
        self.assertEqual(stages.count("real"), 2)

    def test_a_missing_environment_is_built_with_uv_from_the_pinned_file_and_then_used(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("tests on 3.12: passed", result.stdout)
        calls = self.uv_calls()
        self.assertEqual(len(calls), 2, calls)
        self.assertEqual(calls[0], f"venv --quiet --clear --python 3.12 {self.home}")
        self.assertEqual(
            calls[1],
            f"pip install --quiet --python {self.home}/bin/python -r requirements-dev.txt",
        )
        self.check()
        self.assertEqual(len(self.uv_calls()), 2)

    def test_an_environment_built_from_another_requirements_file_is_rebuilt(self):
        old = os.path.join(self.root, "old-requirements.txt")
        with open(old, "w") as f:
            f.write("ruff==0.0.1\n")
        self.environment(old)
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.uv_calls()), 2)

    def test_without_uv_and_without_an_environment_it_fails_saying_so_and_never_skips(self):
        result = self.check(uv=False)
        self.assertEqual(result.returncode, 2)
        last = self.last_line(result)
        self.assertTrue(last.startswith("check: could not run: Python 3.12 is not available"), last)
        self.assertIn("uv is not installed", last)
        self.assertNotIn("check: passed", result.stdout)

    def test_a_build_that_fails_fails_the_check_and_leaves_no_finished_environment(self):
        result = self.check(UV_FAIL="1")
        self.assertEqual(result.returncode, 2)
        last = self.last_line(result)
        self.assertTrue(last.startswith("check: could not run: Python 3.12 is not available"), last)
        self.assertIn("building the environment", last)
        self.assertIn("uv: no network", result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, "requirements-dev.txt")))
        self.assertEqual(len(self.uv_calls()), 1)

    def test_an_environment_whose_python_is_not_3_12_fails_the_check(self):
        self.environment()
        self.script_in(os.path.join(self.home, "bin"), "python", self.as_312(STAND_IN, "3.13"))
        result = self.check()
        self.assertEqual(result.returncode, 2)
        self.assertIn("does not hold a working Python 3.12", self.last_line(result))

    def test_an_interpreter_that_will_not_say_its_version_fails_the_check(self):
        mute = STAND_IN.replace('echo "${STAND_IN_VERSION:-3.12}"; exit 0', "exit 1")
        result = self.check(PYTHON=self.script("mute", mute))
        self.assertEqual(result.returncode, 2)
        self.assertIn("could not tell which Python version", self.last_line(result))

    def test_the_header_and_the_checks_guide_quote_the_lines_the_script_prints(self):
        refusal = "check: could not run: Python 3.12 is not available for the second tests pass:"
        timed_out = "check: failed: tests on 3.12 (timed out after 45 seconds)"
        building = "python 3.12 environment: building it in"
        self.environment()
        printed = [
            (refusal, self.last_line(self.check(uv=False, XDG_CACHE_HOME=self.root + "/none"))),
            (timed_out, self.last_line(self.check(FAIL_STAGE_312="tests", FAIL_CODE="124"))),
            (building, self.check(XDG_CACHE_HOME=self.root + "/empty").stdout),
        ]
        with open(SCRIPT) as f:
            header = f.read().split("\nTESTS_SECONDS=", 1)[0]
        with open(os.path.join(REPO, "docs", "checks.md")) as f:
            guide = f.read()
        for text, output in printed:
            with self.subTest(text=text):
                self.assertIn(text, output)
                self.assertIn(text, header)
                self.assertIn(text, guide)


OBSERVERS = textwrap.dedent(
    """
    import os
    import unittest

    MARKER = int(os.environ["MARKER_FD"])
    LOG = os.environ["OBSERVED"]


    def seen(label):
        with open(LOG, "a") as f:
            f.write(f"{label}={os.pread(MARKER, 4096, 0)!r}\\n")


    class A1Pass(unittest.TestCase):
        def test_it(self):
            seen("during A1Pass")


    class A2Fail(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            seen("before A2Fail")

        def test_it(self):
            seen("during A2Fail")
            self.fail("on purpose")


    class A3Skip(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            seen("before A3Skip")

        @unittest.skip("on purpose")
        def test_it(self):
            seen("during A3Skip")


    class A4Error(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            seen("before A4Error")

        def test_it(self):
            seen("during A4Error")
            raise RuntimeError("on purpose")


    class A5Last(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            seen("before A5Last")

        def test_it(self):
            seen("during A5Last")


    class Odd(unittest.TestCase):
        def test_it(self):
            seen("during Odd")


    Odd.__qualname__ = "Odd\\nName"
    """
)

# A suite that stops where STALL says: while it is found (before), after one test and before the
# next (between) or inside a test (during). It says so through SAID, then waits on HOLD, which
# nothing writes to, until the test that started it ends it.
STALLS = textwrap.dedent(
    """
    import os
    import unittest


    def stall(where):
        if os.environ["STALL"] == where:
            os.write(int(os.environ["SAID"]), b"x")
            os.read(int(os.environ["HOLD"]), 1)


    stall("before")


    class B1First(unittest.TestCase):
        def test_it(self):
            pass


    class B2Second(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            stall("between")

        def test_it(self):
            stall("during")
    """
)

SUITES = {
    "every test passes": "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n",
    "a test fails": "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.fail('x')\n",
    "a test errors": "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        1 / 0\n",
    "a test is skipped": "import unittest\nclass T(unittest.TestCase):\n    @unittest.skip('x')\n    def test_a(self):\n        pass\n",
    "a module does not import": "import not_a_module_anywhere\n",
    "a test warns": "import unittest, warnings\nclass T(unittest.TestCase):\n    def test_a(self):\n        warnings.warn('x', DeprecationWarning)\n",
    "no test is found": "x = 1\n",
}


class StageTestsTest(unittest.TestCase):
    """checks/stage_tests.py itself, on a suite made for the test: what its marker holds and
    when, and that it ends as `python -m unittest` does."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.suite = os.path.join(self.root, "suite")
        os.mkdir(self.suite)
        self.marker = os.open(os.path.join(self.root, "marker"), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, self.marker)
        self.observed = os.path.join(self.root, "observed")

    def add(self, name, text):
        with open(os.path.join(self.suite, name), "w") as f:
            f.write(text)

    def marker_holds(self):
        return os.pread(self.marker, 4096, 0)

    def environment(self, **more):
        env = {"PATH": os.environ["PATH"], "OBSERVED": self.observed}
        return {**env, "MARKER_FD": str(self.marker), **more}

    def start(self, descriptor, *options, pass_fds=(), preexec_fn=None, **env):
        arguments = ["discover", "-s", self.suite, "-t", self.suite, *options]
        return subprocess.Popen(
            [sys.executable, "-B", STAGE_TESTS, str(descriptor), "unittest", *arguments],
            cwd=self.root,
            env=self.environment(**env),
            pass_fds=(self.marker, *pass_fds),
            preexec_fn=preexec_fn,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def run_through(self, *options, **env):
        process = self.start(self.marker, *options, **env)
        out, err = process.communicate(timeout=60)
        return process.returncode, out, err

    def logged(self):
        with open(self.observed) as f:
            return f.read().splitlines()

    def test_inherited_ignored_interrupt_and_quit_are_restored_for_tests(self):
        self.add(
            "test_signals.py",
            textwrap.dedent(
                """
                import signal
                import unittest

                class T(unittest.TestCase):
                    def test_dispositions(self):
                        self.assertIs(signal.getsignal(signal.SIGINT), signal.default_int_handler)
                        self.assertEqual(signal.getsignal(signal.SIGQUIT), signal.SIG_DFL)
                """
            ),
        )

        def ignore_signals():
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            signal.signal(signal.SIGQUIT, signal.SIG_IGN)

        code, _, err = self.run_through(preexec_fn=ignore_signals)
        self.assertEqual(code, 0, err)

    def test_a_skip_reason_that_is_not_text_is_recorded_and_the_suite_still_passes(self):
        self.add(
            "test_odd_reason.py",
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    @unittest.skip(ValueError('odd reason'))\n"
            "    def test_skipped(self):\n"
            "        pass\n",
        )
        records = os.path.join(self.root, "records.json")
        code, _, err = self.run_through(SHUTTLE_CHECK_RECORDS=records)
        self.assertEqual(code, 0, err)
        with open(records) as f:
            self.assertEqual(json.load(f)["tests"][0]["reason"], "odd reason")

    def test_records_that_cannot_be_written_leave_the_suites_verdict(self):
        passing = (
            "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n"
        )
        rows = (
            ("the path", passing, os.path.join(self.root, "missing", "records.json")),
            (
                "the writer",
                "import json\njson.dump = None\n" + passing,
                os.path.join(self.root, "records.json"),
            ),
        )
        for label, suite, records in rows:
            with self.subTest(label=label):
                self.add("test_plain.py", suite)
                code, _, err = self.run_through(SHUTTLE_CHECK_RECORDS=records)
                self.assertEqual(code, 0, err)
                self.assertIn("could not write test records", err)
                self.assertNotIn("Traceback", err)

    def test_it_holds_each_tests_whole_line_while_it_runs_and_nothing_after_it_stops(self):
        self.add("test_observers.py", OBSERVERS)
        code, _, err = self.run_through()
        self.assertEqual(code, 1, err)
        self.assertEqual(
            self.logged(),
            [
                "during A1Pass=b'test_observers.A1Pass.test_it\\n'",
                "before A2Fail=b''",
                "during A2Fail=b'test_observers.A2Fail.test_it\\n'",
                "before A3Skip=b''",
                "before A4Error=b''",
                "during A4Error=b'test_observers.A4Error.test_it\\n'",
                "before A5Last=b''",
                "during A5Last=b'test_observers.A5Last.test_it\\n'",
                "during Odd=b'test_observers.Odd\\\\nName.test_it\\n'",
            ],
        )
        self.assertEqual(self.marker_holds(), b"")

    def test_a_record_left_by_an_earlier_run_is_gone_before_the_first_test_is_found(self):
        os.write(self.marker, b"stale.Old.test_old\n")
        self.add("test_stalls.py", STALLS)
        self.assertEqual(self.stalled_at("before"), b"")

    def test_a_run_ended_while_a_test_runs_leaves_that_tests_line(self):
        self.add("test_stalls.py", STALLS)
        self.assertEqual(self.stalled_at("during"), b"test_stalls.B2Second.test_it\n")

    def test_a_run_ended_between_two_tests_leaves_nothing(self):
        self.add("test_stalls.py", STALLS)
        self.assertEqual(self.stalled_at("between"), b"")

    def stalled_at(self, where):
        """What the marker holds when the suite says it is at `where`; the run is then ended."""
        said, say = os.pipe()
        hold, never = os.pipe()
        self.addCleanup(os.close, said)
        self.addCleanup(os.close, never)
        process = self.start(
            self.marker, pass_fds=(say, hold), STALL=where, SAID=str(say), HOLD=str(hold)
        )
        # Only the run holds these two ends now: its end shows as the end of what `said` reads.
        os.close(say)
        os.close(hold)
        ready, _, _ = select.select([said], [], [], 60)
        held = self.marker_holds()
        process.kill()
        _, err = process.communicate(timeout=60)
        self.assertEqual(ready, [said], err)
        self.assertEqual(os.read(said, 1), b"x", err)
        return held

    def test_it_ends_as_python_dash_m_unittest_does(self):
        for (what, text), option in itertools.product(SUITES.items(), ([], ["-v"])):
            with self.subTest(what=what, option=option):
                self.add("test_one.py", text)
                ours = self.run_through(*option)
                plain = subprocess.run(
                    [sys.executable, "-B", "-m", "unittest", "discover", "-s", self.suite]
                    + ["-t", self.suite, *option],
                    cwd=self.root,
                    env={"PATH": os.environ["PATH"]},
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                seconds = re.compile(r"in \d+\.\d+s")
                self.assertEqual(ours[0], plain.returncode)
                self.assertEqual(ours[1], plain.stdout)
                self.assertEqual(seconds.sub("in Ns", ours[2]), seconds.sub("in Ns", plain.stderr))

    def test_publishing_a_shorter_line_leaves_nothing_of_a_longer_one_before_it(self):
        code = textwrap.dedent(
            """
            import sys
            import stage_tests

            with open(sys.argv[1], "w+") as marker:
                marker.write("a.very.long.Name.test_that_was_there_before\\n")
                stage_tests.publish(marker, "a.B.test_c")
                marker.seek(0)
                print(repr(marker.read()))
            """
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", code, os.path.join(self.root, "scratch")],
            cwd=os.path.dirname(STAGE_TESTS),
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.stdout, "'a.B.test_c\\n'\n", result.stderr)

    def test_a_descriptor_that_cannot_be_used_is_refused_with_one_line_and_exit_2(self):
        read_only = os.open(os.path.join(self.root, "marker"), os.O_RDONLY)
        pipe_read, pipe_write = os.pipe()
        for descriptor in (read_only, pipe_read, pipe_write):
            self.addCleanup(os.close, descriptor)
        closed = os.open(os.path.join(self.root, "marker"), os.O_RDWR)
        os.close(closed)
        self.add("test_one.py", SUITES["every test passes"])
        for what, descriptor in (
            ("read only", read_only),
            ("a pipe", pipe_write),
            ("not open", closed),
            ("standard output", 1),
        ):
            with self.subTest(what=what):
                process = self.start(descriptor, pass_fds=(read_only, pipe_write))
                out, err = process.communicate(timeout=60)
                self.assertEqual(process.returncode, 2, err)
                self.assertEqual(out, "")
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertRegex(err, r"^(stage_tests\.py: descriptor \d+ is not open|usage:)")
                self.assertNotIn("Ran ", err)

    def test_arguments_that_are_not_a_descriptor_then_unittest_are_refused_with_the_usage_line(
        self,
    ):
        usage = "usage: stage_tests.py <descriptor> unittest <arguments of unittest>"
        for arguments in ([], ["9"], ["x", "unittest"], ["9", "discover"], ["-1", "unittest"]):
            with self.subTest(arguments=arguments):
                result = subprocess.run(
                    [sys.executable, "-B", STAGE_TESTS, *arguments],
                    capture_output=True,
                    text=True,
                    cwd=self.root,
                    timeout=60,
                )
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stderr.splitlines(), [usage])

    def test_the_descriptor_is_not_passed_on_to_a_program_a_test_starts(self):
        self.add(
            "test_child.py",
            textwrap.dedent(
                """
                import os
                import subprocess
                import sys
                import unittest


                class T(unittest.TestCase):
                    def test_it(self):
                        marker = int(os.environ["MARKER_FD"])
                        code = f"import os; os.fstat({marker})"
                        child = subprocess.run([sys.executable, "-c", code], close_fds=False)
                        self.assertNotEqual(child.returncode, 0)
                """
            ),
        )
        code, _, err = self.run_through()
        self.assertEqual(code, 0, err)


GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
}
# A stand-in interpreter that names itself on standard error and fails the lint stage.
NAMING = '#!/bin/sh\ncase "$*" in *--version) exit 0 ;; esac\necho "ran: LABEL" >&2\nexit 1\n'


class InterpreterLookupTest(unittest.TestCase):
    """Which interpreter all.sh picks when PYTHON is unset, in a clone and a linked worktree."""

    def setUp(self):
        skip_when_the_script_would_refuse(self)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.main = os.path.join(self.root, "main")
        self.linked = os.path.join(self.root, "linked")
        self.git("init", "-q", "-b", "main", self.main, cwd=self.root)
        os.mkdir(os.path.join(self.main, "checks"))
        shutil.copy(SCRIPT, os.path.join(self.main, "checks", "all.sh"))
        shutil.copy(INTERPRETER, os.path.join(self.main, "checks", "interpreter.sh"))
        self.git("add", ".", cwd=self.main)
        self.git("commit", "-q", "-m", "x", cwd=self.main)
        self.git("worktree", "add", "-q", "-b", "feature", self.linked, cwd=self.main)

    def git(self, *args, cwd):
        env = {"PATH": os.environ["PATH"], **GIT_ENV}
        subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)

    def interpreter(self, path, label):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(NAMING.replace("LABEL", label))
        os.chmod(path, 0o755)

    def run_in(self, tree, **env):
        bin_dir = os.path.join(self.root, "bin")
        self.interpreter(os.path.join(bin_dir, "python3"), "python3")
        full = {"PATH": bin_dir + os.pathsep + os.environ["PATH"], **GIT_ENV, **env}
        result = subprocess.run(
            [os.path.join(tree, "checks", "all.sh")],
            capture_output=True,
            text=True,
            env=full,
            cwd=tree,
            timeout=60,
        )
        return result.stderr

    def test_a_linked_worktree_without_an_environment_uses_the_main_working_trees(self):
        self.interpreter(os.path.join(self.main, ".venv", "bin", "python"), "main venv")
        self.assertIn("ran: main venv", self.run_in(self.linked))

    def test_unchanged_behaviour_a_tree_with_its_own_environment_uses_its_own(self):
        self.interpreter(os.path.join(self.main, ".venv", "bin", "python"), "main venv")
        self.interpreter(os.path.join(self.linked, ".venv", "bin", "python"), "own venv")
        self.assertIn("ran: own venv", self.run_in(self.linked))

    def test_unchanged_behaviour_an_explicit_python_wins_over_any_environment(self):
        self.interpreter(os.path.join(self.main, ".venv", "bin", "python"), "main venv")
        explicit = os.path.join(self.root, "explicit", "python")
        self.interpreter(explicit, "explicit")
        self.assertIn("ran: explicit", self.run_in(self.linked, PYTHON=explicit))

    def test_a_lookup_file_that_is_missing_empty_or_a_folder_could_not_run_exit_2(self):
        lookup = os.path.join(self.linked, "checks", "interpreter.sh")
        bin_dir = os.path.join(self.root, "bin")
        self.interpreter(os.path.join(bin_dir, "python3"), "python3")
        env = {"PATH": bin_dir + os.pathsep + os.environ["PATH"], **GIT_ENV}
        for what in ("missing", "empty", "folder"):
            with self.subTest(what=what):
                os.remove(lookup) if os.path.isfile(lookup) else shutil.rmtree(lookup, True)
                if what == "empty":
                    open(lookup, "w").close()
                elif what == "folder":
                    os.mkdir(lookup)
                result = subprocess.run(
                    [os.path.join(self.linked, "checks", "all.sh")],
                    capture_output=True,
                    text=True,
                    env=env,
                    cwd=self.linked,
                    timeout=60,
                )
                self.assertEqual(result.returncode, 2)
                self.assertEqual(
                    result.stdout.strip(),
                    "check: could not run: checks/interpreter.sh is missing or unusable; "
                    "set PYTHON or restore the file",
                )

    def test_a_path_with_a_backslash_is_kept_whole(self):
        odd = os.path.join(self.root, "back\\tslash")
        shutil.copytree(self.main, odd, ignore=shutil.ignore_patterns(".git"))
        self.interpreter(os.path.join(odd, ".venv", "bin", "python"), "odd venv")
        self.assertIn("ran: odd venv", self.run_in(odd))

    def test_unchanged_behaviour_with_no_environment_anywhere_it_uses_python3(self):
        self.assertIn("ran: python3", self.run_in(self.linked))


if __name__ == "__main__":
    unittest.main()
