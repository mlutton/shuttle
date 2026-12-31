"""By value, on the simulated world: a run of a kind that takes a setup call and a closing call, on
a driver that resumes a session, asks the session three times (the setup call, the instruction and
the closing call); the setup call can end the run before the instruction, and each way the closing
call can fail leaves the work standing with the ending the table gives. The tool is a registered
name in the simulated world; each start of it is given its own behaviour (`program_next`, and for
the setup call `responds`, which answers by the values the setup text names). Nothing here starts
a process.
"""

import hashlib
import importlib
import json
import os
import re
import sys
import unittest

from shuttle.core import exit_codes
from shuttle.core.shapes import LimitPassed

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


def document(kind="statement_in_closing_call", **extra):
    return scenes.document(
        **{
            "executor": {"name": PROGRAM, "settings": {"model": "example-model"}},
            "network": "off",
            "changes_to_place": "allowed",
            "kind": kind,
            "instruction": INSTRUCTION,
            "statement_location": LOCATION,
            "instruction_hash": hashlib.sha256(INSTRUCTION.encode()).hexdigest(),
            **extra,
        }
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


def setup_events(prompt, world, options):
    """What a tool that did the setup call as asked streams: the session, the command (as the real
    tool runs one, through a shell), a reply with the reference's value, and the end of its turn.
    `options` bend one thing at a time."""
    command = re.search(r"Run this command and give its output exactly: (.+)", prompt)
    reference = re.search(r"Read the file at (\S+) and give its first line exactly", prompt)
    value = world.text_of(reference.group(1)).splitlines()[0] if reference else ""
    answer = {
        "restatement": "I restate the rules and wait.",
        "check_results": {
            "run_command": "done",
            "read_reference": "wrong" if options.get("reference") == "wrong" else value,
            "write_file": "done",
        },
    }
    if options.get("shape") == "wrong":
        del answer["restatement"]
    reply = json.dumps(answer)
    if options.get("shape") == "not json":
        reply = "I am ready."
    ids = options.get("session", [SESSION])
    lines = [{"type": "thread.started", "thread_id": i} for i in ids]
    lines.append({"type": "turn.started"})
    if command and not options.get("skip_command"):
        said = command.group(1)
        lines.append(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_1",
                    "type": "command_execution",
                    "command": f"/bin/bash -lc '{said}'",
                    "aggregated_output": options.get("printed", said.removeprefix("echo ") + "\n"),
                    "exit_code": options.get("command_exit", 0),
                    "status": "completed",
                },
            }
        )
    lines.append(
        {"type": "item.completed", "item": {"id": "item_2", "type": "agent_message", "text": reply}}
    )
    lines.append({"type": "turn.completed", "usage": {"input_tokens": 50, "output_tokens": 5}})
    return "".join(json.dumps(line) + "\n" for line in lines)


def setup_answers(world, options):
    """The setup call's `responds` function: it does what the text asks, bent by `options`."""

    def responds(prompt, argv):
        made = {}
        wanted = re.search(
            r"Create a file named (\S+) directly in the place \(the folder you start in\) "
            r"holding exactly this text: (\S+)",
            prompt,
        )
        where = f"{scenes.PLACE}/{wanted.group(1)}" if wanted else None
        kind = options.get("write", "right")
        if where and kind == "link":
            world.put_link(where, "/outside/keep.txt")
        elif where and kind == "folder":
            world.make_folder(where)
        elif where and kind != "none":
            made[where] = "other\n" if kind == "wrong" else wanted.group(2) + "\n"
        if options.get("change_place"):
            made[f"{scenes.PLACE}/left-behind.txt"] = "left by the setup call\n"
        made.update(options.get("extra_writes", {}))
        return {"output": setup_events(prompt, world, options), "writes": made}

    return responds


SETUP_OPTIONS = (
    "reference",
    "shape",
    "session",
    "skip_command",
    "printed",
    "command_exit",
    "write",
    "change_place",
    "extra_writes",
)


def asked_thrice(setup=None, first=None, closing=None, doc=None):
    """A world in which the tool's first start is the setup call, which does as it was asked
    (bent by the options in `setup`, anything else in it is how that start ends), its second the
    instruction (as `first` says: its stream and how it ends) and its third the closing call (as
    `closing` says: by default, a right-shaped statement)."""
    world = scenes.scene(doc or document())
    world.variables.update({"HOME": "/h", "PATH": "/bin"})
    for folder in ("/out", "/h/.codex"):
        world.make_folder(folder)
    world.put_file("/h/.codex/config.toml", "made-up settings\n")
    world.put_file(LOGIN, "NOT-A-LOGIN-just-a-stand-in\n")
    options = {k: v for k, v in (setup or {}).items() if k in SETUP_OPTIONS}
    behaviour = {k: v for k, v in (setup or {}).items() if k not in SETUP_OPTIONS}
    world.program(PROGRAM, responds=setup_answers(world, options), **behaviour)
    instruction = {"output": saved("events-finished.jsonl")}
    instruction.update(first or {})
    world.program_next(PROGRAM, **instruction)
    answer = {"output": closing_events(saved("last-message-statement.json"))}
    answer.update(closing or {})
    world.program_next(PROGRAM, **answer)
    return world


