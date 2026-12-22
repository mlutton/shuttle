"""By value: where a changeset is to go. The destination's shape, the branch-name check and the
refusals at the start, as tables of cases (`shuttle.core.delivery`)."""

import itertools
import unittest

from shuttle.core import decisions as core
from shuttle.core import delivery, fixed

from by_value import test_document as documents

OPENING = "a" * 40
ELSEWHERE = "b" * 40

# (name, accepted): a name `git check-ref-format --branch` and Shuttle's two rules answer to.
BRANCH_NAMES = (
    ("", False),
    ("-x", False),
    ("a..b", False),
    ("a b", False),
    ("a~1", False),
    ("a^b", False),
    ("a:b", False),
    ("a?b", False),
    ("a*b", False),
    ("a[b", False),
    ("a@{b", False),
    ("a\\b", False),
    ("a\0b", False),
    ("a\nb", False),
    ("a\x01b", False),
    ("a\x7fb", False),
    ("x.lock", False),
    ("a/x.lock", False),
    ("a/", False),
    ("/a", False),
    ("a//b", False),
    ("a/.b", False),
    (".a", False),
    ("a.", False),
    ("HEAD", False),
    ("refs/heads/x", False),
    ("refs/x", False),
    ("a" * 200, True),
    ("a" * 201, False),
    ("é" * 100, True),
    ("é" * 101, False),
    ("feature/x", True),
    ("shuttle/x", True),
    ("@", True),
    ("v1.2", True),
    ("héllo", True),
    ("a\ud800b", False),
)


class TheBranchNameCheck(unittest.TestCase):
    def test_each_name_in_the_table_is_answered_as_the_row_says(self):
        for name, accepted in BRANCH_NAMES:
            with self.subTest(name=name[:30]):
                self.assertEqual(delivery.branch_name_problem(name) is None, accepted)

    def test_the_length_is_counted_in_bytes_the_way_git_makes_the_file_name(self):
        self.assertEqual(len(("é" * 100).encode()), 200)
        self.assertIn("bytes", delivery.branch_name_problem("é" * 101))

    def test_a_refused_name_is_a_refusal_at_the_input_check_with_one_line(self):
        found = delivery.not_valid("a..b")
        self.assertEqual((found["reason"], found["step"]), ("destination_not_valid", "input_check"))
        self.assertNotIn("\n", found["problem"])
        self.assertIn("destination_not_valid", fixed.REASONS_BY_ENDING["could_not_start"])
        self.assertIsNone(delivery.not_valid("feature/x"))

    def test_a_very_long_hostile_name_is_not_printed_whole(self):
        found = delivery.not_valid("x\n" * 5000)
        self.assertLess(len(found["problem"]), 400)


class TheDestinationInTheDocument(unittest.TestCase):
    def refused(self, **change):
        return core.validate_document(documents.with_change(**change))

    def test_the_three_forms_pass_and_a_document_without_one_passes(self):
        for destination in (
            {"kind": "none"},
            {"kind": "repository"},
            {"kind": "branch", "branch": "work"},
        ):
            with self.subTest(destination):
                got = self.refused(destination=destination)
                self.assertIsNone(got["refusal"], got["problem"])
        self.assertIsNone(core.validate_document(documents.GOOD)["refusal"])

    def test_a_form_that_is_not_one_of_the_three_is_refused_by_its_kind_of_fault(self):
        cases = (
            ("another kind", {"kind": "elsewhere"}, "unknown_setting"),
            ("no kind", {}, "unknown_setting"),
            ("a branch form without a branch", {"kind": "branch"}, "missing_setting"),
            ("a branch that is not text", {"kind": "branch", "branch": 5}, "missing_setting"),
            ("an extra key", {"kind": "none", "also": 1}, "unknown_field"),
            (
                "a branch on the repository form",
                {"kind": "repository", "branch": "x"},
                "unknown_field",
            ),
            ("not an object", "work", "missing_setting"),
            ("null", None, "missing_setting"),
        )
        for label, destination, reason in cases:
            with self.subTest(label):
                got = self.refused(destination=destination)
                self.assertEqual(got["refusal"], documents.at_input_check(reason), got["problem"])

    def test_a_hostile_branch_name_is_refused_as_not_valid(self):
        got = self.refused(destination={"kind": "branch", "branch": "a..b"})
        self.assertEqual(got["refusal"], documents.at_input_check("destination_not_valid"))

    def test_a_document_of_version_four_that_names_a_destination_is_refused_naming_five(self):
        got = self.refused(format_version=4, destination={"kind": "none"})
        self.assertEqual(got["refusal"], documents.at_input_check("unknown_field"))
        self.assertIn("destination", got["problem"])
        self.assertIn("format_version 5", got["problem"])
        self.assertIsNone(self.refused(format_version=5, destination={"kind": "none"})["refusal"])

    def test_the_destination_is_none_when_the_document_gives_none(self):
        self.assertEqual(delivery.destination_of({}), {"kind": "none"})
        self.assertEqual(
            delivery.destination_of({"destination": {"kind": "repository"}}), {"kind": "repository"}
        )


