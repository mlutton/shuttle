"""A box call's sessions, through the real command in the real boundary: what the boxed program
can do to the terminal and the process group of whoever started Shuttle, and what a signal to
Shuttle's group does. A test whose name starts with `test_unchanged` pins behaviour that does not
depend on the box call having sessions of its own.

Every case starts Shuttle in a session of its own, with a pseudo-terminal where the case needs
one, so a boxed program that signals its group cannot reach the process running the tests.
"""

import fcntl
import importlib
import json
import os
import pty
import select
import signal
import subprocess
import sys
import termios
import unittest

from shuttle.world.signals import HANDLED

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
caller_environment = importlib.import_module("rehearsal.caller_environment")
pipe_wait = importlib.import_module("rehearsal.pipe_wait")
real_run = importlib.import_module("rehearsal.real_run")

# The shell stays the parent of Shuttle and says how it ended, so a signal that reaches the
# starter's group is seen in the shell's own end.
STARTER = '"$@"; echo SHUTTLE-EXIT=$?'

TYPED = "TYPED-MARKER"

# argv: the pipe to say it is up through, the report to write.
OPENS_THE_TERMINAL = """
import json, os, select, sys
up, report = sys.argv[1:]
try:
    terminal = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
except OSError:
    terminal = None
open(up, "w").write("up")
got = ""
if terminal is not None and select.select([terminal], [], [], 20)[0]:
    got = os.read(terminal, 1000).decode()
json.dump({"opened": terminal is not None, "read": got}, open(report, "w"))
"""

SIGNALS_ITS_GROUP = """
import os, sys
os.kill(0, int(sys.argv[1]))
"""

SAYS_IT_IS_UP_AND_SLEEPS = """
import sys, time
open(sys.argv[1], "w").write("up")
time.sleep(30)
"""

# A child in a session of its own, then the same wait. argv: the pipe, the child's marker.
LEAVES_A_SESSION_AND_SLEEPS = """
import subprocess, sys, time
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", sys.argv[2]],
                 start_new_session=True)
open(sys.argv[1], "w").write("up")
time.sleep(30)
"""


