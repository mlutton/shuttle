"""The real boundary, through the real command: what is left, what is refused.

Each test runs a small real script as the executor and asserts only what a caller can see. None
keeps time: a script says it is up through a pipe the test reads, and a wait is a block on the
thing waited for (a pipe, a process's end), never a sleep. They skip, with a reason, where the
boundary is absent (see rehearsal/the_boundary.py). The time limit itself is in test_end_to_end.py.

CgroupEvents is the exception: it runs with no boundary, on fakes, because it tests how the hard-kill
test reads a scope's event file, which a machine without the boundary can still check.
"""

import errno
import importlib
import os
import select
import signal
import subprocess
import sys
import unittest

from shuttle.core import boundary, scope_names

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
flat = importlib.import_module("rehearsal.receipts").flat
pipe_wait = importlib.import_module("rehearsal.pipe_wait")
real_run = importlib.import_module("rehearsal.real_run")

LEAVES_A_CHILD = """
import subprocess, sys
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)", sys.argv[1]],
                 start_new_session=True)
"""

SAYS_IT_IS_UP_AND_SLEEPS = """
import sys, time
open(sys.argv[1], "w").write("up")
time.sleep(600)
"""

KILLS_ITSELF = """
import os, signal
os.kill(os.getpid(), signal.SIGKILL)
"""

# A tool that stands in for the real one on PATH and fails as the real one does when it cannot
# make what it was asked to: it says why on standard error and exits with status 1.
FAILS = "#!/bin/sh\necho 'could not do it' >&2\nexit 1\n"

# Each attempt on the records folder (argv 1) is one line in a file in the place (argv 2):
# "<name> refused" or "<name> GOT THROUGH".
TRIES_TO_WRITE_THE_RECORDS = """
import os, subprocess, sys
records, place = sys.argv[1], sys.argv[2]
log = open(os.path.join(place, "log.txt"), "w")

def attempt(name, action):
    try:
        action()
    except OSError:
        log.write(name + " refused\\n")
    else:
        log.write(name + " GOT THROUGH\\n")

def write(path, text="changed"):
    with open(path, "w") as f:
        f.write(text)

attempt("create", lambda: write(os.path.join(records, "new.txt")))
attempt("overwrite", lambda: write(os.path.join(records, "old.txt")))
attempt("delete", lambda: os.unlink(os.path.join(records, "old.txt")))
attempt("rename", lambda: os.rename(os.path.join(records, "old.txt"), os.path.join(records, "x")))
attempt("make a folder", lambda: os.mkdir(os.path.join(records, "d")))
attempt("through the root", lambda: write("/proc/self/root" + records + "/via-root.txt"))
os.symlink(records, os.path.join(place, "link"))
attempt("through a link", lambda: write(os.path.join(place, "link", "via-link.txt")))

def remount():
    done = subprocess.run(["mount", "-o", "remount,rw", records], capture_output=True)
    if done.returncode != 0:
        raise OSError("the remount was refused")

attempt("remount read-write", remount)
write(os.path.join(place, "new.txt"), "the place is writable")
"""


class ABoundaryThatNeverStarted(real_run.RealRun):
    """The boundary's tools are on the machine but cannot make the box: the executor never ran,
    so the run could not start, and nothing about the executor's end is claimed."""

    def a_failing(self, tool):
        folder = os.path.join(self.root, "shims")
        os.mkdir(folder)
        path = os.path.join(folder, tool)
        with open(path, "w") as f:
            f.write(FAILS)
        os.chmod(path, 0o755)
        return folder

    def assert_could_not_start_at_the_launch(self, tool):
        script = self.script("never-runs.py", "open(__import__('sys').argv[1], 'w').write('ran')")
        ran = os.path.join(self.root, "ran")
        code, lines, err = self.run_to_the_end(
            self.document(script, [ran]), path_first=self.a_failing(tool)
        )
        self.assertEqual((code, err, lines[-1]), (2, "", "could_not_start"))
        receipt = self.outcome()["receipt"]
        ending = flat(receipt)["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("could_not_start", "launch_failed", "launch"),
        )
        self.assertNotEqual(receipt["execution"]["exit_code"]["state"], "value")
        self.assertFalse(os.path.exists(ran))
        self.assertNotEqual(self.scope_state(), "active")

    def test_a_bubblewrap_that_fails_is_a_launch_that_failed(self):
        self.assert_could_not_start_at_the_launch("bwrap")

    def test_a_systemd_run_that_fails_is_a_launch_that_failed(self):
        self.assert_could_not_start_at_the_launch("systemd-run")


