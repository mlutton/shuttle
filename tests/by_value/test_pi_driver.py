"""By value: the pi driver's settings, check, set-up, launch command and reading of the event stream.

No test starts a process. Most event lines are made here in the form of pi's documentation for its
JSON mode, with made-up counts. Some tests read the whole of a cleaned copy of a stream pi 1.8.0
printed on a real run (`rehearsal/driver_fixtures/`), the only files opened.
"""

import json
import os
import unittest

from shuttle.core import decisions, pairs
from shuttle.core.drivers import table
from shuttle.core.tokens import MOST

MODELS = "/caller/private/models.json"
SETTINGS = {"provider": "example", "model": "vendor/example:7b", "models_file": MODELS}
FACTS = {
    "tool_found": True,
    "login_found": False,
    "network": True,
    "changes_allowed": True,
    "kind": "plain",
    "memory_limit_bytes": 1 << 29,
}
AREA = "/tmp/area"
COUNTS = ("tokens_in", "tokens_out", "tokens_cached")
UNKNOWN = pairs.cannot_tell()
SAVED = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rehearsal", "driver_fixtures"
)


class WithTheDriver(unittest.TestCase):
    def setUp(self):
        self.assertIn("pi", table.DRIVERS)
        self.driver = table.DRIVERS["pi"]


class TheDriversConstants(WithTheDriver):
    def test_they_are_what_a_driver_of_one_call_in_the_local_pool_says(self):
        driver = self.driver
        self.assertEqual(
            (driver.NAME, driver.POOL, driver.VERSION, driver.STATEMENT, driver.RESUMES),
            ("pi", "local", "1", "file", False),
        )
        self.assertEqual((driver.WORDING, driver.READS), ("", ()))
        self.assertEqual(driver.program(SETTINGS), "pi")
        self.assertIsNone(driver.login_path({"HOME": "/h"}))
        self.assertIsNone(driver.session_record_path())
        self.assertIs(driver.is_session_id("0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"), False)


class TheSettings(WithTheDriver):
    def test_the_values_it_takes(self):
        for name, value in (
            ("provider", "a"),
            ("provider", "A.b_c-9"),
            ("provider", "p" * 64),
            ("model", "m"),
            ("model", "org/name:tag-1.0_x"),
            ("model", "m" * 100),
            ("models_file", "/models.json"),
            ("models_file", "/a folder/with spaces/models.json"),
        ):
            with self.subTest(name=name, value=value):
                self.assertIsNone(self.driver.settings_refusal({**SETTINGS, name: value}))

    def test_each_refused_value_is_a_missing_setting_with_a_line_that_does_not_hold_it(self):
        url = "http://model-server.invalid:8080/v1"
        for name, value in (
            ("provider", url),
            ("provider", "-provider-secret"),
            ("provider", ".hidden-secret"),
            ("provider", "has secret space"),
            ("provider", "p" * 65),
            ("provider", ""),
            ("provider", 90210),
            ("model", "-model-secret"),
            ("model", "model secret"),
            ("model", "model-secret\n"),
            ("model", "m" * 101),
            ("model", ""),
            ("model", ["model-secret"]),
            ("models_file", url),
            ("models_file", url + "/models.json"),
            ("models_file", "relative-secret/models.json"),
            ("models_file", "models.json"),
            ("models_file", "/secret/.pi/agent"),
            ("models_file", "/secret/.pi/agent/auth.json"),
            ("models_file", "/secret/models.json/"),
            ("models_file", "/secret/Models.json"),
            ("models_file", "/secret/my-models.json"),
            ("models_file", "/secret\0/models.json"),
            ("models_file", 90210),
        ):
            with self.subTest(name=name, value=value):
                reason, line = self.driver.settings_refusal({**SETTINGS, name: value})
                self.assertEqual(reason, "missing_setting")
                self.assertIn(f"setting '{name}'", line)
                self.assertIn("; give ", line)
                for held in ("secret", "model-server.invalid", "90210"):
                    self.assertNotIn(held, line)

    def test_a_setting_left_out_is_missing(self):
        for name in SETTINGS:
            with self.subTest(name):
                left = {k: v for k, v in SETTINGS.items() if k != name}
                reason, line = self.driver.settings_refusal(left)
                self.assertEqual(reason, "missing_setting")
                self.assertIn(f"setting '{name}'", line)

    def test_an_unknown_setting_is_named_without_its_value_and_comes_first(self):
        reason, line = self.driver.settings_refusal({"base_url": "http://secret.invalid"})
        self.assertEqual(reason, "unknown_setting")
        self.assertIn("base_url; remove it", line)
        self.assertNotIn("secret", line)


