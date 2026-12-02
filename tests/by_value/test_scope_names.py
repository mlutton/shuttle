"""By value: the names of the scopes a run makes. Each carries a part that is the run's own, so
no two runs, and no check of the same document, ask systemd for the same name.

The part is the id of the run's request record, which a later command reads back from the record.
The real boundary's side of this (two runs at once, a unit of an old name held by something else,
a check during a run's gates) is in tests/boundary/test_scope_names.py.
"""

import fnmatch
import importlib
import io
import json
import os
import re
import sys
import typing
import unittest

from shuttle.core import boundary, fixed, scope_names
from shuttle.shell import check_form

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")

GATE = {"name": "quota", "command": "gate", "arguments": [], "limit_seconds": 5}
A_PART = "0123456789abcdef0123456789abcdef"
# What systemd takes in a unit name's first part: ASCII letters, digits and ":-_.\" (not more than
# 255 characters with the suffix).
UNIT_NAME = re.compile(r"[A-Za-z0-9:_.\\-]+")


def name_of(kind, request_id, run_part):
    """The name of one kind of scope; a gate also needs its place in the list."""
    return scope_names.scope_name(kind, request_id, run_part, 99 if kind == "gate" else None)


def units_started(world):
    """The unit names asked of the scope tool, from the processes and the freeze."""
    commands = [args[0] for args, _ in world.calls("processes.start")]
    commands += [args[0] for args, _ in world.calls("git.freeze")]
    return [
        part[len("--unit=") :]
        for command in commands
        for part in command
        if part.startswith("--unit=")
    ]


def another_place(world, records, place):
    """The document the scene holds, moved to another records folder and place."""
    doc = json.loads(world.text_of(scenes.DOCUMENT))
    doc["records_location"], doc["place"] = records, place
    world.make_folder(records)
    world.make_place(place, {"README": "the place\n"})
    world.put_file(scenes.DOCUMENT, json.dumps(doc))


