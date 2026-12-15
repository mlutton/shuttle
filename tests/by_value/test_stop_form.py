"""By value: the stop form. The command line and the stop answer are tables over the core; the form
itself runs on the simulated world, whose clock and sleep move by the seconds slept, so no test
waits real time and a test counts the looks the form made.
"""

import importlib
import io
import json
import os
import sys
import unittest

from shuttle.core import decisions, stop
from shuttle.shell import cli, usage

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
simulated = importlib.import_module("rehearsal.simulated_world")

RECORDS = "/records"
HEADER = {
    "record_id": "00000000000000000000000000000001",
    "record_type": "request",
    "time": "2026-01-01T00:00:00.000+00:00",
    "request_id": "inj-1",
    "thread": "t",
    "round": 1,
    "parent_session": "none",
    "asked_by": "none",
    "ticket": "none",
    "kind": "plain",
    "executor_name": "command",
    "record_version": 19,
}
REQUEST = json.dumps({"header": HEADER, "input": "{}"})


def outcome(ending, reason):
    held = lambda value: {"state": "value", "value": value}  # noqa: E731
    return json.dumps(
        {
            "header": {**HEADER, "record_type": "outcome"},
            "receipt": {"ending": {"ending": held(ending), "reason": held(reason)}},
        }
    )


def world_with_a_request(request=REQUEST):
    world = simulated.SimulatedWorld()
    world.make_folder(RECORDS)
    world.put_file(f"{RECORDS}/inj-1.request.json", request)
    return world


def stop_it(world, *arguments, folder=RECORDS):
    out, err = io.StringIO(), io.StringIO()
    argv = ["stop", folder, "inj-1", "quota concern", *arguments]
    code = cli.main(argv, out, err, world.operations, world.means)
    return code, out.getvalue(), err.getvalue()


class TheCommandLine(unittest.TestCase):
    def parse(self, *arguments):
        return decisions.parse_command_line(["stop", *arguments])

    def test_a_good_line_gives_the_form_with_the_default_wait(self):
        self.assertEqual(
            self.parse("/r", "inj-1", "quota"),
            {
                "form": "stop",
                "records_folder": "/r",
                "request_id": "inj-1",
                "reason": "quota",
                "wait_seconds": "60",
            },
        )

    def test_a_wait_is_taken_before_between_or_after_the_three_words(self):
        for arguments in (
            ("--wait", "7", "/r", "i", "q"),
            ("/r", "--wait", "7", "i", "q"),
            ("/r", "i", "q", "--wait", "7"),
        ):
            with self.subTest(arguments):
                self.assertEqual(self.parse(*arguments)["wait_seconds"], "7")

    def test_the_wait_bounds_are_zero_and_thirty_six_hundred(self):
        for text in ("0", "1", "3600"):
            with self.subTest(text):
                self.assertEqual(self.parse("/r", "i", "q", "--wait", text)["wait_seconds"], text)

    def test_each_of_these_is_refused_in_one_line_that_names_a_form(self):
        wrong_wait = ("-1", "3601", "abc", "1.5", " 5", "+5", "05", "", "٣", "5 ", "0x5", "1e2")
        lines = [
            (),
            ("/r",),
            ("/r", "i"),
            ("/r", "i", "q", "extra"),
            ("/r", "", "q"),
            ("/r", "a.b", "q"),
            ("/r", "a/b", "q"),
            ("/r", "a b", "q"),
            ("/r", "x" * 65, "q"),
            ("/r", "i", ""),
            ("/r", "i", "x" * 501),
            ("/r", "i", "two\nlines"),
            ("/r", "i", "tab\there"),
            ("/r", "i", "bell\x07"),
            ("/r", "i", "del\x7f"),
            ("/r", "i", "c1\x85"),
            ("/r", "i", "--reason"),
            ("/r", "i", "q", "--other"),
            ("/r", "i", "q", "--wait"),
            ("/r", "i", "q", "--wait", "1", "--wait", "2"),
            ("--wait", "1", "--wait", "2", "/r", "i", "q"),
            *[("/r", "i", "q", "--wait", text) for text in wrong_wait],
        ]
        for line in lines:
            with self.subTest(line):
                got = self.parse(*line)
                self.assertEqual(list(got), ["refusal"])
                self.assertEqual(got["refusal"].count("\n"), 0)
                self.assertTrue(got["refusal"].startswith("shuttle: "))

    def test_a_reason_of_500_characters_and_a_single_hyphen_start_are_taken(self):
        self.assertEqual(self.parse("/r", "i", "x" * 500)["form"], "stop")
        self.assertEqual(self.parse("/r", "i", "-not a flag")["form"], "stop")
        self.assertEqual(self.parse("/r", "i", "é 日本")["form"], "stop")

    def test_a_request_id_of_64_characters_is_taken(self):
        self.assertEqual(self.parse("/r", "A_-9" + "z" * 60, "q")["form"], "stop")


