"""By value: what each part of a run cost, from the totals the calls' streams ended on."""

import math
import unittest

from shuttle.core import pairs, tokens

NONE = pairs.none()
CANNOT = pairs.cannot_tell()
nan, inf = math.nan, math.inf


def v(number):
    return pairs.value(number)


# (the total each part's stream ended on, None for a part that did not run) -> each part's figure
ROWS = {
    "three calls, each total larger": (
        {"setup": v(10), "instruction": v(25), "closing": v(40)},
        {"setup": v(10), "instruction": v(15), "closing": v(15), "framework": v(25)},
    ),
    "a total that did not grow gives a figure of zero": (
        {"setup": v(10), "instruction": v(10), "closing": v(10)},
        {"setup": v(10), "instruction": v(0), "closing": v(0), "framework": v(10)},
    ),
    "a decimal total": (
        {"setup": v(1.5), "instruction": v(4.0), "closing": None},
        {"setup": v(1.5), "instruction": v(2.5), "closing": NONE, "framework": v(1.5)},
    ),
    "no setup call: the instruction is measured from nothing": (
        {"setup": None, "instruction": v(7), "closing": v(9)},
        {"setup": NONE, "instruction": v(7), "closing": v(2), "framework": v(2)},
    ),
    "a run that ended at setup": (
        {"setup": v(10), "instruction": None, "closing": None},
        {"setup": v(10), "instruction": NONE, "closing": NONE, "framework": v(10)},
    ),
    "a closing call that was not made": (
        {"setup": v(10), "instruction": v(25), "closing": None},
        {"setup": v(10), "instruction": v(15), "closing": NONE, "framework": v(10)},
    ),
    "no part ran": (
        {"setup": None, "instruction": None, "closing": None},
        {"setup": NONE, "instruction": NONE, "closing": NONE, "framework": NONE},
    ),
    "the setup total is missing": (
        {"setup": CANNOT, "instruction": v(25), "closing": v(40)},
        {"setup": CANNOT, "instruction": CANNOT, "closing": CANNOT, "framework": CANNOT},
    ),
    "the instruction total is missing: the closing has nothing to be measured from": (
        {"setup": v(10), "instruction": CANNOT, "closing": v(40)},
        {"setup": v(10), "instruction": CANNOT, "closing": CANNOT, "framework": CANNOT},
    ),
    "the closing total is missing": (
        {"setup": v(10), "instruction": v(25), "closing": CANNOT},
        {"setup": v(10), "instruction": v(15), "closing": CANNOT, "framework": CANNOT},
    ),
    "a stream that gave no total reads none for a call that ran": (
        {"setup": v(10), "instruction": NONE, "closing": v(40)},
        {"setup": v(10), "instruction": CANNOT, "closing": CANNOT, "framework": CANNOT},
    ),
    "a total that went down at the instruction": (
        {"setup": v(10), "instruction": v(4), "closing": v(9)},
        {"setup": v(10), "instruction": CANNOT, "closing": CANNOT, "framework": CANNOT},
    ),
    "a total that went down at the closing call": (
        {"setup": v(10), "instruction": v(25), "closing": v(3)},
        {"setup": v(10), "instruction": v(15), "closing": CANNOT, "framework": CANNOT},
    ),
    "a number that is not finite, at the setup": (
        {"setup": v(inf), "instruction": v(25), "closing": v(40)},
        {"setup": CANNOT, "instruction": CANNOT, "closing": CANNOT, "framework": CANNOT},
    ),
    "a total that went down at the instruction does not hide itself in the closing figure": (
        {"setup": v(1000), "instruction": v(10), "closing": v(3500)},
        {"setup": v(1000), "instruction": CANNOT, "closing": CANNOT, "framework": CANNOT},
    ),
    "a total of zero at the instruction, setup not run": (
        {"setup": None, "instruction": v(0), "closing": v(9)},
        {"setup": NONE, "instruction": v(0), "closing": v(9), "framework": v(9)},
    ),
    "a count too large for a decimal number, at the setup": (
        {"setup": v(10**400), "instruction": v(25), "closing": v(40)},
        {"setup": CANNOT, "instruction": CANNOT, "closing": CANNOT, "framework": CANNOT},
    ),
    "a count too large for a decimal number, at the instruction": (
        {"setup": v(10), "instruction": v(10**400), "closing": v(40)},
        {"setup": v(10), "instruction": CANNOT, "closing": CANNOT, "framework": CANNOT},
    ),
    "a count too large for a decimal number, at the closing call": (
        {"setup": v(10), "instruction": v(25), "closing": v(10**400)},
        {"setup": v(10), "instruction": v(15), "closing": CANNOT, "framework": CANNOT},
    ),
    "a count above the most used, as a decimal number": (
        {"setup": v(1e300), "instruction": None, "closing": None},
        {"setup": CANNOT, "instruction": NONE, "closing": NONE, "framework": CANNOT},
    ),
    "a count just at the most used": (
        {"setup": v(tokens.MOST), "instruction": None, "closing": None},
        {
            "setup": v(tokens.MOST),
            "instruction": NONE,
            "closing": NONE,
            "framework": v(tokens.MOST),
        },
    ),
    "a count that is a list": (
        {"setup": v([1]), "instruction": v(25), "closing": None},
        {"setup": CANNOT, "instruction": CANNOT, "closing": NONE, "framework": CANNOT},
    ),
    "a count that is an object": (
        {"setup": v({"a": 1}), "instruction": None, "closing": None},
        {"setup": CANNOT, "instruction": NONE, "closing": NONE, "framework": CANNOT},
    ),
    "not a number, at the closing call": (
        {"setup": v(10), "instruction": v(25), "closing": v(nan)},
        {"setup": v(10), "instruction": v(15), "closing": CANNOT, "framework": CANNOT},
    ),
    "a negative total": (
        {"setup": v(-1), "instruction": v(25), "closing": None},
        {"setup": CANNOT, "instruction": CANNOT, "closing": NONE, "framework": CANNOT},
    ),
    "a total that is text": (
        {"setup": v("10"), "instruction": v(25), "closing": None},
        {"setup": CANNOT, "instruction": CANNOT, "closing": NONE, "framework": CANNOT},
    ),
    "a total that is a boolean": (
        {"setup": v(True), "instruction": v(25), "closing": None},
        {"setup": CANNOT, "instruction": CANNOT, "closing": NONE, "framework": CANNOT},
    ),
    "a part that was not made between two that were": (
        {"setup": v(10), "instruction": None, "closing": v(40)},
        {"setup": v(10), "instruction": NONE, "closing": v(30), "framework": v(40)},
    ),
}


