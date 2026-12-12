"""By value: finding the tool's session record after a run, keeping it, and reading it.

The decision (`shuttle.core.evidence.which_session_record`) is a table over plain data. The run is
on the simulated world with the Codex driver (a stand-in program, no login, no real tool): the
stand-in leaves its session record where the tool writes it, and the receipt, the records folder
and what the driver read are looked at. The saved text is hand-made (tests/by_value/saved_output/).
The real command and the real boundary are in tests/boundary/test_session_record.py.
"""

import hashlib
import importlib
import itertools
import os
import sys
import unittest

from shuttle.core import evidence, exit_codes, run_area
from shuttle.core.drivers import codex, command

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")

SAVED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "saved_output")
PROGRAM = "co" + "dex"
AREA = "/tmp/shuttle-run-area-" + f"{1:032x}"  # the first run's area: named for its run part
LOGIN = "/h/.codex/auth.json"
INSTRUCTION = "Do the task."
SESSIONS = f"{AREA}/home/.codex/sessions"
DAY = f"{SESSIONS}/2026/11/28"
RECORD = f"{DAY}/rollout-2026-11-28T10-00-00-0001.jsonl"
KEPT = "/records/inj-1.session-file.kept"
LEVELS = codex.session_record_path()


def saved(name):
    with open(os.path.join(SAVED, name), encoding="utf-8") as f:
        return f.read()


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def tree(*paths):
    """What looking at a run area's names gave: each path is names joined by "/", the last with the
    look at it ("file" unless said), every name above it a folder."""
    seen = {}
    for path in paths:
        names, _, look = path.partition("=")
        parts = names.split("/")
        here = seen
        for part in parts[:-1]:
            here = here.setdefault(part, ("folder", {}))[1]
        here[parts[-1]] = (look or "file", {})
    return seen


def named(*names):
    return ("home", ".codex", "sessions", *names)


def under(*paths):
    return tree(*(f"home/.codex/sessions/{p}" for p in paths))


class TheDecision(unittest.TestCase):
    def decide(self, seen):
        return evidence.which_session_record(LEVELS, seen)

    def test_exactly_one_regular_file_where_the_tool_writes_is_the_one_to_keep(self):
        found = self.decide(under("2026/11/28/rollout-a.jsonl"))
        self.assertEqual(found, ("copy", named("2026", "11", "28", "rollout-a.jsonl")))

    def test_nothing_there_reads_none_at_every_depth(self):
        for label, seen in (
            ("no home", {}),
            ("no tool home", tree("home/other=file")),
            ("no sessions folder", tree("home/.codex/config.toml")),
            (
                "an empty sessions folder",
                {"home": ("folder", {".codex": ("folder", {"sessions": ("folder", {})})})},
            ),
            ("a year with no month", under("2026/x")),
            (
                "an empty day",
                {
                    "home": (
                        "folder",
                        {
                            ".codex": (
                                "folder",
                                {
                                    "sessions": (
                                        "folder",
                                        {
                                            "2026": (
                                                "folder",
                                                {"11": ("folder", {"28": ("folder", {})})},
                                            )
                                        },
                                    )
                                },
                            )
                        },
                    )
                },
            ),
            (
                "only names the tool does not write",
                under(
                    "2026/11/28/notes.txt", "2026/11/28/rollout-a.jsonl.tmp", "old/rollout-a.jsonl"
                ),
            ),
        ):
            with self.subTest(label):
                self.assertEqual(self.decide(seen), ("none", ()))

    def test_several_files_cannot_be_told_and_none_is_picked(self):
        for label, files in (
            ("one day", ("2026/11/28/rollout-a.jsonl", "2026/11/28/rollout-b.jsonl")),
            ("two days", ("2026/11/28/rollout-a.jsonl", "2026/11/29/rollout-a.jsonl")),
            ("two years", ("2025/01/01/rollout-a.jsonl", "2026/11/28/rollout-z.jsonl")),
        ):
            with self.subTest(label):
                self.assertEqual(self.decide(under(*files)), ("cannot_tell", ()))

    def test_anything_but_a_plain_folder_or_file_on_the_way_cannot_be_told(self):
        good = "2026/11/28/rollout-a.jsonl"
        for look, where in itertools.product(
            ("link", "other", "file"), ("2026", "2026/11", "2026/11/28")
        ):
            with self.subTest(look=look, where=where):
                below = () if look == "file" else (good,)  # a file has nothing below it
                self.assertEqual(self.decide(under(f"{where}={look}", *below)), ("cannot_tell", ()))
        for look in ("link", "other", "folder"):
            with self.subTest(record=look):
                seen = under(f"2026/11/28/rollout-a.jsonl={look}")
                self.assertEqual(self.decide(seen), ("cannot_tell", ()))
        for part, look in itertools.product(
            ("home", "home/.codex", "home/.codex/sessions"), ("link", "other", "file")
        ):
            with self.subTest(part=part, look=look):
                self.assertEqual(self.decide(tree(f"{part}={look}")), ("cannot_tell", ()))

    def test_an_odd_name_is_never_passed_over_for_a_good_file_beside_it(self):
        seen = under("2026/11/28/rollout-a.jsonl", "2026/11/28/rollout-b.jsonl=link")
        self.assertEqual(self.decide(seen), ("cannot_tell", ()))

    def test_which_names_are_on_the_way_at_each_depth(self):
        rows = [
            (0, "home", True),
            (0, "tmp", False),
            (1, ".codex", True),
            (1, "other", False),
            (2, "sessions", True),
            (3, "2026", True),
            (3, "26", False),
            (3, "202a", False),
            (4, "11", True),
            (4, "1", False),
            (5, "28", True),
            (5, "28x", False),
            (6, "rollout-2026-11-28T10-00-00-0001.jsonl", True),
            (6, "rollout-.jsonl", False),
            (6, "rollout-a.jsonl.tmp", False),
            (6, "notes.jsonl", False),
        ]
        for depth, name, expected in rows:
            with self.subTest(depth=depth, name=name):
                self.assertEqual(evidence.on_the_way(LEVELS, depth, name), expected)

    def test_the_kept_name_is_the_request_id_and_session_file_with_dashes(self):
        self.assertEqual(
            evidence.kept_name("req-1", evidence.SESSION_FILE), "req-1.session-file.kept"
        )

    def test_the_command_driver_has_no_place_for_one_and_the_codex_driver_has_one_in_its_home(self):
        self.assertIsNone(command.session_record_path())
        self.assertEqual(LEVELS[:3], (run_area.HOME_NAME, r"\.codex", "sessions"))


