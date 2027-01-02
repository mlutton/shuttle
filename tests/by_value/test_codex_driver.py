"""By value: the Codex driver's decisions, with no tool and no login.

Nothing here starts a process or reads a login: the driver is handed facts and gives answers. The
saved output it reads (tests/by_value/saved_output/) is hand-made, small, with made-up identifiers
and counts, in the shape of what the tool writes; none of it is copied from a real run. The tool's
program name appears as data, which the rule test allows for a file that cannot start a process.
"""

import json
import os
import unittest

from shuttle.core import decisions, fixed, run_area, statement
from shuttle.core.drivers import codex
from shuttle.core.shapes import Facts

SAVED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "saved_output")
PROGRAM = "co" + "dex"  # as the rule test writes it
SETTINGS = {"model": "example-model", "effort": "low"}
FOUND = {"tool_found": True, "login_found": True, "network": False, "changes_allowed": True}
AREA = "/area"


def saved_text(name):
    with open(os.path.join(SAVED, name), encoding="utf-8") as f:
        return f.read()


def shipped_schema():
    path = os.path.join(os.path.dirname(os.path.dirname(SAVED)), "..", "shuttle", "data")
    with open(os.path.join(path, "statement_schema.json"), encoding="utf-8") as f:
        return f.read()


def as_lines(text, limit=1000):
    """The lines of a text as the world's `read_lines` gives them."""
    lines = text.encode().split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    return [(line[:limit], len(line) > limit) for line in lines]


def saved(events=None, last_message=None, record=None):
    def lines(name):
        return None if name is None else as_lines(saved_text(name))

    return {
        "events": lines(events),
        "last_message": lines(last_message),
        "session_record": lines(record),
    }


def context(**extra):
    return {
        "program": "codex",
        "place": "/place",
        "run_area": AREA,
        "network": False,
        "changes_allowed": True,
        "strict_box": False,
        **extra,
    }


def state_of(pair):
    return (pair["state"], pair["value"])


class TheCheck(unittest.TestCase):
    def test_what_it_refuses_and_why(self):
        cases = {
            "an absent model": ({}, FOUND, "missing_setting"),
            "a model that is not text": ({"model": 3}, FOUND, "missing_setting"),
            "a model with a space": ({"model": "a b"}, FOUND, "missing_setting"),
            "an unknown setting": ({**SETTINGS, "colour": "red"}, FOUND, "unknown_setting"),
            "an effort that is not a word": (
                {"model": "m", "effort": 'low"x'},
                FOUND,
                "missing_setting",
            ),
            "no network setting in the document": (
                SETTINGS,
                {**FOUND, "network": None},
                "missing_setting",
            ),
            "no changes setting in the document": (
                SETTINGS,
                {**FOUND, "changes_allowed": None},
                "missing_setting",
            ),
            "the network on with no changes to the place": (
                SETTINGS,
                {**FOUND, "network": True, "changes_allowed": False},
                "unknown_setting",
            ),
            "a missing tool": (SETTINGS, {**FOUND, "tool_found": False}, "tool_not_installed"),
            "a missing login": (SETTINGS, {**FOUND, "login_found": False}, "no_login"),
        }
        for label, (settings, facts, reason) in cases.items():
            with self.subTest(label):
                got = codex.check(settings, facts)
                self.assertIsNotNone(got)
                self.assertEqual(got[0], reason)
                self.assertIn(reason, fixed.REASONS_BY_ENDING["could_not_start"])
                self.assertTrue(got[1])

    def test_the_refusal_of_network_without_changes_says_why(self):
        got = codex.check(SETTINGS, {**FOUND, "network": True, "changes_allowed": False})
        self.assertIn("cannot offer the network without changes to the place", got[1])

    def test_the_other_three_combinations_of_the_standard_settings_pass(self):
        for network, changes in ((False, True), (True, True), (False, False)):
            with self.subTest(network=network, changes=changes):
                facts = {**FOUND, "network": network, "changes_allowed": changes}
                self.assertIsNone(codex.check(SETTINGS, facts))

    def test_in_a_strict_box_network_off_is_refused_and_says_nothing_else_enforces_it(self):
        for changes in (True, False):
            with self.subTest(changes=changes):
                facts = {**FOUND, "strict_box": True, "network": False, "changes_allowed": changes}
                reason, line = codex.check(SETTINGS, facts)
                self.assertEqual(reason, "unknown_setting")
                for words in ("network off", "strict box", "nothing else enforces"):
                    self.assertIn(words, line)

    def test_in_a_strict_box_a_left_out_setting_is_missing_and_only_on_is_advised(self):
        for changes in (True, False, None):
            with self.subTest(changes=changes):
                facts = {**FOUND, "strict_box": True, "network": None, "changes_allowed": changes}
                reason, line = codex.check(SETTINGS, facts)
                self.assertEqual(reason, "missing_setting")
                self.assertIn("say 'on'", line)
                self.assertNotIn("'off'", line)
        for network in (True, False):
            with self.subTest(network=network):
                facts = {**FOUND, "strict_box": True, "network": network, "changes_allowed": None}
                self.assertEqual(codex.check(SETTINGS, facts)[0], "missing_setting")

    def test_in_a_strict_box_network_on_without_changes_is_accepted(self):
        for changes in (True, False):
            with self.subTest(changes=changes):
                facts = {**FOUND, "strict_box": True, "network": True, "changes_allowed": changes}
                self.assertIsNone(codex.check(SETTINGS, facts))

    def test_no_line_of_a_strict_refusal_advises_another_box_or_the_callers_network(self):
        for network, changes in ((False, True), (False, False), (None, True), (True, None)):
            with self.subTest(network=network, changes=changes):
                facts = {
                    **FOUND,
                    "strict_box": True,
                    "network": network,
                    "changes_allowed": changes,
                }
                _, line = codex.check(SETTINGS, facts)
                for advice in ("ordinary", "leave", "turn the network", "say 'off'"):
                    self.assertNotIn(advice, line)

    def test_good_settings_pass_with_or_without_an_effort(self):
        self.assertIsNone(codex.check(SETTINGS, FOUND))
        self.assertIsNone(codex.check({"model": "example-model"}, FOUND))

    def test_it_asks_where_the_login_is_and_never_opens_it(self):
        self.assertEqual(
            codex.login_path({"CODEX_HOME": "/custom", "HOME": "/h"}), "/custom/auth.json"
        )
        self.assertEqual(codex.login_path({"HOME": "/h"}), "/h/.codex/auth.json")
        self.assertIsNone(codex.login_path({}))
        self.assertIsNone(codex.login_path({"HOME": "relative"}))
        # The check is given only whether it is there: nothing in its facts can be read.
        self.assertEqual(set(FOUND), {"tool_found", "login_found", "network", "changes_allowed"})

    def test_the_document_check_names_a_driver_that_exists(self):
        good = {"name": PROGRAM, "settings": SETTINGS}
        self.assertIsNone(decisions._executor_refusal(good))
        self.assertEqual(
            decisions._executor_refusal({"name": PROGRAM, "settings": {}})[0], "missing_setting"
        )
        self.assertEqual(decisions._executor_refusal({"name": "nothing"})[0], "unknown_executor")