class TheCheck(WithTheDriver):
    """Each row of the table, and its place in the order: a row's request also breaks later
    rows, so the reason shown is the row's own."""

    def test_each_row_in_its_order(self):
        broken = {
            "kind": "statement_in_notice",
            "memory_limit_bytes": None,
            "network": False,
            "tool_found": False,
        }
        rows = (
            ({**SETTINGS, "extra": 1}, broken, "unknown_setting", "extra"),
            ({**SETTINGS, "model": "-x"}, broken, "missing_setting", "setting 'model'"),
            (SETTINGS, broken, "unknown_setting", "only kind 'plain'"),
            (SETTINGS, {**broken, "kind": "plain"}, "missing_setting", "memory_limit_bytes"),
            (
                SETTINGS,
                {"network": False, "tool_found": False},
                "unknown_setting",
                "cannot enforce network off",
            ),
            (
                SETTINGS,
                {"network": None, "tool_found": False},
                "missing_setting",
                "say 'on'",
            ),
            (SETTINGS, {"tool_found": False}, "tool_not_installed", "install it"),
        )
        for settings, facts, reason, words in rows:
            with self.subTest(words):
                got, line = self.driver.check(settings, {**FACTS, **facts})
                self.assertEqual(got, reason)
                self.assertIn(words, line)
                self.assertNotIn(MODELS, line)

    def test_any_value_of_changes_to_the_place_passes(self):
        for changes in (True, False, None):
            with self.subTest(changes):
                self.assertIsNone(
                    self.driver.check(SETTINGS, {**FACTS, "changes_allowed": changes})
                )

    def test_a_kind_no_one_knows_is_refused_too(self):
        got, _ = self.driver.check(SETTINGS, {**FACTS, "kind": "no-such-kind"})
        self.assertEqual(got, "unknown_setting")

    def test_a_request_that_names_no_cap_is_refused_by_the_driver_facts_the_core_makes(self):
        document = {"kind": "plain", "network": "on"}
        facts = decisions.driver_facts(document, True, False)
        self.assertEqual(self.driver.check(SETTINGS, facts)[0], "missing_setting")


class TheSetUpAndTheCommand(WithTheDriver):
    def test_the_three_requests(self):
        self.assertEqual(
            self.driver.setup_requests(SETTINGS, {"HOME": "/h"}),
            [
                {"action": "copy", "name": "home/.pi/agent/models.json", "source": MODELS},
                {
                    "action": "write",
                    "name": "home/.pi/agent/settings.json",
                    "text": '{"cacheWarming": "off"}\n',
                },
                {
                    "action": "variable",
                    "variable": "PI_CODING_AGENT_DIR",
                    "in_run_area": "home/.pi/agent",
                },
            ],
        )

    def test_the_command_is_these_words_and_no_prompt(self):
        context = {"program": "/usr/bin/tool", "place": "/place", "run_area": AREA}
        self.assertEqual(
            self.driver.launch(SETTINGS, context),
            {
                "argv": [
                    "/usr/bin/tool",
                    "-p",
                    "--mode",
                    "json",
                    "--no-session",
                    "--offline",
                    "--no-mcp",
                    "--no-skills",
                    "--no-extensions",
                    "--no-approve",
                    "--provider",
                    "example",
                    "--model",
                    "vendor/example:7b",
                ]
            },
        )

    def test_what_it_declares(self):
        self.assertEqual(
            self.driver.declare(),
            {
                "loads_by_itself": [
                    "the copied models file",
                    "the written settings file",
                    "AGENTS.md or CLAUDE.md in the place",
                ],
                "runs_by_itself": ["shell commands the model chooses, inside the box"],
                "needs_setup": [
                    "the caller's models file copied into a tool folder in the executor's own "
                    "home, in the run area",
                    "a settings file written there that turns cache warming off",
                    "the variable that points the tool at that folder",
                ],
            },
        )

    def test_its_output_is_its_standard_output_and_error_with_no_final_message(self):
        self.assertEqual(
            self.driver.output_files(AREA),
            {
                "events": f"{AREA}/shuttle-standard-output",
                "standard_output": f"{AREA}/shuttle-standard-output",
                "standard_error": f"{AREA}/shuttle-standard-error",
            },
        )


