"""The saved quota readings and the gate, with a given clock reading."""

import itertools
import unittest

from shuttle.core import pools, quota

NOW = 1_700_000_000
WEEK = 604_800


def data(reset=NOW + WEEK, used=20, reached=False):
    return (
        f'{{"resets_at":{reset},"used_percent":{used},"limit_reached":{str(reached).lower()}}}\n'
    ).encode()


def entry(reset=NOW + WEEK, used=20, reached=False):
    return data(reset, used, reached).decode().rstrip("\n")


def listed(*entries):
    return ('{"readings":[' + ",".join(entries) + "]}\n").encode()


def held(*readings):
    """Readings written as (seconds after NOW, used, reached)."""
    return tuple(quota.Reading(NOW + after, used, reached) for after, used, reached in readings)


class QuotaTest(unittest.TestCase):
    pass


class TheFormat(QuotaTest):
    def test_two_readings_round_trip_through_one_line(self):
        readings = held((100, 12.5, False), (WEEK, 90, True))
        encoded = quota.render(readings)
        self.assertEqual(
            encoded,
            listed(entry(NOW + 100, 12.5), entry(NOW + WEEK, 90, True)),
        )
        self.assertEqual(quota.parse(encoded), readings)

    def test_the_line_is_written_in_the_order_of_the_resets(self):
        readings = held((WEEK, 90, True), (100, 12.5, False))
        self.assertEqual(quota.parse(quota.render(readings)), readings[::-1])

    def test_no_readings_cannot_be_rendered(self):
        with self.assertRaises(ValueError):
            quota.render(())

    def test_a_line_holding_one_reading_is_one_reading(self):
        self.assertEqual(quota.parse(data(NOW, 12.5)), held((0, 12.5, False)))

    def test_the_exact_byte_limit_of_each_shape_is_usable(self):
        for encoded, limit in ((data(), 256), (listed(entry()), 16384)):
            with self.subTest(limit=limit):
                padded = b" " * (limit - len(encoded)) + encoded
                self.assertEqual(quota.parse(padded), held((WEEK, 20, False)))
                self.assertIsNone(quota.parse(b" " + padded))

    def test_the_most_readings_with_the_longest_figure_fit(self):
        readings = held(*((3601 * n, 2.2250738585072014e-308, False) for n in range(1, 170)))
        encoded = quota.render(readings)
        self.assertLessEqual(len(encoded), 16384)
        self.assertEqual(quota.parse(encoded), readings)

    def test_other_shapes_do_not_parse(self):
        bad = (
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
        )
        for encoded in (
            *bad,
            listed(),
            b'{"readings":{}}',
            b'{"readings":[' + data().rstrip(b"\n") + b'],"other":1}',
            b'{"other":[]}',
            b'{"readings":[],"readings":[' + data().rstrip(b"\n") + b"]}",
            listed("1"),
            listed("[]"),
            listed(entry(), entry(used=101)),
            listed(entry(), entry(reached=1)),
            listed(entry(), '{"resets_at":1,"used_percent":5}'),
            listed(entry(), '{"resets_at":1,"used_percent":5,"limit_reached":false,"other":1}'),
            listed('{"resets_at":1,"resets_at":2,"used_percent":5,"limit_reached":false}'),
            listed(entry()) + listed(entry()),
        ):
            with self.subTest(encoded=encoded):
                self.assertIsNone(quota.parse(encoded))


class Gate(QuotaTest):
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


class TheGate(Gate):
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

    def test_a_file_over_the_size_limit_of_its_shape_is_unusable(self):
        self.unusable("file", b" " * (257 - len(data())) + data())
        self.unusable("file", b" " * (16385 - len(listed(entry()))) + listed(entry()))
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


