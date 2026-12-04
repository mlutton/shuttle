"""The caller's own shape of a statement, through the real command in the real boundary, with the
stand-in tool that keeps a session (tests/rehearsal/session_tool.py), which writes its statement
from the shape in the request. The test asserts what a caller can see: the records, the kept
statement, the receipt, and that a refused request starts nothing.
"""

import hashlib
import importlib
import json
import os
import re
import sys

from shuttle.core import statement_shape

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_run = importlib.import_module("rehearsal.real_run")
session_tool = importlib.import_module("rehearsal.session_tool")
statements = importlib.import_module("rehearsal.statements")
flat = importlib.import_module("rehearsal.receipts").flat

VERDICT = {
    "fields": [
        {
            "name": "verdict",
            "kind": "word",
            "words": ["correct", "wrong"],
            "about": "Whether the work is right.",
        },
        {"name": "reasons", "kind": "list", "items": {"kind": "text"}, "about": "Why."},
        {
            "name": "findings",
            "kind": "list",
            "items": {
                "kind": "object",
                "fields": [{"name": "problem", "kind": "text", "about": "What is wrong."}],
            },
            "about": "Each fault found.",
        },
    ]
}
OTHER = {"fields": [{"name": "mark", "kind": "word", "words": ["A", "B"], "about": "A mark."}]}


class TheCallersShapeThroughTheRealCommand(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.root, "home")
        self.driver = real_run.tool_driver_names()[0]
        self.make_the_callers_tool_home(self.driver, self.home)

    def run_it(self, shape, kind="statement_in_closing_call", request_id="r-1", told=()):
        text = "Do the task.\n" + "".join(f"stand-in: {line}\n" for line in told)
        doc = self.document_for_a_tool(kind, text, statement_shape=shape)
        doc["request_id"] = request_id
        doc["statement_location"] = os.path.join(self.root, f"statement-{request_id}.json")
        code, lines, err = self.run_a_stand_in_tool(doc, session_tool.SCRIPT, {"HOME": self.home})
        self.assertEqual((code, err), (0, ""))
        return doc, lines[-1], self.outcome(request_id)["receipt"]

    def kept(self, name, request_id="r-1"):
        with open(os.path.join(self.records, f"{request_id}.{name}.kept"), "rb") as f:
            return f.read()

    def test_a_shape_with_fields_todays_never_had_comes_back_right_shaped_and_is_kept(self):
        _, ending, receipt = self.run_it(VERDICT)
        self.assertEqual(ending, "ended_by_itself")
        got = flat(receipt)
        self.assertEqual(got["executor"]["statement_state"], "right_shape")
        self.assertEqual(receipt["execution"]["closing_part"]["value"]["answer"], "right_shape")
        kept = json.loads(self.kept("statement"))
        self.assertEqual(kept, statements.statement_from_shape(VERDICT))
        self.assertEqual(list(kept), ["verdict", "reasons", "findings"])
        sent = self.kept("closing-sent").decode()
        self.assertIn('- verdict: one of: "correct", "wrong". Whether the work is right.', sent)
        self.assertNotIn("claim", got["executor"])

    def test_an_answer_that_does_not_fit_the_shape_is_wrong_shaped_and_the_work_stands(self):
        _, ending, receipt = self.run_it(VERDICT, told=("closing-drop findings",))
        self.assertEqual(ending, "ended_by_itself")
        self.assertEqual(flat(receipt)["executor"]["statement_state"], "wrong_shape")
        self.assertNotIn("findings", json.loads(self.kept("statement")))
        self.assertTrue(os.path.exists(os.path.join(self.place, "made.txt")))

    def test_the_record_carries_the_hash_of_the_shape_by_the_published_rule(self):
        _, _, receipt = self.run_it(VERDICT)
        rule = hashlib.sha256(
            json.dumps(VERDICT, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
                "utf-8"
            )
        ).hexdigest()
        self.assertEqual(
            receipt["executor"]["statement_shape_hash"], {"state": "value", "value": rule}
        )
        self.assertEqual(rule, statement_shape.shape_hash(VERDICT))

    def test_the_setup_text_is_identical_for_two_requests_that_differ_only_in_shape(self):
        self.run_it(VERDICT, request_id="r-1")
        os.remove(os.path.join(self.place, "made.txt"))  # the place is clean for the next run
        self.run_it(OTHER, request_id="r-2")
        # the ids a run makes up for its checks and its run area are the one thing that differs
        first, second = (
            re.sub(rb"[0-9a-f]{32}", b"ID", self.kept("setup-sent", r)) for r in ("r-1", "r-2")
        )
        self.assertTrue(first.startswith(b"Shuttle setup"))
        self.assertEqual(first, second)  # byte for byte
        self.assertEqual(self.kept("instruction-sent", "r-1"), self.kept("instruction-sent", "r-2"))
        self.assertNotEqual(self.kept("closing-sent", "r-1"), self.kept("closing-sent", "r-2"))
        versions = [
            flat(self.outcome(r)["receipt"])["execution"]["closing_questions_version"]
            for r in ("r-1", "r-2")
        ]
        self.assertEqual(versions[0], versions[1])

    def test_a_single_call_run_is_sent_the_callers_fields_in_its_notice(self):
        self.run_it(VERDICT, kind="statement_in_notice")
        with open(os.path.join(self.records, "r-1.session-file.kept")) as f:
            prompts = [
                r["payload"]["text"] for r in map(json.loads, f) if r["type"] == "user_message"
            ]
        self.assertEqual(len(prompts), 1)
        self.assertIn(
            '- verdict: one of: "correct", "wrong". Whether the work is right.', prompts[0]
        )
        self.assertIn("- findings: a list (it may be empty) of an object with exactly", prompts[0])

    def test_a_request_refused_at_the_input_check_starts_nothing(self):
        for label, change, reason in (
            ("no shape", lambda d: d.pop("statement_shape"), "missing_setting"),
            (
                "an unknown field kind",
                lambda d: d["statement_shape"]["fields"][0].update(kind="number"),
                "statement_shape_unknown_field_kind",
            ),
            (
                "an empty word list",
                lambda d: d["statement_shape"]["fields"][0].update(words=[]),
                "statement_shape_empty_words",
            ),
            ("an old kind name", lambda d: d.update(kind="build"), "unknown_kind"),
        ):
            with self.subTest(label):
                doc = self.document_for_a_tool(
                    "statement_in_closing_call",
                    "Do the task.",
                    statement_shape=json.loads(json.dumps(VERDICT)),
                )
                doc["request_id"] = f"refused-{abs(hash(label))}"
                change(doc)
                code, lines, err = self.run_a_stand_in_tool(
                    doc, session_tool.SCRIPT, {"HOME": self.home}
                )
                self.assertEqual((code, lines[-1]), (2, "could_not_start"))
                ending = flat(self.outcome(doc["request_id"])["receipt"])["ending"]
                self.assertEqual((ending["reason"], ending["failed_step"]), (reason, "input_check"))
                self.assertEqual(self.units_left(), [])
                self.assertFalse(os.path.exists(os.path.join(self.place, "made.txt")))
