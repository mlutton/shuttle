"""By value: which facts make which entry of the receipt's anomalies list, and the fixed list of
kinds. Plain facts in, entries out; no world."""

import unittest

from shuttle.core import anomalies, evidence, fixed, run_area

OK = ["folder", "folder"]


def entries(**facts):
    return anomalies.entries(facts)


class TheFixedListOfKinds(unittest.TestCase):
    def test_the_kinds_and_the_one_fact_each_entry_carries(self):
        self.assertEqual(
            fixed.ANOMALY_KINDS,
            {
                "link_on_a_read_path": "path",
                "statement_file_left_by_first_call": "path",
                "two_session_ids": "count",
                "session_id_not_shaped_like_one": "count",
                "box_not_seen_empty": "call",
            },
        )
        self.assertEqual(fixed.ANOMALY_CALLS, ("instruction", "closing"))

    def test_every_entry_made_has_a_kind_from_the_list_and_only_its_fact(self):
        every = entries(
            reads=[("out/events.jsonl", OK, "link")],
            statement_left=True,
            session_ids={"named": 2, "differ": True, "unshaped": True},
            boxes_not_empty=["instruction", "closing"],
        )
        self.assertEqual([e["kind"] for e in every], [*fixed.ANOMALY_KINDS, "box_not_seen_empty"])
        for entry in every:
            self.assertEqual(set(entry), {"kind", fixed.ANOMALY_KINDS[entry["kind"]]})


class AnOrdinaryRun(unittest.TestCase):
    def test_makes_no_entry(self):
        self.assertEqual(
            entries(
                reads=[("shuttle-statement.json", ["folder"], "missing"), ("out/e", OK, "file")],
                statement_left=False,
                session_ids={"named": 1, "differ": False, "unshaped": False},
                boxes_not_empty=[],
            ),
            [],
        )

    def test_a_fact_that_is_missing_makes_no_entry(self):
        self.assertEqual(entries(), [])
        self.assertEqual(entries(session_ids=None), [])


class ALinkOnAReadPath(unittest.TestCase):
    def test_which_looks_make_a_link_met(self):
        rows = [
            # (what each folder above looked like, what the name looked like, whether met)
            (["folder"], "link", True),  # the name itself
            (["folder", "link"], "missing", True),  # a folder on the way
            (["link", "folder"], "file", True),  # the run area itself
            (["folder", "folder"], "file", False),
            (["folder"], "missing", False),
            (["folder"], "folder", False),
            (["folder"], "other", False),  # a pipe or a device is odd, but it is not a link
            (["folder", "other"], "missing", False),
        ]
        for above, last, met in rows:
            with self.subTest(above=above, last=last):
                self.assertIs(anomalies.link_met(above, last), met)

    def test_the_entry_names_the_path_relative_to_the_run_area_once(self):
        got = entries(
            reads=[
                ("out/events.jsonl", ["folder", "link"], "missing"),
                ("shuttle-standard-error", ["folder"], "link"),
                ("out/events.jsonl", ["folder", "link"], "missing"),
                ("out/last-message.txt", ["folder", "folder"], "file"),
            ]
        )
        self.assertEqual(
            got,
            [
                {"kind": "link_on_a_read_path", "path": "out/events.jsonl"},
                {"kind": "link_on_a_read_path", "path": "shuttle-standard-error"},
            ],
        )


class AStatementFileTheFirstCallLeft(unittest.TestCase):
    def test_is_an_entry_with_the_statements_own_path(self):
        self.assertEqual(
            entries(statement_left=True),
            [{"kind": "statement_file_left_by_first_call", "path": run_area.STATEMENT_NAME}],
        )

    def test_is_none_when_the_flag_is_false(self):
        self.assertEqual(entries(statement_left=False), [])


class TheSessionIdsOfTheFirstCallsStream(unittest.TestCase):
    def test_each_row_of_what_the_stream_said(self):
        rows = [
            # (named, differ, unshaped) -> the kinds made
            ((1, False, False), []),
            ((2, False, False), []),
            ((2, True, False), ["two_session_ids"]),
            ((1, False, True), ["session_id_not_shaped_like_one"]),
            ((3, True, True), ["two_session_ids", "session_id_not_shaped_like_one"]),
        ]
        for (named, differ, unshaped), kinds in rows:
            with self.subTest(named=named, differ=differ, unshaped=unshaped):
                got = entries(session_ids={"named": named, "differ": differ, "unshaped": unshaped})
                self.assertEqual([e["kind"] for e in got], kinds)
                self.assertTrue(all(e["count"] == named for e in got))


class ABoxNotSeenEmpty(unittest.TestCase):
    def test_names_the_call_in_the_order_the_calls_are_made(self):
        for calls in (
            ["instruction"],
            ["closing"],
            ["instruction", "closing"],
            ["closing", "instruction"],
        ):
            with self.subTest(calls=calls):
                got = entries(boxes_not_empty=calls)
                self.assertEqual(
                    [e["call"] for e in got],
                    [c for c in fixed.ANOMALY_CALLS if c in calls],
                )

    def test_a_call_that_is_not_on_the_list_makes_no_entry(self):
        self.assertEqual(entries(boxes_not_empty=["setup"]), [])


class TheLinksOnTheWayToTheSessionRecord(unittest.TestCase):
    LEVELS = ("home", ".codex", "sessions", r"rollout-[^/]+\.jsonl")

    def test_a_link_on_the_way_is_named_and_a_link_off_the_way_is_not(self):
        seen = {
            "home": (
                "folder",
                {
                    ".codex": (
                        "folder",
                        {
                            "sessions": ("link", {}),
                            "elsewhere": ("link", {}),
                        },
                    )
                },
            ),
            "other": ("link", {}),
        }
        self.assertEqual(
            evidence.links_on_the_way(self.LEVELS, seen), [("home", ".codex", "sessions")]
        )

    def test_a_link_where_the_record_is_expected_is_named(self):
        seen = {
            "home": (
                "folder",
                {".codex": ("folder", {"sessions": ("folder", {"rollout-1.jsonl": ("link", {})})})},
            )
        }
        self.assertEqual(
            evidence.links_on_the_way(self.LEVELS, seen),
            [("home", ".codex", "sessions", "rollout-1.jsonl")],
        )

    def test_a_real_folder_with_no_link_gives_none(self):
        seen = {"home": ("folder", {".codex": ("folder", {})})}
        self.assertEqual(evidence.links_on_the_way(self.LEVELS, seen), [])