class TheGateOverSeveralReadings(Gate):
    def judged(self, *readings, **changed):
        """The same answer is wanted whatever order the file holds the readings in."""
        entries = [entry(NOW + after, used, reached) for after, used, reached in readings]
        answers = [
            self.verdict("file", listed(*ordered), **changed)
            for ordered in (entries, entries[::-1])
        ]
        self.assertEqual(answers[0], answers[1])
        return answers[0]

    def test_none_refusing_passes(self):
        self.assertEqual(self.judged((WEEK // 2, 20, False), (WEEK, 5, False)), (None, None))

    def test_all_expired_passes(self):
        self.assertEqual(self.judged((0, 100, True), (-5, 100, True)), (None, None))

    def test_the_longer_wait_gives_the_refusal(self):
        refusal, wait = self.judged((1000, 20, True), (WEEK // 2, 90, False))
        self.assertEqual((refusal["reason"], wait), ("quota_ahead_of_pace", 181440))
        self.assertIn("90%", refusal["problem"])
        refusal, wait = self.judged((400000, 20, True), (WEEK // 2, 90, False))
        self.assertEqual((refusal["reason"], wait), ("quota_limit_reached", 400000))
        self.assertIn("20%", refusal["problem"])

    def test_an_exact_tie_gives_the_reached_limit(self):
        refusal, wait = self.judged((WEEK // 2, 70, False), (60480, 20, True))
        self.assertEqual((refusal["reason"], wait), ("quota_limit_reached", 60480))

    def test_the_longer_wait_is_compared_before_the_shortest_wait(self):
        refusal, wait = self.judged((3, 0, True), (302400, 60.001, False))
        self.assertEqual((refusal["reason"], wait), ("quota_ahead_of_pace", 30))

    def test_one_reset_beyond_the_window_makes_the_file_unusable(self):
        refusal, wait = self.judged((WEEK, 5, False), (WEEK + 3601, 5, False))
        self.assertEqual((refusal["reason"], wait), ("quota_not_usable", None))


class TheMerge(QuotaTest):
    def merged(self, saved, new):
        return quota.merge(None if saved is None else held(*saved), held(new)[0], NOW, 10080)

    def test_m1_no_usable_saved_file_takes_the_new_reading_alone(self):
        for saved in (None, ()):
            with self.subTest(saved=saved):
                self.assertEqual(self.merged(saved, (300, 10, False)), held((300, 10, False)))

    def test_m1_a_saved_reset_beyond_the_window_takes_the_new_reading_alone(self):
        saved = ((200000, 90, True), (WEEK + 3601, 5, False))
        self.assertEqual(self.merged(saved, (600000, 1, False)), held((600000, 1, False)))
        kept = self.merged(((WEEK + 3600, 50, False),), (100, 90, False))
        self.assertEqual(kept, held((100, 90, False), (WEEK + 3600, 50, False)))

    def test_m2_an_expired_reading_is_dropped(self):
        saved = ((0, 85, True), (-1, 85, True))
        self.assertEqual(self.merged(saved, (300, 10, False)), held((300, 10, False)))

    def test_m3_same_window_keeps_the_higher_use_any_reached_limit_and_the_later_reset(self):
        one, two = (4000, 60, True), (7600, 30, False)
        for saved, new in ((one, two), (two, one)):
            self.assertEqual(self.merged((saved,), new), held((7600, 60, True)))

    def test_m3_a_new_reading_can_join_two_saved_windows(self):
        saved = ((10000, 50, False), (17200, 40, False))
        self.assertEqual(self.merged(saved, (13600, 60, False)), held((17200, 60, False)))

    def test_a_later_reset_with_a_lower_figure_keeps_both(self):
        self.assertEqual(
            self.merged(((100, 90, True),), (3701, 10, False)),
            held((100, 90, True), (3701, 10, False)),
        )

    def test_an_earlier_reset_with_a_higher_figure_keeps_both(self):
        self.assertEqual(
            self.merged(((3701, 10, False),), (100, 90, True)),
            held((100, 90, True), (3701, 10, False)),
        )

    def test_m4_a_covered_reading_is_dropped(self):
        for saved, new in (
            ((100, 10, False), (3701, 10, False)),
            ((3701, 90, True), (100, 90, True)),
        ):
            with self.subTest(saved=saved, new=new):
                self.assertEqual(self.merged((saved,), new), held((3701, saved[1], saved[2])))

    def test_several_saved_readings_are_all_kept(self):
        saved = ((200000, 90, True), (500000, 5, False))
        self.assertEqual(self.merged(saved, (600000, 1, False)), held(*saved, (600000, 1, False)))

    def test_no_merge_lets_the_gate_be_looser_than_either_reading_alone(self):
        figures = [(used, reached) for used in (0, 50, 90, 100) for reached in (False, True)]
        looser = []
        for saved_used, saved_reached in figures:
            saved = held((100000, saved_used, saved_reached))
            for offset in (-4000, -3601, -3600, 0, 3600, 3601, 500000):
                for used, reached in figures:
                    new = held((100000 + offset, used, reached))
                    merged = quota.merge(saved, new[0], NOW, 10080)
                    looser += self.looser(merged, saved, new)
        self.assertEqual(looser, [])

    def looser(self, merged, saved, new):
        found = []
        times = (0, 101, 96001, 100001, 103601, 400000)
        for margin, later, alone in itertools.product((0, 10, 100), times, (saved, new)):
            _, merged_wait = self.gate(merged, margin, later)
            refusal, wait = self.gate(alone, margin, later)
            if refusal is not None and (merged_wait is None or merged_wait < wait):
                found.append((saved, new, margin, later))
        return found

    def gate(self, readings, margin, later):
        return quota.verdict(
            "codex",
            pools.Limit(1, 60, 0, margin),
            10080,
            kind="file",
            data=quota.render(readings),
            now=NOW + later,
            fresh_id="0",
            folder="/slots",
            id_used=False,
        )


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