class TheNamesAreMadeOfTheRequestAndTheRunsPart(unittest.TestCase):
    def test_each_kind_of_scope_has_the_name_it_has_always_had(self):
        """A pin: the names are an interface (a person lists units by them, and the sweep of an
        older run's areas finds scopes by them), so each kind's string is written out here."""
        names = {
            "executor": scope_names.scope_name("executor", "r-1", "p"),
            "gate": scope_names.scope_name("gate", "r-1", "p", 2),
            "freeze": scope_names.scope_name("freeze", "r-1", "p"),
            "setup_freeze": scope_names.scope_name("setup_freeze", "r-1", "p"),
            "setup": scope_names.scope_name("setup", "r-1", "p"),
            "closing": scope_names.scope_name("closing", "r-1", "p"),
        }
        self.assertEqual(
            names,
            {
                "executor": "shuttle-run-r-1-p",
                "gate": "shuttle-gate-r-1-p-2",
                "freeze": "shuttle-freeze-r-1-p",
                "setup_freeze": "shuttle-freeze-r-1-p-setup",
                "setup": "shuttle-setup-r-1-p",
                "closing": "shuttle-closing-r-1-p",
            },
        )
        self.assertEqual(set(names), set(scope_names.KINDS))

    def test_the_kinds_are_the_members_of_the_scope_kind_type_in_its_order(self):
        self.assertEqual(scope_names.KINDS, typing.get_args(scope_names.ScopeKind))

    def test_a_gate_is_named_for_its_place_in_the_list_and_no_other_kind_takes_one(self):
        self.assertEqual(scope_names.scope_name("gate", "r", "p", 0), "shuttle-gate-r-p-0")
        self.assertEqual(scope_names.scope_name("gate", "r", "p", 12), "shuttle-gate-r-p-12")
        for kind in scope_names.KINDS:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                if kind == "gate":
                    scope_names.scope_name(kind, "r", "p")
                else:
                    scope_names.scope_name(kind, "r", "p", 0)

    def test_a_kind_that_is_not_in_the_closed_set_is_refused(self):
        for kind in ("", "run", "Gate", "executor ", None, 3):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                scope_names.scope_name(kind, "r", "p")  # type: ignore[arg-type]

    def test_every_kind_takes_the_part_and_puts_it_in_the_name(self):
        """Over the closed set, not a list: a kind added to it that leaves the part out fails
        here, so a scope leaked under a name without a part cannot go unseen by the real tests,
        which look only at units that carry a part."""
        self.assertGreaterEqual(len(scope_names.KINDS), 6)
        for kind in scope_names.KINDS:
            with self.subTest(kind=kind):
                self.assertIn(A_PART, name_of(kind, "x-id", A_PART))
                self.assertIn("x-id", name_of(kind, "x-id", A_PART))

    def test_unchanged_the_names_of_one_run_are_all_different(self):
        """Every kind, and two places for a gate, make another name: two scopes of one run never
        ask the manager for the same one."""
        names = [name_of(kind, "r-1", A_PART) for kind in scope_names.KINDS]
        names.append(scope_names.scope_name("gate", "r-1", A_PART, 0))
        self.assertEqual(len(set(names)), len(names))

    def test_every_request_id_the_code_accepts_makes_a_valid_unit_name_within_the_length(self):
        longest = fixed.ID_CHARACTERS * 2
        for request_id in (*fixed.ID_CHARACTERS, longest[:64]):
            for kind in scope_names.KINDS:
                name = name_of(kind, request_id, A_PART)
                with self.subTest(name=name):
                    self.assertRegex(boundary.unit_of(name), UNIT_NAME)
                    self.assertLessEqual(len(boundary.unit_of(name)), 255)

    def test_every_name_of_every_kind_is_found_by_the_pattern_for_its_run_and_by_no_other(self):
        other = "fedcba9876543210fedcba9876543210"
        pattern = scope_names.unit_pattern(A_PART)
        for request_id in (*fixed.ID_CHARACTERS, "inj-1"):
            for kind in scope_names.KINDS:
                with self.subTest(kind=kind, request_id=request_id):
                    mine = boundary.unit_of(name_of(kind, request_id, A_PART))
                    theirs = boundary.unit_of(name_of(kind, request_id, other))
                    self.assertTrue(fnmatch.fnmatchcase(mine, pattern), mine)
                    self.assertFalse(fnmatch.fnmatchcase(theirs, pattern), theirs)

    def test_the_pattern_holds_no_character_special_to_the_manager_but_the_stars(self):
        pattern = scope_names.unit_pattern(A_PART)
        self.assertEqual(pattern, f"shuttle-*-{A_PART}*")
        self.assertEqual(set(pattern) & set("?[]\\"), set())

    def test_the_runs_part_is_read_back_from_its_request_record(self):
        record = {"header": {"record_id": A_PART, "request_id": "r-1"}, "input": "{}"}
        self.assertEqual(boundary.run_part_of(record), A_PART)
        for bad in ({}, {"header": []}, {"header": {"record_id": 3}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError if bad else KeyError):
                boundary.run_part_of(bad)


class ARunsScopes(unittest.TestCase):
    def a_run(self):
        world = scenes.scene(scenes.document(gates=[GATE]))
        world.program("gate")
        scenes.run_in(world)
        return world

    def test_all_three_kinds_carry_the_part_the_request_record_holds(self):
        world = self.a_run()
        part = scenes.run_part(world)
        names = units_started(world)
        self.assertEqual(
            sorted(names),
            sorted(
                [
                    scope_names.scope_name("gate", "inj-1", part, 0),
                    scope_names.scope_name("executor", "inj-1", part),
                    scope_names.scope_name("freeze", "inj-1", part),
                ]
            ),
        )

    def test_the_run_leaves_no_unit_of_its_own(self):
        self.assertEqual(self.a_run().units, {})

    def test_two_runs_of_one_request_id_in_two_records_locations_share_no_name(self):
        world = self.a_run()
        another_place(world, "/records-2", "/place-2")
        scenes.run_in(world)
        every = units_started(world)
        self.assertEqual(len(every), 6)
        self.assertEqual(len(set(every)), 6)


class ACheckOfTheSameDocument(unittest.TestCase):
    def test_makes_gate_scopes_that_a_run_of_the_document_does_not(self):
        doc = scenes.document(gates=[GATE])
        world = scenes.scene(doc)
        world.program("gate")
        scenes.run_in(world)
        run_names = set(units_started(world))
        world.log.clear()
        world.put_file(scenes.DOCUMENT, json.dumps({**doc, "request_id": "inj-1"}))
        another_place(world, "/records-2", "/place-2")
        check_form.check(
            scenes.DOCUMENT, io.StringIO(), io.StringIO(), world.operations, world.scopes_for
        )
        checked = units_started(world)
        self.assertEqual(len(checked), 1)
        self.assertTrue(checked[0].startswith("shuttle-gate-inj-1-"))
        self.assertNotIn(checked[0], run_names)
        self.assertEqual(world.units, {})


if __name__ == "__main__":
    unittest.main()
