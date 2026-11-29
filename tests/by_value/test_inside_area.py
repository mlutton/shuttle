"""By value: looking at a name in the run area never raises for anything an executor can leave
there. A stub world answers `look_at` from a table."""

import unittest
from types import SimpleNamespace

from shuttle.shell import inside_area

AREA = "/area"
NAME = f"{AREA}/out/events.jsonl"


def world_with(looks):
    def look_at(path):
        found = looks[path]
        if isinstance(found, Exception):
            raise found
        return (found, None)

    return SimpleNamespace(files=SimpleNamespace(look_at=look_at))


class LookingAtAName(unittest.TestCase):
    def test_each_thing_an_executor_can_leave_is_looked_at_without_raising(self):
        rows = {
            "a plain file": ({AREA: "folder", f"{AREA}/out": "folder", NAME: "file"}, "file"),
            "nothing": ({AREA: "folder", f"{AREA}/out": "folder", NAME: "missing"}, "missing"),
            "a link in place of the folder": ({AREA: "folder", f"{AREA}/out": "link"}, "other"),
            "a link to a file in place of the folder (below it raises)": (
                {AREA: "folder", f"{AREA}/out": "link", NAME: NotADirectoryError()},
                "other",
            ),
            "a file in place of the folder": ({AREA: "folder", f"{AREA}/out": "file"}, "other"),
            "a folder that cannot be searched": (
                {AREA: "folder", f"{AREA}/out": "folder", NAME: PermissionError()},
                inside_area.UNLOOKED,
            ),
            "a folder that cannot be looked at": (
                {AREA: "folder", f"{AREA}/out": PermissionError()},
                inside_area.UNLOOKED,
            ),
            "a pipe": ({AREA: "folder", f"{AREA}/out": "folder", NAME: "other"}, "other"),
            "a device": ({AREA: "folder", f"{AREA}/out": "folder", NAME: "other"}, "other"),
            "a link": ({AREA: "folder", f"{AREA}/out": "folder", NAME: "link"}, "link"),
            "a link as the area": ({AREA: "link"}, "other"),
        }
        for label, (looks, expected) in rows.items():
            with self.subTest(label):
                self.assertEqual(inside_area.look(world_with(looks), AREA, NAME), expected)