class HookNamesForTheSetupComparison(unittest.TestCase):
    def test_failure_of_either_listing_leaves_the_place_uncompared(self):
        for nth in (1, 2):
            for error in (OSError, LimitPassed):
                with self.subTest(nth=nth, error=error):
                    world = asked_thrice()
                    world.places[scenes.PLACE]["git_folders"] = [
                        "/repo/.git/worktrees/place",
                        "/repo/.git",
                    ]
                    world.will_raise("git.configured_hooks", error("listing"), nth=nth)
                    scenes.run_in(world)
                    receipt = flat(scenes.outcome(world)["receipt"])
                    self.assertEqual(receipt["ending"]["reason"], "place_not_compared_after_setup")
                    self.assertEqual(world.calls("git.freeze"), [])
                    self.assertEqual(world.refs, {})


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
        world = asked_thrice()
        receipt, got = self.run_it(world)
        starts = self.starts_of_the_tool(world)
        self.assertEqual(len(starts), 3)
        setup, first, second = (self.tool_argv(argv) for argv in starts)
        self.assertNotIn("resume", setup)
        self.assertEqual(first[-3:], ["resume", SESSION, "-"])  # the instruction resumes it too
        self.assertEqual(second[-3:], ["resume", SESSION, "-"])
        self.assertEqual(second[second.index("-s") + 1], "read-only")
        self.assertEqual(first[first.index("-s") + 1], "workspace-write")
        self.assertEqual(setup[setup.index("-s") + 1], "workspace-write")
        for argv in (setup, first, second):  # no file for the tool's final message, no schema
            self.assertNotIn("-o", argv)
            self.assertNotIn("--output-schema", argv)
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")
        self.assertEqual(got["execution"]["statement_asked_by"], "closing_call")
        self.assertEqual(got["executor"]["statement_state"], "right_shape")
        self.assertNotIn("claim", got["executor"])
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
        world = asked_thrice()
        self.run_it(world)
        order = [op for op, _, _ in world.log]
        second_start = [i for i, op in enumerate(order) if op == "processes.start"][-1]
        freeze = len(order) - 1 - order[::-1].index("git.freeze")  # the closing freeze is the last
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
                "sent-record.txt",  # the setup text, from a copy the call is never handed
                "sent-record.txt",  # the instruction, likewise, before the call starts
                "events.jsonl",  # the instruction call's own files, in Shuttle's own folder
                "standard-error.txt",
                "reply.json",
                "sent-record.txt",  # the closing text, likewise
            ],
        )
        self.assertEqual(
            [name.rpartition("/")[0] for name in before][2:5],
            ["/records/inj-1.instruction-work"] * 3,
        )

    def test_the_closing_box_shows_the_place_read_only_and_the_area_writable(self):
        world = asked_thrice()
        self.run_it(world)
        setup, first, second = self.starts_of_the_tool(world)
        place = scenes.PLACE

        def binds(argv, how):
            return [
                argv[i + 1] for i, a in enumerate(argv) if a == how and argv[i + 1] == argv[i + 2]
            ]

        self.assertIn(place, binds(setup, "--bind"))
        self.assertIn(place, binds(first, "--bind"))
        self.assertIn(place, binds(second, "--ro-bind"))
        self.assertNotIn(place, binds(second, "--bind"))
        self.assertIn(AREA, binds(second, "--bind"))

    def test_the_closing_call_has_its_own_scope_and_limit_and_nothing_is_left_running(self):
        world = asked_thrice()
        self.run_it(world)
        setup, first, second = self.starts_of_the_tool(world)
        units = [
            next(p for p in argv if p.startswith("--unit=")) for argv in (setup, first, second)
        ]
        self.assertTrue(units[0].startswith("--unit=shuttle-setup-"))
        self.assertTrue(units[1].startswith("--unit=shuttle-run-"))
        self.assertTrue(units[2].startswith("--unit=shuttle-closing-"))
        self.assertIn("RuntimeMaxSec=30000000us", setup)  # the run's own limit, the whole of it
        self.assertIn("RuntimeMaxSec=60000000us", second)
        self.assertTrue(world.every_child_has_ended())

    def test_the_instruction_is_the_callers_alone_and_the_closing_text_has_nothing_of_the_callers(
        self,
    ):
        world = asked_thrice()
        self.run_it(world)
        sent = world.text_of("/records/inj-1.instruction-sent.kept")
        self.assertEqual(sent, INSTRUCTION)  # the caller's bytes and nothing else
        self.assertEqual(world.children[1].input, INSTRUCTION.encode())
        opening = world.text_of("/records/inj-1.setup-sent.kept")
        self.assertNotIn(INSTRUCTION, opening)
        for word in ("closing", "statement", "report", "evidence"):
            self.assertIsNone(re.search(rf"\b{word}\b", opening.lower()), word)
        closing = world.text_of("/records/inj-1.closing-sent.kept")
        self.assertIn("No more work is wanted", closing)
        self.assertNotIn(INSTRUCTION, closing)

    def test_each_call_keeps_its_sent_text_event_stream_error_output_and_reply_with_hashes(self):
        world = asked_thrice(
            setup={"error": "setup warning\n"},
            first={"error": "first warning\n"},
            closing={
                "output": closing_events(saved("last-message-statement.json")),
                "error": "closing warning\n",
            },
        )
        receipt, _ = self.run_it(world)
        execution = receipt["execution"]
        kept = {
            "setup_sent_kept": ("setup-sent", None),
            "setup_standard_error_kept": ("setup-standard-error", "setup warning\n"),
            "instruction_sent_kept": ("instruction-sent", INSTRUCTION),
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

    def test_the_session_id_is_the_instruction_calls_and_the_token_fields_the_closing_calls_total(
        self,
    ):
        world = asked_thrice(
            closing={
                "output": '{"type":"thread.started","thread_id":"another"}\n'
                '{"type":"turn.completed","usage":{"input_tokens":999,"output_tokens":99,"cached_input_tokens":9}}\n',
            }
        )
        _, got = self.run_it(world)
        group = got["executor_driver"]
        self.assertEqual(group["session_id"], SESSION)
        # the session's total is the closing call's; its cached count (9) is below the instruction
        # call's (40), a total that went down, so that one cannot be told
        self.assertEqual(
            (group["tokens_in"], group["tokens_out"], group["tokens_cached"]),
            (999, 99, "cannot tell"),
        )


class ListingTheClosingCommit(unittest.TestCase):
    def changed_place(self):
        return scenes.scene(writes={f"{scenes.PLACE}/written": "new\n"})

    def run_it(self, world):
        code, _, err = scenes.run_in(world)
        receipt = scenes.outcome(world)["receipt"]
        self.assertEqual((code, err), (exit_codes.of_receipt(receipt), ""))
        return flat(receipt)

    def test_a_failed_listing_fails_the_freeze_and_gives_no_fingerprint(self):
        world = self.changed_place()
        world.will_raise("git.commit_paths", OSError("cannot read the commit"))
        got = self.run_it(world)
        ending = got["ending"]
        self.assertEqual(
            (ending["ending"], ending["reason"], ending["failed_step"]),
            ("execution_failed", "closing_freeze_failed", "closing_freeze"),
        )
        self.assertIn("commit could not be listed", ending["reason_text"])
        self.assertEqual(got["execution"]["fingerprint_after"], "cannot tell")
        self.assertEqual(got["execution"]["closing_reference"], "cannot tell")

    def test_the_opening_commit_needs_no_listing_unchanged_behaviour(self):
        world = scenes.scene()
        world.will_raise("git.commit_paths", OSError("cannot read the commit"))
        got = self.run_it(world)
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")
        run = got["execution"]
        self.assertEqual(run["fingerprint_after"], run["fingerprint_before"])
        self.assertEqual(world.calls("git.commit_paths"), [])

    def test_only_a_successful_changed_freeze_is_listed_after_its_scope_ends(self):
        failed = self.changed_place()
        failed.the_freeze = "fails"
        self.assertEqual(self.run_it(failed)["ending"]["reason"], "closing_freeze_failed")
        self.assertEqual(failed.calls("git.commit_paths"), [])

        good = self.changed_place()
        got = self.run_it(good)
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")
        listing = good.calls("git.commit_paths")
        self.assertEqual(len(listing), 1)
        (_, environment, commit), _ = listing[0]
        self.assertEqual(commit, got["execution"]["fingerprint_after"])
        self.assertEqual(environment["GIT_WORK_TREE"], scenes.PLACE)
        freeze_command = good.calls("git.freeze")[0][0][0]
        unit = next(
            arg.removeprefix("--unit=") for arg in freeze_command if arg.startswith("--unit=")
        )
        unit += ".scope"
        listing_position = next(
            i for i, (op, _, _) in enumerate(good.log) if op == "git.commit_paths"
        )
        before_listing = [
            op for op, args, _ in good.log[:listing_position] if args and args[0] == unit
        ]
        self.assertIn("boundary.show", before_listing[before_listing.index("boundary.stop") + 1 :])


class WhenTheClosingCallIsNotMade(unittest.TestCase):
    def run_it(self, world):
        code, lines, err = scenes.run_in(world)
        receipt = scenes.outcome(world)["receipt"]
        self.assertEqual((code, err), (exit_codes.of_receipt(receipt), ""))
        return receipt, flat(receipt)

    def assert_not_asked(self, world, why, ending=("ended_by_itself", "none")):
        receipt, got = self.run_it(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 2)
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

    def test_the_instructions_own_stream_naming_no_session_changes_nothing_for_the_closing_call(
        self,
    ):
        world = asked_thrice(first={"output": '{"type":"turn.started"}\n'})
        receipt, got = self.run_it(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 3)
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["asked"], True)
        argv = [a for a, _ in world.started if "bwrap" in a][2]
        self.assertEqual(argv[-3:], ["resume", SESSION, "-"])  # the setup call's id, no other

    def test_a_vendor_limit_reached_in_the_instruction_call_skips_it(self):
        world = asked_thrice()

        def leave():
            world.make_folder(RECORD.rpartition("/")[0])
            world.put_file(RECORD, saved("session-record-limit-reached.jsonl"))

        world.on_call("processes.start", leave, nth=1)
        self.assert_not_asked(world, "vendor_limit_reached")

    def test_an_instruction_that_passed_the_time_limit_skips_it_and_the_ending_is_the_limit(self):
        world = asked_thrice(first={"times_out": True})
        self.assert_not_asked(world, "limit_passed", ("time_limit", "time_limit"))

    def test_an_instruction_stopped_from_outside_skips_it_and_the_ending_is_the_stop(self):
        world = asked_thrice(first={"hangs": True})
        world.on_call("processes.poll", lambda: world.deliver("SIGTERM"), nth=2)
        self.assert_not_asked(world, "stopped", ("stopped_from_outside", "signal"))

    def test_a_failed_freeze_skips_it(self):
        world = asked_thrice()
        world.on_call("git.freeze", lambda: setattr(world, "the_freeze", "fails"), nth=2)
        receipt, got = self.run_it(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 2)
        self.assertEqual(
            receipt["execution"]["closing_part"]["value"]["reason"], "place_not_frozen"
        )
        self.assertEqual(got["ending"]["ending"], "execution_failed")

    def test_a_kind_without_a_closing_call_asks_once_as_before_and_says_so(self):
        world = asked_thrice(doc=document(kind="statement_in_notice"))
        world.next_starts[PROGRAM].clear()  # one start only: no setup call, no closing call
        world.program(
            PROGRAM,
            output=saved("events-finished.jsonl"),
            writes={f"{AREA}/out/last-message.txt": saved("last-message-statement.json")},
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
        doc = scenes.document(
            kind="statement_in_closing_call", statement_location="/out/statement.json"
        )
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
        receipt = scenes.outcome(world)["receipt"]
        self.assertEqual((code, err), (exit_codes.of_receipt(receipt), ""))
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
        world = asked_thrice(closing={"exit_code": 1, "output": "", "error": "boom\n"})
        receipt, _ = self.assert_stands(world, "failed", "no_answer", "none")
        # its error output is kept: it is the account of why it failed
        self.assertEqual(world.text_of("/records/inj-1.closing-standard-error.kept"), "boom\n")
        self.assertEqual(receipt["execution"]["closing_final_message_kept"]["state"], "none")

    def test_a_closing_call_that_fails_after_streaming_a_reply_gives_no_statement_but_keeps_the_stream(
        self,
    ):
        world = asked_thrice(closing={"exit_code": 1})
        receipt, _ = self.assert_stands(world, "failed", "no_answer", "none")
        self.assertEqual(receipt["execution"]["closing_standard_output_kept"]["state"], "value")
        self.assertEqual(receipt["execution"]["closing_final_message_kept"]["state"], "none")

    def test_a_closing_call_that_passes_its_limit_is_ended_by_the_boundary_and_the_work_stands(
        self,
    ):
        world = asked_thrice(closing={"times_out": True})
        self.assert_stands(world, "limit_passed", "no_answer", "none")

    def test_a_closing_call_stopped_from_outside_ends_the_run_as_stopped_from_outside(self):
        world = asked_thrice(closing={"hangs": True})
        world.on_call("processes.poll", lambda: world.deliver("SIGTERM"), nth=3)
        self.assert_stands(
            world, "stopped", "cannot tell", "cannot tell", ("stopped_from_outside", "signal")
        )

    def test_a_signal_that_comes_after_the_instruction_and_before_the_closing_call_stops_the_run(
        self,
    ):
        world = asked_thrice()
        world.on_call("git.freeze", lambda: world.deliver("SIGTERM"), nth=2)
        receipt, got = self.run_it(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 2)
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["reason"], "stopped")
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["reason"]), ("stopped_from_outside", "signal")
        )

    def test_a_signal_before_delivery_sends_the_work_to_the_request_id_branch_not_the_named_one(
        self,
    ):
        world = asked_thrice(doc=document(destination={"kind": "branch", "branch": "work"}))
        head = world.make_place(scenes.PLACE, {"README": "x\n"})
        world.point_branch_at(scenes.PLACE, "work", head)

        def changed_and_stopped():
            world.put_file(f"{scenes.PLACE}/made.txt", "made")
            world.deliver("SIGTERM")

        world.on_call("git.freeze", changed_and_stopped, nth=2)
        receipt, got = self.run_it(world)
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["reason"]), ("stopped_from_outside", "signal")
        )
        self.assertEqual(
            [call[0][2] for call in world.calls("git.update_ref")], ["refs/heads/shuttle/inj-1"]
        )
        self.assertEqual(world.places[scenes.PLACE]["refs"]["work"], head)
        self.assertEqual(
            (got["execution"]["delivery_branch"], got["execution"]["delivery_branch_reason"]),
            ("shuttle/inj-1", "ending_not_ended_by_itself"),
        )

    def test_a_signal_during_the_delivery_write_leaves_the_named_branch_written_and_the_run_stopped(
        self,
    ):
        world = asked_thrice(doc=document(destination={"kind": "branch", "branch": "work"}))
        head = world.make_place(scenes.PLACE, {"README": "x\n"})
        world.point_branch_at(scenes.PLACE, "work", head)
        world.on_call("git.freeze", lambda: world.put_file(f"{scenes.PLACE}/made.txt", "m"), nth=2)
        world.on_call("git.update_ref", lambda: world.deliver("SIGTERM"), nth=1)
        receipt, got = self.run_it(world)
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["reason"]), ("stopped_from_outside", "signal")
        )
        self.assertEqual(got["execution"]["delivery_branch"], "work")
        self.assertEqual(got["execution"]["delivery_branch_reason"], "asked_branch")

    def test_a_reply_in_the_wrong_shape_is_kept_and_recorded_as_such_and_the_work_stands(self):
        world = asked_thrice(
            closing={"output": closing_events("I am done and have nothing to add.")}
        )
        self.assert_stands(world, "by_itself", "wrong_shape", "wrong_shape")
        self.assertEqual(
            world.text_of("/records/inj-1.statement.kept"), "I am done and have nothing to add."
        )

    def test_a_reply_streamed_by_a_call_that_passed_its_limit_is_no_statement(self):
        world = asked_thrice(closing={"times_out": True})  # its reply is in its stream, unread
        self.assert_stands(world, "limit_passed", "no_answer", "none")
        self.assertNotIn("inj-1.statement.kept", world.names_in("/records"))

    def test_a_folder_for_the_calls_files_that_cannot_be_made_means_the_call_is_not_made(self):
        world = asked_thrice()
        world.on_call("processes.start", lambda: world.make_folder(WORK), nth=2)
        receipt, got = self.run_it(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 2)
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["asked"], part["reason"]), (False, "closing_folder_not_made"))
        self.assertEqual(got["executor"]["statement_state"], "none")
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")

    def test_a_reply_longer_than_the_line_limit_is_no_statement_and_is_said_to_be_unreadable(self):
        long = closing_events("x" * (2 << 20))
        world = asked_thrice(closing={"output": long})
        receipt, got = self.run_it(world)
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["ended"], part["answer"]), ("by_itself", "unreadable"))
        self.assertEqual(got["executor"]["statement_state"], "cannot tell")

    def test_the_longest_statement_the_stream_can_carry_is_read_whole(self):
        statement = json.loads(saved("last-message-statement.json"))
        statement["summary"] = "y" * (900 * 1024)
        text = json.dumps(statement)
        world = asked_thrice(closing={"output": closing_events(text)})
        _, got = self.run_it(world)
        self.assertEqual(got["executor"]["statement_state"], "right_shape")
        self.assertEqual(world.text_of("/records/inj-1.statement.kept"), text)

    def test_a_closing_call_that_replies_with_nothing_has_no_statement(self):
        world = asked_thrice(closing={"output": closing_events(None)})
        self.assert_stands(world, "by_itself", "no_answer", "none")

    def test_a_closing_call_whose_box_was_not_seen_empty_is_a_stop_that_is_not_confirmed(self):
        world = asked_thrice()

        def break_the_looking():
            world.will_raise("boundary.show", OSError("injected"), nth=None)

        world.on_call("processes.start", break_the_looking, nth=3)
        receipt, got = self.run_it(world)
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["ended"], part["answer"]), ("cannot tell", "cannot tell"))
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["reason"]),
            ("execution_failed", "stop_not_confirmed"),
        )
        self.assertEqual(got["executor"]["statement_state"], "cannot tell")

    def test_an_instruction_that_failed_by_itself_is_still_followed_by_the_closing_call(self):
        world = asked_thrice(first={"exit_code": 3})
        receipt, got = self.run_it(world)
        self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 3)
        self.assertEqual(receipt["execution"]["instruction_part"]["value"]["ended"], "failed")
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["answer"], "right_shape")
        self.assertEqual(got["executor"]["statement_state"], "right_shape")
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")

    def test_a_start_that_raises_is_a_failed_closing_call_and_the_work_stands(self):
        world = asked_thrice()
        world.will_raise("processes.start", OSError("injected"), nth=3)
        receipt, got = self.run_it(world)
        part = receipt["execution"]["closing_part"]["value"]
        self.assertEqual((part["asked"], part["ended"]), (True, "cannot tell"))
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")


