"""By value: the status form's decisions, `settle`'s action and the late outcome record. Tables
over the core; nothing here reads a file, a clock or a lock.
"""

import json
import os
import unittest

import jsonschema
from shuttle.core import decisions, status, stop
from shuttle.core.stop import header_from_request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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
    "record_version": 3,
}


def held(value):
    return {"state": "value", "value": value}


def outcome_bytes(ending, reason):
    return json.dumps(
        {"receipt": {"ending": {"ending": held(ending), "reason": held(reason)}}}
    ).encode()


class TheCommandLine(unittest.TestCase):
    def test_a_good_line_gives_the_form(self):
        self.assertEqual(
            decisions.parse_command_line(["status", "/r", "inj-1"]),
            {"form": "status", "records_folder": "/r", "request_id": "inj-1"},
        )

    def test_each_wrong_line_is_one_refusal(self):
        for arguments in (
            [],
            ["/r"],
            ["/r", "inj-1", "extra"],
            ["/r", "--wait"],
            ["/r", "a.b"],
            ["/r", ""],
            ["/r", "x" * 65],
            ["/r", "a b"],
            ["/r", "a/b"],
        ):
            with self.subTest(arguments=arguments):
                parsed = decisions.parse_command_line(["status", *arguments])
                self.assertEqual(list(parsed), ["refusal"])
                self.assertEqual(parsed["refusal"].count("\n"), 0)
                self.assertTrue(parsed["refusal"].startswith("shuttle: "))


class TheOutcomeLook(unittest.TestCase):
    def test_what_an_outcome_record_came_to(self):
        rows = [
            (("missing", False, None), status.OUTCOME_NONE),
            (("file", True, outcome_bytes("execution_failed", "lost")), status.OUTCOME_LOST),
            (("file", True, outcome_bytes("ended_by_itself", "ended")), status.OUTCOME_ENDED),
            (
                (
                    "file",
                    True,
                    json.dumps(
                        {
                            "receipt": {
                                "ending": {
                                    "ending": held("ended_by_itself"),
                                    "reason": {"state": "none", "value": None},
                                }
                            }
                        }
                    ).encode(),
                ),
                status.OUTCOME_ENDED,
            ),
            (("file", True, outcome_bytes("execution_failed", "delivery_failed")), "ended"),
            (("file", True, outcome_bytes("stopped_from_outside", "stop_record")), "ended"),
            (("file", True, b"not json"), status.OUTCOME_UNREADABLE),
            (("file", True, b"[]"), status.OUTCOME_UNREADABLE),
            (("file", True, b"{}"), status.OUTCOME_UNREADABLE),
            (("file", True, b'{"receipt": {"ending": {}}}'), status.OUTCOME_UNREADABLE),
            (("file", True, None), status.OUTCOME_UNREADABLE),
            (("file", True, b" " * (stop.READ_LIMIT + 1)), status.OUTCOME_UNREADABLE),
            (("file", False, outcome_bytes("execution_failed", "lost")), "unreadable"),
            (("link", True, None), status.OUTCOME_UNREADABLE),
            (("folder", True, None), status.OUTCOME_UNREADABLE),
            (("pipe", True, None), status.OUTCOME_UNREADABLE),
        ]
        for arguments, expected in rows:
            with self.subTest(kind=arguments[0], owned=arguments[1], expected=expected):
                self.assertEqual(status.look_at_outcome(*arguments), expected)


class TheRequestLook(unittest.TestCase):
    def look(self, kind, owned, data, request_id="inj-1"):
        return status.look_at_request(kind, owned, data, request_id, header_from_request)

    def test_what_a_request_record_came_to(self):
        good = json.dumps({"header": HEADER, "input": "{}"}).encode()
        other_id = json.dumps({"header": {**HEADER, "request_id": "inj-2"}, "input": ""}).encode()
        self.assertEqual(self.look("missing", False, None), status.REQUEST_NONE)
        self.assertEqual(self.look("file", True, good), status.REQUEST_OK)
        self.assertEqual(self.look("file", True, other_id), status.REQUEST_OTHER)
        self.assertEqual(self.look("file", True, b"nope"), status.REQUEST_OTHER)
        self.assertEqual(self.look("file", False, good), status.REQUEST_OTHER)
        self.assertEqual(self.look("link", True, None), status.REQUEST_OTHER)
        self.assertEqual(self.look("folder", True, None), status.REQUEST_OTHER)
        self.assertEqual(self.look("pipe", True, None), status.REQUEST_OTHER)
        self.assertEqual(self.look("file", True, None), status.REQUEST_OTHER)