def line(**event):
    return (json.dumps(event).encode() + b"\n", False)


def ended(message):
    return line(type="message_end", message=message)


def usage(input=100, output=10, cacheRead=30, cacheWrite=5):
    return {
        "input": input,
        "output": output,
        "cacheRead": cacheRead,
        "cacheWrite": cacheWrite,
        "totalTokens": 1,
    }


def reply(stop="stop", held=None):
    return {
        "role": "assistant",
        "stopReason": stop,
        "usage": usage() if held is None else held,
    }


SETTLED = line(type="agent_settled", aborted=False)
SECOND = reply("toolUse", usage(input=7, output=3, cacheRead=2, cacheWrite=0))


def stream(*lines):
    return [
        line(type="session", version=3, id="made-up", cwd="/place"),
        line(type="agent_start"),
        line(type="turn_start"),
        line(type="message_start", message={"role": "user"}),
        ended({"role": "user"}),
        ended(SECOND),
        ended({"role": "toolResult"}),
        line(type="tool_execution_end", toolCallId="c"),
        ended(reply("length")),
        *lines,
        line(type="agent_end", messages=[], willRetry=False),
        SETTLED,
    ]


class Reading(WithTheDriver):
    def observe(self, lines):
        saved = {"events": lines, "last_message": None, "session_record": None}
        return self.driver.observe(SETTINGS, saved)

    def tokens(self, lines):
        group = self.observe(lines)["group"]
        return tuple(group[name] for name in COUNTS)


class TheTokenSums(Reading):
    def test_the_replies_are_summed_with_the_cached_tokens_inside_the_tokens_in(self):
        self.assertEqual(
            self.tokens(stream()), (pairs.value(144), pairs.value(13), pairs.value(32))
        )

    def test_every_listed_event_is_taken(self):
        others = [
            line(type=kind)
            for kind in (
                "turn_end",
                "message_update",
                "tool_execution_start",
                "tool_execution_update",
                "queue_update",
                "session_info_changed",
                "thinking_level_changed",
            )
        ]
        extra = [ended({"role": "system"}), (b"\n", False), (b"  \r\n", False)]
        self.assertEqual(self.tokens(stream(*others, *extra))[0], pairs.value(144))

    def test_a_settled_stream_with_no_reply_has_none(self):
        self.assertEqual(
            self.tokens([line(type="agent_start"), ended({"role": "user"}), SETTLED]),
            (pairs.none(),) * 3,
        )

    def test_a_count_of_nothing_is_a_value(self):
        zero = reply(held=usage(0, 0, 0, 0))
        self.assertEqual(self.tokens([ended(zero), SETTLED]), (pairs.value(0),) * 3)


def compaction_start():
    return line(type="compaction_start", reason="threshold")


def compaction_end(**fields):
    event = {
        "type": "compaction_end",
        "aborted": False,
        "willRetry": False,
        "result": {"usage": {"input": 11, "output": 4, "cacheRead": 0, "cacheWrite": 0}},
    }
    return line(**{**event, **fields})


