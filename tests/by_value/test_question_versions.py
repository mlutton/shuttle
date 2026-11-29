"""By value: the version of the setup questions and of the closing questions is worked out from the
wording the driver owns, so it changes with a word of what is sent and with nothing else."""

import unittest
from pathlib import Path

from shuttle.core import notice, setup
from shuttle.core.drivers import codex
from shuttle.shell import kinds

WORDING = setup.parse_wording(
    Path(f"{kinds.DATA_FOLDER}/{codex.WORDING}").read_text(encoding="utf-8")
)
SCHEMA = {"fields": [{"name": "claim", "kind": "text", "about": "What you claim."}]}
CHECKS = ("run_command", "read_reference", "write_file")


def changed(wording, section, word="x"):
    return {**wording, section: wording[section] + word}


class TheSetupQuestionsVersion(unittest.TestCase):
    def version(self, wording=WORDING, checks=CHECKS):
        return setup.questions_version(wording, checks)

    def test_it_is_a_short_hash_that_is_the_same_each_time(self):
        self.assertRegex(self.version(), r"^[0-9a-f]{12}$")
        self.assertEqual(self.version(), self.version(dict(WORDING)))

    def test_it_changes_with_a_word_of_the_setup_section_or_of_a_check_it_asks(self):
        for section in ("setup", "check run_command", "check read_reference", "check write_file"):
            with self.subTest(section):
                self.assertNotEqual(self.version(), self.version(changed(WORDING, section)))

    def test_it_changes_with_the_checks_asked_and_their_order(self):
        self.assertNotEqual(self.version(), self.version(checks=CHECKS[:2]))
        self.assertNotEqual(self.version(), self.version(checks=CHECKS[::-1]))

    def test_a_word_of_a_check_that_is_not_asked_or_of_the_closing_section_does_not_change_it(self):
        asked = ("run_command",)
        before = self.version(checks=asked)
        self.assertEqual(before, self.version(changed(WORDING, "check write_file"), asked))
        self.assertEqual(before, self.version(changed(WORDING, "closing"), asked))

    def test_it_changes_when_what_is_sent_changes_and_only_then(self):
        # the text the call is sent is made of the same sections: a change that reaches it moves
        # the version, and a change to a section it does not use reaches neither
        asked = {c: {"command": "c", "path": "p", "name": "n", "value": "v"} for c in CHECKS}
        sent = setup.text(WORDING, [], CHECKS, asked)
        for section in ("setup", "check run_command"):
            moved = changed(WORDING, section, " more")
            self.assertNotEqual(setup.text(moved, [], CHECKS, asked), sent)
            self.assertNotEqual(self.version(moved), self.version())
        moved = changed(WORDING, "closing", " more")
        self.assertEqual(setup.text(moved, [], CHECKS, asked), sent)
        self.assertEqual(self.version(moved), self.version())

    def test_it_covers_the_lines_that_describe_the_replys_fields(self):
        sections = [WORDING["setup"], *(WORDING[f"check {c}"] for c in CHECKS)]
        lines = notice.field_lines(setup.reply_schema(CHECKS)["fields"], "  ")
        self.assertTrue(lines)  # the reply is described by lines of its own
        self.assertEqual(self.version(), notice.version_of([*sections, *lines]))
        self.assertNotEqual(self.version(), notice.version_of(sections))

    def test_a_missing_section_is_a_key_error(self):
        with self.assertRaises(KeyError):
            self.version({"setup": "x"})


class WhereOneTextEndsAndTheNextBegins(unittest.TestCase):
    def test_moving_the_end_of_one_text_into_the_next_changes_the_version(self):
        self.assertNotEqual(notice.version_of(["ab", "c"]), notice.version_of(["a", "bc"]))
        self.assertNotEqual(notice.version_of(["a", ""]), notice.version_of(["a"]))
        self.assertNotEqual(notice.version_of(["a", "b"]), notice.version_of(["ab"]))

    def test_the_closing_version_keeps_the_wording_apart_from_the_field_lines(self):
        lines = notice.field_lines(SCHEMA["fields"], "  ")
        joined = WORDING["closing"] + lines[0]
        self.assertNotEqual(
            notice.closing_version(WORDING["closing"], SCHEMA),
            notice.version_of([joined, *lines[1:]]),
        )


class TheClosingQuestionsVersion(unittest.TestCase):
    def test_it_is_a_short_hash_that_is_the_same_each_time(self):
        version = notice.closing_version(WORDING["closing"], SCHEMA)
        self.assertRegex(version, r"^[0-9a-f]{12}$")
        self.assertEqual(version, notice.closing_version(str(WORDING["closing"]), dict(SCHEMA)))

    def test_it_changes_with_a_word_of_the_closing_section(self):
        self.assertNotEqual(
            notice.closing_version(WORDING["closing"], SCHEMA),
            notice.closing_version(WORDING["closing"] + " more", SCHEMA),
        )

    def test_it_changes_with_the_fields_the_statement_asks_for(self):
        other = {"fields": [{"name": "claim", "kind": "text", "about": "Changed."}]}
        self.assertNotEqual(
            notice.closing_version(WORDING["closing"], SCHEMA),
            notice.closing_version(WORDING["closing"], other),
        )

    def test_it_does_not_change_with_a_word_of_another_section(self):
        self.assertEqual(
            notice.closing_version(WORDING["closing"], SCHEMA),
            notice.closing_version(changed(WORDING, "setup")["closing"], SCHEMA),
        )

    def test_it_is_not_the_setup_questions_version(self):
        self.assertNotEqual(
            notice.closing_version(WORDING["closing"], SCHEMA),
            setup.questions_version(WORDING, CHECKS),
        )
