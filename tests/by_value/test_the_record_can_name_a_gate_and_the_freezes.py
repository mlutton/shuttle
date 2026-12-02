"""By value: the receipt's anomalies list can name a gate and the two freezes among the boxes not
seen empty, beside the three calls it named before (record version 11). Every site that runs a
scope has one name, in the order a run makes them, and one sentence for it.
"""

import unittest

from shuttle.core import anomalies, boundary, fixed

SITES = ("gate", "setup", "setup_freeze", "instruction", "freeze", "closing")


class TheSitesThatRunAScope(unittest.TestCase):
    def test_the_list_names_each_in_the_order_a_run_makes_them(self):
        self.assertEqual(fixed.ANOMALY_CALLS, SITES)

    def test_the_record_version_is_at_least_eleven(self):
        self.assertGreaterEqual(fixed.RECORD_VERSION, 11)

    def test_each_has_the_sentence_and_it_names_the_box(self):
        for site in SITES:
            with self.subTest(site):
                line = boundary.not_seen_empty_line(site)
                self.assertIn("was not seen empty", line)
                self.assertIn("the place is not to be trusted", line)

    def test_the_sentences_differ_by_site(self):
        self.assertEqual(len({boundary.not_seen_empty_line(site) for site in SITES}), len(SITES))

    def test_unchanged_each_of_the_three_calls_makes_one_entry_with_its_own_name(self):
        for site in ("setup", "instruction", "closing"):
            with self.subTest(site):
                self.assertEqual(
                    anomalies.entries({"boxes_not_empty": [site]}),
                    [{"kind": "box_not_seen_empty", "call": site}],
                )

    def test_each_of_the_gate_and_the_freezes_makes_one_entry_with_its_own_name(self):
        for site in ("gate", "setup_freeze", "freeze"):
            with self.subTest(site):
                self.assertEqual(
                    anomalies.entries({"boxes_not_empty": [site]}),
                    [{"kind": "box_not_seen_empty", "call": site}],
                )

    def test_a_run_that_listed_them_all_gets_them_in_the_list_order(self):
        got = anomalies.entries({"boxes_not_empty": list(reversed(SITES))})
        self.assertEqual([e["call"] for e in got], list(SITES))


if __name__ == "__main__":
    unittest.main()