class TheLaunchCommand(unittest.TestCase):
    def argv(self, settings=SETTINGS, **extra):
        return codex.launch(settings, context(**extra))["argv"]

    def test_the_instruction_is_read_from_standard_input_and_never_named_on_the_line(self):
        argv = self.argv()
        self.assertEqual(argv[-1], "-")  # the tool reads its standard input when given a dash
        self.assertEqual(argv[:2], [PROGRAM, "exec"])
        self.assertEqual(argv[argv.index("-C") + 1], "/place")
        self.assertEqual(argv[argv.index("-m") + 1], "example-model")
        self.assertIn("--json", argv)
        self.assertEqual(argv[argv.index("-o") + 1], f"{AREA}/out/last-message.txt")
        self.assertNotIn("output_to", codex.launch(SETTINGS, context()))  # `output_files` says

    def test_the_event_stream_is_its_standard_output_and_its_errors_go_to_the_areas_own_file(self):
        files = codex.output_files(AREA)
        self.assertEqual(files["standard_output"], f"{AREA}/out/events.jsonl")
        self.assertEqual(files["events"], files["standard_output"])
        self.assertEqual(files["last_message"], f"{AREA}/out/last-message.txt")
        self.assertEqual(files["standard_error"], run_area.standard_error_path(AREA))

    def test_the_two_standard_settings_become_the_tools_own_sandbox(self):
        for network, changes, mode, net in (
            (False, True, "workspace-write", "false"),
            (True, True, "workspace-write", "true"),
            (False, False, "read-only", "false"),
            (True, False, "read-only", "true"),
        ):
            with self.subTest(network=network, changes=changes):
                argv = self.argv(network=network, changes_allowed=changes)
                self.assertEqual(argv[argv.index("-s") + 1], mode)
                self.assertIn(f"sandbox_workspace_write.network_access={net}", argv)
                self.assertIn("sandbox_workspace_write.exclude_slash_tmp=true", argv)

    def test_in_a_strict_box_every_launch_turns_the_tools_own_sandbox_off(self):
        launches = {
            "launch": lambda c: codex.launch(SETTINGS, c),
            "setup": lambda c: codex.setup_launch(SETTINGS, c),
            "resume": lambda c: codex.resume_launch(SETTINGS, c, "thread-0001"),
        }
        for name, made in launches.items():
            for changes in (True, False):
                with self.subTest(name, changes=changes):
                    argv = made(context(strict_box=True, network=True, changes_allowed=changes))
                    argv = argv["argv"]
                    self.assertEqual(argv[argv.index("-s") + 1], "danger-full-access")
                    self.assertFalse([p for p in argv if "sandbox_workspace_write" in p])

    def test_an_ordinary_box_keeps_the_arguments_it_had_for_each_pair_of_settings(self):
        """Pins unchanged behaviour."""
        head = [PROGRAM, "exec", "-C", "/place", "-m", "example-model", "-c"]
        tail = ["--json", "-o", f"{AREA}/out/last-message.txt", "-"]
        for network in (False, True):
            for changes in (False, True):
                with self.subTest(network=network, changes=changes):
                    mode = "workspace-write" if changes else "read-only"
                    wanted = [
                        *head,
                        'model_reasoning_effort="low"',
                        "-s",
                        mode,
                        "-c",
                        "sandbox_workspace_write.exclude_slash_tmp=true",
                        "-c",
                        f"sandbox_workspace_write.network_access={str(network).lower()}",
                        *tail,
                    ]
                    self.assertEqual(self.argv(network=network, changes_allowed=changes), wanted)

    def test_the_effort_is_passed_when_given_and_left_out_when_not(self):
        self.assertIn('model_reasoning_effort="low"', self.argv())
        self.assertFalse(any("effort" in part for part in self.argv({"model": "m"})))

    def test_no_part_of_the_line_holds_the_instruction_or_a_login(self):
        argv = self.argv()
        self.assertFalse(any("auth" in part or "instruction" in part for part in argv))