def branch(name="work"):
    return {"kind": "branch", "branch": name}


class TheRefusalAtTheStart(unittest.TestCase):
    """One answer per row, in the order the function checks: the first that applies wins."""

    # (label, destination, branch tips, checked out, the reason answered or None)
    ROWS = (
        (
            "none, even with the request id branch there",
            {"kind": "none"},
            {"shuttle/r-1": OPENING},
            [],
            None,
        ),
        ("no destination key at all", {}, {"shuttle/r-1": OPENING}, [], None),
        ("a named branch that is not there", branch(), {}, [], None),
        ("a named branch at the opening commit", branch(), {"work": OPENING}, [], None),
        (
            "a named branch checked out",
            branch(),
            {"work": OPENING},
            ["work"],
            "destination_branch_checked_out",
        ),
        (
            "checked out wins over elsewhere",
            branch(),
            {"work": ELSEWHERE},
            ["work"],
            "destination_branch_checked_out",
        ),
        (
            "elsewhere than the opening commit",
            branch(),
            {"work": ELSEWHERE},
            [],
            "destination_branch_not_at_opening_commit",
        ),
        (
            "elsewhere wins over the request id branch",
            branch(),
            {"work": ELSEWHERE, "shuttle/r-1": OPENING},
            [],
            "destination_branch_not_at_opening_commit",
        ),
        (
            "the request id branch there, for a named branch",
            branch(),
            {"work": OPENING, "shuttle/r-1": OPENING},
            [],
            "request_id_branch_exists",
        ),
        (
            "the request id branch there, for the repository alone",
            {"kind": "repository"},
            {"shuttle/r-1": ELSEWHERE},
            [],
            "request_id_branch_exists",
        ),
        ("another checked out branch is not the destination", branch(), {}, ["other"], None),
        (
            "a branch named shuttle stops git making shuttle/r-1",
            branch(),
            {"shuttle": OPENING},
            [],
            "request_id_branch_exists",
        ),
        (
            "a branch under shuttle/r-1 stops git making it",
            {"kind": "repository"},
            {"shuttle/r-1/x": OPENING},
            [],
            "request_id_branch_exists",
        ),
        (
            "a name that only starts alike is no obstacle",
            {"kind": "repository"},
            {"shuttle/r-10": OPENING, "shuttle2": OPENING},
            [],
            None,
        ),
        (
            "the repository alone with nothing in the way",
            {"kind": "repository"},
            {"main": ELSEWHERE},
            [],
            None,
        ),
    )

    def test_each_row_is_answered_as_the_table_says(self):
        for label, destination, tips, out, reason in self.ROWS:
            with self.subTest(label):
                found = delivery.start_refusal(destination, "r-1", OPENING, tips, out)
                if reason is None:
                    self.assertIsNone(found)
                    continue
                self.assertIsNotNone(found, f"expected the refusal {reason}")
                self.assertEqual((found["reason"], found["step"]), (reason, "input_check"))
                self.assertIn(reason, fixed.REASONS_BY_ENDING["could_not_start"])
                self.assertIn("input_check", fixed.STEPS_FOR_REASON[reason])
                self.assertNotIn("\n", found["problem"])

    def test_a_named_branch_that_is_a_link_is_refused_whatever_its_target(self):
        for tips, out in (
            ({"alias": OPENING}, []),
            ({"alias": OPENING, "main": OPENING}, ["main"]),
        ):
            with self.subTest(out):
                found = delivery.start_refusal(
                    branch("alias"), "r-1", OPENING, tips, out, ["alias"]
                )
                self.assertEqual(found["reason"], "destination_not_valid")
                self.assertNotIn("\n", found["problem"])
        self.assertIsNone(
            delivery.start_refusal(branch("work"), "r-1", OPENING, {"work": OPENING}, [], ["alias"])
        )
        self.assertIsNone(
            delivery.start_refusal({"kind": "repository"}, "r-1", OPENING, {}, [], ["x"])
        )

    def test_a_link_that_leads_nowhere_is_in_no_listing_and_is_still_refused(self):
        """A dangling link is left out of the tips; it is known only because it was asked about."""
        found = delivery.start_refusal(branch("alias"), "r-1", OPENING, {}, [], ["alias"])
        self.assertEqual(found["reason"], "destination_not_valid")
        for link in ("shuttle/r-1", "shuttle"):
            with self.subTest(link):
                found = delivery.start_refusal(
                    {"kind": "repository"}, "r-1", OPENING, {}, [], [link]
                )
                self.assertEqual(found["reason"], "request_id_branch_exists")
                found = delivery.start_refusal(branch("fresh"), "r-1", OPENING, {}, [], [link])
                self.assertEqual(found["reason"], "request_id_branch_exists")

    def test_the_names_asked_about_are_the_named_branch_the_request_id_branch_and_its_first_part(
        self,
    ):
        self.assertEqual(delivery.names_to_ask({"kind": "none"}, "r-1"), [])
        self.assertEqual(delivery.names_to_ask({}, "r-1"), [])
        self.assertEqual(
            delivery.names_to_ask({"kind": "repository"}, "r-1"), ["shuttle/r-1", "shuttle"]
        )
        self.assertEqual(
            delivery.names_to_ask(branch("work"), "r-1"), ["work", "shuttle/r-1", "shuttle"]
        )

    def test_the_request_id_branch_is_named_from_the_id(self):
        self.assertEqual(delivery.request_id_branch("r-1"), "shuttle/r-1")
        self.assertIsNone(
            delivery.branch_name_problem(delivery.request_id_branch("A_b-" + "9" * 60))
        )


