"""By value, on the simulated world: a run of a kind that takes a closing call, on a driver that
resumes a session, asks the session twice, and each way the second call can fail leaves the work
standing with the ending the table gives. The tool is a registered name in the simulated world; each
start of it is given its own behaviour (`program_next`). Nothing here starts a process.
"""

import hashlib
import importlib
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat

SAVED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "saved_output")
PROGRAM = "co" + "dex"
AREA = "/tmp/shuttle-run-area-" + f"{1:032x}"
LOGIN = "/h/.codex/auth.json"
LOCATION = "/out/statement.json"
INSTRUCTION = "Do the task."
RECORD = f"{AREA}/home/.codex/sessions/2026/11/28/rollout-2026-11-28T10-00-00-0001.jsonl"
WORK = "/records/inj-1.closing-work"


SESSION = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"


def saved(name):
    """A hand-made output; its made-up session id is given the shape of the tool's ids."""
    with open(os.path.join(SAVED, name), encoding="utf-8") as f:
        return f.read().replace("thread-0001", SESSION)


def document(kind="build", **extra):
    return scenes.document(
        executor={"name": PROGRAM, "settings": {"model": "example-model"}},
        network="off",
        changes_to_place="allowed",
        kind=kind,
        instruction=INSTRUCTION,
        statement_location=LOCATION,
        **{"instruction_hash": hashlib.sha256(INSTRUCTION.encode()).hexdigest(), **extra},
    )


def closing_events(reply):
    """The closing call's own event stream: the session, a turn, and (unless `reply` is None) the
    reply as its last agent message and the turn's end."""
    lines = [
        {"type": "thread.started", "thread_id": SESSION},
        {"type": "turn.started"},
    ]
    if reply is not None:
        lines.append(
            {
                "type": "item.completed",
                "item": {"id": "item_1", "type": "agent_message", "text": reply},
            }
        )
        lines.append(
            {
                "type": "turn.completed",
                "usage": {"input_tokens": 9, "output_tokens": 9, "cached_input_tokens": 0},
            }
        )
    return "".join(json.dumps(line) + "\n" for line in lines)


def asked_twice(first=None, closing=None, doc=None):
    """A world in which the tool's first start finishes as `first` says (its stream names a
    session unless it is changed) and its second as `closing` says: by default, a right-shaped
    statement."""
    world = scenes.scene(doc or document())
    world.variables.update({"HOME": "/h", "PATH": "/bin"})
    for folder in ("/out", "/h/.codex"):
        world.make_folder(folder)
    world.put_file("/h/.codex/config.toml", "made-up settings\n")
    world.put_file(LOGIN, "NOT-A-LOGIN-just-a-stand-in\n")
    behaviour = {
        "output": saved("events-finished.jsonl"),
        "writes": {f"{AREA}/out/last-message.txt": saved("last-message-done.txt")},
    }
    behaviour.update(first or {})
    world.program(PROGRAM, **behaviour)
    answer = {"output": closing_events(saved("last-message-statement.json"))}
    answer.update(closing or {})
    world.program_next(PROGRAM, **answer)
    return world


