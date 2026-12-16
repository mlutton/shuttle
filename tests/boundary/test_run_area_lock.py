"""The real command and the real boundary: the lock beside a run's area says its Shuttle is alive,
and a run that starts removes the areas of runs that are gone.

A run's area is named for the run and has a lock file beside it, held while the run lives. These
tests run the real command with `TMPDIR` set to a folder of the test's own, so nothing but that
folder is looked at. None keeps time: a script says it is up through a pipe the test reads and is
let go through one the test writes.
"""

import ast
import fcntl
import importlib
import os
import subprocess
import sys
import uuid

from shuttle.core import boundary, run_area, scope_names, sweep

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
flat = importlib.import_module("rehearsal.receipts").flat
pipe_wait = importlib.import_module("rehearsal.pipe_wait")
real_run = importlib.import_module("rehearsal.real_run")
caller_environment = importlib.import_module("rehearsal.caller_environment")

# Says what the executor sees of the area's surroundings (on the pipe in argument 1), then waits
# for one byte on the pipe in argument 2, which it opens for reading and writing so that it never
# sees an end of file. The area is where the executor's own home (HOME) is kept.
REPORTS_WHAT_IT_SEES_AND_WAITS = """
import os, sys
area = os.path.dirname(os.environ["HOME"])
seen = {
    "area": os.path.isdir(area),
    "lock": os.path.lexists(area + ".lock"),
}
try:
    os.close(os.open(area + ".lock", os.O_WRONLY))
    seen["lock_opened"] = True
except OSError:
    seen["lock_opened"] = False
go = os.open(sys.argv[2], os.O_RDWR)  # before it says it is up, so the byte let through stays
with open(sys.argv[1], "w") as up:
    up.write(repr(seen))
os.read(go, 1)
"""


# Prints a marker line to standard output and another to standard error, then says it is up (on the
# pipe in argument 1) and waits for one byte on the pipe in argument 2.
PRINTS_TO_BOTH_AND_WAITS = r"""
import os, sys
sys.stdout.write("OUT-MARKER\n")
sys.stdout.flush()
sys.stderr.write("ERR-MARKER\n")
sys.stderr.flush()
go = os.open(sys.argv[2], os.O_RDWR)
with open(sys.argv[1], "w") as up:
    up.write("up")
os.read(go, 1)
"""


def let_go(path):
    descriptor = os.open(path, os.O_RDWR)
    os.write(descriptor, b"g")
    os.close(descriptor)  # the byte stays: the script opened the pipe before it said it was up


class RealRunInItsOwnTemporaryFolder(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.variables = {"TMPDIR": self.temporary}  # the harness's own folder, named for clarity

    def names_in_the_temporary_folder(self):
        return sorted(os.listdir(self.temporary))


class TheLockOfARun(RealRunInItsOwnTemporaryFolder):
    def test_is_beside_the_area_named_for_the_run_held_while_it_lives_hidden_from_the_executor_and_gone_after(
        self,
    ):
        up, go = self.pipe("up"), self.pipe("go")
        script = self.script("reports.py", REPORTS_WHAT_IT_SEES_AND_WAITS)
        proc = self.start(self.document(script, [up, go]), variables=self.variables)
        seen = ast.literal_eval(pipe_wait.read_until_closed(up).decode())
        area = run_area.area_name(self.run_part())
        self.assertEqual(self.names_in_the_temporary_folder(), [area, area + ".lock"])
        lock = os.path.join(self.temporary, area + ".lock")
        descriptor = os.open(lock, os.O_RDONLY)
        self.addCleanup(os.close, descriptor)
        with self.assertRaises(BlockingIOError):  # the run holds it
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(os.stat(lock).st_mode & 0o777, 0o600)
        self.assertEqual(seen, {"area": True, "lock": False, "lock_opened": False})
        let_go(go)
        stdout, stderr = proc.communicate(timeout=120)
        self.assertEqual((proc.returncode, stderr), (0, ""))
        self.assertEqual(stdout.splitlines()[-1], "ended_by_itself")
        self.assertEqual(self.names_in_the_temporary_folder(), [])
        fcntl.flock(
            descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB
        )  # the file is gone; the lock was let go

    def test_of_a_run_killed_hard_is_free_and_its_area_and_file_stay(self):
        up, go = self.pipe("up"), self.pipe("go")
        script = self.script("reports.py", REPORTS_WHAT_IT_SEES_AND_WAITS)
        proc = self.start(self.document(script, [up, go]), variables=self.variables)
        pipe_wait.read_until_closed(up)
        proc.kill()
        proc.communicate()
        area = run_area.area_name(self.run_part())
        self.assertEqual(self.names_in_the_temporary_folder(), [area, area + ".lock"])
        descriptor = os.open(os.path.join(self.temporary, area + ".lock"), os.O_RDONLY)
        self.addCleanup(os.close, descriptor)
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)  # free: the kernel gave it back