class ACompactionIsAModelCall(Reading):
    def test_a_compaction_is_summed_from_its_own_usage(self):
        self.assertEqual(
            self.tokens(stream(compaction_start(), compaction_end())),
            (pairs.value(155), pairs.value(17), pairs.value(32)),
        )

    def test_a_whole_compaction_with_no_assistant_reply_is_summed_not_none(self):
        lines = [line(type="agent_start"), compaction_start(), compaction_end(), SETTLED]
        self.assertEqual(self.tokens(lines), (pairs.value(11), pairs.value(4), pairs.value(0)))

    def test_a_compaction_that_is_not_whole_leaves_every_count_cannot_tell(self):
        """Every row of the loop pins the answer the driver gave before compactions were listed;
        only the bad-number row after it is new behaviour."""
        held = {"usage": usage(1, 1, 1, 1)}
        no_aborted = {"type": "compaction_end", "willRetry": False, "result": held}
        no_retry = {"type": "compaction_end", "aborted": False, "result": held}
        rows = {
            "no end": stream(compaction_start()),
            "no end before another start": stream(
                compaction_start(), compaction_start(), compaction_end()
            ),
            "an end with no start": stream(compaction_end()),
            "aborted": stream(compaction_start(), compaction_end(aborted=True)),
            "aborted not said": stream(compaction_start(), line(**no_aborted)),
            "will retry": stream(compaction_start(), compaction_end(willRetry=True)),
            "will retry not said": stream(compaction_start(), line(**no_retry)),
            "will retry a zero": stream(compaction_start(), compaction_end(willRetry=0)),
            "no result": stream(compaction_start(), compaction_end(result=None)),
            "usage that is a number": stream(
                compaction_start(), compaction_end(result={"usage": 5})
            ),
            "no usage": stream(compaction_start(), compaction_end(result={})),
            "a start after settled": [*stream(), compaction_start()],
            "an end after settled": [*stream(compaction_start()), compaction_end()],
            "a whole one after settled": [*stream(), compaction_start(), compaction_end()],
            "a retry beside a whole one": stream(
                compaction_start(), compaction_end(), line(type="auto_retry_start")
            ),
        }
        for label, lines in rows.items():
            with self.subTest(label):
                self.assertEqual(self.tokens(lines), (UNKNOWN,) * 3)
        bad = {"usage": {"input": 11, "output": "4", "cacheRead": 0, "cacheWrite": 0}}
        self.assertEqual(
            self.tokens(stream(compaction_start(), compaction_end(result=bad))),
            (pairs.value(155), UNKNOWN, pairs.value(32)),
        )


class TheRepliesThatStoppedAtTheOutputCap(Reading):
    def length_stops(self, lines):
        return self.observe(lines).get("length_stops")

    def test_every_assistant_reply_that_stopped_at_length_is_counted(self):
        self.assertEqual(self.length_stops(stream()), 1)  # the helper's stream holds one
        others = [ended(reply(stop)) for stop in ("stop", "toolUse", "error")]
        no_cap = [line(type="agent_start"), *others, SETTLED]
        self.assertEqual(self.length_stops(no_cap), 0)
        self.assertEqual(self.length_stops(stream(ended(reply("length")))), 2)
        not_assistant = [
            ended({"role": "toolResult", "stopReason": "length"}),
            ended({"role": "user", "stopReason": "length"}),
        ]
        self.assertEqual(self.length_stops(stream(*not_assistant)), 1)

    def test_a_stream_with_a_line_that_is_not_whole_still_counts_the_length_stops_it_read(self):
        lines = [(b"[1, 2]\n", False), ended(reply("length")), SETTLED]
        got = self.observe(lines)
        self.assertEqual(got.get("length_stops"), 1)
        self.assertEqual(tuple(got["group"][name] for name in COUNTS), (UNKNOWN,) * 3)

    def test_no_stream_counts_zero(self):
        saved = {"events": None, "last_message": None, "session_record": None}
        self.assertEqual(self.driver.observe(SETTINGS, saved).get("length_stops"), 0)


