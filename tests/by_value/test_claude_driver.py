"""The decisions of the Claude driver and their wiring on the simulated world."""

import importlib
import io
import json
import os
import sys
import unittest

from shuttle.core import decisions, fixed, line_reader, pairs, run_area
from shuttle.core.drivers import table
from shuttle.core.tokens import MOST
from shuttle.shell import check_form, run

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
claude_tool = importlib.import_module("rehearsal.claude_tool")
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat
writing = importlib.import_module("by_value.test_a_call_that_may_still_be_writing")

DRIVER = claude_tool.DRIVER
SETTINGS = {"model": "example-model", "token_file": "/caller/token"}
RESULT = {**claude_tool.RESULT, "modelUsage": {"example-model": claude_tool.COUNTS}}
SETTINGS_TEXT = '{"disableAllHooks": true, "enableArtifact": false}\n'
UNKNOWN = pairs.cannot_tell()
TOKEN_FIELDS = ("tokens_in", "tokens_out", "tokens_cached")
ONE = tuple(pairs.value(i) for i in (321, 4000, 300))
TWO = tuple(pairs.value(i) for i in (642, 8000, 600))
AREA = "/tmp/shuttle-run-area-" + f"{1:032x}"
CONFIG = f"{run_area.home_path(AREA)}/.claude/settings.json"
WORK = f"{scenes.RECORDS}/{scenes.REQUEST_ID}.reply-work"
REPLY = f"{WORK}/reply.json"
KEPT = f"{scenes.RECORDS}/{scenes.REQUEST_ID}.final-message.kept"


def document(**changes):
    return scenes.document(
        **{
            "executor": {"name": DRIVER, "settings": SETTINGS},
            "network": "on",
            "changes_to_place": "not",
            **changes,
        }
    )


def lines(result):
    return [(json.dumps(result).encode(), False)]


def observe(driver, stream):
    return driver.observe(
        SETTINGS, {"events": stream, "last_message": None, "session_record": None}
    )