class PartFigures(unittest.TestCase):
    def test_each_row(self):
        for label, (totals, expected) in ROWS.items():
            with self.subTest(label):
                self.assertEqual(tokens.part_figures(totals), expected)

    def test_a_part_left_out_of_the_totals_did_not_run(self):
        self.assertEqual(tokens.part_figures({"setup": v(3)})["closing"], NONE)


class ReceiptFields(unittest.TestCase):
    def test_every_part_has_a_field_for_each_count_and_they_are_the_fixed_list(self):
        fields = tokens.receipt_fields({})
        self.assertEqual(set(fields), set(tokens.FIELDS))
        self.assertTrue(all(held == NONE for held in fields.values()))
        self.assertEqual(len(tokens.FIELDS), 12)

    def test_each_count_is_worked_out_on_its_own(self):
        totals = {
            "setup": {"tokens_in": v(10), "tokens_out": CANNOT, "tokens_cached": v(0)},
            "instruction": {"tokens_in": v(30), "tokens_out": v(9), "tokens_cached": v(5)},
            "closing": None,
        }
        fields = tokens.receipt_fields(totals)
        self.assertEqual(fields["setup_tokens_in"], v(10))
        self.assertEqual(fields["setup_tokens_out"], CANNOT)
        self.assertEqual(fields["instruction_tokens_in"], v(20))
        self.assertEqual(fields["instruction_tokens_out"], CANNOT)
        self.assertEqual(fields["instruction_tokens_cached"], v(5))
        self.assertEqual(fields["closing_tokens_in"], NONE)
        self.assertEqual(fields["framework_tokens_out"], CANNOT)
        self.assertEqual(fields["framework_tokens_cached"], v(0))