class TheSetupRequests(unittest.TestCase):
    ENVIRONMENT = {"HOME": "/h"}

    def requests(self):
        return codex.setup_requests(SETTINGS, self.ENVIRONMENT)

    def test_the_requests_are_ones_the_run_area_accepts(self):
        self.assertIsNone(run_area.refusal(self.requests()))

    def test_the_tool_home_is_in_the_executors_home_with_the_settings_and_the_login_copied(self):
        got = run_area.plan(AREA, self.requests())
        self.assertEqual(
            got["variables"],
            {"CODEX_HOME": f"{AREA}/home/.codex"},
        )
        steps = got["steps"]
        self.assertIn(
            {
                "do": "copy",
                "source": "/h/.codex/config.toml",
                "target": f"{AREA}/home/.codex/config.toml",
                "leave_out": [],
                "optional": True,  # the tool starts without a settings file
            },
            steps,
        )
        self.assertIn(
            {
                "do": "copy",
                "source": "/h/.codex/auth.json",
                "target": f"{AREA}/home/.codex/auth.json",
                "leave_out": [],  # not optional: a missing login fails the set-up
                "follow": True,  # a login that is a link is copied as the file it leads to
            },
            steps,
        )
        self.assertFalse([s for s in steps if s["do"] not in ("folder", "copy", "write")])

    def test_every_path_it_makes_is_inside_the_run_area(self):
        for step in run_area.plan(AREA, self.requests())["steps"]:
            self.assertTrue(step["target"].startswith(AREA + "/"), step)

    def test_history_sessions_and_caches_are_never_named(self):
        names = json.dumps(self.requests())
        for left_behind in ("history", "sessions", "models_cache", "sqlite", "logs"):
            self.assertNotIn(left_behind, names)

    def test_a_caller_with_no_home_gives_no_requests(self):
        self.assertEqual(codex.setup_requests(SETTINGS, {}), [])

    def test_the_named_tool_home_wins_over_the_default(self):
        got = codex.setup_requests(SETTINGS, {"CODEX_HOME": "/custom", "HOME": "/h"})
        self.assertEqual(got[0]["source"], "/custom/config.toml")