class TheStatusAnswer(unittest.TestCase):
    """One row for every case of the form's decision: outcome, request, liveness, lock, and
    whether the outcome record was looked at a second time."""

    def test_the_table(self):
        none, ok, other = status.REQUEST_NONE, status.REQUEST_OK, status.REQUEST_OTHER
        no_outcome = status.OUTCOME_NONE
        rows = [
            # an outcome record decides, whatever else is there
            ((status.OUTCOME_LOST, ok, "file", "not_tried", False), status.LOST),
            ((status.OUTCOME_LOST, none, "none", "not_tried", False), status.LOST),
            ((status.OUTCOME_ENDED, ok, "file", "held", False), status.ENDED),
            ((status.OUTCOME_ENDED, none, "none", "not_tried", True), status.ENDED),
            ((status.OUTCOME_UNREADABLE, ok, "file", "taken", False), status.REFUSED),
            # a request record, no outcome, the lock held by another: running
            ((no_outcome, ok, "file", status.LOCK_HELD, False), status.RUNNING),
            # the same with no request record, or another's: refused
            ((no_outcome, none, "file", status.LOCK_HELD, False), status.REFUSED),
            ((no_outcome, other, "file", status.LOCK_HELD, False), status.REFUSED),
            # the lock taken: the run is gone
            ((no_outcome, ok, "file", status.LOCK_TAKEN, False), status.SETTLE),
            ((no_outcome, none, "file", status.LOCK_TAKEN, False), status.REFUSED),
            # the liveness file or its lock went after the first look: look again once
            ((no_outcome, ok, "none", "not_tried", False), status.LOOK_AGAIN),
            ((no_outcome, ok, "file", status.LOCK_VANISHED, False), status.LOOK_AGAIN),
            ((no_outcome, ok, "none", "not_tried", True), status.REFUSED),
            ((no_outcome, ok, "file", status.LOCK_VANISHED, True), status.REFUSED),
            # a liveness file that is not a regular file the user owns
            ((no_outcome, ok, "other", "not_tried", False), status.REFUSED),
            ((no_outcome, ok, "other", status.LOCK_HELD, False), status.REFUSED),
            # a lock that cannot be tried
            ((no_outcome, ok, "file", status.LOCK_CANNOT, False), status.REFUSED),
            ((no_outcome, ok, "file", status.LOCK_NOT_TRIED, False), status.REFUSED),
        ]
        for arguments, expected in rows:
            with self.subTest(arguments=arguments):
                self.assertEqual(status.status_answer(*arguments), expected)

    def test_a_run_in_its_closing_freeze_or_delivery_is_running_all_the_same(self):
        # the lock is held for the run's whole life, so no fact of the run's steps is an input
        self.assertEqual(
            status.status_answer(
                status.OUTCOME_NONE, status.REQUEST_OK, "file", status.LOCK_HELD, False
            ),
            status.RUNNING,
        )

    def test_every_answer_that_is_not_a_refusal_exits_zero_and_a_refusal_one(self):
        for answer in (status.RUNNING, status.ENDED, status.LOST):
            self.assertEqual(status.exit_code(answer), 0)
        self.assertEqual(status.exit_code(status.REFUSED), 1)

    def test_the_loser_of_two_closers_finds_the_winners_record(self):
        # the lock was taken by the other closer, who wrote the late record and removed the file:
        # the look at the file or the lock fails, the second look finds the record, and it is lost
        first = status.status_answer(
            status.OUTCOME_NONE, status.REQUEST_OK, "file", status.LOCK_VANISHED, False
        )
        self.assertEqual(first, status.LOOK_AGAIN)
        second = status.status_answer(
            status.OUTCOME_LOST, status.REQUEST_OK, "file", status.LOCK_VANISHED, True
        )
        self.assertEqual(second, status.LOST)


class TheSettleAction(unittest.TestCase):
    def test_the_table(self):
        rows = [
            ((status.REQUEST_OK, False), status.CLOSE),
            ((status.REQUEST_OK, True), status.REMOVE),
            ((status.REQUEST_NONE, False), status.REMOVE),
            ((status.REQUEST_NONE, True), status.REMOVE),
            ((status.REQUEST_OTHER, False), status.LEFT),
            ((status.REQUEST_OTHER, True), status.REMOVE),
        ]
        for arguments, expected in rows:
            with self.subTest(arguments=arguments):
                self.assertEqual(status.settle_action(*arguments), expected)


class TheLateRecord(unittest.TestCase):
    def setUp(self):
        self.record = decisions.late_outcome_record(
            HEADER, "00000000000000000000000000000002", "2026-01-02T00:00:00.000+00:00"
        )

    def test_it_is_an_ordinary_outcome_record(self):
        with open(os.path.join(ROOT, "contract", "outcome.schema.json"), encoding="utf-8") as f:
            schema = json.load(f)
        jsonschema.Draft202012Validator(schema).validate(self.record)

    def test_its_header_is_the_requests_with_its_own_type_id_time_and_the_current_version(self):
        header = self.record["header"]
        self.assertEqual(header["record_type"], "outcome")
        self.assertEqual(header["record_id"], "00000000000000000000000000000002")
        self.assertEqual(header["time"], "2026-01-02T00:00:00.000+00:00")
        self.assertEqual(header["record_version"], decisions.fixed.RECORD_VERSION)
        for field in HEADER:
            if field not in ("record_type", "record_id", "time", "record_version"):
                self.assertEqual(header[field], HEADER[field], field)

    def test_it_says_lost_and_cannot_tell_for_everything_else(self):
        ending = self.record["receipt"]["ending"]
        self.assertEqual(ending["ending"], held("execution_failed"))
        self.assertEqual(ending["reason"], held("lost"))
        self.assertEqual(ending["failed_step"], {"state": "cannot tell", "value": None})
        every_other_field = [
            pair
            for group, fields in self.record["receipt"].items()
            for name, pair in fields.items()
            if (group, name) not in (("ending", "ending"), ("ending", "reason"))
        ]
        self.assertTrue(every_other_field)
        for pair in every_other_field:
            self.assertEqual(pair, {"state": "cannot tell", "value": None})


if __name__ == "__main__":
    unittest.main()