# (the totals of the parts that ran, None for one that did not) -> the session's total
SESSION_ROWS = {
    "no closing call: the instruction's": (
        {"setup": v(10), "instruction": v(25), "closing": None},
        v(25),
    ),
    "no closing call and the instruction's is unreadable": (
        {"setup": None, "instruction": CANNOT, "closing": None},
        CANNOT,
    ),
    "no closing call and the instruction gave none": (
        {"setup": None, "instruction": NONE, "closing": None},
        NONE,
    ),
    "no closing call, the instruction's total below the setup's": (
        {"setup": v(1000), "instruction": v(10), "closing": None},
        CANNOT,
    ),
    "no closing call, the instruction gave none after a setup call": (
        {"setup": v(10), "instruction": NONE, "closing": None},
        CANNOT,
    ),
    "no closing call, the instruction's total not usable after a setup call": (
        {"setup": v(10), "instruction": v(10**400), "closing": None},
        CANNOT,
    ),
    "no closing call, the instruction's total equal to the setup's": (
        {"setup": v(10), "instruction": v(10), "closing": None},
        v(10),
    ),
    "a run of one call reads as the driver read it, whatever that was": (
        {"setup": None, "instruction": v(10**400), "closing": None},
        v(10**400),
    ),
    "closing made and readable: its total": (
        {"setup": v(10), "instruction": v(25), "closing": v(40)},
        v(40),
    ),
    "closing total equal to the instruction's": (
        {"setup": v(10), "instruction": v(25), "closing": v(25)},
        v(25),
    ),
    "closing made, its total cannot be read": (
        {"setup": v(10), "instruction": v(25), "closing": CANNOT},
        CANNOT,
    ),
    "closing made, its stream gave none": (
        {"setup": v(10), "instruction": v(25), "closing": NONE},
        CANNOT,
    ),
    "closing total went down from the instruction's": (
        {"setup": v(10), "instruction": v(25), "closing": v(3)},
        CANNOT,
    ),
    "closing total went down from the setup's, the instruction's being unusable": (
        {"setup": v(10), "instruction": CANNOT, "closing": v(3)},
        CANNOT,
    ),
    "closing total not finite": ({"setup": None, "instruction": v(25), "closing": v(inf)}, CANNOT),
    "closing total not a number": (
        {"setup": None, "instruction": v(25), "closing": v(nan)},
        CANNOT,
    ),
    "closing total too large for a decimal number": (
        {"setup": None, "instruction": v(25), "closing": v(10**400)},
        CANNOT,
    ),
    "closing total a list": ({"setup": None, "instruction": v(25), "closing": v([4])}, CANNOT),
    "closing total a string": ({"setup": None, "instruction": v(25), "closing": v("40")}, CANNOT),
    "closing total a boolean": ({"setup": None, "instruction": v(25), "closing": v(True)}, CANNOT),
    "closing readable, instruction's is not usable: taken as it stands": (
        {"setup": None, "instruction": CANNOT, "closing": v(40)},
        v(40),
    ),
    "closing readable, instruction's too large: taken as it stands": (
        {"setup": None, "instruction": v(10**400), "closing": v(40)},
        v(40),
    ),
    "no closing call, the instruction's total not usable: the setup's does not stand in": (
        {"setup": v(10), "instruction": CANNOT, "closing": None},
        CANNOT,
    ),
    "the setup call alone, its total usable": (
        {"setup": v(10), "instruction": None, "closing": None},
        v(10),
    ),
    "the instruction went down from the setup's, the closing is above both": (
        {"setup": v(1000), "instruction": v(10), "closing": v(3500)},
        v(3500),
    ),
}


class SessionTotal(unittest.TestCase):
    def test_each_row(self):
        for label, (totals, expected) in SESSION_ROWS.items():
            with self.subTest(label):
                self.assertEqual(tokens.session_total(totals), expected)

    def test_where_every_part_is_known_the_parts_add_up_to_the_total(self):
        for label, totals in {
            "three calls": {"setup": v(10), "instruction": v(25), "closing": v(40)},
            "no setup call": {"setup": None, "instruction": v(7), "closing": v(9)},
        }.items():
            with self.subTest(label):
                figures = tokens.part_figures(totals)
                parts = [
                    figures[p]["value"]
                    for p in ("setup", "instruction", "closing")
                    if totals[p] is not None
                ]
                self.assertEqual(sum(parts), tokens.session_total(totals)["value"])


class NothingRaises(unittest.TestCase):
    """Whatever JSON value a total holds, neither rule raises, and a value that is not usable
    only makes the figures that depend on it `cannot tell`."""

    VALUES = (
        0,
        1,
        -1,
        10**400,
        -(10**400),
        2**53,
        2**53 + 1,
        1.5,
        1e308,
        1e309,
        inf,
        -inf,
        nan,
        True,
        False,
        None,
        "",
        "7",
        [],
        [3],
        {},
        {"a": 1},
        [[[]]],
        {"a": {"b": [1]}},
    )

    def test_every_value_in_every_position(self):
        for held in self.VALUES:
            for position in ("setup", "instruction", "closing"):
                totals = {"setup": v(10), "instruction": v(25), "closing": v(40)}
                totals[position] = {"state": "value", "value": held}
                with self.subTest(value=repr(held)[:20], position=position):
                    tokens.part_figures(totals)
                    tokens.session_total(totals)
