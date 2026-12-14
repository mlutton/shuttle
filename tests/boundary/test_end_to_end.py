"""The end-to-end test: one real request through every piece that is real so far: an input check,
a gate, the opening fingerprint of a real place, the boundary, the statement the script leaves,
the closing freeze, the kept statement and the outcome record.

From the input document, through the real command and the real boundary, to the outcome record,
asserting only what a caller can see: the exit code, what is printed, the record files, and what
is left running. It keeps no time: the limit is the boundary's, the script says it is up through
a pipe, and the run's end is waited for, not slept to. It skips, with its reason, on a machine
that lacks the boundary, and fails there instead when SHUTTLE_REQUIRE_BOUNDARY is set (the
hosted runner sets it).

The executor is given the instruction and the notice on its standard input, and the run area made
for it (in a temporary folder of the test's own) is there while it runs and gone at the end.

The statement is left by the script before it hangs, at the path in the run area the notice
gives it, and reads "right shape"; it is kept beside the records and copied to the document's
statement location, which the executor is never told.

Delivery is in this test too and has no second one: the request names a branch of the caller's
repository as its destination, the run ends at its time limit, and the changes are found on the
branch of the request id, the named branch being left where it was.
"""

import ast
import hashlib
import importlib
import os
import select
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
flat = importlib.import_module("rehearsal.receipts").flat
real_run = importlib.import_module("rehearsal.real_run")
real_place = importlib.import_module("rehearsal.real_place")
statements = importlib.import_module("rehearsal.statements")

from shuttle.core import statement_shape  # noqa: E402

SHAPE_HASH = statement_shape.shape_hash(statements.example_shape())

# The statement the script leaves, right-shaped and untidy (no final newline): a kept copy that
# was tidied or completed would differ from it.
STATEMENT_TEXT = (
    '{"claim": "partly_done", "summary": "Started; still running.", "evidence":'
    ' [{"claim": "it ran", "command": "true"}], "failures": [], "asked_for": "Run it.",'
    ' "not_done_as_asked": [], "not_tested": ["everything"],'
    ' "feedback": "none"}'
)

HANGS_WITH_A_CHILD = """
import os, re, subprocess, sys, time
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)", sys.argv[2]])
given = sys.stdin.read()
open(sys.argv[4], "w").write(given)  # what it was given as its standard input
areas = os.listdir(sys.argv[5])  # the run areas there are while it runs, with what each holds
open(sys.argv[6], "w").write(repr({a: sorted(os.listdir(sys.argv[5] + "/" + a)) for a in areas}))
# the statement, before the hang, where the notice says to write it
open(re.search("exact path: (.+)", given).group(1), "w").write(sys.argv[3])
open(sys.argv[1], "w").write("up")
time.sleep(600)
"""


GATE_THAT_SAYS_YES = """
import sys
open(sys.argv[1], "w").write("asked")
"""

REFERENCE_TEXT = "the runbook"
INSTRUCTION = "Do the work.\nSecond line with 'quotes', $HOME and `ticks`.\n"