class TheStopAnswer(unittest.TestCase):
    def test_what_the_outcome_record_came_to(self):
        for label, kind, owned, data, expected in (
            ("nothing there", "missing", False, None, stop.NO_OUTCOME),
            ("a link", "link", True, None, stop.ENDED_OTHERWISE),
            ("a folder", "folder", True, None, stop.ENDED_OTHERWISE),
            ("a pipe", "other", True, None, stop.ENDED_OTHERWISE),
            (
                "a file of another user",
                "file",
                False,
                outcome("ended_by_itself", "none").encode(),
                stop.ENDED_OTHERWISE,
            ),
            ("over one MiB", "file", True, None, stop.ENDED_OTHERWISE),
            ("not JSON", "file", True, b"{nope", stop.ENDED_OTHERWISE),
            ("not an object", "file", True, b"[1]", stop.ENDED_OTHERWISE),
            ("no receipt", "file", True, b'{"header": {}}', stop.ENDED_OTHERWISE),
            ("no ending", "file", True, b'{"receipt": {}}', stop.ENDED_OTHERWISE),
            (
                "the pairs one level too high",
                "file",
                True,
                b'{"receipt": {"ending": {"state": "value", "value": "stopped_from_outside"},'
                b' "reason": {"state": "value", "value": "stop_record"}}}',
                stop.ENDED_OTHERWISE,
            ),
            (
                "a state that is not a value",
                "file",
                True,
                b'{"receipt": {"ending": {"ending": {"state": "none", "value": null}}}}',
                stop.ENDED_OTHERWISE,
            ),
            (
                "the stop took notice",
                "file",
                True,
                outcome("stopped_from_outside", "stop_record").encode(),
                stop.TOOK_NOTICE,
            ),
            (
                "stopped before launch",
                "file",
                True,
                outcome("could_not_start", "stopped").encode(),
                stop.TOOK_NOTICE,
            ),
            (
                "a signal's stop",
                "file",
                True,
                outcome("stopped_from_outside", "signal").encode(),
                stop.ENDED_OTHERWISE,
            ),
            (
                "ended by itself",
                "file",
                True,
                outcome("ended_by_itself", "none").encode(),
                stop.ENDED_OTHERWISE,
            ),
            (
                "a time limit",
                "file",
                True,
                outcome("time_limit", "time_limit").encode(),
                stop.ENDED_OTHERWISE,
            ),
        ):
            with self.subTest(label):
                self.assertEqual(stop.look_at_outcome(kind, owned, data), expected)

    def test_a_record_of_more_than_the_read_limit_is_not_read(self):
        padded = outcome("stopped_from_outside", "stop_record").encode() + b" " * stop.READ_LIMIT
        self.assertEqual(stop.look_at_outcome("file", True, padded), stop.ENDED_OTHERWISE)

    def test_the_answer_at_the_call_and_while_waiting(self):
        self.assertIsNone(stop.answer_at_call(stop.NO_OUTCOME))
        self.assertEqual(stop.answer_at_call(stop.TOOK_NOTICE), "already_ended")
        self.assertEqual(stop.answer_at_call(stop.ENDED_OTHERWISE), "already_ended")
        for look, elapsed, wait, expected in (
            (stop.TOOK_NOTICE, 0.0, 0, "stopped"),
            (stop.TOOK_NOTICE, 99.0, 5, "stopped"),
            (stop.ENDED_OTHERWISE, 0.0, 5, "already_ended"),
            (stop.NO_OUTCOME, 0.0, 0, "not_acknowledged"),
            (stop.NO_OUTCOME, 4.9, 5, None),
            (stop.NO_OUTCOME, 5.0, 5, "not_acknowledged"),
        ):
            with self.subTest(look=look, elapsed=elapsed, wait=wait):
                self.assertEqual(stop.answer_while_waiting(look, elapsed, wait), expected)

    def test_the_exit_codes_mean_one_thing_each(self):
        self.assertEqual(stop.EXIT_CODES, {"stopped": 0, "already_ended": 2, "not_acknowledged": 3})

    def test_the_stop_record_is_the_request_header_with_its_own_type_id_and_time(self):
        header = stop.header_from_request(REQUEST.encode(), "inj-1")
        record = stop.stop_record(header, "f" * 32, "2026-02-02T00:00:00.000+00:00", "why")
        self.assertEqual(
            record,
            {
                "header": {
                    **HEADER,
                    "record_type": "stop",
                    "record_id": "f" * 32,
                    "time": "2026-02-02T00:00:00.000+00:00",
                },
                "reason": "why",
            },
        )

    def test_a_request_record_that_is_not_one_for_the_id_gives_no_header(self):
        other = {**HEADER, "request_id": "other"}
        missing = {k: v for k, v in HEADER.items() if k != "thread"}
        extra = {**HEADER, "more": 1}
        for label, data in (
            ("nothing", None),
            ("not JSON", b"{nope"),
            ("not an object", b"[]"),
            ("no header", b"{}"),
            ("another id", json.dumps({"header": other}).encode()),
            ("a field missing", json.dumps({"header": missing}).encode()),
            ("a field more", json.dumps({"header": extra}).encode()),
            ("an outcome", json.dumps({"header": {**HEADER, "record_type": "outcome"}}).encode()),
        ):
            with self.subTest(label):
                self.assertIsNone(stop.header_from_request(data, "inj-1"))


