"""The real operations for a held folder: what is looked at and removed in it is in the folder the
handle was taken on, whatever has happened to the path since. The contract cases
(tests/rehearsal/contract.py) hold both worlds to what a name in a held folder shows; this is what
only a real filesystem can show: the folder moved away, a link put in its place."""

import os
import tempfile
import unittest

from shuttle.world import files


class AHeldFolderIsHeldByIdentityNotByPath(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.place = os.path.join(self.root, "place")
        self.other = os.path.join(self.root, "other")
        for folder in (self.place, self.other):
            os.mkdir(folder)
        files.hold_folder(self.place)
        self.addCleanup(files.release_held, self.place)

    def write(self, folder, name, text="x"):
        with open(os.path.join(folder, name), "w") as f:
            f.write(text)

    def test_a_folder_moved_away_and_a_link_put_where_it_was_is_still_the_folder_held(self):
        self.write(self.place, "check", "in the place")
        self.write(self.other, "check", "in the other folder")
        moved = os.path.join(self.root, "moved")
        os.rename(self.place, moved)
        os.symlink(self.other, self.place)  # the path now leads to another folder
        self.assertEqual(files.look_in_held(self.place, "check"), ("file", b"in the place"))
        self.assertIs(files.remove_in_held(self.place, "check"), True)
        self.assertEqual(os.listdir(moved), [])
        with open(os.path.join(self.other, "check")) as f:
            self.assertEqual(f.read(), "in the other folder")  # nothing there was touched

    def test_a_name_replaced_by_a_link_is_a_link_and_is_neither_followed_nor_removed(self):
        outside = os.path.join(self.root, "outside.txt")
        self.write(self.root, "outside.txt", "keep me")
        os.symlink(outside, os.path.join(self.place, "check"))
        self.assertEqual(files.look_in_held(self.place, "check"), ("link", None))
        self.assertIs(files.remove_in_held(self.place, "check"), False)
        self.assertTrue(os.path.islink(os.path.join(self.place, "check")))
        with open(outside) as f:
            self.assertEqual(f.read(), "keep me")

    def test_a_link_to_a_folder_is_not_entered(self):
        os.symlink(self.other, os.path.join(self.place, "check"))
        self.write(self.other, "inner", "keep me")
        self.assertEqual(files.look_in_held(self.place, "check"), ("link", None))
        self.assertIs(files.remove_in_held(self.place, "check"), False)
        self.assertEqual(os.listdir(self.other), ["inner"])

    def test_a_file_with_other_names_for_it_loses_only_the_one_name(self):
        self.write(self.place, "check", "text")
        os.link(os.path.join(self.place, "check"), os.path.join(self.place, "another-name"))
        self.assertIs(files.remove_in_held(self.place, "check"), True)
        self.assertEqual(os.listdir(self.place), ["another-name"])

    def test_the_handle_is_not_given_to_a_child_that_is_started(self):
        # closed on exec: a program the run starts never holds the place's folder open
        descriptor = files._folders[self.place]
        self.assertFalse(os.get_inheritable(descriptor))

    def test_a_read_is_bounded_and_a_longer_file_gives_its_first_bytes(self):
        self.write(self.place, "check", "a" * (1 << 17))
        look, data = files.look_in_held(self.place, "check")
        self.assertEqual((look, len(data or b"")), ("file", 1 << 16))