class WhenTheInstructionReplyCannotBeRead(unittest.TestCase):
    """In a run of three calls the instruction call's reply is read from its event stream and
    written to a file in Shuttle's private folder; when that could not be done the record says it
    cannot tell, and a whole stream that holds no reply says there was none."""

    ASKS = json.dumps(
        {"type": "item.completed", "item": {"type": "agent_message", "text": "Why? Done."}}
    )

    def stream(self, *lines):
        return "".join(json.dumps(line) + "\n" for line in lines)

    def written_by_the_run(self, world):
        calls = [args[0] for op, args, _ in world.log if op == "files.write_new"]
        return [
            n
            for n, name in enumerate(calls, 1)
            if name.endswith("-work/reply.json") and "instruction" in name
        ]

    def the_instruction_replys_write(self):
        return self.written_by_the_run(self.run_clean(asked_thrice()))[0]

    def run_clean(self, world):
        scenes.run_in(world)
        return world

    def answers(self, world, code=0):
        got, _, err = scenes.run_in(world)
        self.assertEqual((got, err), (code, ""))
        receipt = scenes.outcome(world)["receipt"]
        execution = receipt["execution"]
        kept = execution["final_message_kept"]
        return (
            execution["instruction_part"]["value"]["answer"],
            kept if isinstance(kept, str) else kept["state"],
            flat(receipt)["executor_driver"]["waiting_question"],
        )

    def asks_with(self, text):
        event = {"type": "item.completed", "item": {"type": "agent_message", "text": text}}
        return asked_thrice(first={"output": self.stream(event, {"type": "turn.completed"})})

    def test_a_reply_that_cannot_be_written_is_not_known_and_nothing_is_kept(self):
        nth = self.the_instruction_replys_write()
        world = asked_thrice()
        world.will_raise("files.write_new", OSError("injected"), nth=nth)
        self.assertEqual(self.answers(world)[:2], ("cannot tell", "cannot tell"))

    def test_a_reply_written_half_way_is_not_known_and_the_half_is_not_kept_or_given_to_the_driver(
        self,
    ):
        nth = self.the_instruction_replys_write()
        world = self.asks_with("Why? Done.")
        world.will_stop_half_way("files.write_new", nth=nth)
        answer, kept, question = self.answers(world)
        self.assertEqual((answer, kept), ("cannot tell", "cannot tell"))
        self.assertEqual(question, "cannot tell")

    def test_a_call_whose_box_was_not_seen_empty_has_no_reply_looked_for(self):
        world = asked_thrice()

        def break_the_looking():
            world.will_raise("boundary.show", OSError("injected"), nth=None)

        world.on_call("processes.start", break_the_looking, nth=2)
        self.assertEqual(self.answers(world, code=2)[:2], ("cannot tell", "cannot tell"))

    def test_a_whole_stream_with_no_completed_turn_still_reads_no_answer_and_none_pinned(self):
        world = asked_thrice(first={"output": self.stream({"type": "thread.started"})})
        self.assertEqual(self.answers(world)[:2], ("no_answer", "none"))

    def test_a_whole_stream_with_a_reply_still_reads_answered_and_the_message_kept_pinned(self):
        answer, kept, question = self.answers(self.asks_with("Done."))
        self.assertEqual((answer, kept), ("answered", "value"))
        self.assertEqual(question, "none")

    def test_a_reply_over_the_line_limit_cannot_be_told(self):
        world = self.asks_with("x" * (2 << 20))
        self.assertEqual(self.answers(world)[:2], ("cannot tell", "cannot tell"))


