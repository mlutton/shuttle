"""By value, on the simulated world: what a receipt says of a file a call may still be writing.

A call may still be writing when the instruction call's wait failed, or the box of a setup,
instruction or closing call was not seen empty. What Shuttle would then say was not there, or
judge the shape of, reads "cannot tell"; what it kept and what it saw stays.

A test whose name says `unchanged` pins what that rule leaves alone.
"""

import hashlib
import importlib
import json
import os
import sys
import unittest

from shuttle.core import fixed, unconfirmed
from shuttle.core.drivers import table

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat
tcc = importlib.import_module("by_value.test_closing_call")
freezes = importlib.import_module("by_value.test_a_freeze_not_seen_empty_ends_the_run")

EVENTS = f"{tcc.AREA}/out/events.jsonl"
MESSAGE = f"{tcc.AREA}/out/last-message.txt"
AREA_STATEMENT = f"{tcc.AREA}/shuttle-statement.json"
UNKNOWN = fixed.CANNOT_TELL
NONE = fixed.NONE
STATEMENT_FIELDS = ("statement_state", "statement_hash", "statement_location")
TOKENS = ("instruction_tokens_in", "instruction_tokens_out", "instruction_tokens_cached")


def lines(*objects):
    return "".join(json.dumps(item) + "\n" for item in objects)


def turn(count):
    return {
        "type": "turn.completed",
        "usage": {"input_tokens": count, "output_tokens": count, "cached_input_tokens": 0},
    }


def stream(session=tcc.SESSION, turns=(100,)):
    said = {"type": "item.completed", "item": {"type": "agent_message", "text": "working"}}
    return lines({"type": "thread.started", "thread_id": session}, said, *map(turn, turns))


SESSION_RECORD = lines(
    {"type": "session_meta", "payload": {"cli_version": "9.9.9"}},
    {"type": "turn_context", "payload": {"model": "model-a", "effort": "low"}},
    {
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "rate_limits": {
                "primary": {"used_percent": 12.5, "window_minutes": 300, "resets_at": 1700000000},
                "rate_limit_reached_type": None,
            },
        },
    },
)


def statement_text():
    doc = tcc.document(kind="statement_in_notice")
    return json.dumps(scenes.statements.statement_from_shape(doc["statement_shape"]))


def box_not_seen_empty(world, start):
    """The box of the tool's `start`th start, and every look after it, cannot be read."""
    world.on_call(
        "processes.start",
        lambda: world.will_raise("boundary.show", OSError("injected"), nth=None),
        nth=start,
    )
    return world


def codex(kind="statement_in_notice", **program):
    """A run of one call of the tool."""
    world = scenes.scene(tcc.document(kind=kind))
    world.variables.update({"HOME": "/h", "PATH": "/bin"})
    for folder in ("/out", "/h/.codex"):
        world.make_folder(folder)
    world.put_file("/h/.codex/config.toml", "made-up settings\n")
    world.put_file(tcc.LOGIN, "NOT-A-LOGIN-just-a-stand-in\n")
    world.program(tcc.PROGRAM, **program)
    if tcc.RECORD in program.get("writes", {}):  # the world makes a file, not its folders
        folder = tcc.RECORD.rpartition("/")[0]
        world.on_call("boundary.stop", lambda: world.make_folder(folder), nth=1)
    return world


