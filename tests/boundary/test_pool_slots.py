"""The limit on runs at once with real processes: a stand-in tool, a limit of one, and a slot the
kernel gives back when Shuttle's process ends.

The limits file and the slot folder are the test's own (the harness starts a run on a stand-in
tool through a launcher that points it at them). None keeps time: the stand-in says it is up
through a pipe the test reads and is let go through one the test writes.
"""

import importlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
flat = importlib.import_module("rehearsal.receipts").flat
real_run = importlib.import_module("rehearsal.real_run")

# Says where each of its own open descriptors leads (on the first pipe), then waits for one byte
# on the second, which it opens for reading and writing so that it never sees an end of file.
HOLDS = """
import json, os, sys
sys.stdin.read()
leads = []
for name in os.listdir("/proc/self/fd"):
    try:
        leads.append(os.readlink("/proc/self/fd/" + name))
    except OSError:
        pass
go = os.open({go!r}, os.O_RDWR)  # before it says it is up, so the byte let through stays
with open({up!r}, "w") as up:
    json.dump(leads, up)
os.read(go, 1)
arguments = sys.argv[1:]
sys.stdout.write('{{"type":"thread.started","thread_id":"t"}}\\n')
open(arguments[arguments.index("-o") + 1], "w").write("Done.")
"""


def let_go(path):
    descriptor = os.open(path, os.O_RDWR)
    os.write(descriptor, b"g")
    os.close(descriptor)  # the byte stays: the stand-in opened the pipe before it said it was up


class APoolOfOneRun(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.driver = real_run.tool_driver_names()[0]
        home = os.path.join(self.root, "callers-home")
        self.make_the_callers_tool_home(self.driver, home)
        self.variables = {"HOME": home}

    def start_one(self, request_id):
        """A run started on the stand-in: (the process, the pipe it is up on, the one that lets it
        go)."""
        up, go = self.pipe(f"up-{request_id}"), self.pipe(f"go-{request_id}")
        doc = self.document_for_a_tool(kind="plain", request_id=request_id)
        script = HOLDS.format(up=up, go=go)
        return self.start_a_stand_in_tool(doc, script, self.variables), up, go

    def is_up(self, up):
        with open(up) as f:
            return json.load(f)

    def finish(self, proc):
        stdout, stderr = proc.communicate(timeout=120)
        return proc.returncode, stdout.splitlines()[-1], stderr

    def test_a_second_run_is_refused_while_the_first_lives_and_a_third_starts_after_it(self):
        self.write_pool_limits(1)
        first, up, go = self.start_one("r-1")
        leads = self.is_up(up)
        self.assertEqual([to for to in leads if to.startswith(self.pool_slots)], [])
        self.assertEqual(
            sorted(os.listdir(self.pool_slots)), [f"{self.driver}-1", f"{self.driver}.mutex"]
        )
        second, _, _ = self.start_one("r-2")
        self.assertEqual(self.finish(second), (2, "could_not_start", ""))
        ending = flat(self.outcome("r-2")["receipt"])["ending"]
        self.assertEqual((ending["reason"], ending["failed_step"]), ("pool_full", "pool"))
        self.assertGreaterEqual(ending["retry_after_seconds"], 30)
        let_go(go)
        self.assertEqual(self.finish(first), (0, "ended_by_itself", ""))
        third, up, go = self.start_one("r-3")
        self.is_up(up)
        let_go(go)
        self.assertEqual(self.finish(third), (0, "ended_by_itself", ""))

    def test_the_slot_of_a_run_killed_hard_is_free_for_the_next(self):
        self.write_pool_limits(1)
        first, up, _ = self.start_one("r-1")
        self.is_up(up)
        first.kill()
        first.communicate()
        second, up, go = self.start_one("r-2")
        self.is_up(up)
        let_go(go)
        # what it says on standard error is the sweep of the killed run's area
        self.assertEqual(self.finish(second)[:2], (0, "ended_by_itself"))

    def test_a_limit_of_none_written_in_the_tests_own_folder_refuses(self):
        self.write_pool_limits(0)
        proc, _, _ = self.start_one("r-1")
        self.assertEqual(self.finish(proc), (2, "could_not_start", ""))
        ending = flat(self.outcome("r-1")["receipt"])["ending"]
        self.assertEqual((ending["reason"], ending["retry_after_seconds"]), ("pool_full", "none"))
        self.assertIn(self.pool_limits, ending["reason_text"])
        self.assertEqual(os.listdir(self.pool_slots), [])