class WhenTheSetupCallEndsTheRun(unittest.TestCase):
    """Each way the setup call can end the run before the instruction, on the simulated world."""

    def run_it(self, world):
        code, lines, err = scenes.run_in(world)
        receipt = scenes.outcome(world)["receipt"]
        self.assertEqual((code, err), (exit_codes.of_receipt(receipt), ""))
        return receipt, flat(receipt)

    def starts(self, world):
        return len([a for a, _ in world.started if "bwrap" in a])

    def ended_at_setup(self, world, reason, ending="could_not_start", step="setup_call"):
        receipt, got = self.run_it(world)
        self.assertEqual(self.starts(world), 1)  # the instruction was never sent
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["reason"], got["ending"]["failed_step"]),
            (ending, reason, step),
        )
        self.assertEqual(receipt["execution"]["instruction_part"]["state"], "none")
        self.assertEqual(receipt["execution"]["closing_part"]["state"], "none")
        self.assertEqual(got["executor"]["statement_state"], "none")
        self.assertTrue(world.every_child_has_ended())
        self.assertEqual(world.held, set())
        return receipt, got

    def test_an_ordinary_setup_call_leaves_the_place_as_it_was_and_the_run_goes_on(self):
        world = asked_thrice()
        receipt, got = self.run_it(world)
        part = receipt["execution"]["setup_part"]["value"]
        self.assertEqual(
            {k: part[k] for k in ("asked", "reason", "ended", "answer")},
            {"asked": True, "reason": None, "ended": "by_itself", "answer": "right_shape"},
        )
        self.assertEqual(
            part["checks"],
            {"run_command": "passed", "read_reference": "passed", "write_file": "passed"},
        )
        self.assertEqual(self.starts(world), 3)
        self.assertEqual(got["execution"]["changed_nothing"], True)
        self.assertEqual(world.names_in(scenes.PLACE), ["README"])
        # exactly one removal in the place, through the handle taken before the call
        removals = world.calls("files.remove_in_held")
        self.assertEqual(len(removals), 1)
        self.assertEqual(removals[0][0][0], scenes.PLACE)
        self.assertEqual(world.held, set())

    def test_the_only_removals_are_that_one_name_and_shuttles_own_folders(self):
        world = asked_thrice()
        self.run_it(world)
        for operation in ("files.remove", "files.remove_tree"):
            for args, _ in world.calls(operation):
                self.assertFalse(
                    args[0] == scenes.PLACE or args[0].startswith(scenes.PLACE + "/"),
                    (operation, args),
                )
        removed = {args[0] for args, _ in world.calls("files.remove_tree")}
        self.assertIn(AREA, removed)
        self.assertLessEqual(
            removed - {AREA},
            {f"/records/inj-1.{n}-work" for n in ("setup", "instruction", "closing")},
        )

    def test_the_reading_check_file_is_made_before_any_executor_and_never_touched_after(self):
        world = asked_thrice()
        self.run_it(world)
        order = [(op, args) for op, args, _ in world.log]
        made = [
            i
            for i, (op, args) in enumerate(order)
            if op == "files.write_new" and args[0].endswith("shuttle-read-check.txt")
        ]
        first_start = [i for i, (op, _) in enumerate(order) if op == "processes.start"][0]
        self.assertEqual(len(made), 1)
        self.assertLess(made[0], first_start)
        for op, args in order[first_start:]:
            if args and isinstance(args[0], str) and args[0].endswith("shuttle-read-check.txt"):
                self.assertIn(op, ("files.look_at",), (op, args))  # never written or removed

    def test_nothing_is_written_in_the_run_area_after_the_first_executor_has_run_there(self):
        world = asked_thrice()
        self.run_it(world)
        order = [(op, args) for op, args, _ in world.log]
        first_start = [i for i, (op, _) in enumerate(order) if op == "processes.start"][0]
        writes = (
            "files.write_new",
            "files.make_private_folder",
            "files.make_folders",
            "files.copy",
            "files.link",
            "files.remove",
            "files.copy_path",
            "files.make_writable",
        )
        for op, args in order[first_start:]:
            if op in writes:
                self.assertFalse(
                    str(
                        args[-1]
                        if op in ("files.copy", "files.copy_path", "files.link")
                        else args[0]
                    ).startswith(AREA + "/"),
                    (op, args),
                )

    def test_each_check_that_fails_ends_the_run_before_the_instruction_naming_the_check(self):
        rows = [
            ("run_command", {"skip_command": True}),
            ("run_command", {"command_exit": 1}),
            ("run_command", {"printed": "something else\n"}),
            ("read_reference", {"reference": "wrong"}),
            ("read_reference", {"shape": "not json"}),
            ("write_file", {"write": "none"}),
            ("write_file", {"write": "wrong"}),
        ]
        for check, options in rows:
            with self.subTest(check=check, options=options):
                world = asked_thrice(setup=options)
                receipt, got = self.ended_at_setup(world, f"readiness_{check}_failed")
                self.assertIn(check, got["ending"]["reason_text"])
                self.assertEqual(
                    receipt["execution"]["setup_part"]["value"]["checks"][check], "failed"
                )
                self.assertEqual(world.names_in(scenes.PLACE), ["README"])  # a file made is removed

    def test_a_reply_in_the_wrong_shape_is_recorded_and_the_run_goes_on(self):
        world = asked_thrice(setup={"shape": "wrong"})
        receipt, got = self.run_it(world)
        self.assertEqual(self.starts(world), 3)
        self.assertEqual(receipt["execution"]["setup_part"]["value"]["answer"], "wrong_shape")
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")
        self.assertEqual(got["executor"]["statement_state"], "right_shape")
        self.assertEqual(receipt["execution"]["setup_final_message_kept"]["state"], "value")

    def test_a_reply_that_is_not_json_is_a_wrong_shape_and_gives_no_value_for_the_reference(self):
        world = asked_thrice(setup={"shape": "not json"})
        receipt, _ = self.ended_at_setup(world, "readiness_read_reference_failed")
        self.assertEqual(receipt["execution"]["setup_part"]["value"]["answer"], "wrong_shape")
        self.assertEqual(
            world.text_of("/records/inj-1.setup-final-message.kept"), "I am ready."
        )  # kept as it came

    def test_no_session_id_from_the_setup_call_ends_the_run_and_nothing_starts_a_fresh_session(
        self,
    ):
        for label, ids in (
            ("none", []),
            ("an option", ["--last"]),
            ("a help option", ["-h"]),
            ("not an id", ["thread-0001"]),
            ("spaces", [" " + SESSION]),
            ("two", [SESSION, "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5c"]),
        ):
            with self.subTest(label):
                world = asked_thrice(setup={"session": ids})
                self.ended_at_setup(world, "no_session_id_from_setup")

    def test_the_limit_passing_during_the_setup_call_ends_the_run_before_the_instruction(self):
        world = asked_thrice(setup={"times_out": True})
        receipt, got = self.ended_at_setup(world, "setup_limit_passed")
        self.assertEqual(receipt["execution"]["setup_part"]["value"]["ended"], "limit_passed")
        self.assertIn("limit", got["ending"]["reason_text"])

    def test_a_place_that_differs_after_the_clean_up_ends_the_run_and_only_the_one_name_is_removed(
        self,
    ):
        world = asked_thrice(setup={"change_place": True})
        receipt, got = self.ended_at_setup(world, "place_changed_by_setup")
        self.assertEqual(world.names_in(scenes.PLACE), ["README", "left-behind.txt"])
        self.assertEqual(len(world.calls("files.remove_in_held")), 1)
        self.assertEqual(
            receipt["execution"]["setup_part"]["value"]["checks"]["write_file"], "passed"
        )

    def test_a_failed_check_does_not_hide_a_change_the_call_made_in_the_place(self):
        world = asked_thrice(setup={"skip_command": True, "change_place": True})
        receipt, got = self.ended_at_setup(world, "readiness_run_command_failed")
        execution = got["execution"]
        self.assertIs(execution["changed_nothing"], False)
        self.assertEqual(execution["files_added"], 1)
        self.assertEqual(world.names_in(scenes.PLACE), ["README", "left-behind.txt"])

    def test_the_limit_passing_still_compares_the_place_and_says_what_was_found(self):
        world = asked_thrice(setup={"times_out": True})
        _, got = self.ended_at_setup(world, "setup_limit_passed")
        self.assertIs(got["execution"]["changed_nothing"], True)
        self.assertNotEqual(got["execution"]["fingerprint_after"], "none")

    def test_a_launch_that_fails_after_a_good_setup_call_carries_the_setup_comparison(self):
        world = asked_thrice()
        world.will_raise("processes.start", OSError("injected"), nth=2)
        receipt, got = self.run_it(world)
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["failed_step"]), ("could_not_start", "launch")
        )
        execution = got["execution"]
        self.assertIs(execution["changed_nothing"], True)
        self.assertEqual(execution["fingerprint_after"], execution["fingerprint_before"])
        self.assertEqual(receipt["execution"]["instruction_part"]["state"], "none")

    def test_a_comparison_that_cannot_be_made_reads_cannot_tell_and_the_reason_stays_the_check(
        self,
    ):
        world = asked_thrice(setup={"skip_command": True})
        world.the_freeze = "fails"
        _, got = self.ended_at_setup(world, "readiness_run_command_failed")
        for field in ("changed_nothing", "fingerprint_after", "files_added"):
            self.assertEqual(got["execution"][field], "cannot tell", field)

    def test_a_box_not_seen_empty_is_not_compared_and_the_place_fields_read_cannot_tell(self):
        world = asked_thrice()
        world.on_call(
            "processes.start",
            lambda: world.will_raise("boundary.show", OSError("injected"), nth=None),
            nth=1,
        )
        receipt, got = self.run_it(world)
        self.assertEqual(world.calls("git.freeze"), [])
        for field in ("changed_nothing", "fingerprint_after", "files_added"):
            self.assertEqual(got["execution"][field], "cannot tell", field)

    def test_a_run_whose_place_is_not_to_be_changed_is_not_asked_to_write_and_the_place_is_compared(
        self,
    ):
        world = asked_thrice(setup={"write": "none"}, doc=document(changes_to_place="not"))
        receipt, got = self.run_it(world)
        self.assertEqual(self.starts(world), 3)
        part = receipt["execution"]["setup_part"]["value"]
        self.assertEqual(part["checks"]["write_file"], "not_asked")
        self.assertEqual(part["not_asked"], {"write_file": "changes_to_place_not_allowed"})
        self.assertNotIn("Create a file", world.text_of("/records/inj-1.setup-sent.kept"))
        self.assertEqual(world.calls("files.hold_folder"), [])
        self.assertEqual(world.calls("files.remove_in_held"), [])
        self.assertEqual(
            len(world.calls("git.freeze")), 2
        )  # after the setup call, and the closing one
        self.assertEqual(got["ending"]["ending"], "ended_by_itself")

    def test_a_place_that_cannot_be_compared_is_not_called_changed(self):
        world = asked_thrice()
        world.the_freeze = "fails"
        self.ended_at_setup(world, "place_not_compared_after_setup")

    def test_a_shaped_folder_left_by_setup_is_a_change_with_no_fingerprint(self):
        writes = {
            f"{scenes.PLACE}/stored/{name}": "sample\n"
            for name in ("HEAD", "objects/item", "refs/item")
        }
        world = asked_thrice(setup={"extra_writes": writes})
        _, got = self.ended_at_setup(world, "place_changed_by_setup")
        self.assertEqual(got["execution"]["fingerprint_after"], "cannot tell")
        self.assertEqual(got["execution"]["closing_reference"], "cannot tell")

    def test_a_listing_that_fails_after_setup_leaves_the_place_uncompared(self):
        world = asked_thrice(setup={"change_place": True})
        world.will_raise("git.commit_paths", OSError("cannot read the commit"))
        _, got = self.ended_at_setup(world, "place_not_compared_after_setup")
        self.assertEqual(got["execution"]["fingerprint_after"], "cannot tell")

    def test_a_link_at_the_write_checks_name_is_not_removed_and_not_followed(self):
        world = asked_thrice(setup={"write": "link"})
        world.put_file("/outside/keep.txt", "keep me\n")
        _, got = self.ended_at_setup(world, "readiness_write_file_failed")
        self.assertEqual(world.text_of("/outside/keep.txt"), "keep me\n")
        self.assertEqual([n for n in world.names_in(scenes.PLACE) if n != "README"], [])
        self.assertEqual(len(world.links), 1)  # the link itself is still there
        self.assertEqual(world.calls("files.remove_in_held"), [])  # not even tried
        self.assertIn("link", got["ending"]["reason_text"])

    def test_a_folder_at_the_write_checks_name_is_not_removed(self):
        world = asked_thrice(setup={"write": "folder"})
        _, got = self.ended_at_setup(world, "readiness_write_file_failed")
        self.assertEqual(
            len([f for f in world.folders if f.startswith(scenes.PLACE + "/shuttle-write")]), 1
        )
        self.assertIn("folder", got["ending"]["reason_text"])
        self.assertEqual(world.calls("files.remove_in_held"), [])

    def test_a_signal_during_the_setup_call_is_a_stop_before_the_instruction(self):
        world = asked_thrice(setup={"hangs": True})
        # the call left a right-shaped file at the statement path before it was stopped
        world.programs[PROGRAM]["writes"][f"{AREA}/shuttle-statement.json"] = saved(
            "last-message-statement.json"
        )
        world.on_call("processes.poll", lambda: world.deliver("SIGTERM"), nth=1)
        receipt, got = self.run_it(world)
        self.assertEqual(self.starts(world), 1)
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["reason"]), ("could_not_start", "stopped")
        )
        self.assertEqual(receipt["execution"]["setup_part"]["value"]["ended"], "stopped")
        self.assertTrue(world.every_child_has_ended())
        self.assertEqual(got["executor"]["statement_state"], "none")
        self.assertNotIn("inj-1.statement.kept", world.names_in("/records"))
        for field in ("standard_output_kept", "standard_error_kept", "instruction_sent_kept"):
            self.assertEqual(receipt["execution"][field]["state"], "none", field)
        self.assertEqual(receipt["execution"]["anomalies"]["state"], "none")

    def test_a_signal_between_the_setup_call_and_the_instruction_carries_the_comparison(self):
        world = asked_thrice()
        world.on_call("git.freeze", lambda: world.deliver("SIGTERM"), nth=1)
        receipt, got = self.run_it(world)
        self.assertEqual(self.starts(world), 1)
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["reason"]), ("could_not_start", "stopped")
        )
        self.assertIs(got["execution"]["changed_nothing"], True)  # the comparison, not none
        self.assertNotEqual(got["execution"]["fingerprint_after"], "none")
        self.assertEqual(receipt["execution"]["duration_closing_freeze_seconds"]["state"], "none")

    def test_a_setup_boundary_not_seen_empty_is_a_stop_that_is_not_confirmed(self):
        world = asked_thrice()
        world.on_call(
            "processes.start",
            lambda: world.will_raise("boundary.show", OSError("injected"), nth=None),
            nth=1,
        )
        receipt, got = self.run_it(world)
        self.assertEqual(self.starts(world), 1)
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["reason"]),
            ("execution_failed", "stop_not_confirmed"),
        )
        self.assertEqual(
            receipt["execution"]["anomalies"]["value"],
            [{"kind": "box_not_seen_empty", "call": "setup"}],
        )
        self.assertEqual(len(world.calls("files.look_in_held")), 1)  # before the call only

    def test_a_folder_for_the_setup_calls_files_that_cannot_be_made_means_it_is_not_made(self):
        world = asked_thrice()
        world.make_folder("/records/inj-1.setup-work")
        receipt, got = self.run_it(world)
        self.assertEqual(self.starts(world), 0)
        self.assertEqual(
            (got["ending"]["ending"], got["ending"]["reason"]),
            ("could_not_start", "setup_call_not_made"),
        )
        part = receipt["execution"]["setup_part"]["value"]
        self.assertEqual((part["asked"], part["reason"]), (False, "setup_call_not_made"))

    def test_a_place_that_cannot_be_held_means_the_setup_call_is_not_made(self):
        world = asked_thrice()
        world.will_raise("files.hold_folder", OSError("injected"))
        _, got = self.run_it(world)
        self.assertEqual(self.starts(world), 0)
        self.assertEqual(got["ending"]["reason"], "setup_call_not_made")

    def test_a_file_the_setup_call_left_at_the_statements_path_is_no_statement_of_a_run_that_ended_there(
        self,
    ):
        statement = saved("last-message-statement.json")
        world = asked_thrice(setup={"skip_command": True, "shape": "wrong"})
        world.programs[PROGRAM]["writes"][f"{AREA}/shuttle-statement.json"] = statement
        receipt, got = self.ended_at_setup(world, "readiness_run_command_failed")
        self.assertEqual(got["executor"]["statement_state"], "none")
        self.assertNotIn("inj-1.statement.kept", world.names_in("/records"))
        self.assertEqual(receipt["execution"]["instruction_statement_file_kept"]["state"], "none")
        self.assertEqual(receipt["execution"]["standard_output_kept"]["state"], "none")

    def test_a_setup_call_that_failed_by_itself_holds_no_check_and_the_file_it_left_is_removed(
        self,
    ):
        world = asked_thrice(setup={"exit_code": 3})
        receipt, _ = self.ended_at_setup(world, "readiness_run_command_failed")
        self.assertEqual(receipt["execution"]["setup_part"]["value"]["ended"], "failed")
        self.assertEqual(world.names_in(scenes.PLACE), ["README"])

    def test_a_kind_without_a_setup_call_says_why_and_a_run_that_has_none_keeps_none_of_its_files(
        self,
    ):
        world = scenes.scene()
        receipt, _ = self.run_it(world)
        part = receipt["execution"]["setup_part"]["value"]
        self.assertEqual((part["asked"], part["reason"]), (False, "kind_without_setup_call"))
        self.assertEqual(receipt["execution"]["setup_sent_kept"]["state"], "none")
        self.assertEqual(world.calls("files.hold_folder"), [])
        self.assertEqual(world.calls("files.remove_in_held"), [])

    def test_a_driver_that_cannot_resume_has_no_setup_call(self):
        doc = scenes.document(
            kind="statement_in_closing_call", statement_location="/out/statement.json"
        )
        world = scenes.scene(doc)
        world.make_folder("/out")
        receipt, got = self.run_it(world)
        part = receipt["execution"]["setup_part"]["value"]
        self.assertEqual((part["asked"], part["reason"]), (False, "driver_cannot_resume"))
        self.assertEqual(got["execution"]["statement_asked_by"], "single_call")