# (destination, ending, changed): (branch, reason), or None for nothing delivered.
NAMED = {"kind": "branch", "branch": "work"}
REPOSITORY = {"kind": "repository"}
NONE = {"kind": "none"}
TARGETS = (
    (NAMED, "ended_by_itself", True, ("work", "asked_branch")),
    (NAMED, "time_limit", True, ("shuttle/r-1", "ending_not_ended_by_itself")),
    (NAMED, "memory_limit", True, ("shuttle/r-1", "ending_not_ended_by_itself")),
    (NAMED, "stopped_from_outside", True, ("shuttle/r-1", "ending_not_ended_by_itself")),
    (REPOSITORY, "ended_by_itself", True, ("shuttle/r-1", "repository_destination")),
    (REPOSITORY, "time_limit", True, ("shuttle/r-1", "repository_destination")),
    (REPOSITORY, "memory_limit", True, ("shuttle/r-1", "repository_destination")),
    (REPOSITORY, "stopped_from_outside", True, ("shuttle/r-1", "repository_destination")),
    (NONE, "ended_by_itself", True, None),
    (NONE, "time_limit", True, None),
    ({}, "ended_by_itself", True, None),
    (NAMED, "ended_by_itself", False, None),
    (NAMED, "time_limit", False, None),
    (REPOSITORY, "ended_by_itself", False, None),
    (NAMED, "execution_failed", True, None),
    (REPOSITORY, "execution_failed", True, None),
    (NAMED, "could_not_start", True, None),
    (REPOSITORY, "could_not_start", True, None),
    (NAMED, "asked_for_a_human", True, None),
)


