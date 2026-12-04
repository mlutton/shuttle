"""By value, through the whole run on the simulated world: the caller's own shape of a statement.

A request in, a record and an exit code out, on the command driver (one call) and on the Codex
driver's three calls (whose tool is the simulated one). The cases are the ones the ticket names: a
shape with fields today's never had comes back right-shaped; an answer that does not fit is
wrong-shaped; a request with no shape, an unusable shape and an old kind name are refused before
anything starts; the record carries the shape's hash and a caller computes the same by the published
rule; the setup text is the same whatever the shape; and Shuttle reads no field of a statement.
"""

import copy
import hashlib
import importlib
import io
import json
import os
import re
import sys
import unittest

from shuttle.core import fixed, run_area, statement_shape
from shuttle.shell import check_form

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
statements = importlib.import_module("rehearsal.statements")
flat = importlib.import_module("rehearsal.receipts").flat
closing = importlib.import_module("by_value.test_closing_call")
shapes = importlib.import_module("by_value.test_statement_shape")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOCATION = "/out/statement.json"
INNER = run_area.statement_path("/tmp/shuttle-run-area-" + f"{1:032x}")
KEPT = "/records/inj-1.statement.kept"

# A judge's answer in its own words: nothing of today's builder statement is in it.
VERDICT = {
    "fields": [
        {
            "name": "verdict",
            "kind": "word",
            "words": ["correct", "wrong", "cannot_tell"],
            "about": "Whether the work is right.",
        },
        {"name": "ran", "kind": "list", "items": {"kind": "text"}, "about": "What you ran."},
        {
            "name": "findings",
            "kind": "list",
            "items": {
                "kind": "object",
                "fields": [
                    {"name": "where", "kind": "text", "about": "The file."},
                    {"name": "problem", "kind": "text", "about": "What is wrong."},
                ],
            },
            "about": "Each fault found.",
        },
    ]
}
ANSWER = {"verdict": "wrong", "ran": ["make test"], "findings": [{"where": "a.py", "problem": "x"}]}
SAME_SHAPE_OTHER_WORDS = {
    "fields": [
        {"name": "mark", "kind": "word", "words": ["A", "B"], "about": "Your mark."},
    ]
}


def pairs(world):
    return scenes.outcome(world)["receipt"]["executor"]


def reason(world):
    return flat(scenes.outcome(world)["receipt"])["ending"]


def document(shape=VERDICT, kind="statement_in_notice", **extra):
    """A request for `kind` with `shape` (None: the request carries none)."""
    doc = scenes.document(kind=kind, statement_location=LOCATION, statement_shape=shape, **extra)
    if shape is None:
        del doc["statement_shape"]
    return doc


def run_leaving(text, doc):
    world = scenes.scene(doc)
    world.make_folder("/out")
    if text is not None:
        world.on_call("processes.start", lambda: world.put_file(INNER, text))
    code, _, err = scenes.run_in(world)
    return world, code, err


def check_says(doc):
    world = scenes.scene(doc)
    out, err = io.StringIO(), io.StringIO()
    check_form.check(scenes.DOCUMENT, out, err, world.operations, world.scopes_for)
    return [line for line in out.getvalue().splitlines() if line.startswith("check:")][0]


