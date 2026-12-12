"""The saved quota reading and the gate, with a given clock reading."""

import unittest

from shuttle.core import pools, quota

NOW = 1_700_000_000
WEEK = 604_800


def data(reset=NOW + WEEK, used=20, reached=False):
    return (
        f'{{"resets_at":{reset},"used_percent":{used},"limit_reached":{str(reached).lower()}}}\n'
    ).encode()


class QuotaTest(unittest.TestCase):
    pass


class TheFormat(QuotaTest):
    def test_one_line_round_trips_with_exactly_the_three_fields(self):
        reading = quota.Reading(NOW, 12.5, False)
        self.assertEqual(quota.parse(data(NOW, 12.5)), reading)
        encoded = quota.render(reading)
        self.assertEqual(quota.parse(encoded), reading)
        self.assertEqual(encoded.count(b"\n"), 1)

    def test_the_exact_byte_limit_is_usable(self):
        encoded = data()
        padded = b" " * (256 - len(encoded)) + encoded
        self.assertEqual(quota.parse(padded), quota.Reading(NOW + WEEK, 20, False))

    def test_other_shapes_do_not_parse(self):
        for encoded in (
            data(1.5),
            data("true"),
            data(used="true"),
            data(used=-1),
            data(used=101),
            data(used="1e999"),
            data(reached=0),
            b'{"resets_at":1,"used_percent":5,"limit_reached":false,"other":1}',
            b'{"resets_at":1,"used_percent":5,"used_percent":6,"limit_reached":false}',
            b'{"resets_at":1,"used_percent":5}',
            b"\n" + data(),
            b"\xff" + data(),
        ):
            with self.subTest(encoded=encoded):
                self.assertIsNone(quota.parse(encoded))