class TheFormOnTheSimulatedWorld(unittest.TestCase):
    def test_a_stop_with_no_wait_writes_the_record_looks_once_and_does_not_sleep(self):
        world = world_with_a_request()
        code, out, err = stop_it(world, "--wait", "0")
        self.assertEqual((code, out, err), (3, "not_acknowledged\n", ""))
        self.assertEqual(world.calls("clock.sleep"), [])
        self.assertEqual(sorted(world.names_in(RECORDS)), ["inj-1.request.json", "inj-1.stop.json"])
        written = json.loads(world.text_of(f"{RECORDS}/inj-1.stop.json"))
        self.assertEqual(written["reason"], "quota concern")
        self.assertEqual(written["header"]["record_type"], "stop")
        self.assertEqual(written["header"]["request_id"], "inj-1")
        self.assertEqual(world.text_of(f"{RECORDS}/inj-1.request.json"), REQUEST)

    def test_a_wait_polls_every_two_tenths_of_a_second_on_the_simulated_clock(self):
        world = world_with_a_request()
        code, out, _ = stop_it(world, "--wait", "1")
        self.assertEqual((code, out), (3, "not_acknowledged\n"))
        self.assertEqual([call[0][0] for call in world.calls("clock.sleep")], [0.2] * 5)
        self.assertEqual(world.t, 1.0)

    def test_an_outcome_that_takes_notice_during_the_wait_is_stopped_and_ends_the_wait(self):
        world = world_with_a_request()
        record = outcome("stopped_from_outside", "stop_record")
        world.on_call(
            "clock.sleep", lambda: world.put_file(f"{RECORDS}/inj-1.outcome.json", record), nth=2
        )
        code, out, _ = stop_it(world)
        self.assertEqual((code, out), (0, "stopped\n"))
        self.assertEqual(len(world.calls("clock.sleep")), 2)

    def test_a_run_stopped_before_launch_counts_as_stopped(self):
        world = world_with_a_request()
        record = outcome("could_not_start", "stopped")
        world.on_call(
            "clock.sleep", lambda: world.put_file(f"{RECORDS}/inj-1.outcome.json", record), nth=1
        )
        self.assertEqual(stop_it(world)[:2], (0, "stopped\n"))

    def test_an_outcome_of_another_ending_during_the_wait_is_already_ended(self):
        for record in (outcome("ended_by_itself", "none"), "{nope", ""):
            with self.subTest(record):
                world = world_with_a_request()
                world.on_call(
                    "clock.sleep",
                    lambda world=world, record=record: world.put_file(
                        f"{RECORDS}/inj-1.outcome.json", record
                    ),
                    nth=1,
                )
                self.assertEqual(stop_it(world)[:2], (2, "already_ended\n"))

    def test_an_outcome_there_at_the_call_writes_nothing_whatever_it_holds(self):
        for kind in ("good", "link", "folder", "pipe", "not json"):
            with self.subTest(kind):
                world = world_with_a_request()
                path = f"{RECORDS}/inj-1.outcome.json"
                if kind == "good":
                    world.put_file(path, outcome("stopped_from_outside", "stop_record"))
                elif kind == "link":
                    world.put_link(path, "/elsewhere")
                elif kind == "folder":
                    world.make_folder(path)
                elif kind == "pipe":
                    world.put_pipe(path)
                else:
                    world.put_file(path, "{nope")
                code, out, _ = stop_it(world)
                self.assertEqual((code, out), (2, "already_ended\n"))
                self.assertNotIn("inj-1.stop.json", world.names_in(RECORDS))
                self.assertEqual(world.calls("clock.sleep"), [])

    def test_a_second_stop_leaves_the_first_record_as_it_was(self):
        world = world_with_a_request()
        stop_it(world, "--wait", "0")
        first = world.text_of(f"{RECORDS}/inj-1.stop.json")
        out, err = io.StringIO(), io.StringIO()
        argv = ["stop", RECORDS, "inj-1", "another reason", "--wait", "0"]
        code = cli.main(argv, out, err, world.operations, world.means)
        self.assertEqual((code, out.getvalue()), (3, "not_acknowledged\n"))
        self.assertEqual(world.text_of(f"{RECORDS}/inj-1.stop.json"), first)

    def test_each_of_these_is_refused_and_leaves_the_folder_as_it_was(self):
        refusals = []

        def no_request(world):
            world.files.pop(f"{RECORDS}/inj-1.request.json")

        def request_link(world):
            no_request(world)
            world.put_link(f"{RECORDS}/inj-1.request.json", "/elsewhere")

        def request_folder(world):
            no_request(world)
            world.make_folder(f"{RECORDS}/inj-1.request.json")

        def request_pipe(world):
            no_request(world)
            world.put_pipe(f"{RECORDS}/inj-1.request.json")

        def request_foreign(world):
            world.put_foreign(f"{RECORDS}/inj-1.request.json")

        def request_garbage(world):
            world.put_file(f"{RECORDS}/inj-1.request.json", "{nope")

        def request_of_another_id(world):
            world.put_file(
                f"{RECORDS}/inj-1.request.json",
                json.dumps({"header": {**HEADER, "request_id": "other"}}),
            )

        for label, prepare in (
            ("no request record", no_request),
            ("a request record that is a link", request_link),
            ("a request record that is a folder", request_folder),
            ("a request record that is a pipe", request_pipe),
            ("a request record another user owns", request_foreign),
            ("a request record that is not JSON", request_garbage),
            ("a request record of another id", request_of_another_id),
        ):
            with self.subTest(label):
                world = world_with_a_request()
                prepare(world)
                before = sorted(world.names_in(RECORDS))
                code, out, err = stop_it(world)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertEqual(sorted(world.names_in(RECORDS)), before)
                refusals.append(label)
        self.assertEqual(len(refusals), 7)

    def test_a_records_folder_that_cannot_be_opened_is_refused_and_nothing_is_written(self):
        for label, folder, prepare in (
            ("relative", "records", lambda w: None),
            ("with a dot", "/records/./x", lambda w: None),
            ("absent", "/nowhere", lambda w: None),
            ("a link at a name", "/linked/records", lambda w: w.put_link("/linked", "/records")),
            ("a link at the last name", "/lnk", lambda w: w.put_link("/lnk", "/records")),
        ):
            with self.subTest(label):
                world = world_with_a_request()
                prepare(world)
                code, out, err = stop_it(world, folder=folder)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertEqual(
                    sorted(world.names_in(RECORDS)), ["inj-1.request.json"], "nothing written"
                )

    def test_the_folder_is_let_go_on_every_path(self):
        for argv in (("--wait", "0"), ("--wait", "1")):
            world = world_with_a_request()
            stop_it(world, *argv)
            self.assertEqual(world.held, set())
        world = world_with_a_request()
        world.put_file(f"{RECORDS}/inj-1.outcome.json", outcome("ended_by_itself", "none"))
        stop_it(world)
        self.assertEqual(world.held, set())

    def test_a_failed_write_is_refused_in_one_line(self):
        world = world_with_a_request()
        world.will_raise("files.write_new", OSError("injected"), nth=1)
        code, out, err = stop_it(world)
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertEqual(world.names_in(RECORDS), ["inj-1.request.json"])

    def test_a_look_that_fails_while_waiting_is_refused_not_answered(self):
        world = world_with_a_request()
        world.will_raise("files.look_at", OSError("injected"), nth=3)
        code, out, err = stop_it(world)
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1)


class TheUsageFormIsUnchangedByTheNewNames(unittest.TestCase):
    """Pins behaviour that does not change: the usage form totals what it did before, with stop
    and liveness records in the folder."""

    def totals(self, world):
        out, err = io.StringIO(), io.StringIO()
        code = usage.usage(RECORDS, None, None, out, err, world.operations)
        self.assertEqual((code, err.getvalue()), (0, ""))
        return json.loads(out.getvalue())

    def test_the_totals_are_the_same_with_a_stop_record_and_a_liveness_file_beside(self):
        world = world_with_a_request()
        plain = self.totals(world)
        world.put_file(f"{RECORDS}/inj-1.stop.json", "{}")
        world.put_file(f"{RECORDS}/inj-1.liveness.json", "")
        world.put_file(f"{RECORDS}/.stop.json", "{}")
        world.put_file(f"{RECORDS}/.liveness.json", "")
        self.assertEqual(self.totals(world), plain)


if __name__ == "__main__":
    unittest.main()
