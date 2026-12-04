"""The receipt's anomalies list, through the real command in the real boundary, one test for each
kind of entry. The stand-in tool that keeps a session (tests/rehearsal/session_tool.py) does the
odd thing each test asks for; the test asserts what a caller can see: the receipt, and that the
fields an anomaly touches still read `cannot tell` or as the run's own table says. Which facts make which entry
is by value in tests/by_value/test_anomalies.py.
"""

import importlib
import os
import shutil
import stat
import sys

from shuttle.core import exit_codes

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_run = importlib.import_module("rehearsal.real_run")
session_tool = importlib.import_module("rehearsal.session_tool")
flat = importlib.import_module("rehearsal.receipts").flat

# A `systemctl` that tells the truth about everything but one kind of scope, whose state it always
# reads as active, so the run cannot see that scope empty. The real scope is stopped as usual.
SYSTEMCTL_THAT_SEES_A_SCOPE_ACTIVE = """#!/bin/sh
for last; do :; done
case "$2" in
show)
  case "$last" in
  {prefix}*) {real} "$@" | sed 's/^ActiveState=.*/ActiveState=active/'; exit 0 ;;
  esac ;;
esac
exec {real} "$@"
"""


class TheReceiptListsWhatAnOrdinaryRunNeverProduces(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.root, "home")
        self.driver = real_run.tool_driver_names()[0]
        self.make_the_callers_tool_home(self.driver, self.home)

    def run_it(self, *told, path_first=None, setup=None):
        """`told` steers the instruction call and `setup` (words separated by semicolons) the
        setup call, which the instruction cannot reach."""
        text = "Do the task.\n" + "".join(f"stand-in: {line}\n" for line in told)
        doc = self.document_for_a_tool("statement_in_closing_call", text)
        variables = {"HOME": self.home}
        if setup is not None:
            doc["environment"] = ["STAND_IN_SETUP"]
            variables["STAND_IN_SETUP"] = setup
        code, lines, err = self.run_a_stand_in_tool(doc, session_tool.SCRIPT, variables, path_first)
        self.assertEqual((code, err), (exit_codes.of_receipt(self.outcome()["receipt"]), ""))
        return lines[-1], self.outcome()["receipt"]

    def anomalies(self, receipt):
        return receipt["execution"]["anomalies"]

    def test_an_ordinary_run_has_an_empty_list(self):
        _, receipt = self.run_it()
        self.assertEqual(self.anomalies(receipt), {"state": "none", "value": None})

    def test_a_link_in_place_of_out_is_no_read_path_of_a_run_of_three_calls(self):
        # the instruction call's files are in a folder of Shuttle's own: nothing is read through
        # the link, so nothing is listed and every field is whole
        ending, receipt = self.run_it("first-link-out inside")
        self.assertEqual(self.anomalies(receipt), {"state": "none", "value": None})
        self.assertEqual(ending, "ended_by_itself")
        for field in ("standard_output_kept", "final_message_kept"):
            self.assertEqual(receipt["execution"][field]["state"], "value", field)
        self.assertEqual(receipt["executor_driver"]["session_id"]["state"], "value")

    def test_a_link_to_a_file_where_a_folder_was_expected_costs_only_its_own_entries(self):
        _, receipt = self.run_it("first-link-out /etc/hostname", "first-plant link")
        self.assertEqual(
            self.anomalies(receipt)["value"],
            [{"kind": "link_on_a_read_path", "path": "shuttle-statement.json"}],
        )

    def test_a_link_to_a_file_in_place_of_out_leaves_the_closing_call_asked_and_the_run_whole(self):
        ending, receipt = self.run_it("first-link-out /etc/hostname")
        execution = receipt["execution"]
        self.assertEqual(ending, "ended_by_itself")
        self.assertEqual(execution["statement_asked_by"]["value"], "closing_call")
        part = execution["closing_part"]["value"]
        self.assertEqual((part["asked"], part["reason"]), (True, None))
        self.assertEqual(execution["instruction_part"]["value"]["answer"], "answered")
        self.assertEqual(self.anomalies(receipt), {"state": "none", "value": None})

    def test_a_link_at_the_statements_path_is_listed_by_that_path(self):
        _, receipt = self.run_it("first-plant link")
        self.assertEqual(
            self.anomalies(receipt)["value"],
            [{"kind": "link_on_a_read_path", "path": "shuttle-statement.json"}],
        )

    def test_links_in_the_session_folder_are_named_by_the_way_the_run_knows(self):
        _, receipt = self.run_it("first-session-links 3")
        self.assertEqual(
            self.anomalies(receipt)["value"],
            [{"kind": "link_on_a_read_path", "path": "home/.codex/sessions"}],
        )

    def test_a_flood_of_links_gives_a_list_and_a_record_of_ordinary_size(self):
        _, receipt = self.run_it("first-session-links 3000")
        self.assertEqual(
            self.anomalies(receipt)["value"],
            [{"kind": "link_on_a_read_path", "path": "home/.codex/sessions"}],
        )
        self.assertLess(os.path.getsize(os.path.join(self.records, "r-1.outcome.json")), 50_000)

    def test_names_the_tool_chose_never_reach_the_record(self):
        _, receipt = self.run_it("first-odd-links")
        self.assertEqual(
            self.anomalies(receipt)["value"],
            [{"kind": "link_on_a_read_path", "path": "home/.codex/sessions"}],
        )
        with open(os.path.join(self.records, "r-1.outcome.json"), "rb") as f:
            raw = f.read()
        raw.decode("utf-8")  # whole text, strictly
        for odd in (b"rollout-a", b"\\x1b", b"\x1b", b"udcff", b"\\xff"):
            self.assertNotIn(odd, raw)

    def test_a_statement_file_the_first_call_left_where_a_closing_call_gives_it_is_listed(self):
        ending, receipt = self.run_it("first-statement right")
        self.assertEqual(
            self.anomalies(receipt)["value"],
            [{"kind": "statement_file_left_by_first_call", "path": "shuttle-statement.json"}],
        )
        self.assertEqual(ending, "ended_by_itself")
        self.assertEqual(receipt["execution"]["statement_asked_by"]["value"], "closing_call")
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "right_shape")

    def test_two_different_session_ids_in_one_stream_are_listed_with_how_many_lines_named_one(self):
        ending, receipt = self.run_it(setup="two-session-ids")
        self.assertEqual(
            self.anomalies(receipt)["value"], [{"kind": "two_session_ids", "count": 2}]
        )
        # the setup call named two: no id to resume by, so the run ends before the instruction
        self.assertEqual(ending, "could_not_start")
        self.assertEqual(flat(receipt)["ending"]["reason"], "no_session_id_from_setup")

    def test_a_session_id_not_shaped_like_one_is_listed(self):
        ending, receipt = self.run_it(setup="session-id not-a-uuid")
        self.assertEqual(
            self.anomalies(receipt)["value"],
            [{"kind": "session_id_not_shaped_like_one", "count": 1}],
        )
        self.assertEqual(ending, "could_not_start")
        self.assertEqual(flat(receipt)["ending"]["reason"], "no_session_id_from_setup")

    def a_systemctl_that_sees_scopes_active(self, prefix):
        folder = os.path.join(self.support, "lying-systemctl")
        os.makedirs(folder, exist_ok=True)
        real = shutil.which("systemctl", path=os.pathsep.join(real_run.SYSTEM_PATH))
        written = os.path.join(folder, "systemctl")
        with open(written, "w") as f:
            f.write(SYSTEMCTL_THAT_SEES_A_SCOPE_ACTIVE.format(prefix=prefix, real=real))
        os.chmod(written, os.stat(written).st_mode | stat.S_IXUSR)
        return folder

    def test_a_box_not_seen_empty_after_the_first_call_is_listed_and_the_ending_is_its_own(self):
        folder = self.a_systemctl_that_sees_scopes_active("shuttle-run-")
        ending, receipt = self.run_it(path_first=folder)
        self.assertEqual(
            self.anomalies(receipt)["value"],
            [{"kind": "box_not_seen_empty", "call": "instruction"}],
        )
        self.assertEqual(ending, "execution_failed")  # as a box not seen empty always ended a run
        self.assertEqual(flat(receipt)["ending"]["reason"], "stop_not_confirmed")
        self.assertIs(flat(receipt)["ending"]["everything_stopped"], False)

    def test_a_box_not_seen_empty_after_the_setup_call_is_listed_and_the_ending_is_its_own(self):
        folder = self.a_systemctl_that_sees_scopes_active("shuttle-setup-")
        ending, receipt = self.run_it(path_first=folder)
        self.assertEqual(
            self.anomalies(receipt)["value"], [{"kind": "box_not_seen_empty", "call": "setup"}]
        )
        self.assertEqual(ending, "execution_failed")
        self.assertEqual(flat(receipt)["ending"]["reason"], "stop_not_confirmed")
        self.assertEqual(receipt["execution"]["instruction_part"]["state"], "none")  # not sent

    def test_a_box_not_seen_empty_after_the_closing_call_is_listed(self):
        folder = self.a_systemctl_that_sees_scopes_active("shuttle-closing-")
        ending, receipt = self.run_it(path_first=folder)
        self.assertEqual(
            self.anomalies(receipt)["value"], [{"kind": "box_not_seen_empty", "call": "closing"}]
        )
        self.assertEqual(ending, "execution_failed")
        self.assertEqual(flat(receipt)["ending"]["reason"], "stop_not_confirmed")