def cmdline(pid):
    """The command line of the process `pid`, empty when it has ended."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return f.read()
    except OSError:
        return b""


class OwnSession(real_run.RealRun):
    def start_apart(self, doc, terminal=None, shell=False, variables=None):
        """The command in a session of its own, under the harness's limits; with `terminal` (the
        slave end of a pseudo-terminal) that is its controlling terminal and standard input."""
        path = os.path.join(self.root, f"{doc['request_id']}.input.json")
        with open(path, "w") as f:
            json.dump(doc, f)
        command = [sys.executable, "-m", "shuttle", "run", path]
        if shell:
            command = ["/bin/sh", "-c", STARTER, "sh", *command]

        def prepare():
            self.limited()
            if terminal is not None:
                fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        proc = subprocess.Popen(
            command,
            cwd=real_run.REPO,
            env=caller_environment.caller_environment(
                os.environ, self.caller_home, self.temporary, None, variables
            ),
            stdin=subprocess.DEVNULL if terminal is None else terminal,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
            preexec_fn=prepare,
        )
        self.addCleanup(self.end, doc["request_id"], proc)
        return proc

    def finish(self, proc):
        stdout, stderr = proc.communicate(timeout=120)
        return proc.returncode, stdout.splitlines(), stderr

    def receipt(self, request_id="r-1"):
        return self.outcome(request_id)["receipt"]

    def ending(self, request_id="r-1"):
        found = self.receipt(request_id)["ending"]
        return found["ending"]["value"], found["reason"]["value"]

    def assert_nothing_left(self, marker, request_id="r-1"):
        self.assertEqual(self.processes_with(marker), 0)
        self.assertNotEqual(self.scope_state(request_id), "active")


class TheStartersTerminal(OwnSession):
    def test_the_boxed_program_cannot_open_it_or_read_what_is_typed(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        up = self.pipe("up")
        report = os.path.join(self.place, "report.json")
        script = self.script("opens.py", OPENS_THE_TERMINAL)
        proc = self.start_apart(self.document(script, [up, report]), terminal=slave)
        pipe_wait.read_until_closed(up)
        os.write(master, f"{TYPED}\n".encode())
        code, _, err = self.finish(proc)
        self.assertEqual(code, 0, err)
        with open(report) as f:
            saw = json.load(f)
        self.assertEqual(saw, {"opened": False, "read": ""})


class ASignalTheBoxedProgramSendsItsGroup(OwnSession):
    def sends(self, number, exit_code):
        script = self.script("group.py", SIGNALS_ITS_GROUP)
        proc = self.start_apart(self.document(script, [str(int(number))]), shell=True)
        shell_code, lines, err = self.finish(proc)
        self.assertEqual((shell_code, lines[-1]), (0, "SHUTTLE-EXIT=2"), err)
        self.assertEqual(self.ending()[0], "ended_by_itself")
        self.assertEqual(
            self.receipt()["execution"]["exit_code"], {"state": "value", "value": exit_code}
        )

    def test_sigterm_ends_the_program_and_reaches_neither_shuttle_nor_its_starter(self):
        self.sends(signal.SIGTERM, 143)

    def test_sigkill_ends_the_program_and_reaches_neither_shuttle_nor_its_starter(self):
        self.sends(signal.SIGKILL, 137)


class ASignalToShuttlesGroup(OwnSession):
    def stops(self, number, request_id):
        up = self.pipe(f"up-{request_id}")
        marker = self.marker(f"shuttle-group-{request_id}")
        script = self.script("sleeps.py", SAYS_IT_IS_UP_AND_SLEEPS)
        doc = self.document(script, [up, marker], request_id=request_id)
        proc = self.start_apart(doc)
        pipe_wait.read_until_closed(up)
        os.killpg(proc.pid, number)
        _, lines, err = self.finish(proc)
        self.assertEqual(self.ending(request_id), ("stopped_from_outside", "signal"), err)
        self.assertEqual(lines[-1], "stopped_from_outside")
        self.assert_nothing_left(marker, request_id)

    def test_each_signal_that_stops_a_run_is_recorded_as_a_stop_from_outside(self):
        for number in HANDLED:
            if number != signal.SIGQUIT:
                with self.subTest(number.name):
                    self.stops(number, f"r-{number.name.lower()}")

    def test_unchanged_sigquit_is_recorded_as_a_stop_from_outside(self):
        self.assertIn(signal.SIGQUIT, HANDLED)
        self.stops(signal.SIGQUIT, "r-1")


class NothingIsLeft(OwnSession):
    def started(self, limit=60):
        up = self.pipe("up")
        self.mark = self.marker("shuttle-own-session-child")
        script = self.script("leaves.py", LEAVES_A_SESSION_AND_SLEEPS)
        proc = self.start_apart(self.document(script, [up, self.mark], limit=limit))
        pipe_wait.read_until_closed(up)
        return proc

    def handles_of(self, marker):
        """A handle on each process that carries `marker`, to block on until it has ended."""
        found = []
        for name in os.listdir("/proc"):
            if name.isdigit() and int(name) != os.getpid() and marker.encode() in cmdline(name):
                found.append(os.pidfd_open(int(name)))
        return found

    def test_unchanged_after_a_time_limit(self):
        proc = self.started(limit=5)
        _, lines, err = self.finish(proc)
        self.assertEqual(lines[-1], "time_limit", err)
        self.assert_nothing_left(self.mark)

    def test_unchanged_after_a_sigterm_to_shuttle_alone(self):
        proc = self.started()
        proc.send_signal(signal.SIGTERM)
        _, lines, err = self.finish(proc)
        self.assertEqual(lines[-1], "stopped_from_outside", err)
        self.assert_nothing_left(self.mark)

    def test_unchanged_after_a_sigkill_of_shuttles_group(self):
        proc = self.started()
        handles = self.handles_of(self.mark)
        # the boxed program and its child, both carrying the marker
        self.assertGreaterEqual(len(handles), 2)
        os.killpg(proc.pid, signal.SIGKILL)
        self.finish(proc)
        for handle in handles:
            ready, _, _ = select.select([handle], [], [], 30)
            os.close(handle)
            self.assertTrue(ready, "a process of the run outlived Shuttle")
        self.assertEqual(self.processes_with(self.mark), 0)


class NoSetsid(OwnSession):
    def test_the_run_could_not_start(self):
        links = os.path.join(self.root, "links")
        os.mkdir(links)
        for name in os.listdir("/usr/bin"):
            if name != "setsid":
                os.symlink(os.path.join("/usr/bin", name), os.path.join(links, name))
        ran = os.path.join(self.place, "ran")
        script = self.script("never-runs.py", "open(__import__('sys').argv[1], 'w').write('ran')")
        proc = self.start_apart(self.document(script, [ran]), variables={"PATH": links})
        code, lines, err = self.finish(proc)
        self.assertEqual((code, lines[-1]), (2, "could_not_start"), err)
        found = self.receipt()["ending"]
        self.assertEqual(found["failed_step"]["value"], "launch")
        self.assertFalse(os.path.exists(ran))


if __name__ == "__main__":
    unittest.main()