class Observing(unittest.TestCase):
    def group(self, **given):
        return codex.observe(SETTINGS, saved(**given))["group"]

    def test_a_finished_run_reads_from_its_events_and_session_record(self):
        got = self.group(
            events="events-finished.jsonl",
            last_message="last-message-done.txt",
            record="session-record.jsonl",
        )
        expected = {
            "executor_driver_name": ("value", "codex"),
            "executor_driver_version": ("value", "1"),
            "tool_version": ("value", "9.9.9"),
            "model": ("value", "example-model"),
            "effort": ("value", "low"),
            "tokens_in": ("value", 120),
            "tokens_out": ("value", 9),
            "tokens_cached": ("value", 40),
            "activity": ("value", 3),
            "session_id": ("value", "thread-0001"),
            "quota_level": ("value", 12.5),
            "quota_window_minutes": ("value", 300),
            "vendor_limit_reached": ("value", False),
            "vendor_limit_reset": ("value", 1700000000),  # shown though no limit was reached
            "waiting_question": ("none", None),
        }
        self.assertEqual({k: state_of(got[k]) for k in expected}, expected)

    def test_a_field_the_tool_does_not_give_reads_cannot_tell(self):
        got = self.group(events="events-finished.jsonl", last_message="last-message-done.txt")
        for field in (
            "tool_version",
            "model",
            "effort",
            "quota_level",
            "quota_window_minutes",
            "vendor_limit_reached",
            "refused_actions",
        ):
            self.assertEqual(state_of(got[field]), ("cannot tell", None), field)

    def test_nothing_saved_reads_cannot_tell_for_everything_the_files_would_say(self):
        got = self.group()
        for field in ("tokens_in", "tokens_out", "tokens_cached", "activity", "session_id"):
            self.assertEqual(state_of(got[field]), ("cannot tell", None), field)
        self.assertEqual(state_of(got["waiting_question"]), ("cannot tell", None))

    def test_a_run_cut_short_ending_in_a_torn_line_cannot_tell_what_the_line_held(self):
        got = self.group(events="events-cut-short.jsonl")
        for field in ("tokens_in", "tokens_out", "tokens_cached", "activity", "session_id"):
            self.assertEqual(state_of(got[field]), ("cannot tell", None), field)

    def test_a_reached_limit_gives_its_reset_time(self):
        got = self.group(
            events="events-finished.jsonl", record="session-record-limit-reached.jsonl"
        )
        self.assertEqual(state_of(got["vendor_limit_reached"]), ("value", True))
        self.assertEqual(state_of(got["vendor_limit_reset"]), ("value", 1700003600))
        self.assertEqual(state_of(got["quota_level"]), ("value", 100))

    def test_the_limits_by_value(self):
        """(label, the rate limits the record holds, quota, reached, reset): the reset time shows
        whenever the tool gives one."""
        window = {"used_percent": 12.5, "resets_at": 1700000000}
        rows = [
            (
                "a time and no limit reached",
                {"primary": window, "rate_limit_reached_type": None},
                ("value", 12.5),
                ("value", False),
                ("value", 1700000000),
            ),
            (
                "a time and a limit reached",
                {"primary": window, "rate_limit_reached_type": "primary"},
                ("value", 12.5),
                ("value", True),
                ("value", 1700000000),
            ),
            (
                "a time as a decimal",
                {"primary": {**window, "resets_at": 1700000000.5}},
                ("value", 12.5),
                ("value", False),
                ("value", 1700000000.5),
            ),
            (
                "a time of zero",
                {"primary": {**window, "resets_at": 0}},
                ("value", 12.5),
                ("value", False),
                ("value", 0),
            ),
            (
                "no time in the window",
                {"primary": {"used_percent": 3}},
                ("value", 3),
                ("value", False),
                ("none", None),
            ),
            (
                "a time of null",
                {"primary": {"used_percent": 3, "resets_at": None}},
                ("value", 3),
                ("value", False),
                ("none", None),
            ),
            (
                "a limit reached and no time",
                {"primary": {"used_percent": 100}, "rate_limit_reached_type": "primary"},
                ("value", 100),
                ("value", True),
                ("none", None),
            ),
            (
                "no window",
                {"rate_limit_reached_type": None},
                ("cannot tell", None),
                ("value", False),
                ("none", None),
            ),
            (
                "a time that is text",
                {"primary": {**window, "resets_at": "soon"}},
                ("value", 12.5),
                ("value", False),
                ("cannot tell", None),
            ),
            (
                "a time that is not a number",
                {"primary": {**window, "resets_at": float("nan")}},
                ("value", 12.5),
                ("value", False),
                ("cannot tell", None),
            ),
            (
                "a time that is infinite",
                {"primary": {**window, "resets_at": float("inf")}},
                ("value", 12.5),
                ("value", False),
                ("cannot tell", None),
            ),
            (
                "a quota that is not a number",
                {"primary": {**window, "used_percent": float("nan")}},
                ("cannot tell", None),
                ("value", False),
                ("value", 1700000000),
            ),
            (
                "a quota that is infinite",
                {"primary": {**window, "used_percent": float("-inf")}},
                ("cannot tell", None),
                ("value", False),
                ("value", 1700000000),
            ),
            (
                "a time that is true",
                {"primary": {**window, "resets_at": True}},
                ("value", 12.5),
                ("value", False),
                ("cannot tell", None),
            ),
            (
                "a window that is not an object",
                {"primary": "full"},
                ("cannot tell", None),
                ("value", False),
                ("cannot tell", None),
            ),
            (
                "limits that are not an object",
                "none",
                ("cannot tell", None),
                ("cannot tell", None),
                ("cannot tell", None),
            ),
            (
                "no limits at all",
                None,
                ("cannot tell", None),
                ("cannot tell", None),
                ("cannot tell", None),
            ),
        ]
        for label, limits, quota, reached, reset in rows:
            with self.subTest(label):
                held = {"rate_limits": limits} if limits is not None else {}
                got = codex._limits(({"token_count": held}, set()))
                self.assertEqual(
                    [state_of(pair) for pair in got], [quota, reached, reset, ("cannot tell", None)]
                )

    def test_a_number_the_record_cannot_hold_never_reaches_the_receipt(self):
        for token in ("NaN", "Infinity", "-Infinity", "1e999"):
            for key in ("resets_at", "used_percent"):
                with self.subTest(token=token, key=key):
                    line = (
                        '{"type":"event_msg","payload":{"type":"token_count","rate_limits":'
                        f'{{"primary":{{"used_percent":1,"resets_at":2,"{key}":{token}}},'
                        '"rate_limit_reached_type":null}}}\n'
                    )
                    record = as_lines(line)
                    got = codex.observe(
                        SETTINGS, {"events": None, "last_message": None, "session_record": record}
                    )["group"]
                    field = "vendor_limit_reset" if key == "resets_at" else "quota_level"
                    self.assertEqual(state_of(got[field]), ("cannot tell", None))
                    json.dumps(got, allow_nan=False)  # a value that is not valid JSON raises

    def test_a_record_that_could_not_be_read_cannot_tell_any_of_the_limits(self):
        for record in (None, ({}, {"token_count"})):
            got = codex._limits(record)
            self.assertEqual([state_of(pair) for pair in got], [("cannot tell", None)] * 4)

    def test_a_record_with_no_token_count_cannot_tell_any_of_the_limits(self):
        got = codex._limits(({}, set()))
        self.assertEqual([state_of(pair) for pair in got], [("cannot tell", None)] * 4)

    def test_the_driver_group_has_every_field_of_the_receipts_group(self):
        from shuttle.core.shapes import ExecutorDriverGroup

        self.assertEqual(set(self.group()), set(ExecutorDriverGroup.__annotations__))

    def test_a_reply_is_given_when_the_last_message_holds_anything(self):
        for name in ("last-message-done.txt", "last-message-question.txt"):
            self.assertTrue(codex.observe(SETTINGS, saved(last_message=name))["reply_given"])
        self.assertFalse(codex.observe(SETTINGS, saved())["reply_given"])  # no file
        empty = {"events": None, "last_message": [], "session_record": None}
        self.assertFalse(codex.observe(SETTINGS, empty)["reply_given"])  # a file of nothing

    def test_it_reads_no_stop_reason_so_no_reply_is_counted_as_cut_off(self):
        for name in ("last-message-done.txt", "last-message-question.txt"):
            self.assertEqual(
                codex.observe(SETTINGS, saved(last_message=name)).get("length_stops"), 0
            )

    def test_the_waiting_question_is_the_last_line_that_is_not_blank_and_asks(self):
        def question(text):
            given = {"events": None, "last_message": as_lines(text), "session_record": None}
            return state_of(codex.observe(SETTINGS, given)["group"]["waiting_question"])

        self.assertEqual(question("Notes.\nWhich one?\n\n"), ("value", "Which one?"))
        self.assertEqual(question("Which one? I will wait.\n"), ("none", None))
        self.assertEqual(question(""), ("none", None))
        long_line = "q" * 20 + "?"
        cut = {"events": None, "last_message": as_lines(long_line, 5), "session_record": None}
        self.assertEqual(
            state_of(codex.observe(SETTINGS, cut)["group"]["waiting_question"]),
            ("cannot tell", None),
        )


