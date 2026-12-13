"""The shared reader of a tool's output lines, and every driver's reading of the same lines.

`ROWS` is the table: one line a tool could write, whether the reader gives an object back or
refuses it, and what the line attacks. The tests below run every row through `read_object`, and
through `observe` of every driver in the table of drivers, so a driver added there is run
without being named here.
"""

import json
import sys
import unittest

from shuttle.core import line_reader
from shuttle.core.drivers.table import DRIVERS
from shuttle.shell import the_driver

LIMIT = line_reader.LINE_LIMIT
DEPTH = line_reader.MOST_DEPTH
DIGITS = line_reader.MOST_NUMBER_DIGITS


def nested_objects(levels):
    """A line of `levels` objects inside one another, the innermost empty."""
    return b'{"a":' * (levels - 1) + b"{}" + b"}" * (levels - 1)


def number(digits, sign=b""):
    """An object holding an integer of `digits` digits."""
    return b'{"n":' + sign + b"9" * digits + b"}"


def text_as(encoding):
    return '{"a":1}'.encode(encoding)


def padded(size):
    """An object of exactly `size` bytes."""
    return b'{"a":"' + b"x" * (size - 8) + b'"}'


ENCODING = "an encoding json.loads detects"
KEPT_OUT = "a constant the driver keeps out of a field"
STACK = "a stack that runs out"

# (label, the line, "object" or "refused", what it attacks). Each row starts on its own line.
ROWS = (
    ("a plain object", b'{"type":"x","n":1}', "object", "nothing: the control row"),
    ("brackets inside a string", b'{"a":"[[[[{{{{ \\" ]]}}"}', "object", "depth in strings"),
    ("64 levels of objects", nested_objects(DEPTH), "object", "the deepest line read"),
    ("65 levels of objects", nested_objects(DEPTH + 1), "refused", "one level too deep"),
    ("200000 arrays inside one another", b"[" * 200000, "refused", STACK),
    ("100000 objects inside one another", b'{"a":' * 100000, "refused", STACK),
    ("an integer of 4300 digits", number(DIGITS), "object", "the longest integer read"),
    ("a negative 4300-digit integer", number(DIGITS, b"-"), "object", "a minus is no digit"),
    ("an integer of 4301 digits", number(DIGITS + 1), "refused", "one digit too long"),
    ("NaN", b'{"n":NaN}', "object", KEPT_OUT),
    ("Infinity", b'{"n":Infinity}', "object", KEPT_OUT),
    ("-Infinity", b'{"n":-Infinity}', "object", KEPT_OUT),
    ("a number too large for a float", b'{"n":1e999}', "object", "infinity from text"),
    ("a key twice at the top", b'{"n":1,"n":2}', "refused", "the last key winning"),
    ("a key twice in a nested object", b'{"a":{"b":1,"b":2}}', "refused", "the last key winning"),
    ("a key twice, same value", b'{"a":1,"a":1}', "refused", "a harmless-looking repeat"),
    ("invalid UTF-8", b'{"a":"\xff\xfe"}', "refused", "bytes that are not text"),
    ("UTF-16 with a byte order mark", text_as("utf-16"), "refused", ENCODING),
    ("UTF-16 little-endian, no mark", text_as("utf-16-le"), "refused", ENCODING),
    ("UTF-16 big-endian, no mark", text_as("utf-16-be"), "refused", ENCODING),
    ("UTF-32", text_as("utf-32"), "refused", ENCODING),
    ("UTF-8 with a byte order mark", b'\xef\xbb\xbf{"a":1}', "refused", "a mark before the object"),
    ("a surrogate written as UTF-8", b'{"a":"\xed\xa0\x80"}', "refused", "bytes that are not text"),
    ("a cut line", b'{"a":1,"b":', "refused", "a tool ended while writing"),
    ("text after the object", b'{"a":1} x', "refused", "more than one value"),
    ("two objects on a line", b'{"a":1}{"b":2}', "refused", "more than one value"),
    ("half a surrogate pair", b'{"a":"\\ud83d"}', "object", "text the driver cannot write out"),
    ("an empty line", b"", "refused", "nothing"),
    ("a blank line", b"  \t ", "refused", "nothing"),
    ("a top-level array", b'[{"a":1}]', "refused", "not an object"),
    ("a bare number", b"7", "refused", "not an object"),
    ("a bare string", b'"{}"', "refused", "not an object"),
    ("an object of exactly the line limit", padded(LIMIT), "object", "the longest line read"),
    ("an object one byte over the line limit", padded(LIMIT + 1), "refused", "one byte too long"),
)

KINDS = ("object", "refused")


def is_blank(line):
    return not line.strip()


def lines_of(line):
    """What the files layer hands a driver for a tool that wrote only this line."""
    return [(line, False)]