class TheDriver(unittest.TestCase):
    def setUp(self):
        self.assertIn(DRIVER, table.DRIVERS)
        self.driver = table.DRIVERS[DRIVER]

    def test_identity_and_capabilities(self):
        driver = self.driver
        self.assertEqual(
            (
                driver.NAME,
                driver.POOL,
                driver.VERSION,
                driver.STATEMENT,
                driver.RESUMES,
                driver.QUOTA_WINDOW_MINUTES,
                driver.REPLY_IN_OUTPUT,
            ),
            (DRIVER, DRIVER, "1", "reply", False, None, True),
        )
        self.assertEqual(driver.READS, ())
        self.assertIsNone(driver.login_path({"HOME": "/caller"}))
        self.assertIsNone(driver.session_record_path())
        self.assertEqual(driver.program(SETTINGS), DRIVER)

    def test_settings_refusals_hold_no_setting_values(self):
        for change, expected in (
            ({"extra": "private-value"}, "unknown_setting"),
            ({"model": None}, "missing_setting"),
            ({"model": "--private-value"}, "missing_setting"),
            ({"model": "a" * 101}, "missing_setting"),
            ({"token_file": None}, "missing_setting"),
            ({"token_file": "private-value"}, "missing_setting"),
            ({"token_file": "/private-value/.credentials.json"}, "missing_setting"),
            ({}, None),
        ):
            with self.subTest(change=change):
                settings = {k: v for k, v in (SETTINGS | change).items() if v is not None}
                refusal = self.driver.check(
                    settings, decisions.driver_facts(document(), True, False)
                )
                self.assertEqual(refusal[0] if refusal else None, expected)
                if refusal:
                    self.assertNotIn("private-value", refusal[1])
                    self.assertNotIn(SETTINGS["model"], refusal[1])
                    self.assertEqual(len(refusal[1].splitlines()), 1)
                if refusal and set(change) == {"token_file"}:
                    self.assertIn("file holding only the token", refusal[1])

    def test_facts_from_the_document_drive_the_refusals(self):
        for change, tool, expected in (
            ({}, True, None),
            ({"reach": {"visible": ["/tools"]}}, True, None),
            ({"kind": "statement_in_notice"}, True, "unknown_setting"),
            ({"network": None}, True, "missing_setting"),
            ({"network": "off"}, True, "unknown_setting"),
            ({"changes_to_place": None}, True, "missing_setting"),
            ({"changes_to_place": "allowed"}, True, "unknown_setting"),
            ({"environment": ["EXAMPLE"]}, True, "unknown_setting"),
            (
                {
                    "references": [
                        {
                            "name": "example",
                            "path": "/outside",
                            "hash": "a" * 64,
                            "hash_source": "sha256",
                            "size": 1,
                        }
                    ]
                },
                True,
                "unknown_setting",
            ),
            ({}, False, "tool_not_installed"),
        ):
            with self.subTest(change=change, tool=tool):
                raw = {k: v for k, v in document(**change).items() if v is not None}
                facts = decisions.driver_facts(raw, tool, False)
                self.assertIs(facts["names_environment"], bool(raw.get("environment")))
                self.assertIs(facts["names_references"], bool(raw.get("references")))
                refusal = self.driver.check(SETTINGS, facts)
                self.assertEqual(refusal[0] if refusal else None, expected)

    def test_setup_argv_and_declarations(self):
        self.assertEqual(
            self.driver.setup_requests(SETTINGS, {"HOME": "/caller"}),
            [
                {
                    "action": "write",
                    "name": "home/.claude/settings.json",
                    "text": SETTINGS_TEXT,
                    "check_after_run": True,
                },
                {
                    "action": "variable",
                    "variable": "CLAUDE_CONFIG_DIR",
                    "in_run_area": "home/.claude",
                },
                {
                    "action": "variable",
                    "variable": "CLAUDE_CODE_OAUTH_TOKEN",
                    "from_file": SETTINGS["token_file"],
                },
            ],
        )
        launch = self.driver.launch(
            SETTINGS,
            {
                "program": "/tools/" + DRIVER,
                "run_area": "/area",
                "place": "/place",
                "network": True,
                "changes_allowed": False,
                "strict_box": False,
            },
        )
        self.assertEqual(
            launch,
            {
                "argv": [
                    "/tools/" + DRIVER,
                    "-p",
                    "--model",
                    "example-model",
                    "--restricted",
                    "--strict-mcp-config",
                    "--tools",
                    "Read,Grep,Glob",
                    "--permission-mode",
                    "dontAsk",
                    "--permission-prompts",
                    "none",
                    "--settings",
                    "/area/home/.claude/settings.json",
                    "--no-session-persistence",
                    "--output-format",
                    "json",
                ]
            },
        )
        self.assertEqual(
            self.driver.declare(),
            {
                "loads_by_itself": [
                    "the machine's managed settings files (unverified)",
                    "the place's own instruction files (unverified)",
                ],
                "runs_by_itself": [],
                "needs_setup": [
                    "a private tool folder in the executor's own home and CLAUDE_CONFIG_DIR pointing to it",
                    "a written settings file disabling hooks and artifacts (unverified)",
                    "CLAUDE_CODE_OAUTH_TOKEN read from a file holding only the token",
                ],
            },
        )

    def test_reply_and_its_unreadable_cases(self):
        missing_error = {k: v for k, v in RESULT.items() if k != "is_error"}
        cases = [
            ("success", lines(RESULT), "replied"),
            ("error", lines(RESULT | {"is_error": True, "subtype": "error"}), "none"),
            ("nothing", [], "unreadable"),
            ("no stream", None, "unreadable"),
            ("two lines", lines(RESULT) * 2, "unreadable"),
            ("blank lines around it", [(b"", False)] + lines(RESULT) + [(b" ", False)], "replied"),
            ("cut", [(b'{"type":', True)], "unreadable"),
            ("broken JSON", [(b'{"type":', False)], "unreadable"),
            ("long", lines(RESULT | {"result": "x" * line_reader.LINE_LIMIT}), "unreadable"),
            ("missing error", lines(missing_error), "unreadable"),
            ("wrong type", lines(RESULT | {"type": "message"}), "unreadable"),
            ("wrong subtype", lines(RESULT | {"subtype": "other"}), "unreadable"),
            ("blank", lines(RESULT | {"result": " \t\n"}), "unreadable"),
            ("nontext", lines(RESULT | {"result": []}), "unreadable"),
            ("surrogate", lines(RESULT | {"result": "\ud800"}), "unreadable"),
        ]
        for label, stream, expected in cases:
            with self.subTest(label=label):
                text = claude_tool.REPLY if expected == "replied" else None
                self.assertEqual(self.driver.call_reply(stream), (expected, text))
                self.assertEqual(observe(self.driver, stream)["reply_given"], expected == "replied")

    def test_tokens_model_and_session(self):
        absent = {k: v for k, v in RESULT.items() if k not in ("modelUsage", "session_id")}
        model, session = pairs.value("example-model"), pairs.value("example-session")
        counts = claude_tool.COUNTS
        bad_counts = [
            {k: v for k, v in counts.items() if k != "outputTokens"},
            *[counts | {"outputTokens": bad} for bad in (MOST + 1, -1, True, 1.0, "1")],
            counts | {"inputTokens": MOST, "cacheReadInputTokens": 1},
        ]
        bad = (UNKNOWN,) * 3
        for stream, expected, named, identifier in (
            (lines(RESULT), ONE, model, session),
            (lines(claude_tool.RESULT), TWO, UNKNOWN, session),
            (lines(RESULT | {"is_error": True}), ONE, model, session),
            (lines(RESULT) * 2, bad, UNKNOWN, UNKNOWN),
            (lines(RESULT) + [(b'{"type":', True)], bad, UNKNOWN, UNKNOWN),
            (lines(RESULT | {"result": "x" * line_reader.LINE_LIMIT}), bad, UNKNOWN, UNKNOWN),
            (lines(absent), bad, UNKNOWN, UNKNOWN),
            (lines(RESULT | {"modelUsage": {}}), bad, UNKNOWN, session),
            *[
                (lines(RESULT | {"modelUsage": {"example-model": item}}), bad, model, session)
                for item in bad_counts
            ],
            *[
                (
                    lines(RESULT | {"modelUsage": {text: counts}, "session_id": text}),
                    ONE,
                    UNKNOWN,
                    UNKNOWN,
                )
                for text in ("", "\ud800")
            ],
        ):
            with self.subTest(expected=expected, model=named, session=identifier):
                group = observe(self.driver, stream)["group"]
                self.assertEqual(tuple(group[key] for key in TOKEN_FIELDS), expected)
                self.assertEqual((group["model"], group["session_id"]), (named, identifier))
                known = {
                    *TOKEN_FIELDS,
                    "model",
                    "session_id",
                    "executor_driver_name",
                    "executor_driver_version",
                }
                self.assertTrue(
                    all(value == UNKNOWN for key, value in group.items() if key not in known)
                )