def turn(usage):
    return json.dumps({"type": "turn.completed", "usage": usage})


def from_events(*lines):
    saved_events = as_lines("".join(line + "\n" for line in lines))
    return codex.observe(
        SETTINGS, {"events": saved_events, "last_message": None, "session_record": None}
    )["group"]


class ALineTooLongToHold(unittest.TestCase):
    """A cut line costs nothing when its first bytes say it holds nothing that is read."""

    def observe(self, *lines):
        return codex.observe(
            SETTINGS, {"events": list(lines), "last_message": None, "session_record": None}
        )["group"]

    def test_a_cut_item_is_counted_and_costs_no_field(self):
        got = self.observe(
            (b'{"type":"thread.started","thread_id":"t-1"}', False),
            (b'{"type":"item.completed","item":{"aggregated_output":"xxxxxxxx', True),
            (
                b'{"type":"turn.completed","usage":{"input_tokens":4,"output_tokens":1,"cached_input_tokens":0}}',
                False,
            ),
        )
        self.assertEqual(state_of(got["activity"]), ("value", 1))
        self.assertEqual(state_of(got["tokens_in"]), ("value", 4))
        self.assertEqual(state_of(got["session_id"]), ("value", "t-1"))

    def test_a_cut_line_that_may_have_held_a_count_or_the_id_makes_them_cannot_tell(self):
        for head in (
            b'{"type":"turn.completed","usage":{"input_tokens":1,"outp',
            b'{"unknown first":',
        ):
            with self.subTest(head):
                got = self.observe(
                    (b'{"type":"thread.started","thread_id":"t-1"}', False), (head, True)
                )
                for field in ("tokens_in", "tokens_out", "tokens_cached", "activity", "session_id"):
                    self.assertEqual(state_of(got[field]), ("cannot tell", None), field)


class ALineThatIsNotWhole(unittest.TestCase):
    """A line that does not parse is one a tool ended mid-write may leave: it is judged by its
    first bytes, like a line the shell cut, and it is never counted as an item."""

    WHOLE_TURN = (
        '{"type":"thread.started","thread_id":"t-1"}\n'
        '{"type":"item.completed","item":{"id":"i0"}}\n'
        '{"type":"turn.completed","usage":{"input_tokens":100,"cached_input_tokens":10,'
        '"output_tokens":5}}\n'
    )
    CANNOT = ("cannot tell", None)

    def observe(self, text):
        return codex.observe(
            SETTINGS, {"events": as_lines(text), "last_message": None, "session_record": None}
        )["group"]

    def test_a_turn_completed_cut_mid_line_leaves_nothing_a_plain_value(self):
        got = self.observe(
            self.WHOLE_TURN
            + '{"type":"item.completed","item":{"id":"i1"}}\n{"type":"turn.completed","usage":{"inp'
        )
        for field in ("tokens_in", "tokens_out", "tokens_cached", "activity", "session_id"):
            self.assertEqual(state_of(got[field]), self.CANNOT, field)

    def test_an_item_completed_cut_mid_line_makes_only_the_activity_cannot_tell(self):
        got = self.observe(self.WHOLE_TURN + '{"type":"item.completed","item":{"id":"i1","ty')
        self.assertEqual(state_of(got["activity"]), self.CANNOT)
        self.assertEqual(state_of(got["tokens_in"]), ("value", 100))
        self.assertEqual(state_of(got["tokens_out"]), ("value", 5))
        self.assertEqual(state_of(got["tokens_cached"]), ("value", 10))
        self.assertEqual(state_of(got["session_id"]), ("value", "t-1"))

    def test_a_stream_of_only_a_cut_thread_started_cannot_tell_anything_it_would_hold(self):
        got = self.observe('{"type":"thread.star')
        for field in ("tokens_in", "tokens_out", "tokens_cached", "activity", "session_id"):
            self.assertEqual(state_of(got[field]), self.CANNOT, field)

    def test_a_cut_thread_started_after_a_turn_started_cannot_tell_the_session(self):
        got = self.observe('{"type":"turn.started"}\n{"type":"thread.sta')
        self.assertEqual(state_of(got["session_id"]), self.CANNOT)

    def test_a_cut_line_whose_first_bytes_name_a_kind_never_read_costs_nothing(self):
        got = self.observe(self.WHOLE_TURN + '{"type":"item.started","item":{"id":"i1","com')
        self.assertEqual(state_of(got["activity"]), ("value", 1))
        self.assertEqual(state_of(got["tokens_in"]), ("value", 100))
        self.assertEqual(state_of(got["session_id"]), ("value", "t-1"))

    def test_a_whole_last_line_with_no_line_end_is_read_as_any_other(self):
        got = self.observe(self.WHOLE_TURN + '{"type":"item.completed","item":{"id":"i1"}}')
        self.assertEqual(state_of(got["activity"]), ("value", 2))
        self.assertEqual(state_of(got["tokens_in"]), ("value", 100))
        self.assertEqual(state_of(got["session_id"]), ("value", "t-1"))

    def test_a_blank_line_holds_nothing(self):
        got = self.observe("\n" + self.WHOLE_TURN + "\n   \n")
        self.assertEqual(state_of(got["activity"]), ("value", 1))
        self.assertEqual(state_of(got["tokens_out"]), ("value", 5))
        self.assertEqual(state_of(got["session_id"]), ("value", "t-1"))


