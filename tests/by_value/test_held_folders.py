"""By value: the folders a box binds over themselves, which paths go through the place, and the
PATH for what is started outside the box. The behaviour is in
tests/boundary/test_later_box_paths.py.
"""

import unittest

from shuttle.core import boundary, refusals

REACH: boundary.Reach = {
    "place": "/w/p",
    "area": "/a",
    "home": "/a/home",
    "tmp": "/a/tmp",
    "references": [],
    "visible": [],
    "git_folders": [],
    "place_writable": True,
    "resolver": None,
    "records": "/rec",
}


def binds(**changed):
    """(kind, destination) of each bind of a path at its own path, in order."""
    argv = boundary.box_arguments({**REACH, **changed})
    return [
        (part, argv[at + 2])
        for at, part in enumerate(argv)
        if part in ("--ro-bind", "--bind") and argv[at + 1] == argv[at + 2]
    ]


def writable(**changed):
    return [path for kind, path in binds(**changed) if kind == "--bind"]


class TheHeldFolders(unittest.TestCase):
    def test_the_tmp_folder_and_each_folder_on_the_way_to_a_mounted_path_are_held(self):
        found = writable(references=["/w/p/docs/deep/ref"], records="/w/p/state/records")
        self.assertEqual(
            found, ["/a", "/w/p", "/a/tmp", "/w/p/state", "/w/p/docs", "/w/p/docs/deep"]
        )

    def test_none_is_held_at_or_below_a_read_only_path_between(self):
        found = writable(visible=["/w/p/vendor"], references=["/w/p/vendor/lib/ref"])
        self.assertEqual(found, ["/a", "/w/p", "/a/tmp"])

    def test_one_is_held_when_the_read_only_path_is_above_the_writable_folder(self):
        found = writable(visible=["/w"], references=["/w/p/docs/ref"])
        self.assertEqual(found, ["/a", "/w/p", "/a/tmp", "/w/p/docs"])

    def test_the_run_area_in_a_writable_place_is_held_from_above(self):
        found = writable(area="/w/p/x/area", home="/w/p/x/area/home", tmp="/w/p/x/area/tmp")
        self.assertEqual(found, ["/w/p", "/w/p/x", "/w/p/x/area", "/w/p/x/area/tmp"])

    def test_nothing_of_a_read_only_places_paths_is_held(self):
        found = writable(
            place_writable=False,
            references=["/w/p/docs/ref"],
            records="/w/p/state/records",
        )
        self.assertEqual(found, ["/a", "/a/tmp"])

    def test_a_held_folder_comes_before_a_deeper_read_only_bind_and_the_records_cover(self):
        found = {"references": ["/w/p/docs/ref"], "records": "/w/p/state/records"}
        order = [path for _, path in binds(**found)]
        self.assertIn("/w/p/docs", order)
        self.assertLess(order.index("/w/p/docs"), order.index("/w/p/docs/ref"))
        argv = boundary.box_arguments({**REACH, **found})
        cover = max(at for at, part in enumerate(argv) if part == "/w/p/state/records")
        self.assertLess(argv.index("/w/p/state"), cover)


def followed(end, links=(), up_from=(), complete=True):
    return {"links": list(links), "up_from": list(up_from), "end": end, "complete": complete}


class WhatGoesThroughThePlace(unittest.TestCase):
    CASES = (
        ("a link that lies in the place", followed("/x", links=["/w/p/l"]), True),
        ("two dots from a folder below the place", followed("/x", up_from=["/w/p/sub"]), True),
        ("not followed to its end", followed("/x", complete=False), True),
        ("two dots from the place itself", followed("/w", up_from=["/w/p"]), False),
        ("a link elsewhere into the place", followed("/w/p/d", links=["/l"]), False),
        ("a plain path in the place", followed("/w/p/d"), False),
        ("a sibling with a longer name", followed("/x", links=["/w/pp/l"]), False),
    )

    def test_each_case(self):
        decide = getattr(refusals, "passes_through", None)
        self.assertIsNotNone(decide)
        for label, found, expected in self.CASES:
            with self.subTest(label):
                self.assertEqual(decide(found, "/w/p"), expected)


class ThePathOutsideTheBox(unittest.TestCase):
    def narrowed(self, path, found, place="/w/p"):
        narrow = getattr(boundary, "host_path", None)
        self.assertIsNotNone(narrow)
        return narrow(path, found, place)

    def test_empty_relative_and_entries_in_or_through_the_place_are_dropped(self):
        found = {
            "/usr/bin": followed("/usr/bin"),
            "/w/p/bin": followed("/w/p/bin"),
            "/into": followed("/w/p/bin", links=["/into"]),
            "/through": followed("/x", links=["/w/p/hop"]),
            "/lost": followed("/lost", complete=False),
            "/opt/bin": followed("/opt/bin"),
        }
        path = "/usr/bin::rel:/w/p/bin:/into:/through:/lost:/opt/bin:."
        self.assertEqual(self.narrowed(path, found), "/usr/bin:/opt/bin")

    def test_when_nothing_is_left_it_is_the_systems_two_folders(self):
        for path in (None, "", "rel:.", "/w/p/bin"):
            with self.subTest(path):
                found = {"/w/p/bin": followed("/w/p/bin")}
                self.assertEqual(self.narrowed(path, found), "/usr/bin:/bin")

    def test_with_no_place_the_absolute_entries_are_kept(self):
        found = {"/w/p/bin": followed("/w/p/bin")}
        self.assertEqual(self.narrowed("rel:/w/p/bin", found, None), "/w/p/bin")


if __name__ == "__main__":
    unittest.main()
