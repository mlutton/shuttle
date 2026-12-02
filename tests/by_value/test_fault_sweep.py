"""The fault sweep's comparison, by value: equal sweeps show no difference, and a planted
difference, a record changed or a case in one sweep only, is named. The sweep itself runs in
tests/command/test_fault_sweep_command.py.
"""

import importlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
differences = importlib.import_module("fault_sweep.sweep").differences

RECORD = {"code": 0, "ending": ["done", None], "nops": 12}


class TheComparison(unittest.TestCase):
    def test_equal_sweeps_show_no_difference(self):
        sweep = {"plain|none": RECORD, "plain|op|1|OSError": RECORD}
        self.assertEqual(differences(sweep, dict(sweep)), ["0 differences of 2"])

    def test_a_changed_record_is_named_with_the_field_that_changed(self):
        base = {"plain|none": RECORD, "plain|op|1|OSError": RECORD}
        head = {"plain|none": RECORD, "plain|op|1|OSError": dict(RECORD, code=1)}
        self.assertEqual(
            differences(base, head),
            ["plain|op|1|OSError {'code': (0, 1)}", "1 differences of 2"],
        )

    def test_a_case_in_one_sweep_only_says_which_sweep_has_it(self):
        base = {"plain|none": RECORD, "plain|op|2|OSError": RECORD}
        head = {"plain|none": RECORD, "plain|op|1|OSError": RECORD}
        self.assertEqual(
            differences(base, head),
            [
                "plain|op|1|OSError only in head",
                "plain|op|2|OSError only in base",
                "2 differences of 3",
            ],
        )


if __name__ == "__main__":
    unittest.main()