class TheTargetOfADelivery(unittest.TestCase):
    def test_each_row_of_the_table_has_its_branch_and_reason_or_nothing(self):
        for destination, ending, changed, expected in TARGETS:
            with self.subTest(destination=destination, ending=ending, changed=changed):
                self.assertEqual(delivery.target(destination, ending, "r-1", changed), expected)

    def test_the_reasons_are_the_four_the_contract_lists(self):
        self.assertEqual(
            fixed.DELIVERY_BRANCH_REASONS,
            (
                "asked_branch",
                "repository_destination",
                "ending_not_ended_by_itself",
                "asked_branch_write_failed",
            ),
        )

    def test_every_target_names_a_branch_git_accepts_and_a_reason_of_the_list(self):
        for *_, expected in TARGETS:
            if expected is not None:
                self.assertIsNone(delivery.branch_name_problem(expected[0]))
                self.assertIn(expected[1], fixed.DELIVERY_BRANCH_REASONS)


class TheEndingWhenDeliveryRuns(unittest.TestCase):
    def test_it_is_what_the_wait_ended_on(self):
        for wait, expected in (
            ("exited", "ended_by_itself"),
            ("time_limit", "time_limit"),
            ("memory_limit", "memory_limit"),
            ("stop_record", "stopped_from_outside"),
            ("signal", "stopped_from_outside"),
        ):
            with self.subTest(wait):
                self.assertEqual(core.ending_at_delivery({"wait": wait}, False, False), expected)

    def test_a_signal_seen_before_a_closing_call_that_would_have_been_made_is_a_stop(self):
        self.assertEqual(
            core.ending_at_delivery({"wait": "exited"}, True, True), "stopped_from_outside"
        )

    def test_a_signal_seen_in_a_run_with_no_closing_call_does_not_change_the_ending(self):
        self.assertEqual(
            core.ending_at_delivery({"wait": "exited"}, True, False), "ended_by_itself"
        )

    def test_no_signal_seen_leaves_a_closing_call_run_ended_by_itself(self):
        self.assertEqual(
            core.ending_at_delivery({"wait": "exited"}, False, True), "ended_by_itself"
        )


class TheStopWhileTheSessionWasToBeAsked(unittest.TestCase):
    def test_a_stop_counts_only_for_a_run_asked_by_a_closing_call(self):
        for stop_cause, by_closing_call, expected in (
            (None, True, None),
            (None, False, None),
            ("signal", True, "signal"),
            ("signal", False, None),
            ("stop_record", True, "stop_record"),
            ("stop_record", False, None),
        ):
            with self.subTest(stop_cause=stop_cause, by_closing_call=by_closing_call):
                self.assertEqual(core.stop_while_to_be_asked(stop_cause, by_closing_call), expected)


BY_ITSELF = ("ended_by_itself", "none")
TIME = ("time_limit", "time_limit")
MEMORY = ("memory_limit", "memory_limit")
RECORD = ("stopped_from_outside", "stop_record")
SIGNAL = ("stopped_from_outside", "signal")

STOPS = (None, "signal", "stop_record")

# What the wait ended on: the (ending, reason) for each of STOPS, in that order, in a run that
# asks by closing call, and then in one that does not.
ENDINGS = (
    ("exited", (BY_ITSELF, SIGNAL, RECORD), (BY_ITSELF, BY_ITSELF, BY_ITSELF)),
    ("time_limit", (TIME, TIME, TIME), (TIME, TIME, TIME)),
    ("memory_limit", (MEMORY, MEMORY, MEMORY), (MEMORY, MEMORY, MEMORY)),
    ("stop_record", (RECORD, RECORD, RECORD), (RECORD, RECORD, RECORD)),
    ("signal", (SIGNAL, SIGNAL, SIGNAL), (SIGNAL, SIGNAL, SIGNAL)),
)


class TheEndingAtDeliveryAndAtTheEnd(unittest.TestCase):
    def test_unchanged_for_every_wait_stop_and_way_of_asking(self):
        for (wait, asked, not_asked), (column, stop_cause), by_closing_call in itertools.product(
            ENDINGS, enumerate(STOPS), (True, False)
        ):
            ending, reason = (asked if by_closing_call else not_asked)[column]
            facts = {"launch": "ok", "wait": wait, "stop": "confirmed"}
            facts |= {"closing_freeze": "ok", "delivery": "ok"}
            if by_closing_call and stop_cause is not None:
                facts["closing_wait"] = stop_cause
            with self.subTest(wait=wait, stop_cause=stop_cause, by_closing_call=by_closing_call):
                at_delivery = core.ending_at_delivery(
                    {"wait": wait}, stop_cause is not None, by_closing_call
                )
                self.assertEqual(at_delivery, ending)
                decision = core.decide_ending(facts)
                self.assertEqual((decision["ending"], decision["reason"]), (ending, reason))