class TheShapeOnTheCommandDriver(unittest.TestCase):
    def test_a_shape_with_fields_todays_never_had_comes_back_right_shaped_and_the_kept_statement_holds_it(
        self,
    ):
        text = json.dumps(ANSWER)
        world, code, err = run_leaving(text, document(VERDICT))
        self.assertEqual((code, err), (0, ""))
        got = pairs(world)
        self.assertEqual(got["statement_state"], {"state": "value", "value": "right_shape"})
        self.assertEqual(world.text_of(KEPT), text)
        self.assertEqual(json.loads(world.text_of(KEPT)), ANSWER)
        self.assertEqual(world.text_of(LOCATION), text)

    def test_an_answer_that_does_not_fit_the_shape_is_wrong_shaped_and_kept(self):
        for label, text in {
            "a word off the list": json.dumps({**ANSWER, "verdict": "maybe"}),
            "a field the shape does not have": json.dumps({**ANSWER, "claim": "done"}),
            "a field left out": json.dumps({"verdict": "wrong", "ran": []}),
            "an item of the wrong kind": json.dumps({**ANSWER, "findings": ["a.py"]}),
            "today's builder statement": json.dumps(
                statements.statement_from_shape(statements.example_shape())
            ),
        }.items():
            with self.subTest(label):
                world, code, err = run_leaving(text, document(VERDICT))
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(pairs(world)["statement_state"]["value"], "wrong_shape")
                self.assertEqual(world.text_of(KEPT), text)

    def test_the_stand_in_leaves_a_statement_that_fits_whatever_shape_the_request_carries(self):
        for label, shape in {**shapes.ACCEPTED, "a verdict": VERDICT}.items():
            with self.subTest(label):
                text = json.dumps(statements.statement_from_shape(shape))
                world, _, _ = run_leaving(text, document(shape))
                self.assertEqual(pairs(world)["statement_state"]["value"], "right_shape")

    def test_a_request_that_expects_a_statement_and_has_no_shape_is_refused_before_anything_starts(
        self,
    ):
        for kind in ("statement_in_notice", "statement_in_closing_call"):
            with self.subTest(kind):
                doc = document(None, kind=kind)
                self.assertNotIn("statement_shape", doc)
                world, code, _ = run_leaving(None, doc)
                ending = reason(world)
                self.assertEqual(
                    (code, ending["ending"], ending["reason"], ending["failed_step"]),
                    (2, "could_not_start", "missing_setting", "input_check"),
                )
                self.assertIn("statement_shape", ending["reason_text"])
                self.assertEqual(world.started, [])
                self.assertEqual(check_says(doc), "check: refused: missing_setting")

    def test_a_kind_that_expects_none_refuses_a_shape(self):
        doc = scenes.document(statement_shape=VERDICT)
        world, code, _ = run_leaving(None, doc)
        self.assertEqual((code, reason(world)["reason"]), (2, "unknown_field"))
        self.assertEqual(world.started, [])

    def test_each_unusable_shape_is_refused_by_the_run_and_the_check_form_with_its_named_reason(
        self,
    ):
        for label, (shape, expected) in shapes.REJECTED.items():
            if label in ("far too deep to follow",) or "writes a key twice" in label:
                continue  # as the table's own check, and slow to write to a document
            with self.subTest(label):
                doc = document()
                doc["statement_shape"] = shape  # as the request wrote it, `null` included
                self.assertEqual(check_says(doc), f"check: refused: {expected}")
                world, code, _ = run_leaving(None, doc)
                ending = reason(world)
                self.assertEqual((code, ending["reason"]), (2, expected))
                self.assertEqual(ending["failed_step"], "input_check")
                self.assertEqual(world.started, [])

    def test_a_shape_that_writes_a_key_twice_is_refused_as_the_request_wrote_it(self):
        text = json.dumps(document()).replace(
            '"about": "Whether the work is right."',
            '"about": "Whether the work is right.", "about": "Another."',
            1,
        )
        self.assertIn('"Another."', text)
        world = scenes.scene(document())
        world.put_file(scenes.DOCUMENT, text)
        out, err = io.StringIO(), io.StringIO()
        check_form.check(scenes.DOCUMENT, out, err, world.operations, world.scopes_for)
        self.assertIn("check: refused: statement_shape_not_valid", out.getvalue())

    def test_a_shape_nested_far_deeper_than_python_follows_is_refused_by_the_check_form(self):
        doc = document()
        world = scenes.scene(doc)
        deep = '{"fields": ' * 3000 + "[]" + "}" * 3000
        world.put_file(scenes.DOCUMENT, json.dumps(doc)[:-1] + ', "statement_shape": ' + deep + "}")
        out, err = io.StringIO(), io.StringIO()
        check_form.check(scenes.DOCUMENT, out, err, world.operations, world.scopes_for)
        self.assertNotIn("Traceback", err.getvalue())
        self.assertNotIn("check: no refusal found", out.getvalue())

    def test_an_old_kind_name_is_refused_as_an_unknown_kind(self):
        for old in ("build", "judge"):
            with self.subTest(old):
                doc = document(VERDICT, kind=old)
                world, code, _ = run_leaving(None, doc)
                ending = reason(world)
                self.assertEqual((code, ending["reason"]), (2, "unknown_kind"))
                self.assertEqual(world.started, [])
                self.assertEqual(check_says(doc), "check: refused: unknown_kind")

    def test_an_old_input_version_is_refused(self):
        doc = document(VERDICT)
        doc["format_version"] = 1
        world, code, _ = run_leaving(None, doc)
        self.assertEqual((code, reason(world)["reason"]), (2, "unknown_format_version"))

    def test_the_record_carries_the_shapes_hash_and_a_caller_computing_it_by_the_rule_gets_it(self):
        for label, shape in shapes.ACCEPTED.items():
            with self.subTest(label):
                text = json.dumps(statements.statement_from_shape(shape))
                world, _, _ = run_leaving(text, document(shape))
                held = pairs(world)["statement_shape_hash"]
                rule = hashlib.sha256(shapes.jcs(shape).encode("utf-8")).hexdigest()
                self.assertEqual(held, {"state": "value", "value": rule})

    def test_the_hash_is_the_same_for_the_same_shape_however_the_request_spelled_it(self):
        spelled = copy.deepcopy(VERDICT)
        spelled["fields"] = [dict(reversed(list(f.items()))) for f in spelled["fields"]]
        first, _, _ = run_leaving(json.dumps(ANSWER), document(VERDICT))
        second, _, _ = run_leaving(json.dumps(ANSWER), document(spelled))
        self.assertEqual(
            pairs(first)["statement_shape_hash"], pairs(second)["statement_shape_hash"]
        )

    def test_a_different_shape_gives_a_different_hash(self):
        first, _, _ = run_leaving(None, document(VERDICT))
        second, _, _ = run_leaving(None, document(SAME_SHAPE_OTHER_WORDS))
        self.assertNotEqual(
            pairs(first)["statement_shape_hash"]["value"],
            pairs(second)["statement_shape_hash"]["value"],
        )

    def test_a_run_that_leaves_no_statement_still_names_the_shape_it_asked_for(self):
        world, _, _ = run_leaving(None, document(VERDICT))
        got = pairs(world)
        self.assertEqual(got["statement_state"]["state"], "none")
        self.assertEqual(got["statement_shape_hash"]["value"], statement_shape.shape_hash(VERDICT))

    def test_a_kind_that_expects_no_statement_has_no_shape_hash(self):
        world = scenes.scene()
        scenes.run_in(world)
        self.assertEqual(pairs(world)["statement_shape_hash"], {"state": "none", "value": None})

    def test_the_receipt_has_no_claim_and_the_statements_words_change_nothing_in_it(self):
        receipts = []
        for answer in (ANSWER, {**ANSWER, "verdict": "correct"}, {**ANSWER, "ran": []}):
            world, _, _ = run_leaving(json.dumps(answer), document(VERDICT))
            receipt = scenes.outcome(world)["receipt"]
            self.assertNotIn("claim", receipt["executor"])
            receipts.append(receipt["executor"])
        hashes = [r["statement_hash"] for r in receipts]
        self.assertEqual(len(set(map(json.dumps, hashes))), 3)  # only the hash of the file differs
        self.assertEqual(len({json.dumps(r["statement_shape_hash"]) for r in receipts}), 1)

    def test_no_code_reads_a_field_of_a_statement(self):
        for name in (
            "core/statement.py",
            "core/statement_shape.py",
            "core/notice.py",
            "shell/move_kept_files.py",
            "shell/closing_call.py",
            "shell/launch_executor.py",
        ):
            with open(os.path.join(ROOT, "shuttle", name), encoding="utf-8") as f:
                self.assertIsNone(re.search(r"\bclaim\b", f.read()), name)
        self.assertEqual(
            set(fixed.RECEIPT_FIELDS["executor"]),
            {"statement_state", "statement_hash", "statement_location", "statement_shape_hash"},
        )


