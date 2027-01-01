"""A strict box through the real command and the real boundary.

A document that asks `box: "strict"` runs in a box where no further user namespace can be made,
and says so in its receipt. A machine that cannot make one is refused before launch, and a box
bubblewrap cannot lock stops the program. The `bwrap` stand-ins here fail, or drop one option and
then run the real one.
"""

import importlib
import json
import os
import select
import socket
import sys
import threading

from shuttle.core import boundary
from shuttle.world import boundary as real_boundary

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_place = importlib.import_module("rehearsal.real_place")
real_run = importlib.import_module("rehearsal.real_run")
session_tool = importlib.import_module("rehearsal.session_tool")
flat = importlib.import_module("rehearsal.receipts").flat

CNS = "could_not_start"
WAIT_SECONDS = 30

# argv: 1 where to write the exit status of each way of making a user namespace.
MAKES_USER_NAMESPACES = """
import json, subprocess, sys
PLAIN = ["unshare", "--user", "true"]
ATTEMPTS = {
    "unshare": (PLAIN, False),
    "unshare from a child in a new session": (PLAIN, True),
    "unshare -Ur": (["unshare", "-Ur", "true"], False),
    "nested bwrap": (["bwrap", "--unshare-user", "--ro-bind", "/", "/", "--", "true"], False),
}
found = {}
for name, (command, new_session) in ATTEMPTS.items():
    done = subprocess.run(command, capture_output=True, start_new_session=new_session)
    found[name] = done.returncode
with open(sys.argv[1], "w") as stream:
    json.dump(found, stream)
"""

# argv: 1 where it says it ran.
SAYS_IT_RAN = """
import sys
open(sys.argv[1], "w").write("ran")
"""

# argv: 1 where to write the statuses, 2 the endpoint's port.
REACHES_ITS_ENDPOINT = """
import json, socket, subprocess, sys
connection = socket.create_connection(("127.0.0.1", int(sys.argv[2])), timeout=20)
connection.sendall(b"box")
answer = connection.recv(32).decode()
status = subprocess.run(["unshare", "--user", "true"], capture_output=True).returncode
with open(sys.argv[1], "w") as stream:
    json.dump({"answer": answer, "unshare": status}, stream)
"""

FAILS = "#!/bin/sh\nexit 1\n"

DROPS_THE_LOCK_OF_THE_LAUNCH = """#!/usr/bin/python3
import os, sys
arguments = sys.argv[1:]
if "--json-status-fd" in arguments:
    arguments = [a for a in arguments if a != "--disable-userns"]
os.execv("/usr/bin/bwrap", ["bwrap", *arguments])
"""


class StrictBox(real_run.RealRun):
    def strict_document(self, script, arguments=(), box="strict", **document):
        doc = self.document(script, arguments, **document)
        if box is not None:
            doc["box"] = box
        return doc

    def stand_in_bwrap(self, text, folder=None):
        folder = folder or os.path.join(self.root, "stand-in")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "bwrap")
        with open(path, "w") as stream:
            stream.write(text)
        os.chmod(path, 0o700)
        return folder

    def receipt_of(self, request_id="r-1"):
        return flat(self.outcome(request_id)["receipt"])

    def ending_of(self, receipt):
        ending = receipt["ending"]
        return ending["ending"], ending["reason"], ending["failed_step"]

    def read_json(self, path):
        with open(path) as stream:
            return json.load(stream)


class NoFurtherUserNamespaceInAStrictBox(StrictBox):
    def attempts(self, box):
        script = self.script("namespaces.py", MAKES_USER_NAMESPACES)
        results = os.path.join(self.place, "results.json")
        code, lines, err = self.run_to_the_end(self.strict_document(script, [results], box))
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        return self.read_json(results), self.receipt_of()

    def test_no_way_of_making_one_works_in_a_strict_box(self):
        found, receipt = self.attempts("strict")
        self.assertEqual(len(found), 4)
        for name, status in found.items():
            with self.subTest(name):
                self.assertNotEqual(status, 0)
        self.assertEqual(receipt["execution"]["box"], "strict")

    def test_an_unnamed_box_is_unchanged(self):
        found, receipt = self.attempts(None)
        self.assertEqual(found["unshare"], 0)
        self.assertEqual(receipt["execution"]["box"], "ordinary")

    def test_an_ordinary_box_is_unchanged(self):
        found, receipt = self.attempts("ordinary")
        self.assertEqual(found["unshare"], 0)
        self.assertEqual(receipt["execution"]["box"], "ordinary")