def document():
    return scenes.document(
        executor={"name": PROGRAM, "settings": {"model": "example-model", "effort": "low"}},
        network="off",
        changes_to_place="allowed",
        kind="statement_in_notice",
        instruction=INSTRUCTION,
        statement_location="/out/statement.json",
        instruction_hash=sha(INSTRUCTION),
    )


class TheRun(unittest.TestCase):
    def world(self, left=None):
        """A world whose tool leaves `left` (a mapping of path to text, or of path to a way to
        make it: "link:<target>", "pipe", "folder") as it starts."""
        world = scenes.scene(document())
        world.variables.update({"HOME": "/h", "PATH": "/bin"})
        for folder in ("/out", "/h/.codex"):
            world.make_folder(folder)
        world.put_file("/h/.codex/config.toml", "made-up settings\n")
        world.put_file(LOGIN, "NOT-A-LOGIN-just-a-stand-in\n")
        world.program(PROGRAM, output=saved("events-finished.jsonl"))

        def leave():
            for path, how in (left or {}).items():
                world.make_folder(path.rpartition("/")[0])
                if how == "pipe":
                    world.put_pipe(path)
                elif how == "folder":
                    world.make_folder(path)
                elif how.startswith("link:"):
                    world.put_link(path, how[5:])
                else:
                    world.put_file(path, how)

        world.on_call("processes.start", leave)
        return world

    def run_it(self, world):
        code, _, err = scenes.run_in(world)
        self.assertEqual((code, err), (exit_codes.of_receipt(scenes.outcome(world)["receipt"]), ""))
        return scenes.outcome(world)["receipt"]

    def test_one_session_record_is_kept_whole_for_the_owner_only_and_the_receipt_says_where(self):
        text = saved("session-record.jsonl")
        world = self.world({RECORD: text})
        receipt = self.run_it(world)
        self.assertEqual(world.text_of(KEPT), text)
        self.assertEqual(world.mode_of(KEPT), 0o600)
        self.assertEqual(
            receipt["execution"]["session_file_kept_at"],
            {"state": "value", "value": {"kept_at": KEPT, "hash": sha(text)}},
        )

    def test_the_file_the_driver_read_is_the_file_that_was_kept(self):
        world = self.world({RECORD: saved("session-record.jsonl")})
        self.run_it(world)
        self.assertEqual(
            [a[0] for a, _ in world.calls("files.read_lines") if a[0] == RECORD], [RECORD]
        )
        self.assertEqual(
            [a for a, _ in world.calls("files.copy_private") if a[0] == RECORD], [(RECORD, KEPT)]
        )

    def test_the_driver_reads_tool_version_model_effort_and_quota_from_it(self):
        world = self.world({RECORD: saved("session-record.jsonl")})
        group = self.run_it(world)["executor_driver"]
        for field, value in (
            ("tool_version", "9.9.9"),
            ("model", "example-model"),
            ("effort", "low"),
            ("quota_level", 12.5),
            ("quota_window_minutes", 300),
            ("vendor_limit_reached", False),
        ):
            self.assertEqual(group[field], {"state": "value", "value": value}, field)

    def test_a_record_that_hit_a_limit_says_so(self):
        world = self.world({RECORD: saved("session-record-limit-reached.jsonl")})
        group = self.run_it(world)["executor_driver"]
        self.assertEqual(group["vendor_limit_reached"], {"state": "value", "value": True})

    def test_no_record_reads_none_and_the_tool_version_cannot_be_told(self):
        for label, left in (
            ("no sessions folder", {}),
            ("an empty sessions folder", {SESSIONS: "folder"}),
            ("an empty day", {DAY: "folder"}),
        ):
            with self.subTest(label):
                world = self.world(left)
                receipt = self.run_it(world)
                self.assertEqual(
                    receipt["execution"]["session_file_kept_at"], {"state": "none", "value": None}
                )
                self.assertNotIn(KEPT, world.files)
                self.assertEqual(
                    receipt["executor_driver"]["tool_version"],
                    {"state": "cannot tell", "value": None},
                )

    def test_a_driver_with_no_place_for_one_reads_none_and_no_folder_is_listed(self):
        world = scenes.scene()
        receipt = self.run_it(world)
        self.assertEqual(
            receipt["execution"]["session_file_kept_at"], {"state": "none", "value": None}
        )
        self.assertEqual([a for a, _ in world.calls("files.list_names") if AREA in a[0]], [])

    def test_a_program_the_box_could_not_start_left_none(self):
        world = self.world()
        world.program(PROGRAM, cannot_exec=True)
        receipt = self.run_it(world)
        self.assertEqual(receipt["ending"]["reason"]["value"], "program_not_started")
        self.assertEqual(
            receipt["execution"]["session_file_kept_at"], {"state": "none", "value": None}
        )

    def test_several_records_cannot_be_told_and_nothing_is_kept_or_read(self):
        other = f"{DAY}/rollout-2026-11-28T11-00-00-0002.jsonl"
        for label, left in (
            ("one day", {RECORD: saved("session-record.jsonl"), other: "{}\n"}),
            (
                "two days",
                {
                    RECORD: saved("session-record.jsonl"),
                    f"{SESSIONS}/2026/11/29/rollout-b.jsonl": "{}\n",
                },
            ),
        ):
            with self.subTest(label):
                world = self.world(left)
                receipt = self.run_it(world)
                unknown = {"state": "cannot tell", "value": None}
                self.assertEqual(receipt["execution"]["session_file_kept_at"], unknown)
                self.assertEqual(receipt["executor_driver"]["tool_version"], unknown)
                self.assertNotIn(KEPT, world.files)
                self.assertFalse(
                    [a for a, _ in world.calls("files.read_lines") if "rollout" in a[0]]
                )
                self.assertEqual(receipt["ending"]["ending"]["value"], "ended_by_itself")

    def test_a_link_or_other_thing_on_the_way_cannot_be_told_and_is_never_followed(self):
        text = saved("session-record.jsonl")
        for label, left in (
            ("a link as the record", {RECORD: "link:/secret"}),
            ("a pipe as the record", {RECORD: "pipe"}),
            ("a folder as the record", {RECORD: "folder"}),
            ("a link as the day", {DAY: "link:/elsewhere", "/elsewhere/rollout-a.jsonl": text}),
            (
                "a link as the sessions folder",
                {SESSIONS: "link:/elsewhere", "/elsewhere/2026/11/28/rollout-a.jsonl": text},
            ),
            (
                "a link beside a good record",
                {RECORD: text, f"{DAY}/rollout-z.jsonl": "link:/secret"},
            ),
        ):
            with self.subTest(label):
                world = self.world(left)
                world.put_file("/secret", "not for the records\n")
                receipt = self.run_it(world)
                self.assertEqual(
                    receipt["execution"]["session_file_kept_at"],
                    {"state": "cannot tell", "value": None},
                )
                self.assertNotIn(KEPT, world.files)
                self.assertNotIn(
                    "not for the records",
                    " ".join(
                        bytes(v).decode(errors="ignore")
                        for k, v in world.files.items()
                        if k.startswith("/records")
                    ),
                )

    def test_a_failure_to_copy_or_to_hash_cannot_be_told_for_that_field_alone(self):
        for operation in ("files.copy_private", "files.hash"):
            with self.subTest(operation):
                world = self.world({RECORD: saved("session-record.jsonl")})
                world.will_raise(operation, OSError("no"), nth=None)
                receipt = self.run_it(world)
                self.assertEqual(
                    receipt["execution"]["session_file_kept_at"],
                    {"state": "cannot tell", "value": None},
                )
                self.assertEqual(receipt["ending"]["ending"]["value"], "ended_by_itself")
                self.assertEqual(
                    receipt["executor_driver"]["tool_version"], {"state": "value", "value": "9.9.9"}
                )

    def test_a_failure_to_look_cannot_be_told_and_the_ending_stands(self):
        world = self.world({RECORD: saved("session-record.jsonl")})
        world.will_raise("files.list_names", OSError("no"), nth=2)  # the first is the sweep's
        receipt = self.run_it(world)
        self.assertEqual(
            receipt["execution"]["session_file_kept_at"], {"state": "cannot tell", "value": None}
        )
        self.assertEqual(receipt["ending"]["ending"]["value"], "ended_by_itself")

    def record_ending_with(self, last):
        """A record whose last token_count line is `last`, after a complete one that read 10.0."""
        first = (
            '{"type":"session_meta","payload":{"id":"t","cli_version":"9.9.9"}}\n'
            '{"type":"turn_context","payload":{"model":"example-model","effort":"low"}}\n'
            '{"type":"event_msg","payload":{"type":"token_count","rate_limits":{"primary":'
            '{"used_percent":10.0,"resets_at":1700000000},"rate_limit_reached_type":null}}}\n'
        )
        return first + last

    def test_a_last_line_cut_mid_line_is_not_passed_over_for_an_earlier_record(self):
        whole = (
            '{"type":"event_msg","payload":{"type":"token_count","rate_limits":{"primary":'
            '{"used_percent":100.0,"resets_at":1700000000},"rate_limit_reached_type":"x"}}}'
        )
        unknown = {"state": "cannot tell", "value": None}
        cut = self.run_it(self.world({RECORD: self.record_ending_with(whole[:90])}))
        group = cut["executor_driver"]
        for field in (
            "quota_level",
            "quota_window_minutes",
            "vendor_limit_reached",
            "vendor_limit_reset",
        ):
            self.assertEqual(group[field], unknown, field)
        self.assertEqual(
            cut["execution"]["session_file_kept_at"]["state"], "value"
        )  # the file is kept whole all the same

    def test_a_complete_last_line_with_no_line_end_is_read(self):
        whole = (
            '{"type":"event_msg","payload":{"type":"token_count","rate_limits":{"primary":'
            '{"used_percent":100.0,"resets_at":1700000000},"rate_limit_reached_type":"x"}}}'
        )
        group = self.run_it(self.world({RECORD: self.record_ending_with(whole)}))["executor_driver"]
        self.assertEqual(group["quota_level"], {"state": "value", "value": 100.0})
        self.assertEqual(group["vendor_limit_reached"], {"state": "value", "value": True})

    def test_a_blank_line_in_the_record_holds_nothing(self):
        whole = (
            '{"type":"event_msg","payload":{"type":"token_count","rate_limits":{"primary":'
            '{"used_percent":100.0,"resets_at":1700000000},"rate_limit_reached_type":"x"}}}'
        )
        text = "\n" + self.record_ending_with("\n  \n" + whole + "\n\n")
        group = self.run_it(self.world({RECORD: text}))["executor_driver"]
        self.assertEqual(group["quota_level"], {"state": "value", "value": 100.0})
        self.assertEqual(group["tool_version"], {"state": "value", "value": "9.9.9"})

    def test_the_session_record_does_not_change_the_other_kept_files(self):
        world = self.world({RECORD: saved("session-record.jsonl")})
        receipt = self.run_it(world)
        for field, what in (
            ("standard_output_kept", "standard-output"),
            ("standard_error_kept", "standard-error"),
        ):
            where = f"/records/inj-1.{what}.kept"
            self.assertEqual(
                receipt["execution"][field],
                {"state": "value", "value": {"kept_at": where, "hash": sha(world.text_of(where))}},
            )
        self.assertEqual(  # this tool leaves no final message
            receipt["execution"]["final_message_kept"], {"state": "none", "value": None}
        )


if __name__ == "__main__":
    unittest.main()