class TheShapeOnTheCodexDriver(unittest.TestCase):
    """The three calls: the closing call is sent the caller's fields and its reply is judged by them."""

    def run_it(self, shape, answer, **extra):
        doc = closing.document(statement_shape=shape, **extra)
        world = closing.asked_thrice(closing={"output": closing.closing_events(answer)}, doc=doc)
        code, _, err = scenes.run_in(world)
        self.assertEqual((code, err), (0, ""))
        return world

    def test_a_shape_with_the_callers_own_fields_comes_back_right_shaped(self):
        world = self.run_it(VERDICT, json.dumps(ANSWER))
        got = pairs(world)
        self.assertEqual(got["statement_state"]["value"], "right_shape")
        self.assertEqual(json.loads(world.text_of(KEPT)), ANSWER)
        self.assertEqual(got["statement_shape_hash"]["value"], statement_shape.shape_hash(VERDICT))
        text = world.text_of("/records/inj-1.closing-sent.kept")
        self.assertIn(
            '- verdict: one of: "correct", "wrong", "cannot_tell". Whether the work is right.', text
        )
        self.assertIn("- findings: a list (it may be empty) of an object with exactly", text)
        self.assertNotIn("evidence", text)

    def test_an_answer_that_does_not_fit_is_wrong_shaped_and_the_work_stands(self):
        world = self.run_it(VERDICT, json.dumps({**ANSWER, "verdict": "maybe"}))
        self.assertEqual(pairs(world)["statement_state"]["value"], "wrong_shape")
        ending = flat(scenes.outcome(world)["receipt"])["ending"]
        self.assertEqual(ending["ending"], "ended_by_itself")

    def test_the_setup_text_is_identical_for_two_requests_that_differ_only_in_shape(self):
        sent = []
        for shape, answer in ((VERDICT, ANSWER), (SAME_SHAPE_OTHER_WORDS, {"mark": "A"})):
            world = self.run_it(shape, json.dumps(answer))
            sent.append(
                (
                    world.text_of("/records/inj-1.setup-sent.kept"),
                    world.text_of("/records/inj-1.instruction-sent.kept"),
                    world.text_of("/records/inj-1.closing-sent.kept"),
                    flat(scenes.outcome(world)["receipt"])["execution"],
                )
            )
        self.assertEqual(sent[0][0], sent[1][0])  # byte for byte
        self.assertEqual(sent[0][1], sent[1][1])
        self.assertNotEqual(sent[0][2], sent[1][2])  # the closing text carries the fields
        first, second = sent[0][3], sent[1][3]
        self.assertEqual(first["setup_questions_version"], second["setup_questions_version"])
        self.assertEqual(first["closing_questions_version"], second["closing_questions_version"])

    def test_the_closing_questions_version_is_the_wordings_alone_and_no_shape_moves_it(self):
        versions = set()
        for shape, answer in (
            (VERDICT, ANSWER),
            (SAME_SHAPE_OTHER_WORDS, {"mark": "A"}),
            (
                statements.example_shape(),
                statements.statement_from_shape(statements.example_shape()),
            ),
        ):
            world = self.run_it(shape, json.dumps(answer))
            versions.add(
                flat(scenes.outcome(world)["receipt"])["execution"]["closing_questions_version"]
            )
        self.assertEqual(len(versions), 1)

    def test_a_single_call_run_on_this_driver_gets_the_callers_fields_in_its_notice(self):
        doc = closing.document(kind="statement_in_notice", statement_shape=VERDICT)
        world = closing.asked_thrice(doc=doc)
        scenes.run_in(world)
        sent = world.children[0].input.decode()
        self.assertIn(
            '- verdict: one of: "correct", "wrong", "cannot_tell". Whether the work is right.', sent
        )
        self.assertNotIn("evidence", sent)


if __name__ == "__main__":
    unittest.main()