class ARowThatFailsLeavesEveryCountCannotTell(Reading):
    def assert_cannot_tell(self, rows):
        for label, lines in rows.items():
            with self.subTest(label):
                self.assertEqual(self.tokens(lines), (UNKNOWN,) * 3)

    def test_t1_the_stream_is_there_and_every_line_is_a_whole_object(self):
        whole, _ = ended(reply())
        self.assertEqual(self.tokens(None), (UNKNOWN,) * 3)
        self.assert_cannot_tell(
            {
                "a cut line that parses": stream((whole, True)),
                "a cut blank line": stream((b"   ", True)),
                "a line left half written": [*stream(), (whole[:20], False)],
                "text": stream((b"warming up\n", False)),
                "a list": stream((b"[1]\n", False)),
                "a number": stream((b"7\n", False)),
                "not text": stream((b"\xff\xfe\xfd\n", False)),
                "nested too deeply": stream((b"[" * 200000, False)),
                "no line at all": [],
            }
        )

    def test_t2_every_type_is_one_that_is_listed(self):
        self.assert_cannot_tell(
            {
                label: stream(line(**event))
                for label, event in {
                    "a retry": {"type": "auto_retry_start"},
                    "the end of a retry": {"type": "auto_retry_end"},
                    "a summary retry": {"type": "summarization_retry_finished"},
                    "an entry": {"type": "entry_appended"},
                    "an error": {"type": "error"},
                    "no type": {"message": {}},
                    "a type that is a list": {"type": ["message_end"]},
                    "a type that is an object": {"type": {}},
                }.items()
            }
        )

    def test_t3_the_stream_settles_once_not_aborted_with_no_message_after(self):
        unsettled = stream()[:-1]
        self.assert_cannot_tell(
            {
                "never": unsettled,
                "twice": [*stream(), SETTLED],
                "aborted": [*unsettled, line(type="agent_settled", aborted=True)],
                "aborted not said": [*unsettled, line(type="agent_settled")],
                "aborted a zero": [*unsettled, line(type="agent_settled", aborted=0)],
                "a reply after": [*stream(), ended(reply())],
                "a user message after": [*stream(), ended({"role": "user"})],
            }
        )

    def test_t4_every_ended_message_has_a_known_role_and_a_tool_result_no_usage(self):
        self.assert_cannot_tell(
            {
                "no message": stream(line(type="message_end")),
                "a message that is text": stream(ended("assistant")),
                "no role": stream(ended({})),
                "a role not listed": stream(ended({"role": "compactionSummary"})),
                "a role that is a list": stream(ended({"role": ["assistant"]})),
                "usage on a tool result": stream(ended({"role": "toolResult", "usage": usage()})),
                "empty usage on a tool result": stream(
                    ended({"role": "toolResult", "usage": None})
                ),
            }
        )

    def test_t5_every_reply_finished_and_has_usage(self):
        no_stop = reply()
        del no_stop["stopReason"]
        no_usage = reply()
        del no_usage["usage"]
        self.assert_cannot_tell(
            {
                "an error": stream(ended(reply("error"))),
                "aborted": stream(ended(reply("aborted"))),
                "pending": stream(ended(reply("pending"))),
                "deferred": stream(ended(reply("deferred"))),
                "no stop reason": stream(ended(no_stop)),
                "no usage": stream(ended(no_usage)),
                "usage that is a number": stream(ended(reply(held=5))),
            }
        )

    def test_a_failed_call_that_exited_well_is_not_read_as_zero(self):
        failed = reply("error", usage(0, 0, 0, 0))
        self.assert_cannot_tell(
            {"the whole run": [ended({"role": "user"}), ended(failed), SETTLED]}
        )