class TheTable(unittest.TestCase):
    def test_it_has_enough_rows_each_named_once_with_a_known_kind(self):
        self.assertGreaterEqual(len(ROWS), 28)
        labels = [label for label, *_ in ROWS]
        self.assertEqual(len(labels), len(set(labels)))
        for label, line, kind, attacks in ROWS:
            with self.subTest(label):
                self.assertIsInstance(line, bytes)
                self.assertIn(kind, KINDS)
                self.assertTrue(attacks)


class TheReaderReadsEachRow(unittest.TestCase):
    def test_an_object_row_is_given_back_and_a_refused_row_is_none(self):
        for label, line, kind, _ in ROWS:
            with self.subTest(label):
                got = line_reader.read_object(line)
                if kind == "object":
                    self.assertIsInstance(got, dict)
                else:
                    self.assertIsNone(got)

    def test_a_row_that_is_an_object_is_what_json_makes_of_its_text(self):
        for label, line, kind, _ in ROWS:
            if kind == "object" and len(line) < 10000:
                with self.subTest(label):
                    self.assertEqual(
                        repr(line_reader.read_object(line)), repr(json.loads(line.decode()))
                    )

    def test_a_line_over_the_limit_is_refused_whatever_it_holds(self):
        self.assertIsNone(line_reader.read_object(b" " * (LIMIT + 1)))
        self.assertIsNone(line_reader.read_object(padded(LIMIT + 1)))

    def test_the_limits_are_the_ones_named(self):
        self.assertEqual((LIMIT, DEPTH, DIGITS), (1048576, 64, 4300))

    def test_the_shell_reads_the_limit_from_here_and_does_not_hold_its_own(self):
        self.assertEqual(the_driver.LINE_LIMIT, line_reader.LINE_LIMIT)

    def test_a_setting_of_the_interpreter_does_not_change_the_digits_read(self):
        before = sys.get_int_max_str_digits()
        for setting in (0, 640):
            sys.set_int_max_str_digits(setting)
            try:
                with self.subTest(setting=setting):
                    self.assertIsNone(line_reader.read_object(number(DIGITS + 1)))
                    self.assertIsNone(line_reader.read_object(number(DIGITS + 1, b"-")))
                    got = line_reader.read_object(number(DIGITS))
                    self.assertEqual(got["n"], 10**DIGITS - 1)
                    self.assertEqual(line_reader.read_object(number(1000, b"-"))["n"], 1 - 10**1000)
            finally:
                sys.set_int_max_str_digits(before)

    def test_a_stack_nearly_full_does_not_make_it_raise(self):
        line = nested_objects(DEPTH)

        def deeper(room):
            return deeper(room - 1) if room else line_reader.read_object(line)

        def raised_inside_the_reader(room):
            try:
                deeper(room)
            except RecursionError as error:
                frame = error.__traceback__
                while frame.tb_next:
                    frame = frame.tb_next
                return frame.tb_frame.f_code.co_filename == line_reader.__file__
            return False

        top = sys.getrecursionlimit()
        for room in range(top - 80, top - 5):
            with self.subTest(room=room):
                self.assertFalse(raised_inside_the_reader(room))


def empty_files():
    return {"events": None, "last_message": None, "session_record": None}


class EveryDriverReadsEachRow(unittest.TestCase):
    def observe(self, driver, line, where):
        files = empty_files()
        files[where] = lines_of(line)
        return driver.observe({}, files)

    def test_the_table_of_drivers_is_the_one_run(self):
        self.assertGreaterEqual(len(DRIVERS), 3)

    def each_driver_and_row(self):
        for name, driver in DRIVERS.items():
            for label, line, kind, _ in ROWS:
                yield name, driver, label, line, kind

    def test_no_row_makes_a_driver_raise_or_write_what_json_cannot(self):
        for name, driver, label, line, _ in self.each_driver_and_row():
            for where in ("events", "session_record"):
                with self.subTest(driver=name, row=label, file=where):
                    json.dumps(self.observe(driver, line, where), allow_nan=False)

    def test_a_refused_row_that_is_not_blank_leaves_the_counts_and_activity_unread(self):
        files = {**empty_files(), "events": []}
        nothing = DRIVERS["command"].observe({}, files)
        for name, driver, label, line, kind in self.each_driver_and_row():
            if kind != "refused" or is_blank(line):
                continue
            with self.subTest(driver=name, row=label):
                got = self.observe(driver, line, "events")
                if name == "command":
                    self.assertEqual(got, nothing)
                    continue
                for field in ("tokens_in", "tokens_out", "tokens_cached", "activity"):
                    self.assertEqual(got["group"][field]["state"], "cannot tell", field)
