"""The bounded wait on a named pipe (`tests/rehearsal/pipe_wait.py`), on real pipes.

A wait that no writer ends must fail its own test within its budget, naming the pipe and the
budget, and leave no reader behind. Each case here passes a short budget to the same helper the
boundary tests use and catches the named failure inside the test; a longer watchdog around the
call makes a helper that hangs a failed test and not a stuck suite. Nothing here starts an
executor or the command.
"""

import importlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
pipe_wait = importlib.import_module("rehearsal.pipe_wait")

SHORT = 0.3  # seconds: a wait that is meant to run out
WATCHDOG = 60  # seconds: the longest a call may take before the test says the helper hung


def children():
    """The ids of this process's child processes, live or not yet collected."""
    found = set()
    for task in os.listdir("/proc/self/task"):
        try:
            with open(f"/proc/self/task/{task}/children") as f:
                found.update(int(pid) for pid in f.read().split())
        except FileNotFoundError:
            continue  # the thread ended after the listing; its children moved to another thread
    return found


class Watched(unittest.TestCase):
    def watched(self, call, *arguments, **keywords):
        """The call's result (or its exception). A call that outlasts the watchdog fails the test
        and is left to its daemon thread: a stuck call must not hold the suite up."""
        outcome = []

        def run():
            try:
                outcome.append((True, call(*arguments, **keywords)))
            except BaseException as caught:
                outcome.append((False, caught))

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join(WATCHDOG)
        if not outcome:
            self.fail(f"the call was still waiting after {WATCHDOG} seconds: the helper hangs")
        done, value = outcome[0]
        if not done:
            raise value
        return value


class WaitingOnAPipe(Watched):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.pipe = os.path.join(folder.name, "up")
        os.mkfifo(self.pipe)
        self.before = children()

    def write_in_background(self, *messages):
        """A writer that opens the pipe once for each message, writes it and closes the pipe."""

        def write():
            for message in messages:
                with open(self.pipe, "wb") as pipe:
                    pipe.write(message)

        writer = threading.Thread(target=write, daemon=True)
        writer.start()
        self.addCleanup(writer.join, WATCHDOG)

    def hold_open(self, message):
        """A writer that writes `message` and keeps the pipe open until the test ends."""
        descriptor = os.open(self.pipe, os.O_RDWR)
        self.addCleanup(os.close, descriptor)
        os.write(descriptor, message)

    def assert_it_stalls_naming_the_pipe_and_the_budget(self, call, *arguments):
        with self.assertRaises(pipe_wait.PipeStalled) as caught:
            self.watched(call, *arguments, budget=SHORT)
        self.assertIn("'up'", str(caught.exception))
        self.assertIn(f"{SHORT:g} seconds", str(caught.exception))
        self.assertIsInstance(caught.exception, AssertionError)
        self.assertEqual(children() - self.before, set(), "a reader was left behind")

    def test_a_pipe_no_writer_opens_fails_its_test_and_leaves_no_reader(self):
        self.assert_it_stalls_naming_the_pipe_and_the_budget(pipe_wait.read_until_closed, self.pipe)

    def test_a_writer_that_holds_a_partial_payload_open_fails_its_test_and_leaves_no_reader(self):
        self.hold_open(b'{"par')
        self.assert_it_stalls_naming_the_pipe_and_the_budget(pipe_wait.read_until_closed, self.pipe)

    def test_a_second_writer_that_never_comes_fails_its_test_and_leaves_no_reader(self):
        self.write_in_background(b"a")
        self.assert_it_stalls_naming_the_pipe_and_the_budget(pipe_wait.read_count, self.pipe, 2)

    def test_a_completed_json_message_comes_through_whole(self):
        message = {"name": "up", "numbers": [1, 2.5, None], "text": "café \n ☃"}
        self.write_in_background(json.dumps(message).encode())
        got = self.watched(pipe_wait.read_until_closed, self.pipe)
        self.assertEqual(json.loads(got), message)

    def test_a_literal_message_comes_through_as_the_bytes_it_is(self):
        message = b"{'seen': True}\n\x00\xff; rm -rf x $(y) `z` \\n"
        self.write_in_background(message)
        self.assertEqual(self.watched(pipe_wait.read_until_closed, self.pipe), message)

    def test_a_message_that_comes_in_pieces_before_the_close_comes_whole(self):
        def pieces():
            with open(self.pipe, "wb", buffering=0) as pipe:
                pipe.write(b"one ")
                pipe.write(b"two")

        writer = threading.Thread(target=pieces, daemon=True)
        writer.start()
        self.addCleanup(writer.join, WATCHDOG)
        self.assertEqual(self.watched(pipe_wait.read_until_closed, self.pipe), b"one two")

    def test_two_writers_of_one_byte_each_come_through_in_order(self):
        self.write_in_background(b"a", b"b")
        self.assertEqual(self.watched(pipe_wait.read_count, self.pipe, 2), b"ab")

    def test_one_writer_of_the_whole_count_comes_through(self):
        self.write_in_background(b"ab")
        self.assertEqual(self.watched(pipe_wait.read_count, self.pipe, 2), b"ab")

    def test_a_count_below_one_is_refused(self):
        with self.assertRaises(ValueError):
            pipe_wait.read_count(self.pipe, 0)

    def test_a_finished_wait_leaves_no_reader(self):
        self.write_in_background(b"x")
        self.watched(pipe_wait.read_until_closed, self.pipe)
        self.assertEqual(children() - self.before, set())

    def test_the_reader_given_bad_arguments_says_so_and_ends_with_code_2(self):
        for arguments in (
            [],
            [self.pipe],
            [self.pipe, "x"],
            [self.pipe, "-1"],
            [self.pipe, "1", "2"],
        ):
            with self.subTest(arguments=arguments):
                done = subprocess.run(
                    [sys.executable, "-B", "-I", pipe_wait.__file__, *arguments],
                    capture_output=True,
                    text=True,
                    timeout=WATCHDOG,
                )
                self.assertEqual(done.returncode, 2)
                self.assertEqual(
                    done.stderr.splitlines(),
                    ["usage: pipe_wait.py <path of the pipe> <bytes wanted>"],
                )

    def test_the_failure_text_names_the_pipe_what_it_waited_for_and_the_budget(self):
        self.assertEqual(
            pipe_wait.stalled_text("up", 30, "gave too few bytes"),
            "the pipe 'up' gave too few bytes within 30 seconds",
        )
        self.assertEqual(
            pipe_wait.stalled_text("go", 0.5, "x"), "the pipe 'go' x within 0.5 seconds"
        )

    def test_the_default_budget_is_thirty_seconds(self):
        self.assertEqual(pipe_wait.WAIT_SECONDS, 30)


