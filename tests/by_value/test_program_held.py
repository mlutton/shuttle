"""By value: the comparison of what the check looked at with what a call's start sees
(`shuttle.core.program_held`) answers each row of its table. The calls themselves are in
test_program_not_confirmed.py, and real files in tests/command/test_what_ran.py.
"""

import unittest

from shuttle.core import program_held

HELD = {
    "returned": True,
    "found_at": "/usr/bin/tool",
    "resolves_to": "/opt/tool/bin/tool",
    "identity": "1:2:100755:30:1000:2000",
}


def now(leads_to="/opt/tool/bin/tool", identity="1:2:100755:30:1000:2000", held=None):
    return program_held.refusal(HELD if held is None else held, leads_to, identity)


class TheComparison(unittest.TestCase):
    def test_the_same_path_and_the_same_identity_start(self):
        self.assertIsNone(now())

    def test_a_link_retargeted_and_put_back_is_the_same_path_and_starts(self):
        # the comparison sees only where the found path leads now: put back, it is the same
        self.assertIsNone(now(leads_to=HELD["resolves_to"]))

    def test_each_difference_of_the_identity_is_refused_as_differing(self):
        for what, identity in {
            "another file renamed over it": "1:3:100755:30:1000:2000",
            "rewritten in place": "1:2:100755:31:1001:2001",
            "rewritten and its modification time put back": "1:2:100755:30:1000:2001",
            "the mode changed": "1:2:100644:30:1000:2000",
            "a hard link added or removed (the change time moves)": "1:2:100755:30:1000:2002",
            "on another device": "9:2:100755:30:1000:2000",
        }.items():
            with self.subTest(what):
                self.assertEqual(now(identity=identity), program_held.DIFFERS)

    def test_the_found_path_leading_to_another_path_is_refused_whatever_the_file(self):
        for what, leads_to in {
            "a link retargeted": "/opt/other/tool",
            "a folder on the path replaced by a link": "/srv/tool/bin/tool",
        }.items():
            with self.subTest(what):
                self.assertEqual(now(leads_to=leads_to), program_held.DIFFERS)
        # the same file reached by another path is still another path
        self.assertEqual(now(leads_to="/opt/tool/bin/alias"), program_held.DIFFERS)

    def test_what_cannot_be_read_now_is_refused_as_unknown(self):
        for what, arguments in {
            "gone or a link that leads nowhere": {"identity": None},
            "the path cannot be resolved": {"leads_to": None, "identity": None},
            "only the path is unread": {"leads_to": None},
        }.items():
            with self.subTest(what):
                self.assertEqual(now(**arguments), program_held.UNKNOWN)

    def test_what_was_not_read_at_the_look_is_refused_whether_or_not_it_can_be_read_now(self):
        for what, changes in {
            "the identity not read at the look": {"identity": None},
            "the path not read at the look": {"resolves_to": None},
            "nothing found at the look": {"found_at": None},
            "the look did not return": {"returned": False},
        }.items():
            held = {**HELD, **changes}
            with self.subTest(what, now="readable"):
                self.assertEqual(now(held=held), program_held.UNKNOWN)
            with self.subTest(what, now="unreadable"):
                self.assertEqual(now(held=held, leads_to=None, identity=None), program_held.UNKNOWN)

    def test_two_unread_identities_are_not_the_same(self):
        held = {**HELD, "identity": None}
        self.assertEqual(now(held=held, identity=None), program_held.UNKNOWN)

    def test_no_look_at_all_is_refused(self):
        self.assertEqual(program_held.refusal(None, "/x", "y"), program_held.UNKNOWN)

    def test_the_line_names_the_program_says_which_and_asks_for_a_new_request_id(self):
        for why, words in (
            (program_held.DIFFERS, "is not the file the check looked at"),
            (program_held.UNKNOWN, "could not be looked at"),
        ):
            text = program_held.line("/usr/bin/tool", why)
            with self.subTest(why):
                self.assertIn("/usr/bin/tool", text)
                self.assertIn(words, text)
                self.assertIn("new request id", text)

    def test_a_path_with_a_newline_or_a_direction_control_is_written_escaped(self):
        for program in ("/usr/bin/line\nbreak", "/usr/bin/bidi\u202eexe"):
            for why in (program_held.DIFFERS, program_held.UNKNOWN):
                with self.subTest(program=program, why=why):
                    text = program_held.line(program, why)
                    self.assertEqual(text.splitlines(), [text])
                    self.assertTrue(text.isprintable())
                    self.assertIn(repr(program), text)


if __name__ == "__main__":
    unittest.main()
