"""By value: what each reader of the run area says about a name it could not look at. It says
`cannot tell`, never that nothing is there, that the answer is missing or that the shape is wrong.
A stub world fails every look below the run area itself."""

import unittest
from types import SimpleNamespace

from shuttle.core.drivers import codex
from shuttle.shell import closing_call, move_kept_files, the_driver

AREA = "/area"
SOURCE = {"records_location": "/records", "request_id": "r"}


def world_that_cannot_search():
    def look_at(path):
        if path == AREA:
            return ("folder", None)
        raise PermissionError(path)

    return SimpleNamespace(files=SimpleNamespace(look_at=look_at))


class ReadersOfTheRunArea(unittest.TestCase):
    def test_the_statement_leaves_its_three_fields_cannot_tell(self):
        got = move_kept_files.keep_statement(
            world_that_cannot_search(),
            SOURCE,
            f"{AREA}/shuttle-statement.json",
            "/loc",
            None,
            {"fields": []},
            AREA,
        )
        self.assertEqual(got, {})

    def test_a_kept_output_file_reads_cannot_tell_for_each_kind(self):
        for kind in ("standard_output", "standard_error", "final_message"):
            with self.subTest(kind):
                got = move_kept_files.keep_output_file(
                    world_that_cannot_search(), SOURCE, kind, f"{AREA}/out/x", AREA
                )
                self.assertEqual(got, {})

    def test_the_session_record_reads_cannot_tell(self):
        got = move_kept_files.keep_session_record(
            world_that_cannot_search(), SOURCE, ("copy", f"{AREA}/home/r.jsonl"), AREA
        )
        self.assertEqual(got, {})

    def test_the_driver_is_given_no_stream_to_read_and_so_reads_cannot_tell(self):
        saved = the_driver.saved_output(
            world_that_cannot_search(), codex, AREA, f"{AREA}/home/r.jsonl"
        )
        self.assertEqual(saved, {"events": None, "last_message": None, "session_record": None})

    def test_the_instruction_part_answer_is_cannot_tell_and_not_no_answer(self):
        state = {
            "world": world_that_cannot_search(),
            "facts": {"wait": "exited", "exit_code": 0},
            "raw": {"executor": {"name": "codex"}},
            "run_area": AREA,
            "executor_duration": 1.0,
        }
        part = closing_call._instruction_part(state)
        self.assertEqual(part["answer"], "cannot tell")