class TheDecisionOfAReader(unittest.TestCase):
    def test_a_close_with_fewer_bytes_than_wanted_asks_for_more(self):
        self.assertEqual(pipe_wait.decide("read", 0, 2), pipe_wait.MORE)
        self.assertEqual(pipe_wait.decide("read", 1, 2), pipe_wait.MORE)

    def test_a_close_with_the_bytes_wanted_or_more_is_complete(self):
        for got in (2, 3, 100):
            with self.subTest(got=got):
                self.assertEqual(pipe_wait.decide("read", got, 2), pipe_wait.COMPLETE)

    def test_a_close_when_one_read_is_wanted_is_complete_whatever_came(self):
        for got in (0, 1, 5):
            with self.subTest(got=got):
                self.assertEqual(pipe_wait.decide("read", got, 0), pipe_wait.COMPLETE)

    def test_a_spent_budget_fails_whatever_came(self):
        for got, wanted in ((0, 0), (0, 2), (2, 2), (5, 2)):
            with self.subTest(got=got, wanted=wanted):
                self.assertEqual(pipe_wait.decide("expired", got, wanted), pipe_wait.FAILED)

    def test_a_result_it_does_not_know_fails(self):
        self.assertEqual(pipe_wait.decide("anything else", 9, 2), pipe_wait.FAILED)


class WaitingForAPipeOrAProcessToEnd(Watched):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.pipe = os.path.join(folder.name, "up")
        os.mkfifo(self.pipe)

    def process(self, code):
        """A process that runs `code` with a pipe on its input, so that it ends when the pipe is
        closed or the code ends."""
        process = subprocess.Popen([sys.executable, "-B", "-c", code], stdin=subprocess.PIPE)
        self.addCleanup(process.wait)
        self.addCleanup(process.stdin.close)
        return process

    def ended(self, process):
        """Block until the process has ended, without collecting it."""
        os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT)

    def written(self):
        descriptor = os.open(self.pipe, os.O_RDWR)
        self.addCleanup(os.close, descriptor)
        os.write(descriptor, b"u")

    def test_a_pipe_that_was_written_to_is_ready_while_the_process_runs(self):
        process = self.process("import sys; sys.stdin.read()")
        self.written()
        self.assertEqual(
            self.watched(pipe_wait.ready_or_exited, self.pipe, process.pid), pipe_wait.READY
        )

    def test_a_process_that_ended_with_nothing_written_is_exited_and_not_a_failure(self):
        process = self.process("pass")
        self.ended(process)
        self.assertEqual(
            self.watched(pipe_wait.ready_or_exited, self.pipe, process.pid), pipe_wait.EXITED
        )

    def test_a_pipe_written_to_by_a_process_that_then_ended_is_ready(self):
        process = self.process("pass")
        self.ended(process)
        self.written()
        self.assertEqual(
            self.watched(pipe_wait.ready_or_exited, self.pipe, process.pid), pipe_wait.READY
        )

    def test_neither_a_write_nor_an_end_fails_naming_the_pipe_and_the_budget(self):
        process = self.process("import sys; sys.stdin.read()")
        with self.assertRaises(pipe_wait.PipeStalled) as caught:
            self.watched(pipe_wait.ready_or_exited, self.pipe, process.pid, budget=SHORT)
        self.assertIn("'up'", str(caught.exception))
        self.assertIn(f"{SHORT:g} seconds", str(caught.exception))
        self.assertIsNone(process.poll(), "the wait ended nothing it did not start")

    def test_the_two_results_are_not_the_same_word(self):
        self.assertNotEqual(pipe_wait.READY, pipe_wait.EXITED)


if __name__ == "__main__":
    unittest.main()