class Version(unittest.TestCase):
    def test_the_executor_is_available_only_from_its_added_version(self):
        before = fixed.EXECUTOR_ADDED_IN["claude"] - 1
        previous = decisions.validate_document(document(format_version=before))
        self.assertEqual(previous["refusal"]["reason"], "unknown_executor")
        self.assertIsNone(decisions.validate_document(document())["refusal"])


def world_for(raw=None, result=None):
    world = scenes.scene(raw or document())
    world.variables["PATH"] = "/bin"
    world.put_limits()
    world.make_slot_folder()
    world.make_folder("/caller")
    world.put_file(SETTINGS["token_file"], claude_tool.TOKEN + "\n")
    world.program(DRIVER, output=json.dumps(result or RESULT) + "\n")
    return world


class ARun(unittest.TestCase):
    def test_the_reply_is_written_privately_and_the_token_is_on_no_command_line(self):
        world = world_for()
        self.assertEqual(scenes.run_in(world)[1][-1], "ended_by_itself")
        receipt = flat(scenes.outcome(world)["receipt"])
        self.assertEqual(world.text_of(KEPT), claude_tool.REPLY)
        self.assertEqual(receipt["execution"]["final_message_kept"]["kept_at"], KEPT)
        self.assertIs(receipt["executor_driver"]["changed_self_loaded_file"], False)
        self.assertNotIn(WORK, world.folders)
        self.assertIn(
            (REPLY, claude_tool.REPLY), [args for args, _ in world.calls("files.write_new")]
        )
        self.assertTrue(world.started)
        self.assertTrue(
            any(env.get("CLAUDE_CODE_OAUTH_TOKEN") == claude_tool.TOKEN for _, env in world.started)
        )
        for argv, _ in world.started:
            self.assertNotIn(claude_tool.TOKEN, "\n".join(argv))

    def test_a_box_not_seen_empty_leaves_the_reply_and_settings_unlooked(self):
        world = writing.box_not_seen_empty(world_for(), 1)
        scenes.run_in(world)
        receipt = flat(scenes.outcome(world)["receipt"])
        self.assertEqual(receipt["execution"]["final_message_kept"], fixed.CANNOT_TELL)
        self.assertEqual(receipt["executor_driver"]["changed_self_loaded_file"], fixed.CANNOT_TELL)
        self.assertNotIn((CONFIG,), [args for args, _ in world.calls("files.look_at")])
        self.assertNotIn(REPLY, [args[0] for args, _ in world.calls("files.write_new")])
        self.assertNotIn(KEPT, world.files)
        self.assertIsInstance(receipt["execution"]["standard_output_kept"], dict)

    def test_settings_and_output_links_are_never_read_through(self):
        world = world_for()
        output = run_area.standard_output_path(AREA)
        target = f"{AREA}/same"
        other_output = f"{AREA}/other-result"

        def replace_files():
            world.put_file(target, SETTINGS_TEXT)
            world.put_file(other_output, json.dumps(RESULT | {"result": claude_tool.LINK_REPLY}))
            world.files.pop(CONFIG)
            world.files.pop(output)
            world.put_link(CONFIG, target)
            world.put_link(output, other_output)

        world.on_call("boundary.stop", replace_files)
        scenes.run_in(world)
        receipt = flat(scenes.outcome(world)["receipt"])
        self.assertIs(receipt["executor_driver"]["changed_self_loaded_file"], True)
        self.assertEqual(receipt["execution"]["final_message_kept"], fixed.CANNOT_TELL)
        self.assertNotIn(CONFIG, [args[0] for args, _ in world.calls("files.read_bounded")])
        self.assertNotIn(output, [args[0] for args, _ in world.calls("files.read_lines")])
        self.assertNotIn(KEPT, world.files)

    def test_a_reply_that_could_not_be_saved_is_unknown(self):
        for operation, target in (("files.make_private_folder", WORK), ("files.write_new", REPLY)):
            with self.subTest(operation=operation):
                world = world_for()

                def refuse(world=world, operation=operation, target=target):
                    args, _ = world.calls(operation)[-1]
                    if args[0] == target:
                        raise PermissionError(target)

                world.on_call(operation, refuse, nth=None)
                scenes.run_in(world)
                receipt = flat(scenes.outcome(world)["receipt"])
                self.assertEqual(receipt["execution"]["final_message_kept"], fixed.CANNOT_TELL)
                self.assertNotIn(KEPT, world.files)
                self.assertNotIn(WORK, world.folders)

    def test_a_reply_that_could_not_be_copied_beside_the_records_is_unknown(self):
        world = world_for()

        def refuse():
            args, _ = world.calls("files.copy_private")[-1]
            if args[1] == KEPT:
                raise PermissionError(KEPT)

        world.on_call("files.copy_private", refuse, nth=None)
        scenes.run_in(world)
        receipt = flat(scenes.outcome(world)["receipt"])
        self.assertEqual(receipt["execution"]["final_message_kept"], fixed.CANNOT_TELL)
        self.assertNotIn(KEPT, world.files)

    def test_a_refused_setup_does_not_launch_and_has_no_final_message(self):
        for data, read_error in (
            ("bad\nprivate-token\n", None),
            ("x" * 4096 + "\n!", None),
            (claude_tool.TOKEN, PermissionError("unreadable")),
        ):
            with self.subTest(length=len(data), read_error=read_error):
                world = world_for()
                world.put_file(SETTINGS["token_file"], data)
                if read_error is not None:
                    world.will_raise("files.read_bounded", read_error)
                _, lines, err = scenes.run_in(world)
                self.assertEqual(lines[-1], "could_not_start")
                self.assertIn(SETTINGS["token_file"], err)
                self.assertNotIn("private-token", err)
                self.assertNotIn(claude_tool.TOKEN, err)
                self.assertEqual(world.started, [])
                receipt = flat(scenes.outcome(world)["receipt"])
                self.assertEqual(receipt["execution"]["final_message_kept"], fixed.NONE)

    def test_check_does_not_open_the_token_or_start_any_program(self):
        world = world_for()
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(
            check_form.check(scenes.DOCUMENT, out, err, world.operations, world.scopes_for), 0
        )
        self.assertIn("check: no refusal found", out.getvalue())
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(world.calls("files.read_bounded"), [])
        self.assertEqual(world.started, [])

    def test_the_login_filename_is_refused_in_both_forms_even_if_it_exists(self):
        login = "/caller/.credentials.json"
        world = world_for(
            document(executor={"name": DRIVER, "settings": SETTINGS | {"token_file": login}})
        )
        world.put_file(login, claude_tool.TOKEN)
        out, err = io.StringIO(), io.StringIO()
        check_form.check(scenes.DOCUMENT, out, err, world.operations, world.scopes_for)
        self.assertIn("check: refused: missing_setting", out.getvalue())
        self.assertNotIn(login, out.getvalue() + err.getvalue())
        self.assertEqual(scenes.run_in(world)[1][-1], "could_not_start")
        ending = flat(scenes.outcome(world)["receipt"])["ending"]
        self.assertEqual(ending["reason"], "missing_setting")
        self.assertIn("file holding only the token", ending["reason_text"])
        self.assertNotIn(login, ending["reason_text"])
        self.assertEqual(world.started, [])

    def test_the_private_reply_can_supply_the_statement(self):
        location = "/caller/statement.json"
        doc = document(kind="statement_in_notice", statement_location=location)
        text = json.dumps(scenes.statements.statement_from_shape(doc["statement_shape"]))
        world = world_for(doc, RESULT | {"result": text})

        def checked_with_a_statement(state):
            # Supply the downstream state of an accepted call that expects a statement.
            state["raw"]["kind"] = "plain"
            raw = state["raw"]
            held = {key: raw.pop(key) for key in ("statement_location", "statement_shape")}
            run.step_run_input_checks_and_executor_driver_check(state)
            raw.update(held)
            state["statement_parent"] = "/caller"

        bindings = dict(run.STEPS)
        bindings["run_input_checks_and_executor_driver_check"] = checked_with_a_statement
        code, lines, err = scenes.run_in(world, list(bindings.items()))
        self.assertEqual((code, lines[-1], err), (0, "ended_by_itself", ""))
        self.assertIn(location, world.files)
        self.assertEqual(world.text_of(location), text)
        self.assertEqual(world.text_of(KEPT), text)
