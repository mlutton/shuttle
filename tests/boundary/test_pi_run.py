"""The pi driver through the real command and the real box, against a stand-in for its tool.

Every run goes through `run_a_stand_in_tool` (tests/rehearsal/real_run.py), whose docstring holds
the guard that keeps a real tool from starting; the stand-in is `rehearsal.pi_tool`. The caller's
models file holds a made-up string where a model server's address would be, and the tests look for
it in everything Shuttle keeps.
"""

import hashlib
import importlib
import json
import os
import sys

from shuttle.core.drivers import table

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
flat = importlib.import_module("rehearsal.receipts").flat
real_run = importlib.import_module("rehearsal.real_run")
real_place = importlib.import_module("rehearsal.real_place")
the_boundary = importlib.import_module("rehearsal.the_boundary")
pi_tool = importlib.import_module("rehearsal.pi_tool")

CANARY = "canary-7f3a9c-model-server"


def files_under(folder):
    for where, _, names in os.walk(folder):
        for name in names:
            yield os.path.join(where, name)


def holding_the_canary(folder):
    found = []
    for path in files_under(folder):
        with open(path, "rb") as f:
            if CANARY in path or CANARY.encode() in f.read():
                found.append(os.path.relpath(path, folder))
    return found


class ARunOnTheStandIn(real_run.RealRun):
    def setUp(self):
        super().setUp()
        the_boundary.require_memory_cap(self)
        self.assertIn(pi_tool.DRIVER, table.DRIVERS)
        folder = os.path.join(self.root, "caller")
        os.mkdir(folder)
        self.models = os.path.join(folder, "models.json")
        with open(self.models, "w") as f:
            json.dump({"providers": {"example": {"baseUrl": f"http://{CANARY}/v1"}}}, f)

    def run_it(self, stand_in, models=None):
        doc = self.document_for_a_tool(kind="plain", driver=pi_tool.DRIVER)
        doc["executor"]["settings"]["models_file"] = models or self.models
        return self.run_a_stand_in_tool(doc, stand_in)

    def saw(self):
        with open(os.path.join(self.place, pi_tool.SAW)) as f:
            return json.load(f)

    def frozen_files_holding_the_canary(self, reference):
        names = real_place.git(self.place, "ls-tree", "-r", "--name-only", reference).splitlines()
        self.assertIn(pi_tool.SAW, names)
        message = real_place.git(self.place, "cat-file", "commit", reference)
        found = ["the commit itself"] if CANARY in message else []
        return found + [
            name
            for name in names
            if CANARY in real_place.git(self.place, "show", f"{reference}:{name}")
        ]

    def test_a_plain_run_ends_by_itself_with_the_stand_ins_tokens_and_a_closing_freeze(self):
        code, lines, err = self.run_it(pi_tool.SETTLED)
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        receipt = flat(self.outcome()["receipt"])
        group = receipt["executor_driver"]
        self.assertEqual(
            (group["tokens_in"], group["tokens_out"], group["tokens_cached"]),
            (pi_tool.TOKENS_IN, pi_tool.TOKENS_OUT, pi_tool.TOKENS_CACHED),
        )
        self.assertEqual(group["activity"], pi_tool.ACTIVITY)
        execution = receipt["execution"]
        self.assertNotIn(execution["fingerprint_after"], ("none", "cannot tell", "not built"))
        self.assertNotEqual(execution["fingerprint_after"], execution["fingerprint_before"])
        self.assertEqual(execution["closing_reference"], "refs/shuttle/freeze/r-1")
        saw = self.saw()
        self.assertTrue(saw["instruction"].startswith("Do the task."), saw["instruction"])
        self.assertNotIn("Do the task.", " ".join(saw["arguments"]))
        self.assertEqual(saw["settings"], {"cacheWarming": "off"})
        self.assertEqual(saw["tool_folder"], ["models.json", "settings.json"])

    def test_a_run_whose_last_reply_stopped_at_length_ends_by_itself_with_the_anomaly(self):
        code, lines, err = self.run_it(pi_tool.LAST_REPLY_STOPPED_AT_LENGTH)
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        receipt = self.outcome()["receipt"]
        flat_receipt = flat(receipt)
        self.assertEqual(flat_receipt["ending"]["reason"], "none")
        execution = receipt["execution"]
        self.assertEqual(execution["exit_code"], {"state": "value", "value": 0})
        self.assertEqual(execution["instruction_part"]["value"]["ended"], "by_itself")
        self.assertEqual(
            execution["anomalies"]["value"], [{"kind": "reply_stopped_at_length", "count": 1}]
        )
        group = flat_receipt["executor_driver"]
        # the counts a run of the same stream that stopped on `stop` gives (the test above)
        self.assertEqual(
            (group["tokens_in"], group["tokens_out"], group["tokens_cached"]),
            (pi_tool.TOKENS_IN, pi_tool.TOKENS_OUT, pi_tool.TOKENS_CACHED),
        )

    def test_a_stand_in_that_ends_without_settling_leaves_the_counts_cannot_tell(self):
        code, lines, err = self.run_it(pi_tool.ENDS_UNSETTLED)
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        group = flat(self.outcome()["receipt"])["executor_driver"]
        self.assertEqual(
            (group["tokens_in"], group["tokens_out"], group["tokens_cached"]),
            ("cannot tell", "cannot tell", "cannot tell"),
        )

    def test_a_failed_call_ends_by_itself_with_no_counts_and_its_error_text_is_kept_as_printed_which_already_held(
        self,
    ):
        code, lines, err = self.run_it(pi_tool.FAILS_TO_REACH_THE_MODEL)
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        receipt = self.outcome()["receipt"]
        group = flat(receipt)["executor_driver"]
        self.assertEqual(
            (group["tokens_in"], group["tokens_out"], group["tokens_cached"]),
            ("cannot tell", "cannot tell", "cannot tell"),
        )
        with open(os.path.join(self.records, "r-1.standard-output.kept"), "rb") as f:
            kept = f.read()
        self.assertEqual(
            receipt["execution"]["standard_output_kept"]["value"]["hash"],
            hashlib.sha256(kept).hexdigest(),
        )
        printed = json.dumps({"type": "message_end", "message": pi_tool.FAILED_REPLY}).encode()
        holding_the_text = [
            held for held in kept.splitlines() if pi_tool.ERROR_TEXT.encode() in held
        ]
        self.assertEqual(holding_the_text, [printed] * pi_tool.FAILED_REPLIES)
        self.assertEqual(holding_the_canary(self.records), [])
        self.assertEqual(holding_the_canary(self.temporary), [])
        reference = flat(receipt)["execution"]["closing_reference"]
        self.assertEqual(self.frozen_files_holding_the_canary(reference), [])

    def test_the_address_in_the_models_file_is_in_nothing_shuttle_keeps(self):
        code, lines, err = self.run_it(pi_tool.SETTLED)
        self.assertEqual(lines[-1], "ended_by_itself", err)
        with open(self.models, "rb") as f:
            self.assertEqual(self.saw()["models_sha256"], hashlib.sha256(f.read()).hexdigest())
        self.assertNotIn(CANARY, "\n".join(lines) + err)
        self.assertTrue(list(files_under(self.records)))
        self.assertEqual(holding_the_canary(self.records), [])
        self.assertEqual(holding_the_canary(self.temporary), [])
        reference = flat(self.outcome()["receipt"])["execution"]["closing_reference"]
        self.assertEqual(self.frozen_files_holding_the_canary(reference), [])

    def test_the_same_search_finds_the_address_when_the_stand_in_shows_it(self):
        code, lines, err = self.run_it(pi_tool.PRINTS_THE_ADDRESS)
        self.assertEqual(lines[-1], "ended_by_itself", err)
        self.assertTrue(holding_the_canary(self.records))
        reference = flat(self.outcome()["receipt"])["execution"]["closing_reference"]
        self.assertEqual(self.frozen_files_holding_the_canary(reference), ["shown.txt"])

    def test_a_models_file_that_is_a_link_ends_the_set_up_and_nothing_starts(self):
        link = os.path.join(self.root, "linked", "models.json")
        os.mkdir(os.path.dirname(link))
        os.symlink(self.models, link)
        code, lines, err = self.run_it(pi_tool.SETTLED, models=link)
        self.assertEqual(lines[-1], "could_not_start", err)
        ending = flat(self.outcome()["receipt"])["ending"]
        self.assertEqual((ending["reason"], ending["failed_step"]), ("setup_failed", "setup"))
        self.assertFalse(os.path.exists(os.path.join(self.place, pi_tool.SAW)))