class OneCountThatCannotBeSummedLeavesTheOthers(Reading):
    """T6, per count: each key a count needs is a whole number from 0 in every reply."""

    def test_each_key_takes_only_the_counts_that_need_it(self):
        everything = (pairs.value(144), pairs.value(13), pairs.value(32))
        needs = {"input": (0,), "cacheWrite": (0,), "cacheRead": (0, 2), "output": (1,)}
        bad = {"left out": None, "negative": -1, "a boolean": True, "a fraction": 1.5}
        bad.update({"text": "5", "too large": 2**63, "a list": [1]})
        rows = [(key, how, held) for key in needs for how, held in bad.items()]
        for key, how, held in rows:
            with self.subTest(key=key, how=how):
                counts = {**usage(7, 3, 2, 0), key: held}
                if how == "left out":
                    del counts[key]
                expected = tuple(
                    UNKNOWN if at in needs[key] else value for at, value in enumerate(everything)
                )
                lines = [ended(reply(held=usage())), ended(reply(held=counts)), SETTLED]
                self.assertEqual(self.tokens(lines), expected)

    def test_a_count_of_the_most_a_record_holds_is_a_value_as_it_already_was(self):
        at_most = reply(held=usage(MOST, 0, 0, 0))
        self.assertEqual(
            self.tokens([ended(at_most), SETTLED]),
            (pairs.value(MOST), pairs.value(0), pairs.value(0)),
        )

    def test_a_sum_of_tokens_in_past_the_most_is_cannot_tell_and_the_other_counts_stay(self):
        past = reply(held=usage(MOST, 5, 1, 0))
        self.assertEqual(
            self.tokens([ended(past), SETTLED]), (UNKNOWN, pairs.value(5), pairs.value(1))
        )

    def test_one_count_past_the_most_is_cannot_tell(self):
        past = reply(held=usage(0, MOST + 1, 0, 0))
        self.assertEqual(
            self.tokens([ended(past), SETTLED]), (pairs.value(0), UNKNOWN, pairs.value(0))
        )

    def test_a_sum_over_replies_past_the_most_is_cannot_tell(self):
        large = reply(held=usage(0, MOST, 0, 0))
        one = reply(held=usage(0, 1, 0, 0))
        self.assertEqual(self.tokens([ended(large), SETTLED])[1], pairs.value(MOST))
        self.assertEqual(self.tokens([ended(large), ended(one), SETTLED])[1], UNKNOWN)

    def test_a_number_too_long_to_read_is_a_line_that_is_not_an_object(self):
        long = b'{"type":"message_end","n":' + b"9" * 5000 + b"}"
        self.assertEqual(self.tokens([(long, False), SETTLED]), (UNKNOWN,) * 3)


def refused_forms(whole):
    """The same line of the tool, written four ways the shared line reader refuses."""
    text = whole.decode()
    deep = json.loads(text)
    deep["deep"] = json.loads("[" * 64 + "]" * 64)
    return {
        "with a key twice": text.replace('{"type"', '{"type": "message_end", "type"', 1).encode(),
        "as UTF-16": text.encode("utf-16"),
        "with a byte order mark": b"\xef\xbb\xbf" + whole,
        "nested 65 deep": json.dumps(deep).encode(),
    }


class ALineTheReaderRefusesLeavesEveryCountCannotTell(Reading):
    def test_the_usage_line_is_one_the_reader_reads_when_it_is_whole(self):
        whole, _ = ended(reply(held=usage(1, 2, 3, 0)))
        self.assertEqual(
            self.tokens(stream((whole, False))),
            (pairs.value(148), pairs.value(15), pairs.value(35)),
        )

    def test_a_usage_line_written_a_way_it_refuses_gives_no_count(self):
        whole, _ = ended(reply(held=usage(1, 2, 3, 0)))
        for label, refused in refused_forms(whole).items():
            with self.subTest(label):
                self.assertEqual(self.tokens(stream((refused, False))), (UNKNOWN,) * 3)