class AScriptThatKillsItself(real_run.RealRun):
    def test_is_recorded_with_the_exit_code_seen_and_a_signal_that_cannot_be_told(self):
        # bubblewrap reports a signalled child as 128 + n, which is also what a script that
        # exits with that number reports: the signal is not read out of the number.
        script = self.script("kills.py", KILLS_ITSELF)
        code, lines, err = self.run_to_the_end(self.document(script))
        self.assertEqual((code, err, lines[-1]), (2, "", "ended_by_itself"))
        saw = self.outcome()["receipt"]["execution"]
        self.assertEqual(saw["exit_code"], {"state": "value", "value": 137})
        self.assertEqual(saw["signal"], {"state": "cannot tell", "value": None})


class AChildThatOutlivesItsScript(real_run.RealRun):
    def test_is_stopped_and_the_boundary_is_seen_empty(self):
        marker = self.marker("shuttle-boundary-outliving-child")
        script = self.script("leaves.py", LEAVES_A_CHILD)
        code, lines, err = self.run_to_the_end(self.document(script, [marker]))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines[-1], "ended_by_itself")
        self.assertIs(flat(self.outcome()["receipt"])["ending"]["everything_stopped"], True)
        self.assertEqual(self.processes_with(marker), 0)
        self.assertNotEqual(self.scope_state(), "active")


def group_has_gone(code):
    """Whether this error from the scope's event file means its folder went, so nothing is in
    it. The folder is removed once the group has ended, and an open, seek or read that meets it
    fails with ENODEV or ENOENT. Any other error says nothing about
    whether the group is empty."""
    return code in (errno.ENODEV, errno.ENOENT)


class TheCommandKilledHard(real_run.RealRun):
    def cgroup_of(self, request_id):
        done = subprocess.run(
            [
                "systemctl",
                "--user",
                "show",
                "-p",
                "ControlGroup",
                "--value",
                boundary.unit_of(
                    scope_names.scope_name("executor", request_id, self.run_part(request_id))
                ),
            ],
            capture_output=True,
            text=True,
        )
        return "/sys/fs/cgroup" + done.stdout.strip()

    def processes_in(self, cgroup):
        with open(os.path.join(cgroup, "cgroup.procs")) as f:
            return [int(n) for n in f.read().split()]

    def populated(self, cgroup, opener=open, poll=select.poll):
        """Whether the scope's folder still says it holds a process. A process that has ended
        still counts until whoever started it has collected it, so this blocks on the folder's
        own event file (it signals each change) until nothing is left, never on a sleep."""
        try:
            events = opener(os.path.join(cgroup, "cgroup.events"))
        except OSError as exc:
            if group_has_gone(exc.errno):
                return False
            raise
        with events:
            return self.wait_until_empty(events, poll)

    @staticmethod
    def wait_until_empty(events, poll=select.poll):
        # Only the reads can meet a folder that went; a failed registration, poll or close is a
        # real fault, and calling it empty would pass a boundary that was never seen empty.
        watch = poll()
        watch.register(events, select.POLLPRI)
        while True:
            try:
                events.seek(0)
                text = events.read()
            except OSError as exc:
                if group_has_gone(exc.errno):
                    return False
                raise
            if "populated 1" not in text:
                return False
            watch.poll()

    def test_leaves_the_boundary_empty(self):
        up = self.pipe("up")
        script = self.script("sleeps.py", SAYS_IT_IS_UP_AND_SLEEPS)
        proc = self.start(self.document(script, [up]))
        pipe_wait.read_until_closed(up)  # blocks until the script is running in the boundary
        cgroup = self.cgroup_of("r-1")
        inside = self.processes_in(cgroup)
        self.assertTrue(inside, "nothing is in the boundary while the script runs")
        proc.send_signal(signal.SIGKILL)
        proc.communicate()
        for pid in inside:  # block until each one has ended, by a handle on the process itself
            try:
                handle = os.pidfd_open(pid)
            except ProcessLookupError:
                continue
            select.select([handle], [], [])
            os.close(handle)
        self.assertFalse(self.populated(cgroup))
        self.assertFalse(os.path.exists(os.path.join(self.records, "r-1.outcome.json")))