class AMachineThatCannotLockIsRefused(StrictBox):
    def test_the_run_and_the_check_refuse_and_nothing_is_launched(self):
        folder = self.stand_in_bwrap(FAILS)
        ran = os.path.join(self.place, "ran")
        script = self.script("ran.py", SAYS_IT_RAN)
        code, lines, err = self.run_to_the_end(
            self.strict_document(script, [ran]), path_first=folder
        )
        self.assertEqual((code, err, lines[-1]), (2, "", CNS))
        receipt = self.receipt_of()
        self.assertEqual(self.ending_of(receipt), (CNS, "strict_box_unavailable", "input_check"))
        self.assertFalse(os.path.exists(ran))
        self.assertEqual(self.units_left(), [])
        checked = self.start(
            self.strict_document(script, [ran], request_id="check-1"),
            path_first=folder,
            form="check",
        )
        stdout, stderr = checked.communicate(timeout=120)
        self.assertEqual((checked.returncode, stderr), (0, ""))
        printed = stdout.splitlines()
        self.assertIn("check: refused: strict_box_unavailable", printed)
        would_write = flat(json.loads(printed[1])["receipt"])["ending"]
        self.assertEqual(would_write["reason_text"], receipt["ending"]["reason_text"])
        self.assertFalse(os.path.exists(ran))

    def test_a_bwrap_in_the_place_is_not_run_by_the_trial(self):
        trace = os.path.join(self.root, "stand-in-ran")
        folder = self.stand_in_bwrap(
            f"#!/bin/sh\necho ran >> '{trace}'\nexit 1\n", os.path.join(self.place, "bin")
        )
        real_place.commit_everything(self.place, "bwrap")
        script = self.script("ran.py", SAYS_IT_RAN)
        code, lines, err = self.run_to_the_end(
            self.strict_document(script, [os.path.join(self.place, "ran")]), path_first=folder
        )
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        self.assertFalse(os.path.exists(trace))

    def test_a_trial_that_does_not_answer_raises_and_leaves_no_process(self):
        # The program holds the writing end of a pipe; its end of file says the program is gone.
        pipe = self.pipe("alive")
        reader = os.open(pipe, os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, reader)
        holds = (
            "import sys, time; f = open(sys.argv[1], 'w'); f.write('x'); f.flush(); time.sleep(90)"
        )
        # Without --die-with-parent, which does not work on every machine: the end of the wait has
        # to stop the program by itself.
        options = [a for a in boundary.STRICT_BOX_TRIAL[:-1] if a != "--die-with-parent"]
        trial = [*options, real_run.INTERPRETER, "-c", holds, pipe]
        with self.assertRaises(OSError):
            real_boundary.try_strict_box(trial, timeout=10)
        self.assertEqual(os.read(reader, 1), b"x")
        watcher = select.poll()
        watcher.register(reader, select.POLLIN)
        self.assertTrue(watcher.poll(WAIT_SECONDS * 1000), "the trial's program is still there")
        self.assertEqual(os.read(reader, 1), b"")


class ABoxThatCannotBeLockedStopsTheProgram(StrictBox):
    def launched_with_no_lock(self, **settings):
        folder = self.stand_in_bwrap(DROPS_THE_LOCK_OF_THE_LAUNCH)
        ran = os.path.join(self.place, "ran")
        doc = self.strict_document(self.script("ran.py", SAYS_IT_RAN), [ran])
        doc["executor"]["settings"].update(settings)
        code, lines, err = self.run_to_the_end(doc, path_first=folder)
        self.assertEqual((code, err, lines[-1]), (2, "", CNS))
        self.assertFalse(os.path.exists(ran))
        return self.receipt_of()

    def test_without_an_endpoint_the_program_is_not_started(self):
        receipt = self.launched_with_no_lock()
        self.assertEqual(self.ending_of(receipt), (CNS, "program_not_started", "launch"))
        self.assertEqual(receipt["execution"]["box"], "none")
        self.assertIn("the box could not be locked", receipt["ending"]["reason_text"])

    def test_with_an_endpoint_the_launch_failed(self):
        receipt = self.launched_with_no_lock(endpoint="127.0.0.1:19090")
        self.assertEqual(self.ending_of(receipt), (CNS, "launch_failed", "launch"))
        self.assertEqual(receipt["execution"]["box"], "none")
        self.assertIn("the box could not be locked", receipt["ending"]["reason_text"])


