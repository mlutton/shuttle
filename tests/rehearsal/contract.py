"""The cases every set of operations is held to: the real one and the simulated one.

`ContractCases` is a mixin. A test class that mixes it in with unittest.TestCase sets
`self.world` (an Operations), `self.means` (the world's `ScopeMeans`) and `self.harness` (what a case needs that is not an operation:
a fresh folder, a listing of it, a program to start, a signal to send). The real half is
tests/command/test_world_contract.py (a temporary folder, real short-lived child processes);
the simulated half is tests/by_value/test_world_contract.py. Both must pass every case: a
case the simulated world cannot honestly model is a finding to report, not a case to drop.
Where a case is not here for that reason, UNMODELLED says so.

Each case's name says the invariant. The waits are the processes' own, bounded by a count of
tries, and end as soon as what is waited for has happened; no test reads a clock or sleeps.
"""

import hashlib
import importlib
import os
import re
import sys

from shuttle.core import boundary as core_boundary
from shuttle.core import place, scope_names
from shuttle.core.shapes import NotARegularFile, PackageFacts, PlaceFacts

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NAMES = importlib.import_module("hostile.names_table").NAMES

# What the simulated world cannot honestly do, so no case exists for it (reported in the
# pull request): it runs no program, so it cannot show which environment a child sees, what
# a real child prints or writes, or that a real child's exit status is the program's own.
UNMODELLED = (
    "the environment a started child really sees",
    "what a started child really does beyond the behaviour declared for it",
    "the git configuration, ignore rules, hooks and identity a real git would read or use "
    "(the simulated freeze only counts files; the real half's own cases show the commit's "
    "identity, that nothing of the caller's is read, and a file that cannot be read)",
)

HOLDABLE_NAMES = [row for row in NAMES if row["holdable"] and not row["path"]]
HANDLED_SIGNALS = ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT", "SIGUSR1", "SIGUSR2", "SIGALRM")
TEXT = "line one\nline two \u00e9 \u2713\n"


# A folder name with what a command line or a unit file treats specially: a dash, spaces, a
# dollar, a braced name, a percent, a backslash and a newline.
AWKWARD_FOLDER = "-p a$$b ${X} $HOME %h %n\\\nz"

TRIES = 200
TRY_SECONDS = 0.05


def ended(world, process):
    """Wait on the process until it has ended; False if it had not after TRIES tries."""
    return any(world.processes.wait(process, TRY_SECONDS) is not None for _ in range(TRIES))


# What a look says of attribute objects when none is missing, once the facts have the field: this
# file also loads before they do.
NONE_MISSING = (
    {"attributes_missing": []} if "attributes_missing" in PlaceFacts.__annotations__ else {}
)
NO_ATTRIBUTES_MISSING = (
    {"attributes_missing": False} if "attributes_missing" in PackageFacts.__annotations__ else {}
)


