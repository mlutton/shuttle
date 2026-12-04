"""By value: what a caller's statement shape may hold, the reason each unusable one is refused with,
and the hash a record carries.

The hash rule is published as RFC 8785 (JCS). The check here writes the form with a writer of its
own below, which holds nothing of Shuttle's code, so a hash that only agrees with itself fails.
"""

import copy
import importlib
import json
import os
import sys
import unittest

from shuttle.core import fixed, statement_shape

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
statements = importlib.import_module("rehearsal.statements")
published_samples = importlib.import_module("rehearsal.published_samples")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SAMPLES = os.path.join(ROOT, "contract", "samples", "shapes")

VERDICT = {
    "fields": [
        {"name": "verdict", "kind": "word", "words": ["pass", "fail"], "about": "The verdict."},
        {"name": "reasons", "kind": "text", "about": "Why."},
    ]
}


def with_field(**changes):
    """VERDICT's first field changed; a value of `...` removes the member."""
    shape = copy.deepcopy(VERDICT)
    shape["fields"][0] = {
        k: v for k, v in {**shape["fields"][0], **changes}.items() if v is not ...
    }
    return shape


def nested(depth):
    """A shape whose deepest field is at `depth`: objects inside objects, built without recursion."""
    inner: dict = {"name": "leaf", "kind": "text", "about": "x"}
    for level in range(depth - 1):
        inner = {"name": f"n{level}", "kind": "object", "fields": [inner], "about": "x"}
    return {"fields": [inner]}