# A script that leaves a right-shaped statement where its notice says, then makes the run area
# unsearchable: Shuttle can see nothing below it.
LEAVES_A_STATEMENT_AND_SHUTS_THE_AREA = """
import json, os, re, sys
inner = re.search("exact path: (.+)", sys.stdin.read()).group(1)
with open(inner, "w") as f:
    json.dump(
        {
            "claim": "done",
            "summary": "s",
            "asked_for": "a",
            "evidence": [],
            "failures": [],
            "not_done_as_asked": [],
            "not_tested": [],
            "feedback": "f",
        },
        f,
    )
os.chmod(os.path.dirname(inner), 0o600)
"""


class AFileShuttleCouldNotLookAtIsNotSaidToBeAnythingElse(real_run.RealRun):
    def test_a_right_shaped_statement_in_an_unsearchable_run_area_is_cannot_tell(self):
        script = self.script("shuts.py", LEAVES_A_STATEMENT_AND_SHUTS_THE_AREA)
        doc = self.expecting_a_statement(
            self.document(script), os.path.join(self.root, "statement.json")
        )
        code, lines, err = self.run_to_the_end(doc)
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        receipt = self.outcome()["receipt"]
        for field in ("statement_state", "statement_hash", "statement_location"):
            self.assertEqual(receipt["executor"][field]["state"], "cannot tell", field)
        self.assertEqual(
            receipt["execution"]["anomalies"]["value"],
            [
                {"kind": "path_could_not_be_looked_at", "path": path}
                for path in (
                    "shuttle-statement.json",
                    "shuttle-standard-output",
                    "shuttle-standard-error",
                )
            ],
        )