class ContractCases:
    def assertRaisesExactly(self, expected, function, *arguments):
        """The call raises `expected` itself, not a parent or a sibling class: the run prints the
        class's name in lines a caller reads, so the two halves must agree on it."""
        try:
            function(*arguments)
        except BaseException as error:
            self.assertIs(type(error), expected, f"{type(error).__name__}: {error}")
            return
        self.fail(f"nothing was raised; expected {expected.__name__}")

    # ------------------------------------------------------------------ files

    def fresh(self, name="a-file"):
        return f"{self.harness.folder()}/{name}"

    def test_a_text_put_in_place_reads_back_whole_as_utf_8(self):
        path = self.fresh()
        self.world.files.write_new(path, TEXT)
        self.assertEqual(self.world.files.read(path), TEXT.encode("utf-8"))

    def test_a_bounded_read_takes_at_most_the_given_bytes_and_follows_only_when_asked(self):
        path, link = self.fresh(), self.fresh("linked")
        self.world.files.write_new(path, "abcdef")
        self.harness.make_a_link(link, path)
        self.assertEqual(self.world.files.read_bounded(path, 3, False), b"abc")
        self.assertEqual(self.world.files.read_bounded(link, 9, True), b"abcdef")
        self.assertRaisesExactly(NotARegularFile, self.world.files.read_bounded, link, 3, False)
        self.assertRaisesExactly(NotARegularFile, self.world.files.read_lines, link, 3, False)

    def test_a_bounded_read_refuses_non_regular_files(self):
        things = dict(self.not_regular_things())
        for label in ("a device", "a named pipe", "a link to a named pipe"):
            with self.subTest(label):
                self.assertRaisesExactly(
                    NotARegularFile, self.world.files.read_bounded, things[label], 3, True
                )
        self.assertRaisesExactly(
            IsADirectoryError, self.world.files.read_bounded, self.harness.folder(), 3, True
        )
        self.assertRaisesExactly(
            FileNotFoundError, self.world.files.read_bounded, self.fresh("absent"), 3, True
        )

    def test_a_file_read_by_lines_gives_each_line_without_its_end_and_never_a_cut_one_whole(self):
        path = self.fresh()
        self.world.files.write_new(path, "one\ntwo\r\n\nlast without an end")
        lines = list(self.world.files.read_lines(path, 100))
        self.assertEqual(
            lines,
            [(b"one", False), (b"two\r", False), (b"", False), (b"last without an end", False)],
        )

    def test_a_line_over_the_limit_gives_its_first_bytes_cut_and_the_lines_after_it_whole(self):
        path = self.fresh()
        self.world.files.write_new(path, "abcdef\n12345\nxyzzy\nabcdefghij")
        got = list(self.world.files.read_lines(path, 5))
        self.assertEqual(
            got, [(b"abcde", True), (b"12345", False), (b"xyzzy", False), (b"abcde", True)]
        )

    def test_a_file_of_one_endless_line_is_read_in_bounded_pieces(self):
        path = self.fresh()
        self.world.files.write_new(path, "x" * 3_000_000 + "\nnext\n")
        got = list(self.world.files.read_lines(path, 10))
        self.assertEqual(got, [(b"x" * 10, True), (b"next", False)])

    def test_reading_an_empty_file_by_lines_gives_none_and_an_end_with_a_line_end_gives_no_extra(
        self,
    ):
        empty, ended = self.fresh("empty"), self.fresh("ended")
        self.world.files.write_new(empty, "")
        self.world.files.write_new(ended, "a\n")
        self.assertEqual(list(self.world.files.read_lines(empty, 5)), [])
        self.assertEqual(list(self.world.files.read_lines(ended, 5)), [(b"a", False)])

    def test_reading_by_lines_raises_as_reading_does_when_the_call_is_made(self):
        things = dict(self.not_regular_things())
        self.assertRaisesExactly(
            FileNotFoundError, self.world.files.read_lines, self.fresh("absent"), 5
        )
        self.assertRaisesExactly(
            IsADirectoryError, self.world.files.read_lines, self.harness.folder(), 5
        )
        for label in ("a named pipe", "a device", "a link to a device", "a link to a named pipe"):
            with self.subTest(label):
                self.assertRaisesExactly(
                    NotARegularFile, self.world.files.read_lines, things[label], 5
                )

    def test_a_new_file_that_is_not_there_yet_is_not_there_and_then_is(self):
        path = self.fresh()
        self.assertFalse(self.world.files.exists(path))
        self.world.files.write_new(path, "x")
        self.assertTrue(self.world.files.exists(path))
        self.world.files.remove(path)
        self.assertFalse(self.world.files.exists(path))

    def test_writing_a_new_file_over_a_name_that_is_there_raises_file_exists_and_changes_nothing(
        self,
    ):
        path = self.fresh()
        self.world.files.write_new(path, "first")
        self.assertRaisesExactly(FileExistsError, self.world.files.write_new, path, "second")
        self.assertEqual(self.world.files.read(path), b"first")

    def test_writing_a_new_file_in_a_folder_that_is_not_there_raises_and_makes_nothing(self):
        folder = self.harness.folder()
        self.assertRaisesExactly(
            FileNotFoundError, self.world.files.write_new, f"{folder}/absent/file", "x"
        )
        self.assertEqual(self.harness.names_in(folder), [])

    def test_a_text_that_cannot_be_encoded_raises_a_value_error(self):
        path = self.fresh()
        self.assertRaisesExactly(
            UnicodeEncodeError, self.world.files.write_new, path, "lone surrogate \ud800"
        )
        # the name was made before the text was encoded, and is left there, empty
        self.assertEqual(self.world.files.read(path), b"")

    def test_a_linked_name_reads_the_same_and_outlives_the_removal_of_the_first(self):
        first, second = self.fresh("first"), self.fresh("second")
        self.world.files.write_new(first, TEXT)
        self.world.files.link(first, second)
        self.assertEqual(self.world.files.read(second), TEXT.encode("utf-8"))
        self.world.files.remove(first)
        self.assertFalse(self.world.files.exists(first))
        self.assertEqual(self.world.files.read(second), TEXT.encode("utf-8"))

    def test_linking_onto_a_name_that_is_there_raises_file_exists_and_changes_neither(self):
        first, second = self.fresh("first"), self.fresh("second")
        self.world.files.write_new(first, "one")
        self.world.files.write_new(second, "two")
        self.assertRaisesExactly(FileExistsError, self.world.files.link, first, second)
        self.assertEqual(self.world.files.read(first), b"one")
        self.assertEqual(self.world.files.read(second), b"two")

    def test_linking_from_a_name_that_is_not_there_raises_and_makes_nothing(self):
        folder = self.harness.folder()
        self.assertRaisesExactly(
            FileNotFoundError, self.world.files.link, f"{folder}/absent", f"{folder}/new"
        )
        self.assertEqual(self.harness.names_in(folder), [])

    def test_a_copy_reads_the_same_and_outlives_the_removal_of_the_first(self):
        first, second = self.fresh("first"), self.fresh("second")
        text = "no final newline, crlf\r\n, trailing spaces   "
        self.world.files.write_new(first, text)
        self.world.files.copy(first, second)
        self.assertEqual(self.world.files.read(second), text.encode("utf-8"))
        self.assertEqual(self.world.files.read(first), text.encode("utf-8"))
        self.world.files.remove(first)
        self.assertEqual(self.world.files.read(second), text.encode("utf-8"))

    def test_a_copy_of_an_empty_file_is_an_empty_file(self):
        first, second = self.fresh("first"), self.fresh("second")
        self.world.files.write_new(first, "")
        self.world.files.copy(first, second)
        self.assertEqual(self.world.files.read(second), b"")

    def test_copying_onto_a_name_that_is_there_raises_file_exists_and_changes_neither(self):
        first, second = self.fresh("first"), self.fresh("second")
        self.world.files.write_new(first, "one")
        self.world.files.write_new(second, "two")
        self.assertRaisesExactly(FileExistsError, self.world.files.copy, first, second)
        self.assertEqual(self.world.files.read(first), b"one")
        self.assertEqual(self.world.files.read(second), b"two")

    def test_copying_from_a_name_that_is_not_there_raises_and_makes_nothing(self):
        folder = self.harness.folder()
        self.assertRaisesExactly(
            FileNotFoundError, self.world.files.copy, f"{folder}/absent", f"{folder}/new"
        )
        self.assertEqual(self.harness.names_in(folder), [])

    def test_copying_into_a_folder_that_is_not_there_raises_and_makes_nothing(self):
        first = self.fresh("first")
        self.world.files.write_new(first, "one")
        self.assertRaisesExactly(
            FileNotFoundError, self.world.files.copy, first, f"{self.fresh('absent')}/new"
        )

    def test_copying_a_folder_raises_is_a_directory_and_makes_nothing(self):
        folder, other = self.harness.folder(), self.harness.folder()
        self.assertRaisesExactly(IsADirectoryError, self.world.files.copy, folder, f"{other}/new")
        self.assertEqual(self.harness.names_in(other), [])

    def test_a_copy_of_a_name_that_leads_nowhere_raises_not_a_regular_file_and_makes_nothing(self):
        path, other = self.fresh("dangling"), self.fresh("other")
        self.harness.make_a_name_that_leads_nowhere(path)
        self.assertRaisesExactly(NotARegularFile, self.world.files.copy, path, other)
        self.assertFalse(self.world.files.exists(other))

    def not_regular_things(self):
        """One of each thing that is not a regular file, as (label, name). The harness makes
        each so that a call that waits on it or reads it without end fails instead of hanging."""
        target, folder = self.fresh("target"), self.harness.folder()
        self.world.files.write_new(target, TEXT)
        things = {
            "a link to a file": (self.harness.make_a_link, target),
            "a link to a folder": (self.harness.make_a_link, folder),
            "a link to a missing name": (self.harness.make_a_link, self.fresh("missing")),
            "a link to a link to a file": (
                self.harness.make_a_link,
                self.harness.make_a_link(self.fresh("inner"), target),
            ),
            "a link to a device": (self.harness.make_a_link, self.harness.a_device()),
            "a link to a named pipe": (
                self.harness.make_a_link,
                self.harness.make_a_pipe(self.fresh("target-pipe")),
            ),
        }
        made = []
        for label, (make, leads_to) in things.items():
            made.append((label, make(self.fresh("thing"), leads_to)))
        made.append(("a named pipe", self.harness.make_a_pipe(self.fresh("pipe"))))
        made.append(("a device", self.harness.a_device()))
        return made

    def test_copying_a_link_a_pipe_or_a_device_raises_not_a_regular_file_and_makes_nothing(self):
        for label, path in self.not_regular_things():
            with self.subTest(label):
                new = self.fresh("new")
                self.assertRaisesExactly(NotARegularFile, self.world.files.copy, path, new)
                self.assertFalse(self.world.files.exists(new))

    def test_a_private_copy_is_a_copy_that_only_its_owner_can_read_or_write(self):
        first, second = self.fresh("first"), self.fresh("second")
        text = "no final newline, crlf\r\n, trailing spaces   "
        self.world.files.write_new(first, text)
        self.world.files.copy_private(first, second)
        self.assertEqual(self.world.files.read(second), text.encode("utf-8"))
        self.assertEqual(self.harness.mode_of(second), 0o600)
        self.world.files.remove(first)
        self.assertEqual(self.world.files.read(second), text.encode("utf-8"))

    def test_a_private_copy_refuses_as_a_copy_does_and_makes_nothing(self):
        first, second, folder = self.fresh("first"), self.fresh("second"), self.harness.folder()
        self.world.files.write_new(first, "one")
        self.world.files.write_new(second, "two")
        self.assertRaisesExactly(FileExistsError, self.world.files.copy_private, first, second)
        self.assertEqual(self.world.files.read(second), b"two")
        for error, existing, new in (
            (FileNotFoundError, f"{folder}/absent", f"{folder}/new"),
            (FileNotFoundError, first, f"{self.fresh('absent')}/new"),
            (IsADirectoryError, folder, f"{folder}/new"),
        ):
            with self.subTest(error=error.__name__):
                self.assertRaisesExactly(error, self.world.files.copy_private, existing, new)
                self.assertFalse(self.world.files.exists(new))
        for label, path in self.not_regular_things():
            with self.subTest(label):
                new = self.fresh("new")
                self.assertRaisesExactly(NotARegularFile, self.world.files.copy_private, path, new)
                self.assertFalse(self.world.files.exists(new))

    def test_reading_or_hashing_a_pipe_or_a_device_raises_not_a_regular_file(self):
        things = dict(self.not_regular_things())
        for label in ("a named pipe", "a device", "a link to a device", "a link to a named pipe"):
            for operation in (self.world.files.read, self.world.files.hash):
                with self.subTest(label, operation=operation):
                    self.assertRaisesExactly(NotARegularFile, operation, things[label])

    def test_reading_and_hashing_a_link_to_a_file_follow_it(self):
        target, link = self.fresh("target"), self.fresh("link")
        self.world.files.write_new(target, TEXT)
        self.harness.make_a_link(link, target)
        self.assertEqual(self.world.files.read(link), TEXT.encode("utf-8"))
        self.assertEqual(self.world.files.hash(link), self.world.files.hash(target))

    def test_a_file_put_in_place_under_every_name_the_filesystem_will_hold_copies_and_hashes(self):
        folder = self.harness.folder()
        for row in HOLDABLE_NAMES:
            with self.subTest(label=row["label"]):
                path, alias = f"{folder}/{row['name']}", f"{folder}/copy-of-it"
                self.world.files.write_new(path, TEXT)
                self.world.files.copy(path, alias)
                self.assertEqual(self.world.files.read(alias), TEXT.encode("utf-8"))
                self.assertEqual(self.world.files.hash(path), self.world.files.hash(alias))
                self.world.files.remove(alias)
                self.world.files.copy(path, alias)  # into a name that was just freed
                self.world.files.remove(alias)
                self.world.files.remove(path)

    def test_the_hash_is_the_sha256_of_the_bytes_in_lower_case_hex(self):
        empty, text, big = self.fresh("empty"), self.fresh("text"), self.fresh("big")
        self.world.files.write_new(empty, "")
        self.world.files.write_new(text, TEXT)
        self.world.files.write_new(big, "0123456789" * 300000)  # more than one read of any size
        self.assertEqual(self.world.files.hash(empty), hashlib.sha256(b"").hexdigest())
        self.assertEqual(self.world.files.hash(text), hashlib.sha256(TEXT.encode()).hexdigest())
        self.assertEqual(
            self.world.files.hash(big), hashlib.sha256(b"0123456789" * 300000).hexdigest()
        )

    def test_hashing_a_name_that_is_not_there_raises_file_not_found_and_a_folder_is_a_directory(
        self,
    ):
        self.assertRaisesExactly(FileNotFoundError, self.world.files.hash, self.fresh("absent"))
        self.assertRaisesExactly(IsADirectoryError, self.world.files.hash, self.harness.folder())

    def test_removing_a_name_that_is_not_there_raises_file_not_found(self):
        self.assertRaisesExactly(FileNotFoundError, self.world.files.remove, self.fresh("absent"))

    def test_reading_a_name_that_is_not_there_raises_file_not_found(self):
        self.assertRaisesExactly(FileNotFoundError, self.world.files.read, self.fresh("absent"))

    def test_reading_a_folder_raises_is_a_directory(self):
        self.assertRaisesExactly(IsADirectoryError, self.world.files.read, self.harness.folder())

    def test_only_a_folder_is_a_usable_folder(self):
        folder, absent = self.harness.folder(), self.fresh("absent")
        self.assertTrue(self.world.files.usable_folder(folder))
        self.assertFalse(self.world.files.usable_folder(absent))
        self.world.files.write_new(absent, TEXT)
        self.assertFalse(self.world.files.usable_folder(absent))

    def test_a_folder_is_there_and_cannot_be_written_over_linked_from_or_removed(self):
        folder, other = self.harness.folder(), self.fresh("other")
        self.assertTrue(self.world.files.exists(folder))
        self.assertRaisesExactly(FileExistsError, self.world.files.write_new, folder, "x")
        self.assertRaisesExactly(PermissionError, self.world.files.link, folder, other)
        self.assertRaisesExactly(IsADirectoryError, self.world.files.remove, folder)
        self.assertTrue(self.world.files.exists(folder))

    def test_a_name_that_leads_nowhere_is_there_cannot_be_read_or_written_over_and_can_be_removed(
        self,
    ):
        path, other = self.fresh("dangling"), self.fresh("other")
        self.harness.make_a_name_that_leads_nowhere(path)
        self.assertTrue(self.world.files.exists(path))
        self.assertRaisesExactly(FileNotFoundError, self.world.files.read, path)
        self.assertRaisesExactly(FileExistsError, self.world.files.write_new, path, "x")
        self.world.files.write_new(other, "x")
        self.assertRaisesExactly(FileExistsError, self.world.files.link, other, path)
        self.world.files.remove(path)
        self.assertFalse(self.world.files.exists(path))

    def test_a_file_of_a_hundred_thousand_bytes_reads_back_whole(self):
        path, text = self.fresh(), "0123456789" * 10000
        self.world.files.write_new(path, text)
        self.assertEqual(self.world.files.read(path), text.encode("utf-8"))

    def test_a_record_put_in_place_under_every_name_the_filesystem_will_hold_reads_back_whole(self):
        # tests/hostile/names_table.py: the rows that are one name (not a path of several parts)
        folder = self.harness.folder()
        for row in HOLDABLE_NAMES:
            with self.subTest(label=row["label"]):
                path = f"{folder}/{row['name']}"
                alias = f"{folder}/linked-{len(self.harness.names_in(folder))}"
                self.world.files.write_new(path, TEXT)
                self.assertTrue(self.world.files.exists(path))
                self.assertEqual(self.world.files.read(path), TEXT.encode("utf-8"))
                self.assertIn(row["name"], self.harness.names_in(folder))
                self.world.files.link(path, alias)
                self.world.files.remove(path)
                self.assertEqual(self.world.files.read(alias), TEXT.encode("utf-8"))
                self.world.files.remove(alias)
                self.assertNotIn(row["name"], self.harness.names_in(folder))

    # ------------------------------------------------------------ the run area's operations

    def test_the_temporary_folder_is_absolute_usable_and_the_same_each_time(self):
        first = self.world.files.temporary_folder()
        self.assertTrue(first.startswith("/"))
        self.assertTrue(self.world.files.usable_folder(first))
        self.assertEqual(self.world.files.temporary_folder(), first)

    def test_a_private_folder_is_new_and_empty_and_a_taken_name_or_a_missing_folder_above_raises(
        self,
    ):
        folder = self.harness.folder()
        made = f"{folder}/area"
        self.world.files.make_private_folder(made)
        self.assertTrue(self.world.files.usable_folder(made))
        self.assertEqual(self.harness.everything_below(made), [])
        self.assertRaisesExactly(FileExistsError, self.world.files.make_private_folder, made)
        self.world.files.write_new(f"{folder}/a-file", "x")
        self.assertRaisesExactly(
            FileExistsError, self.world.files.make_private_folder, f"{folder}/a-file"
        )
        self.assertRaisesExactly(
            FileNotFoundError, self.world.files.make_private_folder, f"{folder}/none/area"
        )
        self.assertEqual(self.harness.everything_below(folder), ["a-file", "area/"])

    # ------------------------------------------------------------ locks and looking

    def test_a_lock_is_a_new_empty_file_that_is_held_and_a_taken_name_raises_and_changes_nothing(
        self,
    ):
        folder = self.harness.folder()
        lock = f"{folder}/area.lock"
        self.world.files.create_lock(lock)
        self.assertEqual(self.world.files.read(lock), b"")
        self.assertEqual(self.world.files.look_at(lock), ("file", True))
        self.assertIs(self.world.files.try_lock(lock), False)  # held, by the call that made it
        self.assertRaisesExactly(FileExistsError, self.world.files.create_lock, lock)
        self.assertIs(self.world.files.try_lock(lock), False)  # still held by the first
        self.harness.make_a_name_that_leads_nowhere(f"{folder}/dangling.lock")
        self.assertRaisesExactly(
            FileExistsError, self.world.files.create_lock, f"{folder}/dangling.lock"
        )
        self.assertRaisesExactly(
            FileNotFoundError, self.world.files.create_lock, f"{folder}/x/y.lock"
        )
        self.assertEqual(self.world.files.list_names(folder, ""), ["area.lock", "dangling.lock"])
        self.world.files.release_lock(lock, True)

    def test_a_lock_that_is_free_is_taken_once_and_free_again_when_let_go(self):
        folder = self.harness.folder()
        lock = f"{folder}/area.lock"
        self.world.files.write_new(lock, "")
        self.assertIs(self.world.files.try_lock(lock), True)
        self.assertIs(self.world.files.try_lock(lock), False)
        self.world.files.release_lock(lock, False)
        self.assertTrue(self.world.files.exists(lock))  # let go, not removed
        self.assertIs(self.world.files.try_lock(lock), True)
        self.world.files.release_lock(lock, False)

    def test_a_lock_another_process_holds_is_not_taken_and_the_file_is_left_as_it_was(self):
        folder = self.harness.folder()
        lock = f"{folder}/area.lock"
        self.world.files.write_new(lock, "")
        self.harness.hold_the_lock_elsewhere(lock)
        self.assertIs(self.world.files.try_lock(lock), False)
        self.assertEqual(self.world.files.read(lock), b"")

    def test_taking_a_lock_on_what_is_not_a_regular_file_raises_and_changes_nothing(self):
        folder = self.harness.folder()
        self.assertRaisesExactly(FileNotFoundError, self.world.files.try_lock, f"{folder}/none")
        self.assertRaisesExactly(IsADirectoryError, self.world.files.try_lock, folder)
        self.world.files.write_new(f"{folder}/file", "x")
        link = self.harness.make_a_link(f"{folder}/link", f"{folder}/file")
        self.assertRaisesExactly(NotARegularFile, self.world.files.try_lock, link)
        pipe = self.harness.make_a_pipe(f"{folder}/pipe")
        self.assertRaisesExactly(NotARegularFile, self.world.files.try_lock, pipe)
        self.harness.make_a_name_that_leads_nowhere(f"{folder}/dangling")
        self.assertRaisesExactly(NotARegularFile, self.world.files.try_lock, f"{folder}/dangling")
        self.assertEqual(
            self.world.files.list_names(folder, ""), ["dangling", "file", "link", "pipe"]
        )
        self.assertEqual(self.world.files.read(f"{folder}/file"), b"x")

    def test_letting_go_with_remove_removes_the_file_and_without_it_leaves_it(self):
        folder = self.harness.folder()
        lock = f"{folder}/area.lock"
        self.world.files.create_lock(lock)
        self.world.files.release_lock(lock, True)
        self.assertFalse(self.world.files.exists(lock))
        self.assertRaisesExactly(FileNotFoundError, self.world.files.release_lock, lock, True)
        self.world.files.release_lock(lock, False)  # nothing held, nothing asked: no error

    def test_a_path_followed_names_each_link_met_each_folder_left_by_two_dots_and_its_end(self):
        if not hasattr(self.world.files, "follow"):
            self.skipTest("the world follows no path yet")
        folder = self.harness.folder()
        follow = self.world.files.follow
        self.world.files.make_folders(f"{folder}/a/b")
        link = self.harness.make_a_link(f"{folder}/a/link", f"{folder}/a/b")
        self.assertEqual(
            follow(f"{folder}/a/link/../c"),
            {
                "links": [link],
                "up_from": [f"{folder}/a/b"],
                "end": f"{folder}/a/c",
                "complete": True,
            },
        )
        self.assertEqual(
            follow(f"{folder}//a/./none/b"),
            {"links": [], "up_from": [], "end": f"{folder}/a/none/b", "complete": True},
        )
        round_and_round = self.harness.make_a_link(f"{folder}/loop", f"{folder}/loop")
        self.assertFalse(follow(round_and_round)["complete"])

    def tool_look(self, place, most_entries=100, most_bytes=1000):
        if not hasattr(self.world.files, "look_tool_folders"):
            self.skipTest("the world looks at no tool folders yet")
        from shuttle.core import tool_folders

        return self.world.files.look_tool_folders(
            place, (".agents", ".aws", ".codex"), most_entries, most_bytes, tool_folders.link_target
        )

    def place_with(self, *folders, files=()):
        place = self.harness.folder()
        for name in folders:
            self.world.files.make_folders(f"{place}/{name}")
        for name, text in files:
            self.world.files.write_new(f"{place}/{name}", text)
        return place

    def test_a_tool_folder_look_holds_what_is_under_the_names_and_not_the_rest_or_the_top_git(self):
        place = self.place_with(
            ".codex", "sub/.agents", ".git/.aws", files=[(".codex/a", "abc"), ("other", "x")]
        )
        seen = self.tool_look(place)
        self.assertTrue(seen["whole"])
        self.assertEqual(sorted(seen["entries"]), [".codex", ".codex/a", "sub/.agents"])
        self.assertEqual(seen["entries"][".codex/a"][0], "file")
        self.assertEqual(seen["linked"], {})

    def test_a_tool_folder_look_over_a_bound_is_not_whole_and_one_at_it_is(self):
        place = self.place_with(".codex", files=[(".codex/a", "abcd")])
        self.assertTrue(self.tool_look(place, most_entries=2, most_bytes=4)["whole"])
        for bounds in ({"most_entries": 1}, {"most_bytes": 3}):
            with self.subTest(**bounds):
                seen = self.tool_look(place, **bounds)
                self.assertEqual(seen, {"whole": False, "entries": {}, "linked": {}})

    def test_a_tool_folder_look_that_meets_an_unreadable_folder_is_not_whole(self):
        place = self.place_with(".codex/closed")
        self.harness.make_unreadable(f"{place}/.codex/closed")
        self.assertFalse(self.tool_look(place)["whole"])

    def test_a_link_under_a_name_has_its_target_looked_at_under_each_name_that_leads_there(self):
        place = self.place_with(".agents", ".codex", "skills", files=[("skills/x", "abc")])
        self.harness.make_a_link(f"{place}/.agents/s", f"{place}/skills")
        self.harness.make_a_link(f"{place}/.codex/s", f"{place}/skills/x")
        seen = self.tool_look(place)
        self.assertTrue(seen["whole"])
        self.assertEqual(seen["entries"]["skills/x"][0], "file")
        self.assertEqual(seen["entries"][".agents/s"], ("link", f"{place}/skills"))
        self.assertEqual(seen["linked"]["skills/x"], [".agents", ".codex"])

    def test_a_link_is_passed_when_its_target_is_outside_or_missing_and_not_a_loop(self):
        outside = self.place_with(files=[("far", "abc")])
        place = self.place_with(".codex")
        self.harness.make_a_link(f"{place}/.codex/out", f"{outside}/far")
        self.harness.make_a_link(f"{place}/.codex/absent", f"{place}/absent")
        seen = self.tool_look(place)
        self.assertTrue(seen["whole"])
        self.assertEqual(sorted(seen["entries"]), [".codex", ".codex/absent", ".codex/out"])
        self.harness.make_a_link(f"{place}/.codex/round", f"{place}/.codex/round")
        self.assertFalse(self.tool_look(place)["whole"])

    def test_a_name_looked_at_is_missing_a_file_a_folder_a_link_or_other_and_owned_or_not(self):
        folder = self.harness.folder()
        files = self.world.files
        self.assertEqual(files.look_at(f"{folder}/none"), ("missing", False))
        files.write_new(f"{folder}/file", "x")
        self.assertEqual(files.look_at(f"{folder}/file"), ("file", True))
        self.assertEqual(files.look_at(folder), ("folder", True))
        to_file = self.harness.make_a_link(f"{folder}/to-file", f"{folder}/file")
        to_folder = self.harness.make_a_link(f"{folder}/to-folder", folder)
        self.harness.make_a_name_that_leads_nowhere(f"{folder}/dangling")
        for name in (to_file, to_folder, f"{folder}/dangling"):
            self.assertEqual(files.look_at(name), ("link", True))
        self.assertEqual(files.look_at(self.harness.make_a_pipe(f"{folder}/pipe")), ("other", True))
        self.assertEqual(files.read(f"{folder}/file"), b"x")

    def test_the_identity_of_a_file_is_text_that_follows_links_and_changes_with_the_file(self):
        if not hasattr(self.world.files, "identity"):
            self.skipTest("the world reads no identity of a file yet")
        folder = self.harness.folder()
        files = self.world.files
        files.write_new(f"{folder}/file", "x")
        first = files.identity(f"{folder}/file")
        self.assertIsInstance(first, str)
        self.assertEqual(files.identity(f"{folder}/file"), first)
        to_file = self.harness.make_a_link(f"{folder}/to-file", f"{folder}/file")
        self.assertEqual(files.identity(to_file), first)
        files.write_new(f"{folder}/other", "a different text")
        self.assertNotEqual(files.identity(f"{folder}/other"), first)
        files.remove(f"{folder}/file")
        files.write_new(f"{folder}/file", "a longer text than before")
        self.assertNotEqual(files.identity(f"{folder}/file"), first)

    def test_the_identity_of_what_cannot_be_looked_at_is_none_and_never_an_error(self):
        if not hasattr(self.world.files, "identity"):
            self.skipTest("the world reads no identity of a file yet")
        folder = self.harness.folder()
        files = self.world.files
        self.assertIsNone(files.identity(f"{folder}/none"))
        dangling = f"{folder}/dangling"
        self.harness.make_a_name_that_leads_nowhere(dangling)
        self.assertIsNone(files.identity(dangling))
        files.make_folders(f"{folder}/below")
        self.assertIsNone(files.identity(f"{folder}/below"))  # a folder is not a program file

    def test_a_name_another_user_owns_is_not_owned(self):
        other = self.harness.a_name_owned_by_another_user()
        if other is None:
            self.skipTest("this user owns every name that can be made here")
        self.assertEqual(self.world.files.look_at(other), ("folder", False))

    def test_the_names_in_a_folder_that_start_with_the_prefix_come_back_sorted_of_every_kind(self):
        folder = self.harness.folder()
        files = self.world.files
        files.write_new(f"{folder}/pre-b", "")
        files.make_folders(f"{folder}/pre-a")
        files.write_new(f"{folder}/other", "")
        files.write_new(f"{folder}/pre-a/pre-inside", "")
        self.harness.make_a_name_that_leads_nowhere(f"{folder}/pre-c")
        self.assertEqual(files.list_names(folder, "pre-"), ["pre-a", "pre-b", "pre-c"])
        self.assertEqual(files.list_names(folder, "none"), [])
        self.assertEqual(files.list_names(folder, ""), ["other", "pre-a", "pre-b", "pre-c"])

    def test_every_name_the_filesystem_holds_is_listed_whole(self):
        folder = self.harness.folder()
        for row in HOLDABLE_NAMES:
            self.world.files.write_new(f"{folder}/pre-{row['name']}", "")
        listed = self.world.files.list_names(folder, "pre-")
        self.assertEqual(listed, sorted(f"pre-{row['name']}" for row in HOLDABLE_NAMES))

    def test_listing_a_folder_that_is_not_there_or_a_file_raises(self):
        folder = self.harness.folder()
        self.assertRaisesExactly(FileNotFoundError, self.world.files.list_names, f"{folder}/n", "")
        self.world.files.write_new(f"{folder}/file", "")
        self.assertRaisesExactly(
            NotADirectoryError, self.world.files.list_names, f"{folder}/file", ""
        )

    def test_making_folders_makes_each_missing_one_and_is_no_change_where_they_are(self):
        folder = self.harness.folder()
        self.world.files.make_folders(f"{folder}/a/b/c")
        self.world.files.make_folders(f"{folder}/a/b/c")
        self.assertEqual(self.harness.everything_below(folder), ["a/", "a/b/", "a/b/c/"])

    def test_making_folders_over_a_file_raises_file_exists_and_changes_nothing(self):
        path = self.fresh("file")
        self.world.files.write_new(path, "one")
        self.assertRaisesExactly(FileExistsError, self.world.files.make_folders, path)
        self.assertEqual(self.world.files.read(path), b"one")

    def a_tree(self):
        """A folder holding files and folders, one of each thing a copy leaves out or skips."""
        folder = self.harness.folder()
        files = self.world.files
        files.make_folders(f"{folder}/inside/deeper")
        files.make_folders(f"{folder}/history")
        files.write_new(f"{folder}/settings", TEXT)
        files.write_new(f"{folder}/inside/one", "one")
        files.write_new(f"{folder}/inside/deeper/two", "two")
        files.write_new(f"{folder}/history/old", "old")
        files.write_new(f"{folder}/cache", "cached")
        self.harness.make_a_link(f"{folder}/a-link", f"{folder}/settings")
        return folder

    def test_copying_a_folder_copies_every_file_and_folder_below_and_skips_a_link(self):
        tree, other = self.a_tree(), self.harness.folder()
        self.world.files.copy_path(tree, f"{other}/copy", [])
        self.assertEqual(
            self.harness.everything_below(f"{other}/copy"),
            ["cache", "history/", "history/old", "inside/", "inside/deeper/",
             "inside/deeper/two", "inside/one", "settings"],
        )  # fmt: skip
        self.assertEqual(self.world.files.read(f"{other}/copy/inside/deeper/two"), b"two")
        self.world.files.remove(f"{tree}/settings")  # the copy has its own bytes
        self.assertEqual(self.world.files.read(f"{other}/copy/settings"), TEXT.encode("utf-8"))

    def test_copying_a_folder_leaves_out_the_names_given_a_file_or_a_whole_folder(self):
        tree, other = self.a_tree(), self.harness.folder()
        self.world.files.copy_path(tree, f"{other}/copy", ["history", "inside/deeper/two", "cache"])
        self.assertEqual(
            self.harness.everything_below(f"{other}/copy"),
            ["inside/", "inside/deeper/", "inside/one", "settings"],
        )
        self.assertTrue(self.world.files.exists(f"{tree}/history/old"))  # the original is whole

    def test_copying_a_file_by_copy_path_is_a_copy_and_a_left_out_name_changes_nothing(self):
        first, second = self.fresh("first"), self.fresh("second")
        self.world.files.write_new(first, "text")
        self.world.files.copy_path(first, second, ["anything"])
        self.assertEqual(self.world.files.read(second), b"text")

    def test_copying_a_path_onto_a_name_that_is_there_raises_file_exists_and_changes_neither(self):
        tree, other = self.a_tree(), self.harness.folder()
        self.world.files.make_folders(f"{other}/copy")
        self.assertRaisesExactly(
            FileExistsError, self.world.files.copy_path, tree, f"{other}/copy", []
        )
        self.assertEqual(self.harness.everything_below(f"{other}/copy"), [])

    def test_copying_a_path_that_is_not_there_or_into_a_folder_that_is_not_there_raises(self):
        tree, other = self.a_tree(), self.harness.folder()
        self.assertRaisesExactly(
            FileNotFoundError, self.world.files.copy_path, f"{other}/absent", f"{other}/new", []
        )
        self.assertRaisesExactly(
            FileNotFoundError, self.world.files.copy_path, tree, f"{other}/absent/new", []
        )
        self.assertEqual(self.harness.everything_below(other), [])

    def test_copying_a_path_that_is_a_link_a_pipe_or_a_device_raises_and_makes_nothing(self):
        for label, path in self.not_regular_things():
            with self.subTest(label):
                new = self.fresh("new")
                self.assertRaisesExactly(NotARegularFile, self.world.files.copy_path, path, new, [])
                self.assertFalse(self.world.files.exists(new))

    def test_a_folder_and_a_link_to_one_are_folders_and_nothing_else_is(self):
        where = self.harness.folder()
        folder, file, absent = f"{where}/folder", f"{where}/file", f"{where}/absent"
        self.world.files.make_folders(folder)
        self.world.files.write_new(file, TEXT)
        links = {name: f"{where}/{name}" for name in ("to-folder", "to-file", "to-nothing")}
        self.harness.make_a_link(links["to-folder"], folder)
        self.harness.make_a_link(links["to-file"], file)
        self.harness.make_a_link(links["to-nothing"], absent)
        self.assertTrue(self.world.files.is_folder(folder))
        self.assertTrue(self.world.files.is_folder(links["to-folder"]))
        for label, name in (
            ("absent", absent),
            ("a file", file),
            ("a link to a file", links["to-file"]),
            ("a link to nothing", links["to-nothing"]),
        ):
            with self.subTest(label):
                self.assertFalse(self.world.files.is_folder(name))

    def test_making_a_read_only_tree_writable_changes_what_is_below_and_never_follows_a_link(self):
        tree, outside = self.a_tree(), self.fresh("outside")
        self.world.files.write_new(outside, "x")
        self.harness.make_read_only(outside)
        self.harness.make_a_link(f"{tree}/to-outside", outside)
        for name in ("settings", "inside", "inside/deeper/two"):
            self.harness.make_read_only(f"{tree}/{name}")
        self.world.files.make_writable(tree)
        for name in ("settings", "inside", "inside/deeper/two"):
            self.assertTrue(self.harness.is_writable(f"{tree}/{name}"), name)
        self.assertFalse(self.harness.is_writable(outside))

    def test_making_a_link_writable_raises_not_a_regular_file_and_a_missing_name_raises(self):
        folder, outside = self.harness.folder(), self.fresh("outside")
        self.world.files.write_new(outside, "x")
        self.harness.make_read_only(outside)
        self.harness.make_a_link(f"{folder}/link", outside)
        self.assertRaisesExactly(NotARegularFile, self.world.files.make_writable, f"{folder}/link")
        self.assertFalse(self.harness.is_writable(outside))
        self.assertRaisesExactly(
            FileNotFoundError, self.world.files.make_writable, f"{folder}/absent"
        )

    def test_removing_a_tree_removes_all_of_it_read_only_parts_too_and_a_link_not_what_it_leads_to(
        self,
    ):
        tree, elsewhere = self.a_tree(), self.harness.folder()
        self.world.files.write_new(f"{elsewhere}/kept", "kept")
        self.harness.make_a_link(f"{tree}/to-folder", elsewhere)
        for name in ("inside/deeper/two", "inside/deeper", "inside"):
            self.harness.make_read_only(f"{tree}/{name}")
        self.world.files.remove_tree(tree)
        self.assertFalse(self.world.files.exists(tree))
        self.assertEqual(self.world.files.read(f"{elsewhere}/kept"), b"kept")

    def test_removing_a_tree_that_is_not_there_raises_file_not_found_and_a_file_raises_not_a_directory(
        self,
    ):
        folder, path = self.harness.folder(), self.fresh("file")
        self.assertRaisesExactly(
            FileNotFoundError, self.world.files.remove_tree, f"{folder}/absent"
        )
        self.world.files.write_new(path, "x")
        self.assertRaisesExactly(NotADirectoryError, self.world.files.remove_tree, path)
        self.assertEqual(self.world.files.read(path), b"x")

    # ------------------------------------------------------------ the limit on runs at once

    def a_held_folder(self):
        folder = self.harness.folder()
        self.world.files.hold_folder(folder)
        self.addCleanup(self.world.files.release_held, folder)
        return folder

    def test_the_limits_file_read_gives_the_owner_mode_and_bytes_of_what_was_opened(self):
        path = self.fresh("limits.json")
        self.world.files.write_new(path, "abcdef")
        facts = self.world.pools.read_limits(path, 6)
        self.assertEqual(
            (facts["kind"], facts["owner"], facts["data"]), ("file", os.getuid(), b"abcdef")
        )
        self.assertEqual(facts["mode"], self.harness.mode_of(path))
        self.assertIsNone(self.world.pools.read_limits(path, 5)["data"])

    def test_nothing_at_the_limits_path_is_missing_and_a_path_through_a_file_is_unreadable(self):
        folder = self.harness.folder()
        for path in (f"{folder}/none", f"{folder}/no-folder/limits.json"):
            self.assertEqual(self.world.pools.read_limits(path, 10)["kind"], "missing")
        self.world.files.write_new(f"{folder}/file", "x")
        through = self.world.pools.read_limits(f"{folder}/file/limits.json", 10)
        self.assertEqual(through["kind"], "unreadable")

    def test_a_link_a_folder_a_pipe_or_a_device_at_the_limits_path_is_not_a_regular_file(self):
        folder = self.harness.folder()
        self.world.files.write_new(f"{folder}/file", "x")
        self.harness.make_a_name_that_leads_nowhere(f"{folder}/dangling")
        for path in (
            self.harness.make_a_link(f"{folder}/link", f"{folder}/file"),
            f"{folder}/dangling",
            folder,
            self.harness.make_a_pipe(f"{folder}/pipe"),
            self.harness.a_device(),
        ):
            with self.subTest(path=path):
                facts = self.world.pools.read_limits(path, 10)
                self.assertEqual((facts["kind"], facts["data"]), ("not_regular", None))

    def test_a_mutex_is_made_owner_only_and_had_once_until_it_is_let_go(self):
        folder, pools = self.a_held_folder(), self.world.pools
        self.assertIs(pools.take_mutex(folder, "a.mutex", 0), True)
        self.assertEqual(self.harness.mode_of(f"{folder}/a.mutex"), 0o600)
        self.assertIs(pools.take_mutex(folder, "a.mutex", 0.05), False)
        pools.let_go(folder, "a.mutex")
        self.assertIs(pools.take_mutex(folder, "a.mutex", 0), True)
        pools.let_go(folder, "a.mutex")

    def test_a_mutex_another_process_holds_is_not_had_and_the_wait_for_it_ends(self):
        folder = self.a_held_folder()
        self.world.files.write_new(f"{folder}/a.mutex", "")
        self.harness.hold_the_lock_elsewhere(f"{folder}/a.mutex")
        self.assertIs(self.world.pools.take_mutex(folder, "a.mutex", 0.1), False)

    def test_a_slot_is_made_only_when_asked_held_once_and_holds_what_was_written(self):
        folder, pools = self.a_held_folder(), self.world.pools
        self.assertRaisesExactly(FileNotFoundError, pools.try_slot, folder, "a-1", False)
        self.assertEqual(self.world.files.list_names(folder, ""), [])
        self.assertIs(pools.try_slot(folder, "a-1", True), True)
        self.assertEqual(self.harness.mode_of(f"{folder}/a-1"), 0o600)
        self.assertIs(pools.try_slot(folder, "a-1", False), False)
        for data in (b"1234567\n", b"4\n"):
            pools.write_slot(folder, "a-1", data)
            self.assertEqual(self.world.files.read_in_held(folder, "a-1", 20), ("file", data))
        pools.let_go(folder, "a-1")
        self.assertRaises(OSError, pools.write_slot, folder, "a-1", b"5\n")
        self.assertIs(pools.try_slot(folder, "a-1", False), True)
        pools.let_go(folder, "a-1")
        pools.let_go(folder, "a-1")  # nothing held: no error

    def test_a_slot_another_process_holds_is_not_had(self):
        folder = self.a_held_folder()
        self.world.files.write_new(f"{folder}/a-1", "")
        self.harness.hold_the_lock_elsewhere(f"{folder}/a-1")
        self.assertIs(self.world.pools.try_slot(folder, "a-1", True), False)

    def test_a_lock_name_that_is_not_a_regular_file_raises_and_is_never_followed(self):
        folder, pools = self.a_held_folder(), self.world.pools
        self.world.files.write_new(f"{folder}/file", "x")
        self.harness.make_a_link(f"{folder}/a-1", f"{folder}/file")
        self.harness.make_a_name_that_leads_nowhere(f"{folder}/a-2")
        self.harness.make_a_pipe(f"{folder}/a-3")
        self.world.files.make_private_folder(f"{folder}/a-4")
        for name in ("a-1", "a-2", "a-3"):
            with self.subTest(name):
                self.assertRaisesExactly(NotARegularFile, pools.try_slot, folder, name, True)
                self.assertRaisesExactly(NotARegularFile, pools.take_mutex, folder, name, 0)
        self.assertRaisesExactly(IsADirectoryError, pools.try_slot, folder, "a-4", True)
        self.assertEqual(self.world.files.read(f"{folder}/file"), b"x")
        self.assertFalse(self.world.files.exists(f"{folder}/nowhere"))
        self.assertRaisesExactly(ValueError, pools.try_slot, folder, "a/b", True)
        self.assertRaises(OSError, pools.try_slot, f"{folder}/a-4", "a-1", True)

    def test_the_whole_seconds_since_the_epoch_are_a_whole_number_that_does_not_go_back(self):
        first = self.world.clock.epoch_seconds()
        self.assertIs(type(first), int)
        self.assertGreater(first, 1_700_000_000)
        self.assertGreaterEqual(self.world.clock.epoch_seconds(), first)

    # ------------------------------------------------------------ held folders
    # A folder held by a handle taken once: what is looked at and removed in it is by name in that
    # folder, never by a path walked again. The cases skip until the operations exist, so this
    # harness can come first in a change that adds them.

    def held_operations(self):
        files = self.world.files
        if not hasattr(files, "hold_folder"):
            self.skipTest("the operations for a held folder are not there yet")
        return files

    def test_a_held_folder_shows_each_name_in_it_as_missing_a_file_a_folder_a_link_or_other(self):
        files = self.held_operations()
        folder = self.harness.folder()
        files.hold_folder(folder)
        self.addCleanup(files.release_held, folder)
        self.assertEqual(files.look_in_held(folder, "none"), ("missing", None))
        files.write_new(f"{folder}/file", "a value\n")
        self.assertEqual(files.look_in_held(folder, "file"), ("file", b"a value\n"))
        files.make_private_folder(f"{folder}/sub")
        self.assertEqual(files.look_in_held(folder, "sub"), ("folder", None))
        self.harness.make_a_link(f"{folder}/to-file", f"{folder}/file")
        self.harness.make_a_name_that_leads_nowhere(f"{folder}/dangling")
        self.assertEqual(files.look_in_held(folder, "to-file"), ("link", None))
        self.assertEqual(files.look_in_held(folder, "dangling"), ("link", None))
        self.harness.make_a_pipe(f"{folder}/pipe")
        self.assertEqual(files.look_in_held(folder, "pipe"), ("other", None))

    def test_removing_in_a_held_folder_removes_an_ordinary_file_and_nothing_else(self):
        files = self.held_operations()
        folder = self.harness.folder()
        outside = self.harness.folder()
        files.write_new(f"{outside}/kept", "outside")
        files.hold_folder(folder)
        self.addCleanup(files.release_held, folder)
        files.write_new(f"{folder}/file", "x")
        self.assertIs(files.remove_in_held(folder, "file"), True)
        self.assertFalse(files.exists(f"{folder}/file"))
        self.assertIs(files.remove_in_held(folder, "file"), False)  # nothing there now
        files.make_private_folder(f"{folder}/sub")
        files.write_new(f"{folder}/sub/inner", "x")
        self.harness.make_a_link(f"{folder}/to-file", f"{outside}/kept")
        self.harness.make_a_link(f"{folder}/to-folder", outside)
        self.harness.make_a_pipe(f"{folder}/pipe")
        for name in ("sub", "to-file", "to-folder", "pipe"):
            with self.subTest(name):
                self.assertIs(files.remove_in_held(folder, name), False)
                self.assertTrue(files.exists(f"{folder}/{name}"))
        self.assertEqual(files.read(f"{folder}/sub/inner"), b"x")
        self.assertEqual(files.read(f"{outside}/kept"), b"outside")

    def test_a_name_in_a_held_folder_is_one_name_and_the_folder_must_be_held(self):
        files = self.held_operations()
        folder = self.harness.folder()
        files.hold_folder(folder)
        self.addCleanup(files.release_held, folder)
        for name in ("", ".", "..", "a/b", "/etc/passwd", "a\0b"):
            with self.subTest(name):
                self.assertRaisesExactly(ValueError, files.look_in_held, folder, name)
                self.assertRaisesExactly(ValueError, files.remove_in_held, folder, name)
        other = self.harness.folder()
        self.assertRaises(OSError, files.look_in_held, other, "x")
        self.assertRaises(OSError, files.remove_in_held, other, "x")

    def test_holding_a_folder_that_is_not_one_raises_and_holds_nothing(self):
        files = self.held_operations()
        folder = self.harness.folder()
        files.write_new(f"{folder}/file", "x")
        self.harness.make_a_link(f"{folder}/link", folder)
        self.assertRaisesExactly(FileNotFoundError, files.hold_folder, f"{folder}/none")
        self.assertRaisesExactly(NotADirectoryError, files.hold_folder, f"{folder}/file")
        self.assertRaisesExactly(NotADirectoryError, files.hold_folder, f"{folder}/link")
        self.assertRaises(OSError, files.look_in_held, f"{folder}/link", "x")

    def test_a_folder_held_twice_raises_and_one_let_go_is_not_held(self):
        files = self.held_operations()
        folder = self.harness.folder()
        files.hold_folder(folder)
        self.assertRaisesExactly(FileExistsError, files.hold_folder, folder)
        files.release_held(folder)
        files.release_held(folder)  # nothing held, nothing asked: no error
        self.assertRaises(OSError, files.look_in_held, folder, "x")
        files.hold_folder(folder)
        files.release_held(folder)

    # A folder walked from the root with no link followed at any name, listed and read whole by
    # name (the usage command's reader). The cases skip until the operations exist.

    def walked_operations(self):
        files = self.world.files
        if not hasattr(files, "hold_walked_folder"):
            self.skipTest("the operations for a walked folder are not there yet")
        return files

    def test_a_walked_folder_lists_every_name_in_it_sorted_and_reads_each_one_whole(self):
        files = self.walked_operations()
        folder = self.harness.folder()
        files.hold_walked_folder(folder)
        self.addCleanup(files.release_held, folder)
        self.assertEqual(files.names_in_held(folder), [])
        files.write_new(f"{folder}/b", "two")
        files.write_new(f"{folder}/a", "")
        files.make_private_folder(f"{folder}/sub")
        self.harness.make_a_link(f"{folder}/to-b", f"{folder}/b")
        self.harness.make_a_name_that_leads_nowhere(f"{folder}/dangling")
        self.harness.make_a_pipe(f"{folder}/pipe")
        self.assertEqual(files.names_in_held(folder), ["a", "b", "dangling", "pipe", "sub", "to-b"])
        self.assertEqual(files.read_in_held(folder, "b", 3), ("file", b"two"))  # at the limit
        self.assertEqual(files.read_in_held(folder, "a", 0), ("file", b""))
        self.assertEqual(files.read_in_held(folder, "b", 2), ("too_big", None))
        self.assertEqual(files.read_in_held(folder, "none", 9), ("missing", None))
        for name in ("sub", "to-b", "dangling", "pipe"):
            with self.subTest(name):
                self.assertEqual(files.read_in_held(folder, name, 9), ("other", None))

    def test_a_walked_folder_refuses_a_link_at_any_name_of_its_path(self):
        files = self.walked_operations()
        folder = self.harness.folder()
        outside = self.harness.folder()
        files.make_private_folder(f"{outside}/inner")
        self.harness.make_a_link(f"{folder}/to-outside", outside)
        self.harness.make_a_link(f"{folder}/to-inner", f"{outside}/inner")
        self.harness.make_a_name_that_leads_nowhere(f"{folder}/dangling")
        files.write_new(f"{folder}/file", "x")
        for path in (
            f"{folder}/to-inner",  # a link at the last name
            f"{folder}/to-outside/inner",  # a link at a name above the last
            f"{folder}/dangling",
            f"{folder}/file",
        ):
            with self.subTest(path):
                self.assertRaisesExactly(NotADirectoryError, files.hold_walked_folder, path)
                self.assertRaises(OSError, files.names_in_held, path)
        self.assertRaisesExactly(FileNotFoundError, files.hold_walked_folder, f"{folder}/none")
        self.assertRaisesExactly(
            FileNotFoundError, files.hold_walked_folder, f"{folder}/none/deeper"
        )

    def test_a_walked_folder_wants_an_absolute_path_without_dots_and_is_held_once(self):
        files = self.walked_operations()
        folder = self.harness.folder()
        for path in ("", "relative", f"{folder}/.", f"{folder}/../x", "a/b"):
            with self.subTest(path):
                self.assertRaisesExactly(ValueError, files.hold_walked_folder, path)
        files.hold_walked_folder(folder)
        self.assertRaisesExactly(FileExistsError, files.hold_walked_folder, folder)
        self.assertRaisesExactly(FileExistsError, files.hold_folder, folder)
        files.release_held(folder)
        files.release_held(folder)  # nothing held, nothing asked: no error
        self.assertRaises(OSError, files.names_in_held, folder)
        self.assertRaises(OSError, files.read_in_held, folder, "x", 9)

    def test_a_name_read_in_a_walked_folder_is_one_name(self):
        files = self.walked_operations()
        folder = self.harness.folder()
        files.hold_walked_folder(folder)
        self.addCleanup(files.release_held, folder)
        for name in ("", ".", "..", "a/b", "/etc/passwd", "a\0b"):
            with self.subTest(name):
                self.assertRaisesExactly(ValueError, files.read_in_held, folder, name, 9)

    # -------------------------------------------------------------- processes

    def start(self, kind, **extra):
        argv = self.harness.argv(kind, **extra)
        process = self.means.start_process(argv, self.harness.environment())
        self.addCleanup(self.harness.end, process)
        return process

    def ended(self, process):
        return ended(self.world, process)

    def listing(self):
        """The command lines of the children the means did not start."""
        return self.world.processes.unscoped_children()

    def needs_the_listing(self):
        """Skipped where the operation is not there yet (the harness comes first in a change
        that adds it)."""
        if not hasattr(self.world.processes, "unscoped_children"):
            self.skipTest("the world has no listing of unscoped children yet")

    def test_a_child_not_started_through_the_means_is_listed_by_its_command_line(self):
        self.needs_the_listing()
        stray = self.harness.start_outside_the_scope("sleeps_apart")
        self.addCleanup(self.harness.end_the_stray, stray)
        self.assertEqual(self.listing().count(self.harness.command_line("sleeps_apart")), 1)

    def test_a_child_started_through_the_means_and_still_running_is_not_listed(self):
        self.needs_the_listing()
        process = self.start("sleeps")
        self.assertIsNone(self.world.processes.poll(process))
        self.assertNotIn(self.harness.command_line("sleeps"), self.listing())
        self.harness.end(process)
        self.assertTrue(self.ended(process))  # waited for, so nothing is left to warn of

    def test_a_child_not_started_through_the_means_is_not_listed_once_it_has_ended(self):
        self.needs_the_listing()
        stray = self.harness.start_outside_the_scope("sleeps_apart")
        self.harness.end_the_stray(stray)
        self.assertNotIn(self.harness.command_line("sleeps_apart"), self.listing())

    def test_a_program_that_can_be_found_is_found_and_one_that_cannot_is_not(self):
        found = self.world.processes.find_program(self.harness.argv("exits_at_once")[0])
        self.assertIsInstance(found, str)
        self.assertTrue(found.startswith("/"))  # absolute, the link (if any) not followed
        self.assertIsNone(self.world.processes.find_program(self.harness.argv("not_a_program")[0]))
        for odd in ("a\0b", "a" * 5000, "no/such/dir/" * 500, ""):  # none of these may raise
            self.assertIsNone(self.world.processes.find_program(odd))

    def test_a_program_that_exits_by_itself_ends_with_its_exit_status_and_keeps_it(self):
        for kind, status in (("exits_at_once", 0), ("exits_with_three", 3)):
            with self.subTest(kind):
                process = self.start(kind)
                self.assertTrue(self.ended(process))
                self.assertEqual(self.world.processes.poll(process), status)
                self.assertEqual(self.world.processes.poll(process), status)

    def test_starting_a_program_that_cannot_be_found_raises_file_not_found(self):
        self.assertRaisesExactly(
            FileNotFoundError,
            self.means.start_process,
            self.harness.argv("not_a_program"),
            self.harness.environment(),
        )

    def test_starting_a_program_with_an_argument_holding_a_null_character_raises_a_value_error(
        self,
    ):
        argv = [*self.harness.argv("exits_at_once"), "a\0b"]
        self.assertRaisesExactly(
            ValueError, self.means.start_process, argv, self.harness.environment()
        )

    def test_a_running_program_polls_none_and_waiting_for_it_gives_none_until_it_is_ended(self):
        process = self.start("sleeps")
        self.assertIsNone(self.world.processes.poll(process))
        self.assertIsNone(self.world.processes.wait(process, 0.01))
        self.harness.end(process)
        self.assertTrue(self.ended(process))
        self.assertEqual(self.world.processes.poll(process), -9)

    def test_waiting_for_a_program_that_has_ended_gives_its_status_every_time(self):
        process = self.start("exits_with_three")
        self.assertTrue(self.ended(process))
        self.assertEqual(self.world.processes.wait(process, 0), 3)
        self.assertEqual(self.world.processes.wait(process, 0.01), 3)

    def test_a_started_child_has_all_three_standard_streams_at_the_null_device(self):
        process = self.start("reports_streams", report=self.fresh("report"))
        self.assertTrue(self.ended(process))
        self.assertEqual(self.harness.streams_the_child_saw(), ("null", "null", "null"))

    def test_a_started_child_is_in_the_callers_session_and_process_group(self):
        process = self.start("reports_session", report=self.fresh("report"))
        self.assertTrue(self.ended(process))
        self.assertEqual(self.harness.session_the_child_saw(), (True, True))

    def test_what_a_child_writes_to_the_report_descriptor_it_was_given_is_read_back_every_time(
        self,
    ):
        processes = self.world.processes
        number = processes.open_report()
        argv = self.harness.argv("writes_to_the_report", fd=number)
        process = self.means.start_process(argv, self.harness.environment(), number)
        self.addCleanup(self.harness.end, process)
        self.assertTrue(self.ended(process))
        self.assertEqual(processes.read_report(process), "hello\n")
        self.assertEqual(processes.read_report(process), "hello\n")

    def test_a_child_started_with_an_input_file_reads_it_whole_as_its_standard_input(self):
        text = TEXT * 2000
        path = self.fresh("instruction")
        self.world.files.write_new(path, text)
        process = self.means.start_process(
            self.harness.argv("copies_its_input", report=self.fresh("copied")),
            self.harness.environment(),
            None,
            path,
        )
        self.addCleanup(self.harness.end, process)
        self.assertTrue(self.ended(process))
        self.assertEqual(self.harness.what_the_child_read(), text.encode("utf-8"))

    def test_starting_with_an_input_file_that_is_not_there_raises_file_not_found_and_starts_nothing(
        self,
    ):
        self.assertRaisesExactly(
            FileNotFoundError,
            self.means.start_process,
            self.harness.argv("exits_at_once"),
            self.harness.environment(),
            None,
            self.fresh("absent"),
        )

    def test_a_child_started_with_an_output_name_writes_its_standard_output_there(self):
        path = self.fresh("output")
        process = self.means.start_process(
            self.harness.argv("prints_hello"), self.harness.environment(), None, None, path
        )
        self.addCleanup(self.harness.end, process)
        self.assertTrue(self.ended(process))
        self.assertEqual(self.world.files.read(path), b"hello\n")

    def test_starting_with_an_output_name_that_is_taken_or_has_no_folder_raises_and_starts_nothing(
        self,
    ):
        taken = self.fresh("taken")
        self.world.files.write_new(taken, "kept")
        for name, error in (
            (taken, FileExistsError),
            (f"{self.fresh('absent')}/in", FileNotFoundError),
        ):
            with self.subTest(name):
                self.assertRaisesExactly(
                    error,
                    self.means.start_process,
                    self.harness.argv("prints_hello"),
                    self.harness.environment(),
                    None,
                    None,
                    name,
                )
        self.assertEqual(self.world.files.read(taken), b"kept")

    def test_a_child_started_with_an_error_name_writes_its_standard_error_there(self):
        output, error = self.fresh("output"), self.fresh("error")
        process = self.means.start_process(
            self.harness.argv("prints_to_error"),
            self.harness.environment(),
            None,
            None,
            output,
            error,
        )
        self.addCleanup(self.harness.end, process)
        self.assertTrue(self.ended(process))
        self.assertEqual(self.world.files.read(error), b"oops\n")
        self.assertEqual(self.world.files.read(output), b"")

    def test_starting_with_an_error_name_that_is_taken_or_has_no_folder_raises_and_starts_nothing(
        self,
    ):
        taken, output = self.fresh("taken"), self.fresh("output")
        self.world.files.write_new(taken, "kept")
        for name, error in (
            (taken, FileExistsError),
            (f"{self.fresh('absent')}/in", FileNotFoundError),
            (output, FileExistsError),  # the same name as the standard output's
        ):
            with self.subTest(name):
                self.assertRaisesExactly(
                    error,
                    self.means.start_process,
                    self.harness.argv("prints_to_error"),
                    self.harness.environment(),
                    None,
                    None,
                    output,
                    name,
                )
                self.assertFalse(self.world.files.exists(output))  # nothing made is left
        self.assertEqual(self.world.files.read(taken), b"kept")

    def test_a_child_started_without_a_report_descriptor_has_an_empty_report(self):
        process = self.start("exits_at_once")
        self.assertTrue(self.ended(process))
        self.assertEqual(self.world.processes.read_report(process), "")

    # ------------------------------------------------------------------ git: looking

    def look(self, where):
        environment = place.git_environment(self.harness.environment()["PATH"])
        return self.world.git.look_at_place(where, environment, place.PLAIN_MODES)

    def test_unchanged_a_checkout_with_no_hooks_gives_no_hook_names_when_listed(self):
        listing = getattr(self.world.git, "configured_hooks", None)
        if listing is None:
            return
        where, _ = self.harness.checkout({"a": "1\n"})
        environment = place.git_environment(self.harness.environment()["PATH"])
        self.assertEqual(listing(where, environment, None), [])

    def test_a_folder_that_is_not_there_has_no_facts_to_find(self):
        found = self.look(f"{self.harness.folder()}/absent")
        self.assertEqual(
            found,
            {
                "exists": False,
                "is_checkout": False,
                "head": None,
                "unclean": [],
                "nested": [],
                "filtered": [],
                "submodule_entries": [],
                "tracked_paths": [],
                **NONE_MISSING,
            },
        )

    def test_a_folder_that_is_not_a_checkout_exists_and_nothing_more(self):
        found = self.look(self.harness.folder())
        self.assertEqual(
            found,
            {
                "exists": True,
                "is_checkout": False,
                "head": None,
                "unclean": [],
                "nested": [],
                "filtered": [],
                "submodule_entries": [],
                "tracked_paths": [],
                **NONE_MISSING,
            },
        )

    def test_a_folder_inside_a_checkout_is_not_a_checkout_of_its_own(self):
        top, _ = self.harness.checkout({"inner/file": "x\n"})
        found = self.look(f"{top}/inner")
        self.assertEqual(
            (found["exists"], found["is_checkout"], found["head"]), (True, False, None)
        )

    def test_a_clean_checkout_gives_its_commit_and_nothing_unclean_or_nested(self):
        where, head = self.harness.checkout({"a": "1\n", "dir/b": "2\n"})
        self.assertEqual(
            self.look(where),
            {
                "exists": True,
                "is_checkout": True,
                "head": head,
                "unclean": [],
                "nested": [],
                "filtered": [],
                "submodule_entries": [],
                "tracked_paths": ["a", "dir/b"],
                **NONE_MISSING,
            },
        )

    def test_a_commits_paths_include_links_and_submodule_entries_and_keep_names_whole(self):
        name = "dir/tab\tand\nnewline"
        where, opening = self.harness.checkout({name: "kept\n"})
        self.harness.make_a_link(f"{where}/link", name)
        with_link = self.harness.commit_everything(where)
        looked = self.look(where)
        self.harness.submodule(where, "dependency")
        self.world.files.make_private_folder(f"{where}/dependency")
        commit = self.harness.commit_everything(where)
        self.harness.edit(where, "uncommitted", "new\n")
        environment = place.git_environment(self.harness.environment()["PATH"])
        listing = getattr(self.world.git, "commit_paths", None)
        self.assertTrue(callable(listing))
        self.assertEqual(looked.get("tracked_paths"), [name, "link"])
        self.assertEqual(listing(where, environment, commit), ["dependency", name, "link"])
        self.assertEqual(listing(where, environment, with_link), [name, "link"])
        self.assertEqual(listing(where, environment, opening), [name])

    def test_a_new_a_changed_and_a_removed_file_are_each_unclean_and_named(self):
        where, _ = self.harness.checkout({"kept": "1\n", "changed": "1\n", "gone": "1\n"})
        self.harness.edit(where, "new", "n\n")
        self.harness.edit(where, "changed", "2\n")
        self.harness.remove(where, "gone")
        self.assertEqual(sorted(self.look(where)["unclean"]), ["changed", "gone", "new"])

    def test_every_name_the_filesystem_holds_comes_back_whole_as_unclean(self):
        where, _ = self.harness.checkout({"seed": "x\n"})
        names = [row["name"] for row in HOLDABLE_NAMES if self.harness.can_hold(where, row["name"])]
        self.assertGreater(len(names), 20)
        for name in names:
            self.harness.edit(where, name, "n\n")
        self.assertEqual(sorted(self.look(where)["unclean"]), sorted(names))

    def test_a_checkout_whose_own_path_is_awkward_is_looked_at_whole(self):
        where, head = self.harness.checkout({"a": "1\n"}, folder_name=AWKWARD_FOLDER)
        found = self.look(where)
        self.assertEqual((found["exists"], found["is_checkout"], found["head"]), (True, True, head))

    def test_a_plain_checkouts_git_folder_is_its_own_and_one_that_is_not_a_checkout_has_none(self):
        environment = place.git_environment(self.harness.environment()["PATH"])
        where, _ = self.harness.checkout({"a": "1\n"}, folder_name=AWKWARD_FOLDER)
        self.assertEqual(self.world.git.git_folders(where, environment), [f"{where}/.git"])
        self.assertEqual(self.world.git.git_folders(self.harness.folder(), environment), [])

    def test_a_repository_inside_the_place_is_nested_and_is_not_entered(self):
        where, _ = self.harness.checkout({"a": "1\n"})
        self.harness.nested_repository(where, "deep/inner")
        self.harness.nested_repository(where, "deep/inner/deeper")
        found = self.look(where)
        self.assertEqual(found["nested"], ["deep/inner"])

    def test_a_tracked_file_with_a_filter_attribute_is_named_and_nothing_else_is_looked_at(self):
        where, _ = self.harness.checkout({"a": "1\n", "data.big": "d\n"})
        self.harness.filter_attribute(where, "data.big")
        self.harness.edit(where, "new", "n\n")  # unclean, but not what is found
        found = self.look(where)
        self.assertEqual((found["filtered"], found["unclean"]), (["data.big"], []))

    def test_a_submodule_entry_is_named_and_nothing_else_is_looked_at(self):
        where, head = self.harness.checkout({"a": "1\n"})
        self.harness.submodule(where, "inner")
        self.harness.edit(where, "new", "n\n")  # unclean, but not what is found
        self.assertEqual(
            self.look(where),
            {
                "exists": True,
                "is_checkout": True,
                "head": head,
                "unclean": [],
                "nested": [],
                "filtered": [],
                "submodule_entries": ["inner"],
                "tracked_paths": [],
                **NONE_MISSING,
            },
        )

    def test_a_place_with_an_attribute_object_gone_names_the_file_and_looks_no_further(self):
        if not NONE_MISSING:
            self.skipTest("the facts have no such field yet")
        where, _ = self.harness.checkout({".gitattributes": "*.x text\n", "a": "1\n"})
        self.harness.submodule(where, "inner")
        self.harness.lose_object(where, ".gitattributes")
        self.harness.edit(where, "new", "n\n")
        found = self.look(where)
        self.assertEqual(
            (
                found["attributes_missing"],
                found["unclean"],
                found["submodule_entries"],
                found["tracked_paths"],
            ),
            ([".gitattributes"], [], [], []),
        )

    def test_looking_changes_nothing_in_the_checkout_not_even_its_index(self):
        where, _ = self.harness.checkout({"a": "1\n", "b": "2\n"})
        self.harness.edit(where, "a", "changed\n")  # git would like to refresh its index now
        self.harness.edit(where, "new", "n\n")
        before = self.harness.everything_in(where)
        self.look(where)
        self.look(where)
        self.assertEqual(self.harness.everything_in(where), before)

    # ------------------------------------------------------- git: the package's checkout

    def package(self, where):
        """What looking at the package folder `shuttle` below `where` finds."""
        if not hasattr(self.world.git, "look_at_package"):
            self.skipTest("the world has no look at a package yet")
        environment = place.git_environment(self.harness.environment()["PATH"])
        return self.world.git.look_at_package(f"{where}/shuttle", environment)

    NO_CHECKOUT = {
        **NO_ATTRIBUTES_MISSING,
        "top_is_parent": False,
        "tracked": False,
        "head": None,
        "marked": False,
        "submodules": False,
        "filtered": False,
        "changed": None,
    }
    A_PACKAGE = {"shuttle/__init__.py": "x = 1\n", "other": "y\n"}

    def found_clean(self, head):
        return {
            **self.NO_CHECKOUT,
            "top_is_parent": True,
            "tracked": True,
            "head": head,
            "changed": False,
        }

    def test_a_package_at_the_top_of_a_clean_checkout_is_tracked_and_unchanged(self):
        where, head = self.harness.checkout(self.A_PACKAGE)
        self.assertEqual(self.package(where), self.found_clean(head))

    def test_a_package_in_no_checkout_or_below_the_top_of_one_has_nothing_to_find(self):
        self.assertEqual(self.package(self.harness.folder()), self.NO_CHECKOUT)
        where, _ = self.harness.checkout({"vendor/shuttle/__init__.py": "x\n"})
        self.assertEqual(self.package(f"{where}/vendor"), self.NO_CHECKOUT)

    def test_a_package_the_checkout_does_not_track_is_said_not_to_be(self):
        where, _ = self.harness.checkout({"other": "y\n"})
        self.harness.edit(where, "shuttle/__init__.py", "x = 1\n")
        self.assertIs(self.package(where)["tracked"], False)

    def test_a_changed_a_removed_and_a_new_file_anywhere_are_each_a_change(self):
        for name, change in (
            ("changed", lambda where: self.harness.edit(where, "other", "z\n")),
            ("removed", lambda where: self.harness.remove(where, "other")),
            ("new", lambda where: self.harness.edit(where, "new", "n\n")),
        ):
            with self.subTest(name):
                where, _ = self.harness.checkout(self.A_PACKAGE)
                change(where)
                self.assertIs(self.package(where)["changed"], True)

    def test_a_marked_path_a_submodule_or_a_filter_stops_the_look_before_the_change(self):
        for key, put in (
            ("marked", lambda where: self.harness.assume_unchanged(where, "other")),
            ("submodules", lambda where: self.harness.submodule(where, "inner")),
            ("filtered", lambda where: self.harness.filter_attribute(where, "other")),
        ):
            with self.subTest(key):
                where, _ = self.harness.checkout(self.A_PACKAGE)
                self.package(where)  # a world with no such look skips before `put` asks its harness
                put(where)
                found = self.package(where)
                self.assertEqual((found[key], found["changed"]), (True, None))

    def test_a_package_with_an_attribute_object_gone_is_not_asked_what_changed(self):
        if not NO_ATTRIBUTES_MISSING:
            self.skipTest("the facts have no such field yet")
        where, _ = self.harness.checkout({**self.A_PACKAGE, ".gitattributes": "*.x text\n"})
        self.package(where)
        self.harness.lose_object(where, ".gitattributes")
        self.harness.edit(where, "new", "n\n")
        found = self.package(where)
        self.assertEqual((found["attributes_missing"], found["changed"]), (True, None))

    def test_looking_at_a_package_changes_nothing_in_its_checkout_not_even_its_index(self):
        where, _ = self.harness.checkout(self.A_PACKAGE)
        self.harness.edit(where, "other", "changed\n")
        before = self.harness.everything_in(where)
        self.package(where)
        self.assertEqual(self.harness.everything_in(where), before)

    def check_opening_file_ids(self):
        read = getattr(self.world.git, "opening_file_ids", None)
        self.assertIsNotNone(read)
        where, _ = self.harness.checkout({"a": "one\n", "absent": "two\n"})
        self.harness.edit(where, "a", "three\n")
        self.harness.remove(where, "absent")
        environment = place.git_environment(self.harness.environment()["PATH"])
        got = read(where, environment, place.REGULAR_MODES)
        rows = {path: (tag, mode, indexed) for tag, mode, indexed, path in got.entries}
        self.assertEqual(set(rows), {b"a", b"absent"})
        tag, mode, indexed = rows[b"a"]
        self.assertEqual((tag, mode), ("H", "100644"))
        self.assertEqual(got.paths, [b"a"])
        self.assertEqual(len(got.ids), 1)
        self.assertNotEqual(indexed, got.ids[0])

    # --------------------------------------------------------------- git: freezing

    def freeze(self, where, opening, request_id="contract-1"):
        harness = self.harness
        command = place.freeze_argv(
            scope_names.scope_name("freeze", request_id, self.world.identity.new_id()),
            60,
            where,
            opening,
            request_id,
            "thread-1",
            1,
        )
        return self.means.freeze_folder(command, harness.freeze_environment())

    def frozen(self, where, opening):
        """(commit, added, changed, deleted) the freeze printed, or the failure."""
        answer = self.freeze(where, opening)
        self.assertEqual(answer.status, 0, answer)
        parsed = place.parse_freeze_output(answer.output)
        self.assertIsNotNone(parsed, answer)
        return parsed

    def test_files_that_are_as_they_were_freeze_to_the_opening_commit_itself_and_make_no_reference(
        self,
    ):
        self.harness.needs_the_freeze()
        where, head = self.harness.checkout({"a": "1\n", "b": "2\n"})
        self.assertEqual(self.frozen(where, head), (head, 0, 0, 0))
        self.assertEqual(self.harness.references(where), [])

    def test_a_new_a_changed_and_a_removed_file_are_counted_and_frozen_to_a_commit_on_a_reference_of_its_own(
        self,
    ):
        self.harness.needs_the_freeze()
        where, head = self.harness.checkout({"kept": "1\n", "changed": "1\n", "gone": "1\n"})
        self.harness.edit(where, "new one", "n\n")
        self.harness.edit(where, "new two", "n\n")
        self.harness.edit(where, "changed", "2\n")
        self.harness.remove(where, "gone")
        commit, added, changed, deleted = self.frozen(where, head)
        self.assertEqual((added, changed, deleted), (2, 1, 1))
        self.assertNotEqual(commit, head)
        self.assertEqual(
            self.harness.references(where), [("refs/shuttle/freeze/contract-1", commit)]
        )
        self.assertEqual(self.harness.parent_of(where, commit), head)
        self.assertEqual(
            sorted(self.harness.files_of(where, commit)), ["changed", "kept", "new one", "new two"]
        )

    def test_the_same_files_freeze_to_the_same_commit_whatever_the_history_says(self):
        self.harness.needs_the_freeze()
        where, head = self.harness.checkout({"a": "1\n"})
        self.harness.edit(where, "b", "2\n")
        first = self.frozen(where, head)
        self.harness.drop_references(where)  # the freeze makes a reference only where none is
        self.harness.commit_everything(where)  # the places own history moves
        again = self.frozen(where, head)
        self.assertEqual(first, again)

    def test_every_name_the_filesystem_holds_is_counted_once_whole_and_frozen(self):
        self.harness.needs_the_freeze()
        where, head = self.harness.checkout({"seed": "x\n"})
        names = [row["name"] for row in HOLDABLE_NAMES if self.harness.can_hold(where, row["name"])]
        for name in names:
            self.harness.edit(where, name, "n\n")
        commit, added, _, _ = self.frozen(where, head)
        self.assertEqual(added, len(names))
        self.assertEqual(sorted(self.harness.files_of(where, commit)), sorted([*names, "seed"]))

    def test_a_freeze_of_a_place_that_is_not_a_checkout_or_not_there_fails(self):
        self.harness.needs_the_freeze()
        where, head = self.harness.checkout({"a": "1\n"})
        for gone in (self.harness.folder(), f"{self.harness.folder()}/absent"):
            with self.subTest(gone):
                answer = self.freeze(gone, head)
                self.assertNotEqual(answer.status, 0)
                self.assertIsNone(place.parse_freeze_output(answer.output))

    def test_a_freeze_with_an_opening_commit_the_place_does_not_have_fails(self):
        self.harness.needs_the_freeze()
        where, _ = self.harness.checkout({"a": "1\n"})
        answer = self.freeze(where, "f" * 40)
        self.assertNotEqual(answer.status, 0)
        self.assertIsNone(place.parse_freeze_output(answer.output))

    def test_a_freeze_whose_command_cannot_be_started_raises_os_error(self):
        self.assertRaisesExactly(
            FileNotFoundError,
            self.means.freeze_folder,
            [f"{self.harness.folder()}/no-such-program"],
            {},
        )

    # --------------------------------------------------------------- the boundary

    def memory_cap_trial(self):
        """The trial's answer, or the class of the error it raised."""
        try:
            return self.world.boundary.try_memory_cap(64 * 1024 * 1024, 0)
        except OSError as error:
            return type(error)

    def test_a_memory_cap_trial_gives_two_texts_or_raises_os_error(self):
        answer = self.memory_cap_trial()
        if answer is OSError:  # a machine whose scope could not be made or read
            return
        self.assertIsInstance(answer, tuple)
        self.assertEqual(len(answer), 2)
        self.assertTrue(all(isinstance(part, str) and part for part in answer))

    def test_a_memory_cap_trial_answers_the_same_each_time(self):
        self.assertEqual(self.memory_cap_trial(), self.memory_cap_trial())

    def strict_box_trial(self):
        """The trial's exit status, or the class of the error it raised."""
        try:
            return self.world.boundary.try_strict_box(core_boundary.STRICT_BOX_TRIAL)
        except OSError as error:
            return type(error)

    def test_a_strict_box_trial_gives_a_status_or_raises_os_error_the_same_each_time(self):
        answer = self.strict_box_trial()
        self.assertTrue(answer is OSError or type(answer) is int)
        self.assertEqual(self.strict_box_trial(), answer)

    def test_a_pattern_that_fits_no_unit_gives_none_or_os_error_where_the_manager_cannot_answer(
        self,
    ):
        try:
            found = self.world.boundary.list_units("shuttle-contract-nothing-*")
        except OSError:
            return
        self.assertEqual(dict(found), {})

    # ------------------------------------------------------------------ clock

    def test_a_function_that_finishes_within_its_limit_gives_its_value(self):
        self.assertEqual(self.world.limits.within(5.0, lambda: "value"), (True, "value"))

    def test_an_error_the_function_raises_comes_out_as_that_error(self):
        def fail(error):
            def raise_it():
                raise error

            return raise_it

        for error in (
            ValueError("x"),
            OSError("y"),
            KeyboardInterrupt(),
            SystemExit(2),
        ):
            with self.subTest(error=repr(error)):
                with self.assertRaises(type(error)) as raised:
                    self.world.limits.within(5.0, fail(error))
                self.assertIs(raised.exception, error)

    def test_the_steady_clock_does_not_go_back(self):
        first = self.world.clock.now()
        self.assertGreaterEqual(self.world.clock.now(), first)

    def test_a_sleep_of_no_time_returns_and_the_steady_clock_does_not_go_back(self):
        first = self.world.clock.now()
        self.world.clock.sleep(0.0)
        self.assertGreaterEqual(self.world.clock.now(), first)

    def test_a_timestamp_is_utc_iso_with_milliseconds(self):
        self.assertRegex(
            self.world.clock.timestamp(), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}\+00:00$"
        )

    def test_a_later_timestamp_is_not_before_an_earlier_one(self):
        first = self.world.clock.timestamp()
        self.assertGreaterEqual(self.world.clock.timestamp(), first)

    # ---------------------------------------------------------------- signals

    def test_each_signal_calls_the_handler_with_its_name_and_the_undo_gives_the_old_handler_back(
        self,
    ):
        for name in HANDLED_SIGNALS:
            with self.subTest(name):
                earlier, mine = [], []
                self.harness.have_previous_handler(earlier.append)
                restore = self.world.signals.install(mine.append)
                self.harness.send(name)
                self.assertEqual((mine, earlier), ([name], []))
                restore()
                self.harness.send(name)
                self.assertEqual((mine, earlier), ([name], [name]))

    def test_a_signal_number_has_its_name_or_none(self):
        self.assertEqual(self.world.signals.name_of(15), "SIGTERM")
        self.assertEqual(self.world.signals.name_of(9), "SIGKILL")
        self.assertEqual(self.world.signals.name_of(2), "SIGINT")
        self.assertIsNone(self.world.signals.name_of(99999))
        for not_a_signal in (0, -2, -15):
            self.assertIsNone(self.world.signals.name_of(not_a_signal))

    # ------------------------------------------------- environment and identity

    def test_a_variable_that_is_set_reads_back_exactly_one_that_is_empty_reads_empty_and_one_that_is_not_set_reads_none(
        self,
    ):
        self.harness.set_variable("SHUTTLE_CONTRACT_SET", "a value = with \u00e9")
        self.harness.set_variable("SHUTTLE_CONTRACT_EMPTY", "")
        self.harness.set_variable("SHUTTLE_CONTRACT_PADDED", "  Mixed Case \t")
        read = self.world.environment.read_variable
        self.assertEqual(read("SHUTTLE_CONTRACT_SET"), "a value = with \u00e9")
        self.assertEqual(read("SHUTTLE_CONTRACT_EMPTY"), "")
        self.assertEqual(read("SHUTTLE_CONTRACT_PADDED"), "  Mixed Case \t")
        self.assertIsNone(read("shuttle_contract_set"))  # a name is not case-folded
        self.assertIsNone(read("SHUTTLE_CONTRACT_NOT_SET"))

    def test_the_path_put_in_use_is_the_one_read_back(self):
        if not hasattr(self.world.environment, "use_path"):
            self.skipTest("the world takes no path to use yet")
        self.harness.set_variable("PATH", "/usr/bin:/bin")
        self.world.environment.use_path("/usr/bin")
        self.assertEqual(self.world.environment.read_variable("PATH"), "/usr/bin")

    def test_the_host_name_is_exactly_the_one_the_harness_says_this_host_has(self):
        self.assertEqual(self.world.identity.host_name(), self.harness.host_name())

    def test_new_ids_are_32_lower_case_hex_digits_and_never_the_same_twice(self):
        ids = [self.world.identity.new_id() for _ in range(50)]
        self.assertTrue(all(re.fullmatch(r"[0-9a-f]{32}", i) for i in ids))
        self.assertEqual(len(set(ids)), 50)

    def test_the_account_folders_are_absolute_and_the_same_each_time(self):
        home, runtime = self.world.identity.home_folder(), self.world.identity.runtime_folder()
        if home is not None:  # an account may have none
            self.assertTrue(home.startswith("/"))
        self.assertTrue(runtime.startswith("/"))
        self.assertEqual(self.world.identity.home_folder(), home)
        self.assertEqual(self.world.identity.runtime_folder(), runtime)

    def test_the_account_folders_are_the_systems_and_not_what_the_environment_names(self):
        home, runtime = self.world.identity.home_folder(), self.world.identity.runtime_folder()
        self.harness.set_variable("HOME", "/somewhere/else")
        self.harness.set_variable("XDG_RUNTIME_DIR", "/elsewhere/too")
        self.assertEqual(self.world.identity.home_folder(), home)
        self.assertEqual(self.world.identity.runtime_folder(), runtime)

    def test_a_random_part_is_seven_lower_case_hex_digits_and_differs_from_the_next(self):
        first, second = self.world.identity.random_part(), self.world.identity.random_part()
        self.assertRegex(first, r"\A[0-9a-f]{7}\Z")
        self.assertRegex(second, r"\A[0-9a-f]{7}\Z")
        self.assertNotEqual(first, second)