class TheCountsAndTheSessionIdAreNeverInvented(unittest.TestCase):
    """A count the output lacks is "cannot tell", never zero; "none" is only for a stream that
    looked and held no finished turn at all."""

    CANNOT = ("cannot tell", None)

    def test_each_shape_of_usage_gives_each_count_its_own_state(self):
        full = {"input_tokens": 5, "cached_input_tokens": 2, "output_tokens": 3}
        cases = {
            "all present": ([turn(full)], ("value", 5), ("value", 3), ("value", 2)),
            "two turns are summed": (
                [turn(full), turn(full)],
                ("value", 10),
                ("value", 6),
                ("value", 4),
            ),
            "one count missing": (
                [turn({"input_tokens": 5, "output_tokens": 3})],
                ("value", 5),
                ("value", 3),
                self.CANNOT,
            ),
            "an empty object": ([turn({})], self.CANNOT, self.CANNOT, self.CANNOT),
            "a text where a number belongs": (
                [turn({**full, "input_tokens": "5"})],
                self.CANNOT,
                ("value", 3),
                ("value", 2),
            ),
            "a truth value where a number belongs": (
                [turn({**full, "output_tokens": True})],
                ("value", 5),
                self.CANNOT,
                ("value", 2),
            ),
            "a negative number": (
                [turn({**full, "input_tokens": -1})],
                self.CANNOT,
                ("value", 3),
                ("value", 2),
            ),
            "a usage that is not an object": (
                [turn("many")],
                self.CANNOT,
                self.CANNOT,
                self.CANNOT,
            ),
            "no usage key": (
                ['{"type": "turn.completed"}'],
                self.CANNOT,
                self.CANNOT,
                self.CANNOT,
            ),
            "one turn good and one lacking a count": (
                [turn(full), turn({"input_tokens": 1, "output_tokens": 1})],
                ("value", 6),
                ("value", 4),
                self.CANNOT,
            ),
            "no turn finished": (
                ['{"type": "turn.started"}'],
                ("none", None),
                ("none", None),
                ("none", None),
            ),
        }
        for label, (lines, tokens_in, tokens_out, tokens_cached) in cases.items():
            with self.subTest(label):
                got = from_events(*lines)
                self.assertEqual(state_of(got["tokens_in"]), tokens_in)
                self.assertEqual(state_of(got["tokens_out"]), tokens_out)
                self.assertEqual(state_of(got["tokens_cached"]), tokens_cached)

    def test_the_session_id_is_none_without_a_start_and_cannot_tell_without_an_id(self):
        cases = {
            "an id": (
                '{"type": "thread.started", "thread_id": "thread-0009"}',
                ("value", "thread-0009"),
            ),
            "a start with no id": ('{"type": "thread.started"}', self.CANNOT),
            "a start with an id that is not text": (
                '{"type": "thread.started", "thread_id": 7}',
                self.CANNOT,
            ),
            "a start with a blank id": ('{"type": "thread.started", "thread_id": ""}', self.CANNOT),
            "no start": ('{"type": "turn.started"}', ("none", None)),
        }
        for label, (line, expected) in cases.items():
            with self.subTest(label):
                self.assertEqual(state_of(from_events(line)["session_id"]), expected)

    def test_what_the_stream_said_about_its_session_id_is_given_for_the_anomalies_list(self):
        one = "0123abcd-0123-4abc-8def-0123456789ab"
        other = "ffffffff-0123-4abc-8def-0123456789ab"

        def started(*ids):
            return [json.dumps({"type": "thread.started", "thread_id": i}) for i in ids]

        cases = {
            "one id of the tool's shape": (started(one), (1, False, False)),
            "the same id twice": (started(one, one), (2, False, False)),
            "two different ids": (started(one, other), (2, True, False)),
            "an id not shaped like one": (started("not-a-uuid"), (1, False, True)),
            "a start naming none": (['{"type": "thread.started"}'], (1, False, True)),
            "a good id and a bad one": (started(one, "--last"), (2, True, True)),
            "no start": (['{"type": "turn.started"}'], (0, False, False)),
        }
        for label, (lines, (named, differ, unshaped)) in cases.items():
            with self.subTest(label):
                events = as_lines("\n".join(lines) + "\n")
                got = codex.observe(SETTINGS, {**saved(), "events": events})["session_ids"]
                self.assertEqual(got, {"named": named, "differ": differ, "unshaped": unshaped})

    def test_a_stream_that_is_not_there_names_no_session(self):
        got = codex.observe(SETTINGS, saved())["session_ids"]
        self.assertEqual(got, {"named": 0, "differ": False, "unshaped": False})


class AQuestionAsTheLastMessage(unittest.TestCase):
    def test_it_is_a_statement_of_the_wrong_shape_and_the_run_ended_by_itself(self):
        observed = codex.observe(
            SETTINGS,
            saved(events="events-asked-a-question.jsonl", last_message="last-message-question.txt"),
        )
        schema = json.loads(shipped_schema())
        examined = statement.examine(saved_text("last-message-question.txt").encode(), schema)
        self.assertTrue(observed["reply_given"])
        self.assertTrue(examined)  # wrong shape
        self.assertEqual(state_of(observed["group"]["waiting_question"])[0], "value")
        facts: Facts = {
            "launch": "ok",
            "wait": "exited",
            "stop": "confirmed",
            "closing_freeze": "ok",
            "delivery": "ok",
            "exit_code": 0,
        }
        got = decisions.decide_ending(facts)
        self.assertEqual(got["ending"], "ended_by_itself")

    def test_a_statement_in_the_right_shape_is_judged_right(self):
        schema = json.loads(shipped_schema())
        examined = statement.examine(saved_text("last-message-statement.json").encode(), schema)
        self.assertEqual(examined, [])


