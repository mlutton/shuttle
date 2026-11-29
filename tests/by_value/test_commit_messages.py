"""What the commit-message check refuses, as functions over made-up messages."""

import importlib
import os
import sys
import unittest

CHECKS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "checks")
sys.path.insert(0, CHECKS)
commitmsgs = importlib.import_module("commitmsgs")

CLEAN = (
    "Add the thing\n\nIt does the thing.\n\nCo-Authored-By: Some Model <noreply@anthropic.com>\n"
)


class RulesTest(unittest.TestCase):
    def rules(self, message):
        return commitmsgs.broken_rules(message)

    def test_a_clean_message_passes(self):
        self.assertEqual(self.rules(CLEAN), [])
        self.assertEqual(self.rules(""), [])

    def test_a_session_line_is_refused(self):
        self.assertEqual(self.rules("Fix\n\nClaude-Session: abc\n"), ["Claude-Session line"])

    def test_a_session_line_is_refused_in_any_case_and_after_spaces(self):
        self.assertEqual(self.rules("Fix\n\n  claude-session: abc\n"), ["Claude-Session line"])

    def test_a_link_to_claude_dot_ai_is_refused(self):
        self.assertEqual(self.rules("Fix\n\nsee https://claude.ai/x/1\n"), ["claude.ai link"])

    def test_an_email_address_is_refused(self):
        self.assertEqual(
            self.rules("Fix\n\nCo-Authored-By: P <person@example.org>\n"), ["email address"]
        )

    def test_the_two_allowed_addresses_pass(self):
        for address in ("noreply@anthropic.com", "12345+someone@users.noreply.github.com"):
            with self.subTest(address=address):
                self.assertEqual(self.rules(f"Fix\n\nCo-Authored-By: P <{address}>\n"), [])

    def test_an_address_that_only_ends_like_an_allowed_one_is_refused(self):
        for address in (
            "person@users.noreply.github.com.example.org",
            "person@evil-users.noreply.github.com",
            "x@noreply@anthropic.com.example.org",
            "other@anthropic.com",
        ):
            with self.subTest(address=address):
                self.assertEqual(self.rules(f"Fix {address} now"), ["email address"])

    def test_an_allowed_address_next_to_a_refused_one_still_refuses(self):
        message = "Fix\n\nnoreply@anthropic.com person@example.org\n"
        self.assertEqual(self.rules(message), ["email address"])

    def test_the_allowed_addresses_pass_in_any_letter_case(self):
        for address in ("NoReply@Anthropic.COM", "Someone@Users.NoReply.GitHub.com"):
            with self.subTest(address=address):
                self.assertEqual(self.rules(f"Fix\n\nCo-Authored-By: P <{address}>\n"), [])

    def test_a_version_pin_or_an_ssh_address_is_not_an_email_address(self):
        for text in (
            "Pin ruff@0.5.1 for the build",
            "Bump actions/checkout@v4.1.0",
            "Bump @types/node@20.1.0",
            "Clone git@github.com:org/repo.git first",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.rules(text), [])

    def test_every_plain_address_is_still_refused(self):
        for text in (
            "person@example.org",
            "PERSON@EXAMPLE.ORG",
            "mail person@example.org.",
            "Co-Authored-By: P <person@example.org>",
            "a.b+c@mail.example.co.uk, thanks",
            "person@example.org: thanks",
            "(person@example.org)",
            "noreply@anthropic.com.evil.org",
            "a@users.noreply.github.com.evil.org",
            "a@notusers.noreply.github.com",
            "noreply@anthropic.co",
            "xnoreply@anthropic.com",
            "a@evil-users.noreply.github.com",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.rules(f"Fix\n\n{text}\n"), ["email address"])

    def test_a_path_under_a_home_folder_is_refused(self):
        for text in ("/home/someone/x", "in /Users/someone/code/x.", "(/home/someone/)"):
            with self.subTest(text=text):
                self.assertEqual(self.rules(f"Fix\n\n{text}\n"), ["home-folder path"])

    def test_a_relative_path_or_a_placeholder_is_not_a_home_folder_path(self):
        for text in ("docs/home/guide/x.md", "/home/<name>/...", "the /home/ folder", "/homes/a/b"):
            with self.subTest(text=text):
                self.assertEqual(self.rules(f"Fix\n\n{text}\n"), [])

    def test_every_broken_rule_is_named_once_in_a_fixed_order(self):
        message = "Claude-Session: a\nhttps://claude.ai/a\nperson@example.org\n/home/someone/x\n/home/other/y\n"
        self.assertEqual(
            self.rules(message),
            ["Claude-Session line", "claude.ai link", "email address", "home-folder path"],
        )