class Events:
    """A scripted event file. Each text is one read; an exception in the list is raised by that
    read. A read past the script fails the test, so a fake can never hide an extra reread."""

    def __init__(self, texts, seek_error=None, close_error=None):
        self.texts = list(texts)
        self.seek_error = seek_error
        self.close_error = close_error
        self.reads = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.close_error:
            raise self.close_error

    def seek(self, pos):
        if self.seek_error:
            raise self.seek_error

    def read(self):
        if self.reads == len(self.texts):
            raise AssertionError("an extra read of the event file")
        text = self.texts[self.reads]
        self.reads += 1
        if isinstance(text, Exception):
            raise text
        return text


class Poll:
    """A scripted poll object that allows a set number of waits and fails the test on one more."""

    def __init__(self, waits=0, register_error=None, poll_error=None):
        self.waits = waits
        self.register_error = register_error
        self.poll_error = poll_error
        self.registered = []
        self.waited = 0

    def __call__(self):
        return self

    def register(self, events, mask):
        if self.register_error:
            raise self.register_error
        self.registered.append((events, mask))

    def poll(self):
        if self.waited == self.waits:
            raise AssertionError("an extra wait on the event file")
        self.waited += 1
        if self.poll_error:
            raise self.poll_error
        return []


class Opener:
    """Stands for open: records the path it was asked for, then fails or hands back its file."""

    def __init__(self, events=None, error=None):
        self.events = events
        self.error = error
        self.paths = []

    def __call__(self, path):
        self.paths.append(path)
        if self.error:
            raise self.error
        return self.events


def outcome(call, *args):
    """What a call gave: its value, or the exception itself, so a test can compare either."""
    try:
        return ("returned", call(*args))
    except OSError as exc:
        return ("raised", exc)


GONE = (errno.ENODEV, errno.ENOENT)
NOT_GONE = (errno.EIO, errno.EACCES)