class TheClosingCall(unittest.TestCase):
    def run_it(self, world):
        code, lines, err = scenes.run_in(world)
        self.assertEqual((code, err), (0, ""))
        receipt = scenes.outcome(world)["receipt"]
        return receipt, flat(receipt)

    def starts_of_the_tool(self, world):
        return [argv for argv, _ in world.started if "bwrap" in argv]

    def tool_argv(self, argv):
        return argv[argv.index("--", argv.index("bwrap") + 1) + 1 :]

    def the_closing_part(self, receipt):
        return receipt["execution"]["closing_part"]["value"]

    def test_the_session_is_asked_a_second_time_by_its_id_and_the_reply_is_the_statement(self):
        world = asked_twice()
        receipt, got = self.run_it(world)
        starts = self.starts_of_the_tool(world)
        self.assertEqual(len(starts), 2)
        first, second = (self.tool_argv(argv) for argv in starts)
        self.assertNotIn("resume", first)
        self.assertEqual(second[-3:], ["resume", SESSION, "-"])
        self.assertEqual(second[second.index("-s") + 1], "read-only")
        self.assertEqual(first[first.index("-s") + 1], "workspace-write")
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")
        self.assertEqual(got["execution"]["statement_asked_by"], "closing_call")
        self.assertEqual(got["executor"]["statement_state"], "right_shape")
        self.assertEqual(got["executor"]["claim"], "done")
        self.assertEqual(
            self.the_closing_part(receipt),
            {
                "asked": True,
                "reason": None,
                "ended": "by_itself",
                "answer": "right_shape",
                "seconds": self.the_closing_part(receipt)["seconds"],
            },
        )
        self.assertEqual(receipt["execution"]["instruction_part"]["value"]["answer"], "answered")

    def test_the_closing_call_comes_after_the_freeze_and_before_the_files_are_kept_and_the_area_removed(
        self,
    ):
        world = asked_twice()
        self.run_it(world)
        order = [op for op, _, _ in world.log]
        second_start = [i for i, op in enumerate(order) if op == "processes.start"][-1]
        freeze = order.index("git.freeze")
        copies = [i for i, op in enumerate(order) if op == "files.copy_private"]
        removed = order.index("files.remove_tree")
        self.assertLess(freeze, second_start)
        # what the instruction call left is kept before the second call starts (the run area is
        # writable in its box), what the second call left after it, and all before the removal
        self.assertLess(copies[0], second_start)
        self.assertLess(second_start, copies[-1])
        self.assertLess(copies[-1], removed)
        before = [world.log[i][1][0] for i in copies if i < second_start]
        self.assertEqual(
            [name.rpartition("/")[2] for name in before],
            [
                "shuttle-instruction.txt",  # at launch, from the file just written, no tool yet
                "events.jsonl",
                "shuttle-standard-error",
                "last-message.txt",
                "sent-record.txt",  # the closing text, from a copy the call is never handed
            ],
        )

    def test_the_closing_box_shows_the_place_read_only_and_the_area_writable(self):
        world = asked_twice()
        self.run_it(world)
        first, second = self.starts_of_the_tool(world)
        place = scenes.PLACE

        def binds(argv, how):
            return [
                argv[i + 1] for i, a in enumerate(argv) if a == how and argv[i + 1] == argv[i + 2]
            ]

        self.assertIn(place, binds(first, "--bind"))
        self.assertIn(place, binds(second, "--ro-bind"))
        self.assertNotIn(place, binds(second, "--bind"))
        self.assertIn(AREA, binds(second, "--bind"))

    def test_the_closing_call_has_its_own_scope_and_limit_and_nothing_is_left_running(self):
        world = asked_twice()
        self.run_it(world)
        first, second = self.starts_of_the_tool(world)
        units = [next(p for p in argv if p.startswith("--unit=")) for argv in (first, second)]
        self.assertTrue(units[0].startswith("--unit=shuttle-run-"))
        self.assertTrue(units[1].startswith("--unit=shuttle-closing-"))
        self.assertIn("RuntimeMaxSec=60000000us", second)
        self.assertTrue(world.every_child_has_ended())

    def test_the_instruction_has_no_statement_part_and_the_closing_text_has_nothing_of_the_callers(
        self,
    ):
        world = asked_twice()
        self.run_it(world)
        sent = world.text_of("/records/inj-1.instruction-sent.kept")
        self.assertTrue(sent.startswith(INSTRUCTION))
        self.assertNotIn("statement", sent)
        closing = world.text_of("/records/inj-1.closing-sent.kept")
        self.assertIn("No more work is wanted", closing)
        self.assertNotIn(INSTRUCTION, closing)

    def test_each_call_keeps_its_sent_text_event_stream_error_output_and_reply_with_hashes(self):
        world = asked_twice(
            first={"error": "first warning\n"},
            closing={
                "output": closing_events(saved("last-message-statement.json")),
                "error": "closing warning\n",
            },
        )
        receipt, _ = self.run_it(world)
        execution = receipt["execution"]
        kept = {
            "instruction_sent_kept": ("instruction-sent", None),
            "standard_output_kept": ("standard-output", saved("events-finished.jsonl")),
            "standard_error_kept": ("standard-error", "first warning\n"),
            "final_message_kept": ("final-message", saved("last-message-done.txt")),
            "closing_sent_kept": ("closing-sent", None),
            "closing_standard_output_kept": (
                "closing-standard-output",
                closing_events(saved("last-message-statement.json")),
            ),
            "closing_standard_error_kept": ("closing-standard-error", "closing warning\n"),
            "closing_final_message_kept": (
                "closing-final-message",
                saved("last-message-statement.json"),
            ),
        }
        for field, (name, text) in kept.items():
            with self.subTest(field):
                path = f"/records/inj-1.{name}.kept"
                held = execution[field]
                self.assertEqual(held["state"], "value")
                self.assertEqual(held["value"]["kept_at"], path)
                body = world.text_of(path)
                if text is not None:
                    self.assertEqual(body, text)
                self.assertEqual(held["value"]["hash"], hashlib.sha256(body.encode()).hexdigest())
        # the caller's answer is the instruction call's reply and the statement the closing call's
        self.assertEqual(
            world.text_of("/records/inj-1.final-message.kept"), saved("last-message-done.txt")
        )
        self.assertEqual(
            world.text_of("/records/inj-1.statement.kept"), saved("last-message-statement.json")
        )

    def test_the_session_id_and_the_token_fields_are_those_of_the_instruction_calls_own_output(
        self,
    ):
        world = asked_twice(
            closing={
                "output": '{"type":"thread.started","thread_id":"another"}\n'
                '{"type":"turn.completed","usage":{"input_tokens":999,"output_tokens":99,"cached_input_tokens":9}}\n',
            }
        )
        _, got = self.run_it(world)
        group = got["executor_driver"]
        self.assertEqual(group["session_id"], SESSION)
        self.assertEqual(
            (group["tokens_in"], group["tokens_out"], group["tokens_cached"]), (120, 9, 40)
        )