def jcs(value):
    """RFC 8785 for what a shape holds: objects, lists and text (no number, true, false or null)."""
    if isinstance(value, str):
        out = ['"']
        for ch in value:
            if ch in '"\\':
                out.append("\\" + ch)
            elif ch in "\b\f\n\r\t":
                out.append({"\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}[ch])
            elif ord(ch) < 0x20:
                out.append(f"\\u{ord(ch):04x}")
            else:
                out.append(ch)
        out.append('"')
        return "".join(out)
    if isinstance(value, list):
        return "[" + ",".join(jcs(item) for item in value) + "]"
    keys = sorted(value, key=lambda k: k.encode("utf-16-be"))  # by UTF-16 code unit, as JCS says
    return "{" + ",".join(jcs(k) + ":" + jcs(value[k]) for k in keys) + "}"


ACCEPTED = {
    "a verdict": VERDICT,
    "today's hand-off": statements.example_shape(),
    "every kind nested": {
        "fields": [
            {
                "name": "list_of_objects",
                "kind": "list",
                "items": {
                    "kind": "object",
                    "fields": [
                        {"name": "w", "kind": "word", "words": ["a"], "about": "w"},
                        {"name": "l", "kind": "list", "items": {"kind": "text"}, "about": "l"},
                    ],
                },
                "about": "A list of objects.",
            }
        ]
    },
    "the deepest allowed": nested(statement_shape.MAX_DEPTH),
    "text outside ASCII": published_samples.NON_ASCII_SHAPE,
    "the longest name": {
        "fields": [{"name": "n" * statement_shape.MAX_NAME, "kind": "text", "about": "x"}]
    },
    "the most words": with_field(words=[str(n) for n in range(statement_shape.MAX_WORDS)]),
}

REJECTED = {
    "a list": ([], statement_shape.NOT_VALID),
    "text": ("fields", statement_shape.NOT_VALID),
    "null": (None, statement_shape.NOT_VALID),
    "no fields member": ({}, statement_shape.NOT_VALID),
    "another member beside fields": ({**VERDICT, "about": "x"}, statement_shape.NOT_VALID),
    "fields not a list": ({"fields": {}}, statement_shape.NOT_VALID),
    "no fields": ({"fields": []}, statement_shape.NOT_VALID),
    "a field that is text": ({"fields": ["verdict"]}, statement_shape.NOT_VALID),
    "an unknown field kind": (with_field(kind="number"), statement_shape.UNKNOWN_FIELD_KIND),
    "a field kind in capitals": (with_field(kind="Word"), statement_shape.UNKNOWN_FIELD_KIND),
    "a field kind that is not text": (with_field(kind=["word"]), statement_shape.NOT_VALID),
    "a field without a kind": (with_field(kind=...), statement_shape.NOT_VALID),
    "a field without a name": (with_field(name=...), statement_shape.NOT_VALID),
    "a name with a space": (with_field(name="the verdict"), statement_shape.NOT_VALID),
    "a name with a newline": (with_field(name="a\nb"), statement_shape.NOT_VALID),
    "a name that is not ASCII": (with_field(name="café"), statement_shape.NOT_VALID),
    "a name that is too long": (
        with_field(name="n" * (statement_shape.MAX_NAME + 1)),
        statement_shape.TOO_LARGE,
    ),
    "a field without its description": (with_field(about=...), statement_shape.NOT_VALID),
    "a blank description": (with_field(about=" \n"), statement_shape.NOT_VALID),
    "a description that is too long": (
        with_field(about="x" * (statement_shape.MAX_TEXT + 1)),
        statement_shape.TOO_LARGE,
    ),
    "a member the kind does not take": (
        with_field(items={"kind": "text"}),
        statement_shape.NOT_VALID,
    ),
    "a member of no kind": (with_field(colour="red"), statement_shape.NOT_VALID),
    "a word field without words": (with_field(words=...), statement_shape.EMPTY_WORDS),
    "a word field with an empty list": (with_field(words=[]), statement_shape.EMPTY_WORDS),
    "words that are not a list": (with_field(words="pass"), statement_shape.NOT_VALID),
    "a blank word": (with_field(words=["pass", " "]), statement_shape.NOT_VALID),
    "too many words": (
        with_field(words=[str(n) for n in range(statement_shape.MAX_WORDS + 1)]),
        statement_shape.TOO_LARGE,
    ),
    "a number as a word": (with_field(words=["pass", 1]), statement_shape.NOT_TEXT),
    "a boolean in a description": (with_field(about=True), statement_shape.NOT_TEXT),
    "a null name": (with_field(name=None), statement_shape.NOT_TEXT),
    "a float member": (with_field(extra=1.5), statement_shape.NOT_TEXT),
    "a lone surrogate": (with_field(about="x\ud800"), statement_shape.NOT_TEXT),
    "a lone surrogate in a word": (with_field(words=["\udc00"]), statement_shape.NOT_TEXT),
    "a name used twice": (
        {"fields": [VERDICT["fields"][1], VERDICT["fields"][1]]},
        statement_shape.REPEATED_NAME,
    ),
    "a name used twice inside an object": (
        {
            "fields": [
                {
                    "name": "o",
                    "kind": "object",
                    "about": "x",
                    "fields": [VERDICT["fields"][1], VERDICT["fields"][1]],
                }
            ]
        },
        statement_shape.REPEATED_NAME,
    ),
    "a list without items": (
        {"fields": [{"name": "l", "kind": "list", "about": "x"}]},
        statement_shape.NOT_VALID,
    ),
    "items with a name": (
        {"fields": [{"name": "l", "kind": "list", "about": "x", "items": VERDICT["fields"][1]}]},
        statement_shape.NOT_VALID,
    ),
    "an object with no fields": (
        {"fields": [{"name": "o", "kind": "object", "about": "x", "fields": []}]},
        statement_shape.NOT_VALID,
    ),
    "one level too deep": (nested(statement_shape.MAX_DEPTH + 1), statement_shape.TOO_DEEP),
    "far too deep to follow": (nested(50_000), statement_shape.TOO_DEEP),
    "too many fields": (
        {
            "fields": [
                {"name": f"f{n}", "kind": "text", "about": "x"}
                for n in range(statement_shape.MAX_SPECS + 1)
            ]
        },
        statement_shape.TOO_LARGE,
    ),
    "too large written out": (
        {
            "fields": [
                {"name": f"f{n}", "kind": "word", "about": "a" * 900, "words": ["w" * 900] * 30}
                for n in range(8)
            ]
        },
        statement_shape.TOO_LARGE,
    ),
}


class WhatAShapeMayHold(unittest.TestCase):
    def test_a_shape_that_can_be_judged_against_is_let_through(self):
        for label, shape in ACCEPTED.items():
            with self.subTest(label):
                self.assertIsNone(statement_shape.check(shape))

    def test_each_shape_that_cannot_be_is_refused_with_its_own_reason_and_a_line(self):
        for label, (shape, reason) in REJECTED.items():
            with self.subTest(label):
                refused = statement_shape.check(shape)
                self.assertIsNotNone(refused)
                self.assertEqual(refused[0], reason)
                self.assertTrue(refused[1])

    def test_a_chain_of_lists_far_deeper_than_python_follows_is_refused_not_crashed(self):
        inner: dict = {"kind": "text"}
        for _ in range(100_000):
            inner = {"kind": "list", "items": inner}
        shape = {"fields": [{"name": "l", **inner, "about": "x"}]}
        self.assertEqual(statement_shape.check(shape)[0], statement_shape.TOO_DEEP)

    def test_the_reasons_are_the_ones_the_record_may_name(self):
        named = {r for r in fixed.REASONS if r.startswith("statement_shape_")}
        self.assertEqual(named, set(statement_shape.REASONS))
        self.assertTrue(named <= set(fixed.REASONS_BY_ENDING["could_not_start"]))
        for label, (_, reason) in REJECTED.items():
            self.assertIn(reason, named, label)

    def test_every_reason_is_reached_by_some_shape_in_the_table(self):
        self.assertEqual({r for _, r in REJECTED.values()}, set(statement_shape.REASONS))

    def test_the_example_file_a_caller_may_copy_is_a_shape_that_is_let_through(self):
        self.assertIsNone(statement_shape.check(statements.example_shape()))
        with open(statements.EXAMPLE_FILE, encoding="utf-8") as f:
            self.assertEqual(list(json.load(f)), ["fields"])  # as a request carries it

    def test_the_limits_the_contract_publishes_are_the_ones_the_code_holds(self):
        with open(os.path.join(ROOT, "contract", "README.md"), encoding="utf-8") as f:
            text = f.read()
        text = " ".join(text.split())
        for phrase in (
            f"at most {statement_shape.MAX_DEPTH} levels deep",
            f"holds at most {statement_shape.MAX_SPECS} fields and items",
            f"at most {statement_shape.MAX_BYTES} bytes written out",
        ):
            self.assertIn(phrase, text)


class TheHash(unittest.TestCase):
    def test_it_is_the_sha256_of_the_rfc_8785_form_for_every_shape_let_through(self):
        import hashlib

        for label, shape in ACCEPTED.items():
            with self.subTest(label):
                self.assertEqual(statement_shape.canonical(shape), jcs(shape))
                self.assertEqual(
                    statement_shape.shape_hash(shape),
                    hashlib.sha256(jcs(shape).encode("utf-8")).hexdigest(),
                )

    def test_it_does_not_depend_on_the_order_of_members_or_on_how_the_request_wrote_them(self):
        shuffled = {"fields": [dict(reversed(list(f.items()))) for f in VERDICT["fields"]]}
        self.assertEqual(statement_shape.shape_hash(shuffled), statement_shape.shape_hash(VERDICT))
        written = json.dumps(VERDICT, indent=4, ensure_ascii=True)
        self.assertEqual(
            statement_shape.shape_hash(json.loads(written)), statement_shape.shape_hash(VERDICT)
        )

    def test_it_depends_on_the_order_of_fields_and_on_every_word(self):
        reordered = {"fields": list(reversed(VERDICT["fields"]))}
        self.assertNotEqual(
            statement_shape.shape_hash(reordered), statement_shape.shape_hash(VERDICT)
        )
        self.assertNotEqual(
            statement_shape.shape_hash(with_field(about="The verdict!")),
            statement_shape.shape_hash(VERDICT),
        )

    def test_it_is_lower_case_hex_of_sixty_four_digits(self):
        self.assertRegex(statement_shape.shape_hash(VERDICT), r"^[0-9a-f]{64}$")


class ThePublishedSamples(unittest.TestCase):
    def samples(self):
        found = {}
        for name in sorted(os.listdir(SAMPLES)):
            with open(os.path.join(SAMPLES, name), encoding="utf-8") as f:
                found[name] = json.load(f)
        return found

    def test_there_are_samples_and_one_holds_text_outside_ascii(self):
        found = self.samples()
        self.assertGreaterEqual(len(found), 2)
        self.assertTrue(
            any(not sample["canonical"].isascii() for sample in found.values()),
            "no sample holds text outside ASCII",
        )

    def test_each_samples_published_hash_is_the_one_the_rule_gives_for_its_shape(self):
        import hashlib

        for name, sample in self.samples().items():
            with self.subTest(name):
                self.assertIsNone(statement_shape.check(sample["shape"]))
                self.assertEqual(sample["canonical"], jcs(sample["shape"]))
                self.assertEqual(
                    sample["sha256"],
                    hashlib.sha256(sample["canonical"].encode("utf-8")).hexdigest(),
                )
                self.assertEqual(sample["sha256"], statement_shape.shape_hash(sample["shape"]))


if __name__ == "__main__":
    unittest.main()