class TheOtherFields(Reading):
    def test_they_are_as_listed(self):
        got = self.observe(stream())
        named = {
            "executor_driver_name": pairs.value("pi"),
            "executor_driver_version": pairs.value("1"),
            "tokens_in": pairs.value(144),
            "tokens_out": pairs.value(13),
            "tokens_cached": pairs.value(32),
            "activity": pairs.value(1),
        }
        rest = (
            "tool_version",
            "model",
            "effort",
            "session_id",
            "refused_actions",
            "quota_level",
            "quota_window_minutes",
            "vendor_limit_reached",
            "vendor_limit_reset",
            "tool_made_own_commits",
            "load_lists_differ",
            "load_lists_kept_file",
            "changed_self_loaded_file",
            "waiting_question",
        )
        self.assertEqual(got["group"], {**named, **{name: UNKNOWN for name in rest}})
        self.assertIs(got["reply_given"], False)
        self.assertEqual(got["session_ids"], {"named": 0, "differ": False, "unshaped": False})

    def test_activity_counts_finished_tool_calls_and_needs_only_whole_lines(self):
        finished = line(type="tool_execution_end", toolCallId="d")
        for label, lines, expected in (
            ("two", stream(finished), pairs.value(2)),
            ("none", [SETTLED], pairs.value(0)),
            ("a stream that does not settle", [finished], pairs.value(1)),
            ("a type not listed", [finished, line(type="auto_retry_end")], pairs.value(1)),
            ("a cut line", [finished, (b'{"type":"agent_end"', True)], UNKNOWN),
            ("a line that is not an object", [finished, (b"x\n", False)], UNKNOWN),
            ("no stream", None, UNKNOWN),
        ):
            with self.subTest(label):
                self.assertEqual(self.observe(lines)["group"]["activity"], expected)


def saved(name):
    with open(os.path.join(SAVED, name), "rb") as f:
        return [(held, False) for held in f]


class TheStreamsPi180PrintedOnARealRun(Reading):
    """Cleaned copies, saved by a probe from a real run. Both read as the driver already read them: each test
    pins what held before the real streams were here."""

    def test_a_call_with_a_tool_use_is_summed_over_the_assistant_messages_alone_as_it_already_was(
        self,
    ):
        group = self.observe(saved("pi-1.8.0-tool-call.jsonl"))["group"]
        # `turn_end` and `agent_end` repeat the usage, so only the assistant messages are summed
        self.assertEqual(group["tokens_in"], pairs.value(2773))
        self.assertEqual(group["tokens_out"], pairs.value(32))
        self.assertEqual(group["tokens_cached"], pairs.value(1394))
        self.assertEqual(group["activity"], pairs.value(1))
        for name in ("tool_version", "model", "effort", "session_id"):
            with self.subTest(name):
                self.assertEqual(group[name], UNKNOWN)

    def test_a_call_to_a_server_that_was_not_reached_has_no_counts_as_it_already_had_none(self):
        """The stream also holds types the driver does not list (a retry, an entry), which leave
        the counts `cannot tell` by themselves; the `error` stop rule alone is the row of
        `test_t5_every_reply_finished_and_has_usage`."""
        self.assertEqual(self.tokens(saved("pi-1.8.0-unreachable.jsonl")), (UNKNOWN,) * 3)


class TheInputVersionThatAddsIt(unittest.TestCase):
    def document(self, version):
        return {
            "format_version": version,
            "request_id": "req-1",
            "records_location": "/some/records",
            "thread": "t-1",
            "round": 1,
            "kind": "plain",
            "place": "/some/place",
            "time_limit_seconds": 60,
            "memory_limit_bytes": 1 << 29,
            "network": "on",
            "executor": {"name": "pi", "settings": dict(SETTINGS)},
        }

    def test_an_older_document_naming_it_is_unknown_executor_and_a_current_one_is_taken(self):
        for version in (2, 3):
            with self.subTest(version):
                got = decisions.validate_document(self.document(version))
                self.assertEqual(
                    got["refusal"], {"reason": "unknown_executor", "step": "input_check"}
                )
                self.assertIn("pi", got["problem"])
                self.assertIn("4", got["problem"])
        got = decisions.validate_document(self.document(4))
        self.assertIsNone(got["refusal"], got["problem"])