class WhenTheClosingCallIsNotMade(unittest.TestCase):
    def test_a_session_id_that_is_not_the_shape_of_the_tools_ids_is_never_resumed_by(self):
        for odd in ("--last", "-h", "thread-0001", " " + SESSION, SESSION + " x", "../x"):
            with self.subTest(odd):
                events = json.dumps({"type": "thread.started", "thread_id": odd}) + "\n"
                world = asked_twice(first={"output": events})
                self.assert_not_asked(world, "no_session_id")

    def test_a_stream_that_names_more_than_one_session_is_not_resumed(self):
        other = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5c"
        for order in ((SESSION, other), (other, SESSION)):
            with self.subTest(order):
                events = "".join(
                    json.dumps({"type": "thread.started", "thread_id": i}) + "\n" for i in order
                )
                world = asked_twice(first={"output": events})
                got = self.assert_not_asked(world, "no_session_id")
                self.assertEqual(got["executor_driver"]["session_id"], "cannot tell")

    def test_the_same_session_named_twice_is_one_session(self):
        events = f'{{"type":"thread.started","thread_id":"{SESSION}"}}\n' * 2
        world = asked_twice(first={"output": events})
        scenes.run_in(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 2)

    def run_it(self, world):
        code, lines, err = scenes.run_in(world)
        self.assertEqual((code, err), (0, ""))
        receipt = scenes.outcome(world)["receipt"]
        return receipt, flat(receipt)

    def assert_not_asked(self, world, why, ending=("ended_by_itself", "none")):
        receipt, got = self.run_it(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 1)
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual(
            part,
            {"asked": False, "reason": why, "ended": None, "answer": "no_answer", "seconds": None},
        )
        self.assertEqual((got["ending"]["ending"], got["ending"]["reason"]), ending)
        self.assertEqual(got["executor"]["statement_state"], "none")  # the statement is absent
        for field in (
            "closing_sent_kept",
            "closing_standard_output_kept",
            "closing_final_message_kept",
        ):
            self.assertEqual(receipt["execution"][field]["state"], "none")
        return got

    def test_with_no_session_id_in_the_first_calls_output_nothing_starts_a_fresh_session(self):
        world = asked_twice(first={"output": '{"type":"turn.started"}\n'})
        got = self.assert_not_asked(world, "no_session_id")
        self.assertEqual(got["executor_driver"]["session_id"], "none")

    def test_a_session_id_only_the_first_calls_stream_names_is_used_not_one_from_elsewhere(self):
        world = asked_twice(first={"output": '{"type":"turn.started"}\n'})
        world.put_file("/h/thread.txt", "thread-9999")  # a name the run is never told
        self.assert_not_asked(world, "no_session_id")

    def test_a_vendor_limit_reached_in_the_instruction_call_skips_it(self):
        world = asked_twice()

        def leave():
            world.make_folder(RECORD.rpartition("/")[0])
            world.put_file(RECORD, saved("session-record-limit-reached.jsonl"))

        world.on_call("processes.start", leave, nth=1)
        self.assert_not_asked(world, "vendor_limit_reached")

    def test_an_instruction_that_passed_the_time_limit_skips_it_and_the_ending_is_the_limit(self):
        world = asked_twice(first={"times_out": True})
        self.assert_not_asked(world, "limit_passed", ("time_limit", "time_limit"))

    def test_an_instruction_stopped_from_outside_skips_it_and_the_ending_is_the_stop(self):
        world = asked_twice(first={"hangs": True})
        world.on_call("processes.poll", lambda: world.deliver("SIGTERM"), nth=1)
        self.assert_not_asked(world, "stopped", ("stopped_from_outside", "signal"))

    def test_a_failed_freeze_skips_it(self):
        world = asked_twice()
        world.the_freeze = "fails"
        receipt, got = self.run_it(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 1)
        self.assertEqual(
            receipt["execution"]["closing_part"]["value"]["reason"], "place_not_frozen"
        )
        self.assertEqual(got["ending"]["ending"], "execution_failed")

    def test_a_kind_without_a_closing_call_asks_once_as_before_and_says_so(self):
        world = asked_twice(doc=document(kind="judge"))
        world.programs[PROGRAM]["writes"][f"{AREA}/out/last-message.txt"] = saved(
            "last-message-statement.json"
        )
        receipt, got = self.run_it(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 1)
        self.assertEqual(got["execution"]["statement_asked_by"], "single_call")
        self.assertEqual(
            receipt["execution"]["closing_part"]["value"]["reason"], "kind_without_closing_call"
        )
        self.assertEqual(got["executor"]["statement_state"], "right_shape")  # the reply, as before
        self.assertEqual(got["execution"]["instruction_sent_kept"], "none")

    def test_a_driver_that_cannot_resume_asks_once_with_the_notice_and_says_so(self):
        doc = scenes.document(kind="build", statement_location="/out/statement.json")
        world = scenes.scene(doc)
        world.make_folder("/out")
        receipt, got = self.run_it(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 1)
        self.assertEqual(got["execution"]["statement_asked_by"], "single_call")
        self.assertEqual(
            receipt["execution"]["closing_part"]["value"]["reason"], "driver_cannot_resume"
        )
        self.assertEqual(got["execution"]["instruction_sent_kept"], "none")

    def test_a_plain_run_has_no_statement_and_no_closing_part_asked(self):
        world = scenes.scene()
        receipt, got = self.run_it(world)
        self.assertEqual(got["execution"]["statement_asked_by"], "none")
        self.assertEqual(
            receipt["execution"]["closing_part"]["value"]["reason"], "kind_without_closing_call"
        )
        self.assertEqual(
            sorted(world.names_in("/records")),
            [
                "inj-1.outcome.json",
                "inj-1.request.json",
                "inj-1.standard-error.kept",
                "inj-1.standard-output.kept",
            ],  # what a plain run has always kept, and no file of a second call
        )