class TheWritesToTry(unittest.TestCase):
    def test_a_named_branch_is_followed_by_the_request_id_branch(self):
        self.assertEqual(
            delivery.attempts(("work", "asked_branch"), "r-1"),
            [("work", "asked_branch"), ("shuttle/r-1", "asked_branch_write_failed")],
        )

    def test_every_other_target_is_tried_once(self):
        for reason in ("repository_destination", "ending_not_ended_by_itself"):
            with self.subTest(reason):
                self.assertEqual(
                    delivery.attempts(("shuttle/r-1", reason), "r-1"), [("shuttle/r-1", reason)]
                )

    def test_a_named_branch_that_is_there_must_be_at_the_opening_commit_to_be_written(self):
        tips = {"work": OPENING, "other": ELSEWHERE}
        self.assertEqual(delivery.old_value("work", "asked_branch", tips, OPENING), OPENING)
        self.assertEqual(delivery.old_value("other", "asked_branch", tips, OPENING), OPENING)

    def test_a_branch_that_is_not_there_must_not_be_there_when_written(self):
        self.assertEqual(delivery.old_value("fresh", "asked_branch", {}, OPENING), "")

    def test_the_request_id_branch_must_not_be_there_whatever_the_listing_says(self):
        tips = {"shuttle/r-1": OPENING}
        for reason in (
            "repository_destination",
            "ending_not_ended_by_itself",
            "asked_branch_write_failed",
        ):
            with self.subTest(reason):
                self.assertEqual(delivery.old_value("shuttle/r-1", reason, tips, OPENING), "")


class TheTimeOfTheStep(unittest.TestCase):
    def test_time_left_is_the_limit_less_the_time_taken_and_never_below_zero(self):
        limit = fixed.DELIVERY_LIMIT_SECONDS
        self.assertEqual(delivery.time_left(0.0), limit)
        self.assertEqual(delivery.time_left(limit / 4), limit - limit / 4)
        self.assertEqual(delivery.time_left(limit), 0.0)
        self.assertEqual(delivery.time_left(limit * 3), 0.0)

    def test_a_delivery_not_confirmed_is_not_ok_names_its_limit_and_carries_no_branch(self):
        result = delivery.not_confirmed(3.5)
        self.assertIs(result["ok"], False)
        self.assertEqual(result["duration_seconds"], 3.5)
        self.assertIn(f"within {fixed.DELIVERY_LIMIT_SECONDS:g} seconds", result["problem"])
        self.assertIn("may or may not", result["problem"])
        for key in ("delivered", "branch", "branch_reason"):
            self.assertNotIn(key, result)


class TheStepResults(unittest.TestCase):
    def test_nothing_delivered_is_empty_values_and_ok(self):
        self.assertEqual(
            delivery.nothing_delivered(0.5),
            {
                "ok": True,
                "delivered": "",
                "branch": "",
                "branch_reason": "",
                "duration_seconds": 0.5,
            },
        )

    def test_a_delivery_names_the_commit_the_branch_and_the_reason(self):
        self.assertEqual(
            delivery.delivered(OPENING, "work", "asked_branch", 1.5),
            {
                "ok": True,
                "delivered": OPENING,
                "branch": "work",
                "branch_reason": "asked_branch",
                "duration_seconds": 1.5,
            },
        )

    def test_a_failed_delivery_is_not_ok_and_names_what_was_tried_and_the_freeze_reference(self):
        failed = delivery.not_delivered(["work", "shuttle/r-1"], 2.0)
        self.assertIs(failed["ok"], False)
        self.assertEqual(failed["duration_seconds"], 2.0)
        for text in ("'work'", "'shuttle/r-1'", "closing commit is kept"):
            self.assertIn(text, failed["problem"])
        self.assertNotIn("delivered", failed)


if __name__ == "__main__":
    unittest.main()