class RefusalLinesTest(unittest.TestCase):
    def test_a_clean_range_has_no_lines(self):
        self.assertEqual(commitmsgs.refusals([("a" * 40, CLEAN)]), [])

    def test_one_line_per_offending_commit_naming_the_short_hash_and_the_rules(self):
        commits = [
            ("1234567" + "0" * 33, CLEAN),
            ("abcdef0" + "1" * 33, "Fix\n\nClaude-Session: abc\nperson@example.org\n"),
        ]
        self.assertEqual(
            commitmsgs.refusals(commits),
            ["commit abcdef0: Claude-Session line, email address"],
        )

    def test_a_line_never_holds_the_offending_text(self):
        secret = "person@example.org /home/someone/x Claude-Session: tokenvalue"
        (line,) = commitmsgs.refusals([("abcdef0" + "1" * 33, f"Fix\n\n{secret}\n")])
        for piece in ("person", "someone", "tokenvalue", "example.org"):
            self.assertNotIn(piece, line)

    def test_the_lines_follow_the_order_of_the_commits(self):
        bad = "x\n\nhttps://claude.ai/a\n"
        lines = commitmsgs.refusals([("a" * 40, bad), ("b" * 40, CLEAN), ("c" * 40, bad)])
        self.assertEqual([line[:9] for line in lines], ["commit aa", "commit cc"])

    def test_log_output_is_split_into_hash_and_message(self):
        raw = b"aaaa111\nFix one\n\nbody\0bbbb222\nFix two\0"
        self.assertEqual(
            commitmsgs.parse_log(raw), [("aaaa111", "Fix one\n\nbody"), ("bbbb222", "Fix two")]
        )
        self.assertEqual(commitmsgs.parse_log(b""), [])


class MixedCommitTest(unittest.TestCase):
    def test_only_a_commit_with_files_on_both_sides_is_mixed(self):
        self.assertTrue(commitmsgs.is_mixed(["tests/rehearsal/a.py", "shuttle/b.py"]))
        self.assertFalse(commitmsgs.is_mixed(["tests/rehearsal/a.py", "tests/rehearsal/sub/b.py"]))
        self.assertFalse(commitmsgs.is_mixed(["shuttle/b.py", "tests/by_value/c.py"]))
        self.assertFalse(commitmsgs.is_mixed([]))

    def test_a_folder_that_only_starts_like_the_harness_folder_is_outside_it(self):
        self.assertTrue(commitmsgs.is_mixed(["tests/rehearsal/a.py", "tests/rehearsal_x/b.py"]))
        self.assertFalse(commitmsgs.is_mixed(["tests/rehearsal_x/b.py", "shuttle/c.py"]))

    def test_a_mixed_commit_gets_its_own_line_that_says_how_to_fix_it(self):
        commit = "abcdef0" + "1" * 33
        changed = {commit: ["tests/rehearsal/a.py", "shuttle/b.py"]}
        (line,) = commitmsgs.refusals([(commit, CLEAN)], changed)
        self.assertTrue(line.startswith("commit abcdef0: changes tests/rehearsal/ and files"))
        self.assertIn("split it", line)
        self.assertNotIn("a.py", line)

    def test_a_commit_with_both_kinds_of_fault_gets_two_lines(self):
        commit = "abcdef0" + "1" * 33
        changed = {commit: ["tests/rehearsal/a.py", "shuttle/b.py"]}
        lines = commitmsgs.refusals([(commit, "Fix\n\nClaude-Session: abc\n")], changed)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "commit abcdef0: Claude-Session line")


if __name__ == "__main__":
    unittest.main()