class WhenTheClosingCallGoesWrong(unittest.TestCase):
    def run_it(self, world):
        code, lines, err = scenes.run_in(world)
        self.assertEqual((code, err), (0, ""))
        receipt = scenes.outcome(world)["receipt"]
        return receipt, flat(receipt)

    def assert_stands(self, world, ended, answer, statement, ending=("ended_by_itself", "none")):
        """The work stands: the ending is as named, the statement is as named, the part says how."""
        receipt, got = self.run_it(world)
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["asked"], part["ended"], part["answer"]), (True, ended, answer))
        self.assertIsNotNone(part["seconds"])
        self.assertEqual((got["ending"]["ending"], got["ending"]["reason"]), ending)
        self.assertEqual(got["executor"]["statement_state"], statement)
        self.assertEqual(got["execution"]["changed_nothing"], True)
        self.assertEqual(
            got["execution"]["fingerprint_before"], got["execution"]["fingerprint_after"]
        )
        self.assertTrue(world.every_child_has_ended())
        self.assertEqual([n for n in world.units if world.units[n]["ActiveState"] == "active"], [])
        return receipt, got

    def test_a_closing_call_that_fails_leaves_the_work_and_no_statement(self):
        world = asked_twice(closing={"exit_code": 1, "output": "", "error": "boom\n"})
        receipt, _ = self.assert_stands(world, "failed", "no_answer", "none")
        # its error output is kept: it is the account of why it failed
        self.assertEqual(world.text_of("/records/inj-1.closing-standard-error.kept"), "boom\n")
        self.assertEqual(receipt["execution"]["closing_final_message_kept"]["state"], "none")

    def test_a_closing_call_that_fails_after_streaming_a_reply_gives_no_statement_but_keeps_the_stream(
        self,
    ):
        world = asked_twice(closing={"exit_code": 1})
        receipt, _ = self.assert_stands(world, "failed", "no_answer", "none")
        self.assertEqual(receipt["execution"]["closing_standard_output_kept"]["state"], "value")
        self.assertEqual(receipt["execution"]["closing_final_message_kept"]["state"], "none")

    def test_a_closing_call_that_passes_its_limit_is_ended_by_the_boundary_and_the_work_stands(
        self,
    ):
        world = asked_twice(closing={"times_out": True})
        self.assert_stands(world, "limit_passed", "no_answer", "none")

    def test_a_closing_call_stopped_from_outside_ends_the_run_as_stopped_from_outside(self):
        world = asked_twice(closing={"hangs": True})
        world.on_call("processes.poll", lambda: world.deliver("SIGTERM"), nth=2)
        self.assert_stands(
            world, "stopped", "no_answer", "none", ("stopped_from_outside", "signal")
        )

    def test_a_signal_that_comes_after_the_instruction_and_before_the_closing_call_stops_the_run(
        self,
    ):
        world = asked_twice()
        world.on_call("git.freeze", lambda: world.deliver("SIGTERM"), nth=1)
        receipt, got = self.run_it(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 1)
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["reason"], "stopped")
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["reason"]), ("stopped_from_outside", "signal")
        )

    def test_a_reply_in_the_wrong_shape_is_kept_and_recorded_as_such_and_the_work_stands(self):
        world = asked_twice(
            closing={"output": closing_events("I am done and have nothing to add.")}
        )
        self.assert_stands(world, "by_itself", "wrong_shape", "wrong_shape")
        self.assertEqual(
            world.text_of("/records/inj-1.statement.kept"), "I am done and have nothing to add."
        )

    def test_a_reply_streamed_by_a_call_that_passed_its_limit_is_no_statement(self):
        world = asked_twice(closing={"times_out": True})  # its reply is in its stream, unread
        self.assert_stands(world, "limit_passed", "no_answer", "none")
        self.assertNotIn("inj-1.statement.kept", world.names_in("/records"))

    def test_a_folder_for_the_calls_files_that_cannot_be_made_means_the_call_is_not_made(self):
        world = asked_twice()
        world.on_call("processes.start", lambda: world.make_folder(WORK), nth=1)
        receipt, got = self.run_it(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 1)
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["asked"], part["reason"]), (False, "closing_folder_not_made"))
        self.assertEqual(got["executor"]["statement_state"], "none")
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")

    def test_a_reply_longer_than_the_line_limit_is_no_statement_and_is_said_to_be_unreadable(self):
        long = closing_events("x" * (2 << 20))
        world = asked_twice(closing={"output": long})
        receipt, got = self.run_it(world)
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["ended"], part["answer"]), ("by_itself", "unreadable"))
        self.assertEqual(got["executor"]["statement_state"], "none")

    def test_the_longest_statement_the_stream_can_carry_is_read_whole(self):
        statement = json.loads(saved("last-message-statement.json"))
        statement["summary"] = "y" * (900 * 1024)
        text = json.dumps(statement)
        world = asked_twice(closing={"output": closing_events(text)})
        _, got = self.run_it(world)
        self.assertEqual(got["executor"]["statement_state"], "right_shape")
        self.assertEqual(world.text_of("/records/inj-1.statement.kept"), text)

    def test_a_closing_call_that_replies_with_nothing_has_no_statement(self):
        world = asked_twice(closing={"output": closing_events(None)})
        self.assert_stands(world, "by_itself", "no_answer", "none")

    def test_a_closing_call_whose_box_was_not_seen_empty_is_a_stop_that_is_not_confirmed(self):
        world = asked_twice()

        def break_the_looking():
            world.will_raise("boundary.show", OSError("injected"), nth=None)

        world.on_call("processes.start", break_the_looking, nth=2)
        receipt, got = self.run_it(world)
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["ended"], part["answer"]), ("failed", "no_answer"))
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["reason"]),
            ("execution_failed", "stop_not_confirmed"),
        )
        self.assertEqual(got["executor"]["statement_state"], "none")

    def test_an_instruction_that_failed_by_itself_is_still_followed_by_the_closing_call(self):
        world = asked_twice(first={"exit_code": 3})
        receipt, got = self.run_it(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 2)
        self.assertEqual(receipt["execution"]["instruction_part"]["value"]["ended"], "failed")
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["answer"], "right_shape")
        self.assertEqual(got["executor"]["statement_state"], "right_shape")
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")

    def test_a_start_that_raises_is_a_failed_closing_call_and_the_work_stands(self):
        world = asked_twice()
        world.will_raise("processes.start", OSError("injected"), nth=2)
        receipt, got = self.run_it(world)
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["asked"], part["ended"]), (True, "failed"))
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")


if __name__ == "__main__":
    unittest.main()