QUICK = "pass\n"

# A program that says it is up and then waits to be ended.
HOLDS = [
    sys.executable,
    "-c",
    "import sys; print('up', flush=True); sys.stdin.read()",
]


class ARunThatStartsAfterAShuttleWasKilled(RealRunInItsOwnTemporaryFolder):
    def kill_a_run_with_its_executor_up(self, request_id="r-1"):
        """Start a run, kill Shuttle with SIGKILL while its executor runs, and return the area's
        name. A killed Shuttle takes its executor with it (the box dies with its parent), so no
        scope is meant to stay active."""
        up, go = self.pipe(f"up-{request_id}"), self.pipe(f"go-{request_id}")
        script = self.script("reports.py", REPORTS_WHAT_IT_SEES_AND_WAITS)
        proc = self.start(self.document(script, [up, go], request_id), variables=self.variables)
        pipe_wait.read_until_closed(up)
        proc.kill()
        proc.communicate()
        return run_area.area_name(self.run_part(request_id))

    def wait_until_the_scope_is_gone(self, request_id="r-1"):
        """A killed Shuttle is not meant to leave a scope. The manager may still list the killed
        run's scope as active for a moment (not shown here), so this stops the unit, which returns
        once the manager has settled it (at once for one that has ended), and the test does not
        depend on how soon the manager notices. It would also end a scope that a regression left
        running; the live-scope case is
        `test_leaves_a_stale_looking_area_whose_scope_is_still_active_and_says_so`."""
        name = scope_names.scope_name("executor", request_id, self.run_part(request_id))
        subprocess.run(["systemctl", "--user", "stop", boundary.unit_of(name)], capture_output=True)
        self.assertNotEqual(self.scope_state(request_id), "active")

    def run_a_quick_one_here(self, request_id):
        script = self.script(f"quick-{request_id}.py", QUICK)
        proc = self.start(self.document(script, request_id=request_id), variables=self.variables)
        stdout, stderr = proc.communicate(timeout=120)
        return proc.returncode, stdout.splitlines(), stderr

    def test_removes_the_area_and_the_lock_file_the_dead_run_left_and_its_own_ending_is_unaffected(
        self,
    ):
        area = self.kill_a_run_with_its_executor_up()
        self.assertEqual(self.names_in_the_temporary_folder(), [area, area + ".lock"])
        self.wait_until_the_scope_is_gone()
        code, lines, err = self.run_a_quick_one_here("r-2")
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1], "ended_by_itself")
        self.assertEqual(err, "shuttle: removed 1 stale run area of runs that are gone\n")
        self.assertEqual(self.names_in_the_temporary_folder(), [])
        ending = flat(self.outcome("r-2")["receipt"])["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("ended_by_itself", "none", "none"),
        )

    def test_keeps_nothing_of_what_the_killed_run_printed_and_its_late_record_cannot_tell(self):
        # Pins behaviour that is unchanged: the files are moved after the executor, so a Shuttle
        # killed before that has moved none. What the executor printed is in the run area until
        # the next real run in the same temporary folder removes it, and the late `lost` record
        # reads "cannot tell" for every kept-file field, never "none".
        up, go = self.pipe("up"), self.pipe("go")
        script = self.script("prints.py", PRINTS_TO_BOTH_AND_WAITS)
        proc = self.start(self.document(script, [up, go]), variables=self.variables)
        pipe_wait.read_until_closed(up)
        proc.kill()
        proc.communicate()
        area = os.path.join(self.temporary, run_area.area_name(self.run_part()))
        self.wait_until_the_scope_is_gone()
        self.assertEqual(
            sorted(os.listdir(self.records)), ["r-1.liveness.json", "r-1.request.json"]
        )
        for path, marker in (
            (run_area.standard_output_path(area), "OUT-MARKER\n"),
            (run_area.standard_error_path(area), "ERR-MARKER\n"),
        ):
            with open(path) as f:
                self.assertEqual(f.read(), marker)
        status = subprocess.run(
            [sys.executable, "-B", "-m", "shuttle", "status", self.records, "r-1"],
            cwd=real_run.REPO,
            env=caller_environment.caller_environment(
                os.environ, self.caller_home, self.temporary, None, self.variables
            ),
            capture_output=True,
            text=True,
            timeout=120,
            preexec_fn=self.limited,
        )
        self.assertEqual((status.returncode, status.stdout, status.stderr), (0, "lost\n", ""))
        execution = self.outcome("r-1")["receipt"]["execution"]  # the pairs, not `flat`
        kept = {name: value for name, value in execution.items() if "kept" in name}
        for name in ("standard_output_kept", "standard_error_kept", "session_file_kept_at"):
            self.assertIn(name, kept)
        self.assertEqual(
            {name: value["state"] for name, value in kept.items()},
            {name: "cannot tell" for name in kept},
        )
        code, lines, err = self.run_a_quick_one_here("r-2")
        self.assertEqual((code, lines[-1]), (0, "ended_by_itself"))
        self.assertEqual(self.names_in_the_temporary_folder(), [])
        self.assertEqual(
            [n for n in os.listdir(self.records) if n.startswith("r-1.") and n.endswith(".kept")],
            [],
        )

    def test_leaves_a_stale_looking_area_whose_scope_is_still_active_and_says_so(self):
        # A killed Shuttle takes its executor with it (the box dies with its parent), so no run of
        # this suite leaves a scope active. The scope here is made by the test, by the name a
        # run's executor scope has (`scope_names.scope_name`, kind `executor`) for a part of its
        # own, and ended by the test: the unit is stopped and forgotten on every path out.
        part = uuid.uuid4().hex
        area = os.path.join(self.temporary, run_area.area_name(part))
        os.makedirs(os.path.join(area, "home"))
        with open(run_area.lock_path(area), "w"):
            pass
        unit = boundary.unit_of(scope_names.scope_name("executor", "sweep-test", part))
        holder = subprocess.Popen(
            ["systemd-run", "--user", "--scope", "--quiet", f"--unit={unit}", "--", *HOLDS],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(holder.wait)
        self.addCleanup(holder.stdout.close)
        self.addCleanup(self.end_the_unit, unit, holder)
        self.assertEqual(holder.stdout.readline(), "up\n")  # the scope is there, active
        code, lines, err = self.run_a_quick_one_here("r-2")
        self.assertEqual((code, lines[-1]), (0, "ended_by_itself"))
        name = os.path.basename(area)
        self.assertEqual(
            err,
            "shuttle: removed 0 stale run areas of runs that are gone; left: "
            f"{name!r} ({sweep.REASON_SCOPE_ACTIVE})\n",
        )
        self.assertEqual(self.names_in_the_temporary_folder(), [name, name + ".lock"])
        self.end_the_unit(unit, holder)  # the scope is gone: nothing keeps the area now
        code, lines, err = self.run_a_quick_one_here("r-3")
        self.assertEqual(err, "shuttle: removed 1 stale run area of runs that are gone\n")
        self.assertEqual(self.names_in_the_temporary_folder(), [])

    @staticmethod
    def end_the_unit(unit, holder):
        """The test's own unit is stopped, which returns when it is gone, and forgotten."""
        for action in ("stop", "reset-failed"):
            subprocess.run(["systemctl", "--user", action, unit], capture_output=True)
        holder.stdin.close()


class ARunThatIsAliveWhileAnotherStarts(RealRunInItsOwnTemporaryFolder):
    def test_keeps_its_area_whole_and_ends_normally_while_a_second_run_starts_and_ends(self):
        up, go = self.pipe("up"), self.pipe("go")
        script = self.script("reports.py", REPORTS_WHAT_IT_SEES_AND_WAITS)
        first = self.start(self.document(script, [up, go], "r-1"), variables=self.variables)
        pipe_wait.read_until_closed(up)
        area = run_area.area_name(self.run_part("r-1"))
        self.assertEqual(self.names_in_the_temporary_folder(), [area, area + ".lock"])
        quick = self.script("quick.py", QUICK)
        second = self.start(self.document(quick, request_id="r-2"), variables=self.variables)
        stdout, stderr = second.communicate(timeout=120)
        self.assertEqual((second.returncode, stderr), (0, ""))  # it found nothing that looked stale
        self.assertEqual(stdout.splitlines()[-1], "ended_by_itself")
        self.assertEqual(self.names_in_the_temporary_folder(), [area, area + ".lock"])
        let_go(go)
        stdout, stderr = first.communicate(timeout=120)
        self.assertEqual((first.returncode, stderr), (0, ""))
        self.assertEqual(stdout.splitlines()[-1], "ended_by_itself")
        ending = flat(self.outcome("r-1")["receipt"])["ending"]
        self.assertEqual(
            (
                ending["ending"],
                ending["reason"],
                ending["failed_step"],
                ending["everything_stopped"],
            ),
            ("ended_by_itself", "none", "none", True),
        )
        self.assertEqual(self.names_in_the_temporary_folder(), [])
        self.assertEqual(self.units_left(), [])