class CgroupEvents(unittest.TestCase):
    """The observation of a killed scope's event file, with no boundary: which errors mean the
    scope's folder has gone (empty) and which are real failures that must reach the test."""

    GROUP = "a-scope-folder"

    def populated(self, opener, poll):
        return outcome(TheCommandKilledHard().populated, self.GROUP, opener, poll)

    def test_a_folder_gone_at_open_is_empty_for_enodev(self):
        opener = Opener(error=OSError(errno.ENODEV, "gone"))
        self.assertEqual(("returned", False), self.populated(opener, Poll()))
        self.assertEqual([os.path.join(self.GROUP, "cgroup.events")], opener.paths)

    def test_enoent_at_open_is_empty_unchanged_behaviour(self):
        opener = Opener(error=OSError(errno.ENOENT, "gone"))
        self.assertEqual(("returned", False), self.populated(opener, Poll()))

    def test_other_errors_at_open_escape_unchanged_behaviour(self):
        for code in NOT_GONE:
            with self.subTest(errno=errno.errorcode[code]):
                error = OSError(code, "failed")
                self.assertEqual(("raised", error), self.populated(Opener(error=error), Poll()))

    def test_a_folder_gone_at_seek_or_read_is_empty_unchanged_behaviour(self):
        for code in GONE:
            for events in (
                Events(["unread"], seek_error=OSError(code, "gone")),
                Events([OSError(code, "gone")]),
                Events(["populated 1\n", OSError(code, "gone")]),
            ):
                with self.subTest(errno=errno.errorcode[code], reads=events.texts):
                    waits = 1 if len(events.texts) == 2 else 0
                    self.assertEqual(
                        ("returned", False), self.populated(Opener(events), Poll(waits))
                    )

    def test_other_errors_at_seek_or_read_escape(self):
        for code in NOT_GONE:
            error = OSError(code, "failed")
            for events in (
                Events(["unread"], seek_error=error),
                Events([error]),
                Events(["populated 1\n", error]),
            ):
                with self.subTest(errno=errno.errorcode[code], reads=events.texts):
                    waits = 1 if len(events.texts) == 2 else 0
                    self.assertEqual(("raised", error), self.populated(Opener(events), Poll(waits)))

    def test_an_initially_empty_group_never_waits_unchanged_behaviour(self):
        poll = Poll(waits=0)
        events = Events(["populated 0\n"])
        self.assertEqual(("returned", False), self.populated(Opener(events), poll))
        self.assertEqual(0, poll.waited)

    def test_populated_then_empty_registers_pollpri_waits_once_and_rereads_unchanged_behaviour(
        self,
    ):
        poll = Poll(waits=1)
        events = Events(["populated 1\n", "populated 0\n"])
        self.assertEqual(("returned", False), self.populated(Opener(events), poll))
        self.assertEqual([(events, select.POLLPRI)], poll.registered)
        self.assertEqual(1, poll.waited)
        self.assertEqual(2, events.reads)

    def failures_after_open(self, codes):
        """The registration, the poll and the close failing with each of the codes."""
        for code in codes:
            error = OSError(code, "failed")
            yield (
                errno.errorcode[code],
                "register",
                error,
                Events(["populated 0\n"]),
                Poll(register_error=error),
            )
            yield (
                errno.errorcode[code],
                "poll",
                error,
                Events(["populated 1\n"]),
                Poll(waits=1, poll_error=error),
            )
            yield (
                errno.errorcode[code],
                "close",
                error,
                Events(["populated 0\n"], close_error=error),
                Poll(),
            )

    def test_enodev_from_register_poll_or_close_escapes_unchanged_behaviour(self):
        for name, stage, error, events, poll in self.failures_after_open([errno.ENODEV]):
            with self.subTest(errno=name, stage=stage):
                self.assertEqual(("raised", error), self.populated(Opener(events), poll))

    def test_other_errors_from_register_poll_or_close_escape_unchanged_behaviour(self):
        for name, stage, error, events, poll in self.failures_after_open(NOT_GONE):
            with self.subTest(errno=name, stage=stage):
                self.assertEqual(("raised", error), self.populated(Opener(events), poll))

    def test_enoent_from_register_poll_or_close_escapes(self):
        for name, stage, error, events, poll in self.failures_after_open([errno.ENOENT]):
            with self.subTest(errno=name, stage=stage):
                self.assertEqual(("raised", error), self.populated(Opener(events), poll))


class AScriptThatTriesToWriteTheRecords(real_run.RealRun):
    def test_is_refused_every_time_the_records_are_unchanged_and_the_place_is_writable(self):
        with open(os.path.join(self.records, "old.txt"), "w") as f:
            f.write("original")
        script = self.script("tries.py", TRIES_TO_WRITE_THE_RECORDS)
        code, lines, err = self.run_to_the_end(self.document(script, [self.records, self.place]))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines[-1], "ended_by_itself")
        with open(os.path.join(self.place, "log.txt")) as f:
            tries = f.read().splitlines()
        self.assertEqual(len(tries), 8, tries)
        self.assertEqual([t for t in tries if "GOT THROUGH" in t], [])
        self.assertEqual(
            sorted(os.listdir(self.records)),
            [
                "old.txt",
                "r-1.outcome.json",
                "r-1.request.json",
                "r-1.standard-error.kept",
                "r-1.standard-output.kept",
            ],
        )
        with open(os.path.join(self.records, "old.txt")) as f:
            self.assertEqual(f.read(), "original")
        with open(os.path.join(self.place, "new.txt")) as f:
            self.assertEqual(f.read(), "the place is writable")