class TheClosingCallStepRecordsTheStopItHolds(unittest.TestCase):
    """A stop the run holds when the closing call step begins is recorded for the ending,
    whatever the rest of that step does; here the instruction ended by itself, so that stop is
    the ending. Where the work went is delivery's choice and does not change."""

    def run_stopped(self, stop, op, nth, destination=None, changes=True, at="git.freeze"):
        """`stop` arrives at `at`, the freeze before delivery or delivery's write; `op` and `nth`
        pick a call inside the closing call step."""
        destination = destination or {"kind": "branch", "branch": "work"}
        world = asked_thrice(doc=document(destination=destination))
        head = world.make_place(scenes.PLACE, {"README": "x\n"})
        world.point_branch_at(scenes.PLACE, "work", head)
        if changes:
            world.on_call(
                "git.freeze", lambda: world.put_file(f"{scenes.PLACE}/made.txt", "m"), nth=2
            )
        arrives = {
            "signal": lambda: world.deliver("SIGTERM"),
            "stop_record": lambda: world.put_file("/records/inj-1.stop.json", "{}"),
        }[stop]
        world.on_call(at, arrives, nth=2 if at == "git.freeze" else 1)

        def hook():
            raise RuntimeError("injected")

        world.on_call(op, hook, nth=nth)
        code, _, _ = scenes.run_in(world)
        receipt = scenes.outcome(world)["receipt"]
        got = flat(receipt)
        self.assertEqual(
            (code, got["ending"]["ending"], got["ending"]["reason"]),
            (2, "stopped_from_outside", stop),
        )
        # holds the chosen call inside the closing call step, before its part is recorded
        self.assertEqual(receipt["execution"]["closing_part"]["state"], "none")
        return got["execution"]

    def test_a_stop_before_delivery_is_the_ending(self):
        for stop, op, nth in (
            ("signal", "files.read", 11),
            ("signal", "files.look_at", 20),
            ("stop_record", "files.read", 11),
            ("stop_record", "files.look_at", 21),
        ):
            with self.subTest(stop=stop, op=op, nth=nth):
                execution = self.run_stopped(stop, op, nth)
                self.assertEqual(
                    (execution["delivery_branch"], execution["delivery_branch_reason"]),
                    ("shuttle/inj-1", "ending_not_ended_by_itself"),
                )

    def test_a_stop_is_the_ending_of_a_run_that_delivers_to_the_repository_alone(self):
        execution = self.run_stopped("signal", "files.read", 11, destination={"kind": "repository"})
        self.assertEqual(execution["delivery_branch_reason"], "repository_destination")

    def test_a_stop_is_the_ending_of_a_run_that_changed_nothing(self):
        execution = self.run_stopped("signal", "files.read", 11, changes=False)
        self.assertEqual(execution["changed_nothing"], True)
        self.assertEqual((execution["delivered"], execution["delivery_branch"]), ("none", "none"))

    def test_a_stop_during_the_delivery_write_is_the_ending_and_the_work_stays_where_it_went(self):
        for stop in ("signal", "stop_record"):
            with self.subTest(stop=stop):
                execution = self.run_stopped(stop, "files.read", 11, at="git.update_ref")
                self.assertEqual(
                    (execution["delivery_branch"], execution["delivery_branch_reason"]),
                    ("work", "asked_branch"),
                )


if __name__ == "__main__":
    unittest.main()
