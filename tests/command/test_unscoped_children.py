"""The real listing of the process's children that the scope module did not start, in its parts:
what a line of the process table says (a fake text of /proc/<number>/stat), which processes are
taken, and how a command line is shown. The listing against real processes is in
`tests/command/test_world_contract.py`.
"""

import unittest

from shuttle.world import processes

ME = 100


def stat(state="S", parent=ME, start="5000", name="sleep"):
    """The text of /proc/<number>/stat, the fields after the name as the kernel numbers them."""
    after = [state, str(parent)] + ["0"] * 17 + [start] + ["0"] * 10
    return f"4242 ({name}) " + " ".join(after) + "\n"


def taken(text, number=4242, started=frozenset()):
    return processes.is_unscoped_child(number, processes.fields_of_stat(text), ME, set(started))


class WhatTheTableSays(unittest.TestCase):
    def test_a_name_with_parentheses_and_spaces_does_not_move_the_fields(self):
        fields = processes.fields_of_stat(stat(name="a) (b R 1"))
        self.assertEqual((fields[0], fields[1], fields[19]), ("S", str(ME), "5000"))


class WhichProcessesAreTaken(unittest.TestCase):
    def test_a_running_child_of_the_process_is_taken(self):
        self.assertTrue(taken(stat()))

    def test_a_process_with_another_parent_is_not(self):
        self.assertFalse(taken(stat(parent=ME + 1)))

    def test_a_zombie_and_a_process_being_removed_are_not(self):
        self.assertFalse(taken(stat(state="Z")))
        self.assertFalse(taken(stat(state="X")))

    def test_a_child_the_scope_module_started_is_not(self):
        self.assertFalse(taken(stat(), started={(4242, "5000")}))

    def test_a_number_used_again_for_another_process_is_taken(self):
        self.assertTrue(taken(stat(start="9000"), started={(4242, "5000")}))
        self.assertTrue(taken(stat(), number=4243, started={(4242, "5000")}))


class HowACommandLineIsShown(unittest.TestCase):
    def test_arguments_are_joined_by_a_space(self):
        self.assertEqual(processes.shown_command(b"sleep\x0030\x00"), "sleep 30")

    def test_what_is_not_printable_shows_as_a_space(self):
        self.assertEqual(processes.shown_command(b"a\x01b\nc\x7fd"), "a b c d")

    def test_a_long_one_is_cut_at_the_limit(self):
        shown = processes.shown_command(b"x" * 1000)
        self.assertEqual(shown, "x" * 200)

    def test_bytes_that_are_not_text_do_not_raise(self):
        self.assertIsInstance(processes.shown_command(b"\xff\xfe"), str)


if __name__ == "__main__":
    unittest.main()