class AStrictBoxReachesItsEndpoint(StrictBox):
    def test_the_endpoint_answers_and_no_user_namespace_can_be_made(self):
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.settimeout(WAIT_SECONDS)
        listener.bind(("127.0.0.1", 0))
        listener.listen()

        def serve():
            while True:
                connection, _ = listener.accept()
                with connection:
                    connection.settimeout(WAIT_SECONDS)
                    # a developer's machine can run a watcher that asks a new port for a web page
                    if connection.recv(32) == b"box":
                        connection.sendall(b"answer")
                        return

        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        self.addCleanup(worker.join, WAIT_SECONDS)
        port = listener.getsockname()[1]
        results = os.path.join(self.place, "results.json")
        script = self.script("reaches.py", REACHES_ITS_ENDPOINT)
        doc = self.strict_document(script, [results, str(port)])
        doc["executor"]["settings"]["endpoint"] = f"127.0.0.1:{port}"
        code, lines, err = self.run_to_the_end(doc)
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        found = self.read_json(results)
        self.assertEqual(found["answer"], "answer")
        self.assertNotEqual(found["unshare"], 0)
        self.assertEqual(self.receipt_of()["execution"]["box"], "strict")


class StrictBoxOnTheToolDriver(StrictBox):
    """A run of three calls on the tool driver, on the stand-in tool, in a strict box."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.root, "home")
        self.make_the_callers_tool_home(real_run.TOOL_DRIVER, self.home)

    def three_calls(self, changes="allowed", path_first=None):
        text = "Do the task.\nstand-in: closing-write\n"
        doc = self.document_for_a_tool("statement_in_closing_call", text)
        doc.update({"box": "strict", "network": "on", "changes_to_place": changes})
        code, lines, err = self.run_a_stand_in_tool(
            doc, session_tool.SCRIPT, {"HOME": self.home}, path_first=path_first
        )
        self.assertEqual(err, "")
        return lines[-1], self.receipt_of()

    def session_record_path(self):
        return os.path.join(self.records, "r-1.session-file.kept")

    def sandboxes(self):
        with open(self.session_record_path()) as stream:
            record = [json.loads(line) for line in stream]
        return [r["payload"]["sandbox_flag"] for r in record if r["type"] == "turn_context"]

    def assert_the_run_ended_strict_with_the_sandbox_off(self, changes):
        ending, receipt = self.three_calls(changes)
        self.assertEqual(ending, "ended_by_itself")
        self.assertEqual(receipt["execution"]["box"], "strict")
        self.assertEqual(receipt["execution"]["tool_folders_changed"], "none")
        self.assertEqual(self.sandboxes(), ["danger-full-access"] * 3)
        self.assertFalse(os.path.exists(os.path.join(self.place, "closing-check.txt")))
        return os.path.exists(os.path.join(self.place, "made.txt"))


class ToolDriverThreeCallsInAStrictBox(StrictBoxOnTheToolDriver):
    def test_the_box_alone_holds_the_closing_call_and_the_work_is_made(self):
        self.assertTrue(self.assert_the_run_ended_strict_with_the_sandbox_off("allowed"))

    def test_with_changes_not_allowed_the_box_alone_keeps_the_place_as_it_was(self):
        self.assertFalse(self.assert_the_run_ended_strict_with_the_sandbox_off("not"))


class ToolDriverStrictBoxThatCannotBeLocked(StrictBoxOnTheToolDriver):
    def test_the_setup_call_is_not_started_and_no_session_is_made(self):
        folder = self.stand_in_bwrap(DROPS_THE_LOCK_OF_THE_LAUNCH)
        ending, receipt = self.three_calls(path_first=folder)
        self.assertEqual(ending, CNS)
        self.assertEqual(receipt["ending"]["failed_step"], "setup_call")
        self.assertEqual(receipt["execution"]["box"], "none")
        self.assertFalse(os.path.exists(self.session_record_path()))