DEEP = b"[" * 200_000  # nested further than the parser goes
HALF, OTHER_HALF = chr(0xD800), chr(0xDC00)  # each parses from its escape and is not text


def event_line(held):
    return (json.dumps(held).encode(), False)


def message_line(text):
    return event_line({"type": "item.completed", "item": {"type": "agent_message", "text": text}})


def command_line(command, output, exit_code=0):
    item = {"type": "command_execution", "command": command, "exit_code": exit_code}
    return event_line({"type": "item.completed", "item": {**item, "aggregated_output": output}})


def thread_line(thread_id):
    return event_line({"type": "thread.started", "thread_id": thread_id})


def turn_line(counts=None):
    return event_line({"type": "turn.completed", **({"usage": counts} if counts else {})})


class Reads(unittest.TestCase):
    def read(self, call, *args):
        try:
            return call(*args)
        except (RecursionError, ValueError) as error:
            self.fail(f"not read: {type(error).__name__}")

    def observe(self, events=(), record=()):
        files = {"events": list(events), "last_message": None, "session_record": list(record)}
        return self.read(codex.observe, SETTINGS, files)

    def group(self, events=(), record=()):
        return self.observe(events, record)["group"]


class TheQuotaWindow(Reads):
    def quota(self, primary, secondary):
        record = event_line(
            {
                "type": "token_count",
                "payload": {"rate_limits": {"primary": primary, "secondary": secondary}},
            }
        )
        group = self.group(record=[record])
        return tuple(
            state_of(group[name]) if name in group else None
            for name in ("quota_level", "vendor_limit_reset", "quota_window_minutes")
        )

    def test_the_weekly_secondary_supplies_the_level_reset_and_window(self):
        primary = {"window_minutes": 300, "used_percent": 12, "resets_at": 1700000300}
        secondary = {"window_minutes": 10080, "used_percent": 65, "resets_at": 1700000600}
        self.assertEqual(
            self.quota(primary, secondary),
            (("value", 65), ("value", 1700000600), ("value", 10080)),
        )

    def test_the_weekly_primary_supplies_the_level_reset_and_window(self):
        primary = {"window_minutes": 10080, "used_percent": 12, "resets_at": 1700000300}
        secondary = {"window_minutes": 300, "used_percent": 65, "resets_at": 1700000600}
        self.assertEqual(
            self.quota(primary, secondary),
            (("value", 12), ("value", 1700000300), ("value", 10080)),
        )

    def test_without_a_whole_window_size_it_reads_the_primary_and_cannot_tell_the_size(self):
        for window in ({}, {"window_minutes": "10080"}, {"window_minutes": 300.5}):
            with self.subTest(window=window):
                primary = {"used_percent": 12, "resets_at": 1700000300, **window}
                self.assertEqual(
                    self.quota(primary, None),
                    (("value", 12), ("value", 1700000300), ("cannot tell", None)),
                )


class ALineNestedTooDeep(Reads):
    EVENTS = ("tokens_in", "tokens_out", "tokens_cached", "activity", "session_id")
    RECORD = ("tool_version", "model", "effort")
    LIMITS = ("quota_level", "quota_window_minutes", "vendor_limit_reached", "vendor_limit_reset")

    def files(self):
        return (
            as_lines(saved_text("events-finished.jsonl")),
            as_lines(saved_text("session-record.jsonl")),
        )

    def test_in_the_event_stream_costs_what_the_stream_gives_and_no_more(self):
        events, record = self.files()
        got = self.group([*events, (DEEP, False)], record)
        for name in self.EVENTS:
            self.assertEqual(state_of(got[name]), ("cannot tell", None), name)
        for name in (*self.RECORD, *self.LIMITS):
            self.assertEqual(got[name]["state"], "value", name)

    def test_in_the_session_record_costs_what_the_record_gives_and_no_more(self):
        events, record = self.files()
        got = self.group(events, [*record, (DEEP, False)])
        for name in (*self.RECORD, *self.LIMITS):
            self.assertEqual(state_of(got[name]), ("cannot tell", None), name)
        for name in self.EVENTS:
            self.assertEqual(got[name]["state"], "value", name)

    def test_that_opens_as_a_completed_item_costs_the_activity_and_not_the_counts(self):
        events, record = self.files()
        line = b'{"type":"item.completed","item":' + DEEP
        got = self.group([*events, (line, False)], record)
        self.assertEqual(state_of(got["activity"]), ("cannot tell", None))
        self.assertEqual(got["tokens_in"]["state"], "value")

    def test_leaves_the_reply_and_the_command_unreadable(self):
        lines = [message_line("done"), turn_line(), (DEEP, False)]
        self.assertEqual(self.read(codex.closing_reply, lines), ("unreadable", None))
        lines = [command_line("x", "out"), (DEEP, False)]
        self.assertEqual(self.read(codex.ran_command, lines, "x"), ("unreadable", None))