def partial_codex():
    """A call whose final message is cut short."""
    text = statement_text()
    return codex(
        output=stream(),
        writes={MESSAGE: text[: len(text) // 2], tcc.RECORD: SESSION_RECORD},
    )


def command(**program):
    """A run of the command driver with a statement location."""
    doc = scenes.document(kind="statement_in_notice", statement_location=tcc.LOCATION)
    world = scenes.scene(doc, **program)
    world.make_folder("/out")
    return world


def ran(world):
    scenes.run_in(world)
    receipt = scenes.outcome(world)["receipt"]
    return receipt, flat(receipt)


def answer_of(receipt, part):
    return receipt["execution"][part]["value"]["answer"]


def anomaly_kinds(got):
    return [entry["kind"] for entry in got["execution"]["anomalies"]]


class TheRule(unittest.TestCase):
    def test_which_facts_and_boxes_say_a_call_may_still_be_writing(self):
        cases = [
            ({}, ["setup"], True),
            ({}, ["instruction"], True),
            ({}, ["closing"], True),
            ({}, ["gate"], False),
            ({}, ["setup_freeze"], False),
            ({}, ["freeze"], False),
            ({"wait": "error"}, [], True),
            ({"stop": "not_confirmed"}, ["freeze"], False),
            ({"wait": "exited", "stop": "confirmed"}, [], False),
        ]
        for facts, boxes, expected in cases:
            with self.subTest(facts=facts, boxes=boxes):
                self.assertIs(unconfirmed.may_still_be_writing(facts, boxes), expected)

    def test_what_a_kept_file_result_says(self):
        held = {"a": "", "b": {"kept_at": "/k", "hash": "h"}, "c": ""}
        self.assertEqual(unconfirmed.kept(held, False, ("a", "b")), held)
        self.assertEqual(unconfirmed.kept(held, True, ("a", "b")), {"b": held["b"], "c": ""})

    def test_what_a_statement_result_says(self):
        held = {"statement_state": "right_shape", "statement_hash": "h", "statement_location": "/k"}
        absent = dict.fromkeys(STATEMENT_FIELDS, "")
        self.assertEqual(unconfirmed.statement(held, False), held)
        self.assertEqual(unconfirmed.statement(absent, False), absent)
        self.assertEqual(
            unconfirmed.statement(held, True), {"statement_hash": "h", "statement_location": "/k"}
        )
        self.assertEqual(unconfirmed.statement(absent, True), {})

    def test_what_an_answer_says(self):
        for held in ("no_answer", "answered", "right_shape"):
            with self.subTest(held):
                self.assertEqual(unconfirmed.answer(held, False), held)
        self.assertEqual(unconfirmed.answer("no_answer", True), UNKNOWN)
        self.assertEqual(unconfirmed.answer("answered", True), "answered")


class TheDriverGroup(unittest.TestCase):
    def test_an_instruction_box_not_seen_empty_reads_cannot_tell_for_what_the_tool_reported(self):
        _, seen_empty = ran(partial_codex())
        _, got = ran(box_not_seen_empty(partial_codex(), 1))
        self.assertEqual(
            (seen_empty["executor_driver"]["tokens_in"], seen_empty["executor_driver"]["model"]),
            (100, "model-a"),
        )
        named = ("executor_driver_name", "executor_driver_version")
        for field, held in got["executor_driver"].items():
            with self.subTest(field):
                if field in named:
                    self.assertEqual(held, seen_empty["executor_driver"][field])
                else:
                    self.assertEqual(held, UNKNOWN)

    def test_the_parts_tokens_read_cannot_tell_and_what_was_seen_stays_listed(self):
        world = tcc.asked_thrice(first={"output": stream(), "writes": {AREA_STATEMENT: "{"}})
        _, got = ran(box_not_seen_empty(world, 2))
        self.assertEqual([got["execution"][name] for name in TOKENS], [UNKNOWN] * 3)
        self.assertIn("box_not_seen_empty", anomaly_kinds(got))
        self.assertIn("statement_file_left_by_first_call", anomaly_kinds(got))

    def test_unchanged_another_session_id_from_the_instruction_call_is_still_listed(self):
        other = tcc.SESSION[:-1] + "c"
        world = tcc.asked_thrice(first={"output": stream(session=other)})
        _, got = ran(box_not_seen_empty(world, 2))
        self.assertIn("two_session_ids", anomaly_kinds(got))

    def test_unchanged_no_driver_reports_a_value_for_output_it_was_not_given(self):
        settings = {"model": "m", "provider": "p", "models_file": "/models.json"}
        nothing = {"events": None, "last_message": None, "session_record": None}
        for name, driver in table.DRIVERS.items():
            group = driver.observe(settings, nothing)["group"]
            for field, pair in group.items():
                if field in ("executor_driver_name", "executor_driver_version"):
                    continue
                with self.subTest(driver=name, field=field):
                    self.assertNotEqual(pair["state"], fixed.VALUE)


class TheStatement(unittest.TestCase):
    def left_at_the_path(self, what):
        whole = statement_text()
        writes = {"partial": {AREA_STATEMENT: whole[:20]}, "whole": {AREA_STATEMENT: whole}}
        world = command(writes=writes.get(what, {}))
        if what == "a link":
            world.on_call(
                "processes.poll", lambda: world.put_link(AREA_STATEMENT, "/outside"), nth=1
            )
        return ran(box_not_seen_empty(world, 1))[1]["executor"]

    def test_no_shape_is_judged_and_the_kept_copy_is_still_named(self):
        for what in ("partial", "whole", "absent", "a link"):
            with self.subTest(what):
                got = self.left_at_the_path(what)
                self.assertEqual(got["statement_state"], UNKNOWN)
                kept = [got["statement_hash"], got["statement_location"]]
                if what in ("partial", "whole"):
                    self.assertNotIn(UNKNOWN, kept)
                    self.assertNotIn(NONE, kept)
                else:
                    self.assertEqual(kept, [UNKNOWN, UNKNOWN])


class WhatWasNotThere(unittest.TestCase):
    def test_no_file_yet_reads_cannot_tell(self):
        receipt, got = ran(box_not_seen_empty(codex(), 1))
        self.assertEqual(got["execution"]["final_message_kept"], UNKNOWN)
        self.assertEqual(got["execution"]["session_file_kept_at"], UNKNOWN)
        self.assertEqual(answer_of(receipt, "instruction_part"), UNKNOWN)

    def test_no_statement_file_of_the_instruction_call_reads_cannot_tell(self):
        world = tcc.asked_thrice(first={"output": ""})
        _, got = ran(box_not_seen_empty(world, 2))
        self.assertEqual(got["execution"]["instruction_statement_file_kept"], UNKNOWN)

    def test_unchanged_a_driver_with_no_such_file_reads_none_and_no_answer(self):
        receipt, got = ran(box_not_seen_empty(command(), 1))
        self.assertEqual(got["execution"]["final_message_kept"], NONE)
        self.assertEqual(got["execution"]["session_file_kept_at"], NONE)
        self.assertEqual(answer_of(receipt, "instruction_part"), "no_answer")


class TheSetupBox(unittest.TestCase):
    def run_it(self):
        return ran(box_not_seen_empty(tcc.asked_thrice(), 1))[1]

    def test_no_session_record_reads_cannot_tell(self):
        self.assertEqual(self.run_it()["execution"]["session_file_kept_at"], UNKNOWN)

    def test_unchanged_the_instruction_was_never_sent_and_its_fields_stay(self):
        got = self.run_it()
        for name in (
            "standard_output_kept",
            "standard_error_kept",
            "final_message_kept",
            "instruction_sent_kept",
            "instruction_statement_file_kept",
        ):
            with self.subTest(name):
                self.assertEqual(got["execution"][name], NONE)
        expected = dict.fromkeys(got["executor_driver"], NONE)
        expected.update(dict.fromkeys(("tokens_in", "tokens_out", "tokens_cached"), UNKNOWN))
        self.assertEqual(got["executor_driver"], expected)
        self.assertEqual(
            got["executor"], dict.fromkeys((*STATEMENT_FIELDS, "statement_shape_hash"), NONE)
        )


class AWaitThatFailed(unittest.TestCase):
    def worlds(self, **how):
        """Each driver with a statement to copy; `how` are the tool's ways of going wrong."""
        text = statement_text()
        yield (
            "codex",
            text,
            codex(
                output=stream(turns=(100, 100)),
                writes={MESSAGE: text, tcc.RECORD: SESSION_RECORD},
                **how,
            ),
        )
        yield "command", text, command(writes={AREA_STATEMENT: text}, **how)

    def faulted(self):
        """Each driver, with waiting for the executor failing at each of its two operations."""
        for operation in ("processes.wait", "processes.poll"):
            for name, text, world in self.worlds(hangs=True):
                world.will_raise(operation, OSError("injected"), nth=1)
                yield operation, name, text, world

    def test_the_box_seen_empty_still_reads_cannot_tell_and_the_statement_is_not_copied(self):
        for operation, name, text, world in self.faulted():
            with self.subTest(operation=operation, driver=name):
                state, receipt = freezes.state_after(world)
                got = flat(receipt)
                self.assertFalse(tcc.LOCATION in world.files)
                kept = got["executor"]["statement_location"]
                self.assertEqual(world.text_of(kept), text)
                self.assertEqual(
                    got["executor"]["statement_hash"],
                    hashlib.sha256(text.encode()).hexdigest(),
                )
                self.assertEqual(
                    (got["ending"]["ending"], got["ending"]["reason"]),
                    ("execution_failed", "stop_not_confirmed"),
                )
                self.assertEqual(state["facts"]["wait"], "error")
                self.assertNotIn("instruction", state.get("boxes_not_empty", []))
                self.assertEqual(got["executor"]["statement_state"], UNKNOWN)
                if name == "codex":
                    self.assertEqual(got["executor_driver"]["tokens_in"], UNKNOWN)

    def test_unchanged_with_no_fault_the_statement_is_copied(self):
        for name, text, world in self.worlds():
            with self.subTest(driver=name):
                ran(world)
                self.assertEqual(world.text_of(tcc.LOCATION), text)

    def test_unchanged_a_stop_not_confirmed_with_a_wait_that_did_not_fail_copies_nothing(self):
        text = statement_text()
        world = codex(output=stream(), writes={MESSAGE: text, tcc.RECORD: SESSION_RECORD})
        state, receipt = freezes.state_after(box_not_seen_empty(world, 1))
        self.assertEqual(state["facts"]["stop"], "not_confirmed")
        self.assertNotEqual(state["facts"]["wait"], "error")
        self.assertEqual(world.text_of(flat(receipt)["executor"]["statement_location"]), text)
        self.assertFalse(tcc.LOCATION in world.files)


class AFreezeBox(unittest.TestCase):
    def test_unchanged_a_freeze_box_not_seen_empty_leaves_what_the_call_left(self):
        receipt, got = ran(freezes.unreadable_from(codex(), 1))
        self.assertIn("box_not_seen_empty", anomaly_kinds(got))
        self.assertEqual(got["execution"]["final_message_kept"], NONE)
        self.assertEqual(got["execution"]["session_file_kept_at"], NONE)
        self.assertEqual(got["executor"]["statement_state"], NONE)
        self.assertEqual(answer_of(receipt, "instruction_part"), "no_answer")

    def test_unchanged_a_setup_freeze_box_not_seen_empty_leaves_the_instruction_unsent(self):
        world = freezes.unreadable_from(tcc.asked_thrice(), 1)
        _, got = ran(world)
        self.assertEqual(got["execution"]["anomalies"][0]["call"], "setup_freeze")
        self.assertEqual(got["execution"]["final_message_kept"], NONE)
        self.assertEqual(got["execution"]["session_file_kept_at"], NONE)
        self.assertEqual(got["execution"]["instruction_part"], NONE)
        self.assertEqual(got["executor"]["statement_state"], NONE)


class TheClosingBox(unittest.TestCase):
    def test_no_session_record_reads_cannot_tell_and_the_driver_group_stays(self):
        first = {"output": stream()}
        _, got = ran(box_not_seen_empty(tcc.asked_thrice(first=first), 3))
        self.assertEqual(got["execution"]["session_file_kept_at"], UNKNOWN)
        self.assertEqual(got["executor_driver"]["activity"], 1)

    def test_a_reply_never_read_reads_cannot_tell(self):
        receipt, got = ran(box_not_seen_empty(tcc.asked_thrice(), 3))
        self.assertEqual(answer_of(receipt, "closing_part"), UNKNOWN)
        self.assertEqual(got["execution"]["closing_final_message_kept"], UNKNOWN)
        self.assertEqual([got["executor"][n] for n in STATEMENT_FIELDS], [UNKNOWN] * 3)


class TheSetupCallsOwnReads(unittest.TestCase):
    def test_a_reply_never_read_reads_cannot_tell(self):
        for error in (OSError, RuntimeError):
            with self.subTest(error.__name__):
                world = tcc.asked_thrice()
                world.on_call(
                    "processes.start",
                    lambda w=world, e=error: w.will_raise("boundary.show", e("x"), nth=None),
                    nth=1,
                )
                receipt, got = ran(world)
                self.assertEqual(answer_of(receipt, "setup_part"), UNKNOWN)
                self.assertEqual(got["execution"]["setup_final_message_kept"], UNKNOWN)
                self.assertEqual([got["executor"][n] for n in STATEMENT_FIELDS], [NONE] * 3)
                if error is OSError:
                    checks = receipt["execution"]["setup_part"]["value"]["checks"]
                    self.assertEqual(set(checks.values()), {"not_run"})


if __name__ == "__main__":
    unittest.main()
