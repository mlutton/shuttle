"""The pace reading crosses process lifetimes through the test's own pool files."""

import importlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
flat = importlib.import_module("rehearsal.receipts").flat
real_run = importlib.import_module("rehearsal.real_run")
session_tool = importlib.import_module("rehearsal.session_tool")
real_place = importlib.import_module("rehearsal.real_place")
limits_text = importlib.import_module("rehearsal.simulated_world").limits_text


class APoolWithAWeeklyPace(real_run.RealRun):
    def test_the_next_run_is_refused_using_the_first_runs_weekly_reading(self):
        driver = real_run.TOOL_DRIVER
        home = os.path.join(self.root, "callers-home")
        self.make_the_callers_tool_home(driver, home)
        with open(self.pool_limits, "w") as f:
            f.write(limits_text(pace_margin_percent=10))
        os.chmod(self.pool_limits, 0o644)

        first = self.document_for_a_tool(kind="plain", instruction="stand-in: weekly-quota 90")
        code, lines, error = self.run_a_stand_in_tool(first, session_tool.SCRIPT, {"HOME": home})
        self.assertEqual((code, lines[-1], error), (0, "ended_by_itself", ""))
        group = flat(self.outcome()["receipt"])["executor_driver"]
        self.assertEqual((group["quota_window_minutes"], group["quota_level"]), (10080, 90))
        path = os.path.join(self.pool_slots, f"{driver}.quota")
        self.assertTrue(os.path.isfile(path))
        with open(path) as f:
            self.assertEqual(
                json.load(f),
                {
                    "readings": [
                        {
                            "resets_at": group["vendor_limit_reset"],
                            "used_percent": 90,
                            "limit_reached": False,
                        }
                    ]
                },
            )

        # The first run left a file in its place, which a second run in it would refuse.
        other = os.path.join(self.root, "other-place")
        real_place.make_checkout(other)
        second = self.document_for_a_tool(kind="plain", request_id="r-2", place=other)
        code, lines, error = self.run_a_stand_in_tool(second, session_tool.SCRIPT, {"HOME": home})
        self.assertEqual((code, lines[-1], error), (2, "could_not_start", ""))
        ending = flat(self.outcome("r-2")["receipt"])["ending"]
        self.assertEqual((ending["reason"], ending["failed_step"]), ("quota_ahead_of_pace", "pool"))
        self.assertGreaterEqual(ending["retry_after_seconds"], 30)