class AStringHoldingHalfASurrogatePair(Reads):
    def test_as_a_reply_leaves_the_reply_unreadable_whatever_follows(self):
        for label, lines in {
            "alone": [message_line(HALF), turn_line()],
            "then a good message": [message_line(HALF), message_line("done"), turn_line()],
        }.items():
            with self.subTest(label):
                for reply in (codex.closing_reply, codex.call_reply):
                    self.assertEqual(reply(lines), ("unreadable", None))

    def test_as_the_output_of_the_command_that_ran_leaves_it_unreadable(self):
        for label, lines in {
            "alone": [command_line("x", HALF)],
            "then a good run": [command_line("x", HALF), command_line("x", "out")],
        }.items():
            with self.subTest(label):
                self.assertEqual(codex.ran_command(lines, "x"), ("unreadable", None))

    def test_in_output_that_is_never_handed_on_changes_nothing_as_before(self):
        for label, lines, found in (
            ("a failed command", [command_line("x", HALF, 1)], ("failed", None)),
            ("another command", [command_line("y", HALF)], ("not_seen", None)),
        ):
            with self.subTest(label):
                self.assertEqual(codex.ran_command(lines, "x"), found)

    def test_as_the_session_id_cannot_tell(self):
        got = self.observe([thread_line(HALF)])
        self.assertEqual(state_of(got["group"]["session_id"]), ("cannot tell", None))
        self.assertEqual(got["session_ids"], {"named": 1, "differ": False, "unshaped": True})

    def test_as_two_session_ids_names_none_that_differ(self):
        got = self.observe([thread_line(HALF), thread_line(OTHER_HALF)])
        self.assertEqual(state_of(got["group"]["session_id"]), ("cannot tell", None))
        self.assertEqual(got["session_ids"], {"named": 2, "differ": False, "unshaped": True})

    def test_as_a_session_id_before_a_good_one_cannot_tell_as_before(self):
        got = self.group([thread_line(HALF), thread_line("t-1")])
        self.assertEqual(state_of(got["session_id"]), ("cannot tell", None))

    def test_in_the_session_record_cannot_tell(self):
        record = [
            event_line({"type": "session_meta", "payload": {"cli_version": HALF}}),
            event_line({"type": "turn_context", "payload": {"model": HALF, "effort": HALF}}),
        ]
        got = self.group(record=record)
        for name in ("tool_version", "model", "effort"):
            self.assertEqual(state_of(got[name]), ("cannot tell", None), name)

    def test_a_whole_pair_is_text_as_before(self):
        face = chr(0x1F600)  # written to a line as the two halves of a pair
        got = self.group([thread_line(face)])
        self.assertEqual(state_of(got["session_id"]), ("value", face))


class ATokenCountPastTheLargest(Reads):
    NAMES = ("tokens_in", "tokens_out", "tokens_cached")

    def states(self, *tokens_in):
        lines = [
            turn_line({"input_tokens": n, "output_tokens": 1, "cached_input_tokens": 0})
            for n in tokens_in
        ]
        got = self.group(lines)
        self.read(json.dumps, got)
        return [state_of(got[name]) for name in self.NAMES]

    def test_the_largest_itself_is_a_value_as_before(self):
        self.assertEqual(self.states(2**53)[0], ("value", 2**53))

    def test_one_above_it_cannot_tell_and_leaves_the_other_counts(self):
        self.assertEqual(
            self.states(2**53 + 1), [("cannot tell", None), ("value", 1), ("value", 0)]
        )

    def test_a_sum_that_passes_it_cannot_tell_and_leaves_the_other_counts(self):
        for label, counts in (("by one", (2**53, 1)), ("very long", (int("9" * 4300),) * 2)):
            with self.subTest(label):
                self.assertEqual(
                    self.states(*counts), [("cannot tell", None), ("value", 2), ("value", 0)]
                )


class ALineTheReaderRefusesLeavesEveryCountCannotTell(Reads):
    NAMES = ("tokens_in", "tokens_out", "tokens_cached")
    COUNTS = {"input_tokens": 3, "output_tokens": 2, "cached_input_tokens": 1}

    def states(self, raw):
        got = self.group([(raw, False)])
        return [state_of(got[name]) for name in self.NAMES]

    def test_the_usage_line_is_one_the_reader_reads_when_it_is_whole(self):
        raw = turn(self.COUNTS).encode()
        self.assertEqual(self.states(raw), [("value", 3), ("value", 2), ("value", 1)])

    def test_a_usage_line_written_a_way_it_refuses_gives_no_count(self):
        whole = turn(self.COUNTS)
        deep = {**json.loads(whole), "deep": json.loads("[" * 64 + "]" * 64)}
        for label, raw in {
            "with a key twice": whole.replace(
                '{"type"', '{"type": "turn.completed", "type"', 1
            ).encode(),
            "as UTF-16": whole.encode("utf-16"),
            "with a byte order mark": b"\xef\xbb\xbf" + whole.encode(),
            "nested 65 deep": json.dumps(deep).encode(),
        }.items():
            with self.subTest(label):
                self.assertEqual(self.states(raw), [("cannot tell", None)] * 3)


class TheDriverNamesNoEnding(unittest.TestCase):
    def test_nothing_in_the_driver_names_an_ending_or_a_reason_of_one(self):
        path = os.path.join(os.path.dirname(codex.__file__), "codex.py")
        with open(path, encoding="utf-8") as f:
            source = f.read()
        for ending in fixed.ENDINGS:
            self.assertNotIn(ending, source)
        for reason in ("time_limit", "stop_record", "launch_failed", "setup_failed"):
            self.assertNotIn(reason, source)

    def test_what_it_refuses_with_is_a_reason_the_decisions_already_list_and_not_an_ending(self):
        for reason in ("missing_setting", "unknown_setting", "tool_not_installed", "no_login"):
            self.assertIn(reason, fixed.REASONS_BY_ENDING["could_not_start"])
            self.assertNotIn(reason, fixed.ENDINGS)


if __name__ == "__main__":
    unittest.main()