class TheGate(QuotaTest):
    def verdict(
        self, kind, encoded, *, margin=10, window=10080, spread=0, fresh_id="0", id_used=False
    ):
        return quota.verdict(
            "codex",
            pools.Limit(1, 60, spread, margin),
            window,
            kind=kind,
            data=encoded,
            now=NOW,
            fresh_id=fresh_id,
            folder="/slots",
            id_used=id_used,
        )

    def test_without_a_margin_nothing_is_paced(self):
        self.assertEqual(self.verdict("other", None, margin=None), (None, None))
        self.assertEqual(self.verdict("other", None, window=None), (None, None))

    def test_a_missing_or_empty_file_passes(self):
        self.assertEqual(self.verdict("missing", None), (None, None))
        self.assertEqual(self.verdict("file", b""), (None, None))

    def unusable(self, kind, encoded):
        refusal, wait = self.verdict(kind, encoded, id_used=True)
        self.assertEqual(refusal["reason"], "quota_not_usable")
        self.assertEqual(refusal["step"], "pool")
        self.assertIsNone(wait)
        self.assertIn("owner must remove", refusal["problem"])
        self.assertIn("'/slots/codex.quota'", refusal["problem"])
        self.assertIn("this request id is used", refusal["problem"])
        self.assertEqual(len(refusal["problem"].splitlines()), 1)

    def test_a_name_that_is_not_a_regular_file_is_unusable(self):
        self.unusable("other", None)

    def test_a_file_that_cannot_be_read_is_unusable(self):
        self.unusable("unreadable", None)

    def test_a_file_over_256_bytes_is_unusable(self):
        self.unusable("file", b" " * (257 - len(data())) + data())
        self.unusable("too_big", None)

    def test_a_file_with_the_wrong_format_is_unusable(self):
        self.unusable("file", b"{}")

    def test_a_reset_more_than_an_hour_beyond_the_window_is_unusable(self):
        self.unusable("file", data(NOW + WEEK + 3601))
        self.assertEqual(self.verdict("file", data(NOW + WEEK + 3600, used=10)), (None, None))

    def test_a_reset_now_or_earlier_passes_even_when_marked_reached(self):
        for reset in (NOW, NOW - 1):
            self.assertEqual(self.verdict("file", data(reset, 100, True)), (None, None))

    def test_at_the_limit_waits_for_the_reset_even_when_ahead_of_pace(self):
        for used, reached in ((20, True), (100, False)):
            with self.subTest(used=used, reached=reached):
                refusal, wait = self.verdict("file", data(NOW + WEEK, used, reached))
                self.assertEqual(refusal["reason"], "quota_limit_reached")
                self.assertEqual(refusal["step"], "pool")
                self.assertEqual(wait, 604800)
                self.assertIn(f"{used}%", refusal["problem"])
                self.assertIn("10.0%", refusal["problem"])
                self.assertIn("604800 seconds", refusal["problem"])
                self.assertIn("reset", refusal["problem"])
                self.assertNotIn("request id", refusal["problem"])

    def test_a_run_ahead_of_pace_is_refused_with_the_seconds_to_wait(self):
        refusal, wait = self.verdict("file", data(used=20.00001), id_used=True)
        self.assertEqual(refusal["reason"], "quota_ahead_of_pace")
        self.assertEqual(refusal["step"], "pool")
        self.assertEqual(wait, 60481)
        for text in (
            "codex",
            "20.00001%",
            "10.0%",
            "60481 seconds",
            "try again",
            "request id is used",
        ):
            self.assertIn(text, refusal["problem"])
        self.assertEqual(len(refusal["problem"].splitlines()), 1)

    def test_wait_includes_time_before_the_window_starts(self):
        _, wait = self.verdict("file", data(NOW + WEEK + 3600))
        self.assertEqual(wait, 64080)

    def test_a_wait_under_30_seconds_is_raised_before_adding_the_largest_spread(self):
        _, wait = self.verdict("file", data(used=10.001), spread=8, fresh_id="11")
        self.assertEqual(wait, 38)
        _, wait = self.verdict("file", data(NOW + 1, reached=True))
        self.assertEqual(wait, 30)

    def test_used_at_the_allowed_percentage_passes(self):
        self.assertEqual(self.verdict("file", data(NOW + WEEK // 2, 60)), (None, None))

    def test_the_allowed_percentage_can_go_past_100(self):
        self.assertEqual(self.verdict("file", data(NOW + 60, 99.9)), (None, None))


class TheMerge(QuotaTest):
    def test_no_usable_saved_reading_or_a_reset_now_or_past_takes_the_new_one(self):
        new = quota.Reading(NOW + 300, 10, False)
        for saved in (None, quota.Reading(NOW, 85, True), quota.Reading(NOW - 1, 85, True)):
            with self.subTest(saved=saved):
                self.assertEqual(quota.merge(saved, new, NOW, 10080), new)

    def test_same_window_keeps_the_higher_use_any_reached_limit_and_the_later_reset(self):
        one = quota.Reading(NOW + 4000, 60, True)
        two = quota.Reading(NOW + 7600, 30, False)
        for saved, new in ((one, two), (two, one)):
            self.assertEqual(
                quota.merge(saved, new, NOW, 10080), quota.Reading(NOW + 7600, 60, True)
            )

    def test_a_later_window_replaces_the_saved_one(self):
        saved = quota.Reading(NOW + 100, 90, True)
        new = quota.Reading(NOW + 3701, 10, False)
        self.assertEqual(quota.merge(saved, new, NOW, 10080), new)

    def test_an_older_window_leaves_the_saved_one(self):
        saved = quota.Reading(NOW + 3701, 10, False)
        new = quota.Reading(NOW + 100, 90, True)
        self.assertEqual(quota.merge(saved, new, NOW, 10080), saved)


def value(held):
    return {"state": "value", "value": held}


class TheReadingFromTheDriver(QuotaTest):
    def reading(self, *, margin=0, window=10080, stop="confirmed", **changed):
        group = {
            "quota_window_minutes": value(10080),
            "quota_level": value(20),
            "vendor_limit_reset": value(NOW + WEEK),
            "vendor_limit_reached": value(True),
            **changed,
        }
        return quota.from_driver(group, {"stop": stop}, margin, window, NOW)

    def test_it_needs_a_paced_pool_and_driver(self):
        self.assertEqual(self.reading(margin=None), (None, "unpaced"))
        self.assertEqual(self.reading(window=None), (None, "unpaced"))

    def test_it_needs_a_confirmed_stop(self):
        self.assertEqual(self.reading(stop="unconfirmed"), (None, "stop"))

    def test_it_needs_a_value_of_the_declared_window(self):
        for field in (value(300), {"state": "cannot tell", "value": None}):
            self.assertEqual(self.reading(quota_window_minutes=field), (None, "window"))

    def test_it_needs_a_nonnegative_quota_level(self):
        for field in (value(-1), {"state": "cannot tell", "value": None}):
            self.assertEqual(self.reading(quota_level=field), (None, "level"))

    def test_it_needs_a_reset_in_the_window_and_grace_period(self):
        for field in (value(NOW), value(NOW + WEEK + 3601), {"state": "none", "value": None}):
            self.assertEqual(self.reading(vendor_limit_reset=field), (None, "reset"))

    def test_a_level_of_130_is_saved_as_100(self):
        self.assertEqual(
            self.reading(quota_level=value(130)), (quota.Reading(NOW + WEEK, 100, True), None)
        )

    def test_a_fractional_reset_is_saved_in_whole_seconds(self):
        self.assertEqual(
            self.reading(vendor_limit_reset=value(NOW + WEEK + 0.75)),
            (quota.Reading(NOW + WEEK, 20, True), None),
        )

    def test_reached_is_saved_only_when_its_value_is_true(self):
        for field in (value(False), value(1), {"state": "cannot tell", "value": None}):
            self.assertEqual(
                self.reading(vendor_limit_reached=field),
                (quota.Reading(NOW + WEEK, 20, False), None),
            )


class TheLinesAndThePredicate(QuotaTest):
    def test_a_pool_is_paced_only_with_a_margin_and_a_window(self):
        for margin, window, paced in (
            (10, 10080, True),
            (0, 1, True),
            (None, 10080, False),
            (10, None, False),
        ):
            with self.subTest(margin=margin, window=window):
                self.assertEqual(
                    quota.pace_of(pools.Limit(1, 60, 0, margin), window),
                    (margin, window) if paced else None,
                )

    def test_the_line_for_a_reading_not_saved_is_one_line_naming_the_pool_and_why(self):
        line = quota.not_saved_line("codex", quota.no_reading_problem("stop"))
        self.assertEqual(
            line, "the quota reading for pool codex was not saved: the stop was not confirmed\n"
        )
        self.assertIn("no usable", quota.no_reading_problem("other"))
        self.assertIn("PermissionError", quota.save_failed_problem("PermissionError"))