class AScriptThatHangsEndsAsTimeLimit(real_run.RealRun):
    def test_a_script_that_hangs_ends_as_time_limit_and_nothing_it_started_is_left(self):
        up = self.pipe("up")
        marker = self.marker("shuttle-e2e-child-marker")
        script = self.script("hangs.py", HANGS_WITH_A_CHILD)
        asked = os.path.join(self.root, "asked")
        runbook = self.script("runbook.txt", REFERENCE_TEXT)
        statement = os.path.join(self.root, "statement.json")
        # What the script reports it writes in the place, the place, which outlives it; the test
        # reads it there once the run is over.
        linked = os.path.join(self.root, "linked-place")
        given, seen = os.path.join(linked, "given"), os.path.join(linked, "seen")
        temporary = os.path.join(self.root, "temporary")
        os.mkdir(temporary)
        doc = self.document(script, [up, marker, STATEMENT_TEXT, given, temporary, seen], limit=1)
        self.expecting_a_statement(doc, statement)  # a kind that expects one, with its shape
        doc["instruction"] = INSTRUCTION
        doc["instruction_hash"] = hashlib.sha256(INSTRUCTION.encode()).hexdigest()
        # the place is a linked working copy of the caller's repository, as it is in use
        callers = os.path.join(self.root, "callers-repo")
        real_place.make_checkout(callers)
        doc["place"] = linked
        head = real_place.make_linked_checkout(callers, doc["place"])
        real_place.git(callers, "branch", "work")  # at the opening commit, as a destination must be
        doc["destination"] = {"kind": "branch", "branch": "work"}
        doc["references"] = [  # an input check that passes
            {
                "name": "runbook",
                "path": runbook,
                "hash": hashlib.sha256(REFERENCE_TEXT.encode()).hexdigest(),
                "size": len(REFERENCE_TEXT),
                "hash_source": "caller",
            }
        ]
        doc["gates"] = [  # a gate that says yes
            {
                "name": "quota",
                "command": sys.executable,
                "arguments": [self.script("gate.py", GATE_THAT_SAYS_YES), asked],
                "limit_seconds": 60,
            }
        ]
        proc = self.start(doc, variables={"TMPDIR": temporary})
        # Block until the script says it is up or the command ends, whichever comes first: a run
        # that is refused never starts the script, and must fail here, not hang.
        said = os.open(up, os.O_RDONLY | os.O_NONBLOCK)
        ended = os.pidfd_open(proc.pid)
        try:
            ready, _, _ = select.select([said, ended], [], [])
        finally:
            os.close(said)
            os.close(ended)
        if said not in ready:
            stdout, stderr = proc.communicate(timeout=120)
            self.fail(f"the command ended before the script was up: {stdout!r} {stderr!r}")
        stdout, stderr = proc.communicate(timeout=120)
        self.assertEqual((proc.returncode, stderr), (2, ""))  # the ending is time_limit
        lines = stdout.splitlines()
        self.assertEqual(
            lines, ["r-1", os.path.join(self.records, "r-1.outcome.json"), "time_limit"]
        )
        receipt = flat(self.outcome()["receipt"])
        ending = receipt["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("time_limit", "time_limit", "none"),
        )
        self.assertIs(ending["everything_stopped"], True)
        saw = receipt["execution"]  # the script's reports in the place, nothing else
        self.assertEqual(saw["fingerprint_before"], head)
        self.assertEqual(
            (saw["files_added"], saw["files_changed"], saw["files_deleted"]), (2, 0, 0)
        )
        # a run that did not end by itself leaves the branch it named alone: its changes are on the
        # branch of the request id, which holds the closing commit
        self.assertEqual(
            (saw["delivered"], saw["delivery_branch"], saw["delivery_branch_reason"]),
            (saw["fingerprint_after"], "shuttle/r-1", "ending_not_ended_by_itself"),
        )
        self.assertEqual(
            real_place.git(callers, "rev-parse", "shuttle/r-1"), saw["fingerprint_after"]
        )
        self.assertEqual(real_place.git(callers, "rev-parse", "work"), head)
        self.assertEqual(self.processes_with(marker), 0)  # the child the script started is gone
        self.assertNotEqual(self.scope_state(), "active")
        self.assertTrue(os.path.exists(asked))  # the gate was asked, said yes, and the run went on
        self.assertEqual(self.units_left(), [])  # no scope of the run, a gate or the freeze is left
        with open(seen) as f:  # one run area while it ran, holding what a run area starts with
            during = ast.literal_eval(f.read())
        with open(given) as f:  # the instruction, then the notice, on its standard input
            text = f.read()
        self.assertTrue(text.startswith(INSTRUCTION + "\n"))
        self.assertIn("Shuttle notice, version", text)
        self.assertNotIn(statement, text)  # the document's location is not shown to the executor
        inner = os.path.join(next(iter(during)), "shuttle-statement.json")
        self.assertIn("exact path: " + os.path.join(temporary, inner), text)
        self.assertIn("- runbook: " + runbook, text)
        self.assertEqual(len(during), 1)
        ((name, held),) = during.items()
        self.assertTrue(name.startswith("shuttle-run-area-"))
        # the instruction's file, the files its standard output and error go to, and the executor's own
        # home and `/tmp` (the last two made empty)
        self.assertEqual(
            held,
            [
                "home",
                "shuttle-instruction.txt",
                "shuttle-standard-error",
                "shuttle-standard-output",
                "tmp",
            ],
        )
        self.assertEqual(os.listdir(temporary), [])  # removed whole at the end
        self.assertEqual(receipt["execution"]["teardown_failure"], "none")
        kept = os.path.join(self.records, "r-1.statement.kept")
        with open(kept, "rb") as f:  # the statement is kept as written, even at the time limit
            self.assertEqual(f.read(), STATEMENT_TEXT.encode())
        with open(statement, "rb") as f:  # and copied to the document's location
            self.assertEqual(f.read(), STATEMENT_TEXT.encode())
        self.assertEqual(
            receipt["executor"],
            {
                "statement_state": "right_shape",
                "statement_hash": hashlib.sha256(STATEMENT_TEXT.encode()).hexdigest(),
                "statement_location": kept,
                "statement_shape_hash": SHAPE_HASH,
            },
        )
