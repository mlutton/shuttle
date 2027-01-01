"""A published shape cannot change without its version.

`contract/lock.json` holds, for each shape, the hash of the shape at each version it has been
published at (the rule for the hash is in `contract/README.md` and `contract/generate.py`). The
shape the code gives now must hold the hash locked for the version the code now carries; to change
the shape a version is raised and a row for it is added, which the changelog must also name. A row
that was already there is never edited, and a reviewer sees any edit, since the folder is guarded.
"""

import copy
import importlib
import json
import os
import re
import sys
import unittest

from shuttle.core import fixed

CONTRACT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "contract")
sys.path.insert(0, CONTRACT)
generate = importlib.import_module("generate")

# The words each shape's version is written with in the changelog's headings.
CHANGELOG_WORDS = {
    "input": "input",
    "record": "record",
    "request-record": "record",
    "exit-codes": "exit codes",
}


def read(name):
    with open(os.path.join(CONTRACT, name), encoding="utf-8") as f:
        return f.read()


def lock_problems(shapes, lock):
    """What is wrong between the shapes the code gives (name to version and shape) and the lock
    (name to version to hash); empty when the lock holds."""
    problems = []
    for name, (version, shape) in shapes.items():
        locked = lock.get(name, {})
        if str(version) not in locked:
            problems.append(f"{name}: no row for version {version}; add one if the shape is new")
        elif locked[str(version)] != generate.shape_hash(shape):
            problems.append(
                f"{name}: the shape changed and its version {version} did not; raise the version"
            )
        if locked and max(int(v) for v in locked) != version:
            problems.append(f"{name}: the lock has a version other than the one the code carries")
    return problems


def older_description(description, version):
    """The request schema's description as `version` published it. The description is inside the
    locked hash, so a reworded one is dated here."""
    if version >= 4:
        return description
    return description.replace(
        "This is the shape of the current `format_version`.",
        "The version is the document's own `format_version`.",
    )


def _driver_at_version(driver, version):
    properties = driver["properties"]
    settings = properties["settings"]
    kept = {
        name: spec
        for name, spec in settings["properties"].items()
        if fixed.SETTING_ADDED_IN.get(name, version) <= version
    }
    return {**driver, "properties": {**properties, "settings": {**settings, "properties": kept}}}


def older_request_schema(schema, version, field_added_in, executor_added_in):
    """The request schema of `version` as the tables of later additions say it was."""
    properties = {
        name: value
        for name, value in schema["properties"].items()
        if field_added_in.get(name, version) <= version
    }
    drivers = [
        _driver_at_version(driver, version)
        for driver in properties["executor"]["oneOf"]
        if executor_added_in.get(driver["properties"]["name"]["const"], version) <= version
    ]
    properties["executor"] = {**properties["executor"], "oneOf": drivers}
    properties["format_version"] = {"const": version}
    description = older_description(schema["description"], version)
    return {**schema, "description": description, "properties": properties}


def addition_problems(schema, locked, fields, oldest, field_added_in, executor_added_in):
    """What is wrong with the tables of later additions; empty when the tables hold."""
    current = schema[generate.VERSION_KEY]
    problems = []
    for version in range(oldest, current):
        older = older_request_schema(schema, version, field_added_in, executor_added_in)
        if locked.get(str(version)) != generate.shape_hash(older):
            problems.append(
                f"input {version}: the current shape less what is dated after it is not the locked "
                "shape; date each addition, or raise the oldest version"
            )
    for name, added in [*field_added_in.items(), *executor_added_in.items()]:
        if not oldest < added <= current:
            problems.append(
                f"{name}: added in {added}, which is not above {oldest} and at most {current}"
            )
    for name in field_added_in:
        if fields.get(name, (None, None))[1] != "optional":
            problems.append(f"{name}: a dated field must be optional, or raise the oldest version")
    return problems


def changelog_versions(text):
    """The versions each heading of the changelog names, as a set of (words, number)."""
    found = set()
    for heading in re.findall(r"^## (.*)$", text, flags=re.MULTILINE):
        for words, number in re.findall(r"(input|record|exit codes) (\d+)", heading):
            found.add((words, int(number)))
    return found


class TheLock(unittest.TestCase):
    def setUp(self):
        self.shapes = generate.shapes()
        self.lock = json.loads(read("lock.json"))

    def test_each_shape_holds_the_hash_locked_for_its_version(self):
        self.assertEqual(lock_problems(self.shapes, self.lock), [])

    def test_the_lock_names_exactly_the_shapes_there_are(self):
        self.assertEqual(sorted(self.lock), sorted(self.shapes))

    def test_a_changed_shape_with_the_same_version_is_refused(self):
        version, shape = self.shapes["input"]
        changed = {**shape, "properties": {**shape["properties"], "added": {"type": "string"}}}
        problems = lock_problems({**self.shapes, "input": (version, changed)}, self.lock)
        self.assertEqual(len(problems), 1)
        self.assertIn("raise the version", problems[0])

    def test_a_raised_version_needs_its_row_and_then_passes(self):
        version, shape = self.shapes["record"]
        changed = {**shape, "title": "another"}
        problems = lock_problems({**self.shapes, "record": (version + 1, changed)}, self.lock)
        self.assertIn("record: no row for version", problems[0])
        row = {
            **self.lock,
            "record": {**self.lock["record"], str(version + 1): generate.shape_hash(changed)},
        }
        self.assertEqual(lock_problems({**self.shapes, "record": (version + 1, changed)}, row), [])

    def test_the_version_does_not_move_the_hash_and_the_rest_does(self):
        version, shape = self.shapes["exit-codes"]
        self.assertEqual(
            generate.shape_hash({**shape, generate.VERSION_KEY: version + 1}),
            generate.shape_hash(shape),
        )
        self.assertNotEqual(generate.shape_hash({**shape, "codes": []}), generate.shape_hash(shape))

    def test_the_hash_is_of_the_sorted_compact_utf8_text(self):
        text = generate.canonical_text(
            {"b": "é", "a": [1, {"d": 2, "c": 3}], "x-contract-version": 9}
        )
        self.assertEqual(text, '{"a":[1,{"c":3,"d":2}],"b":"é"}')

    def test_each_locked_version_is_in_a_changelog_heading(self):
        named = changelog_versions(read("CHANGELOG.md"))
        for name, versions in self.lock.items():
            for version in versions:
                with self.subTest(shape=name, version=version):
                    self.assertIn((CHANGELOG_WORDS[name], int(version)), named)


class TheTablesOfLaterAdditions(unittest.TestCase):
    """What lets Shuttle accept an older input version: each older shape is the current one less
    what the tables date after it."""

    def test_they_hold_for_the_repository_and_each_way_they_can_be_wrong_is_reported(self):
        self.assertEqual(getattr(fixed, "OLDEST_INPUT_VERSION", None), 2)
        schema = generate.request_schema()
        locked = json.loads(read("lock.json"))["input"]
        fields, drivers = fixed.FIELD_ADDED_IN, fixed.EXECUTOR_ADDED_IN
        current = fixed.INPUT_VERSION

        def problems(schema=schema, table=fixed.REQUEST_FIELDS, fields=fields, drivers=drivers):
            return addition_problems(
                schema, locked, table, fixed.OLDEST_INPUT_VERSION, fields, drivers
            )

        self.assertEqual(problems(), [])

        properties = schema["properties"]
        a_field = {**schema, "properties": {**properties, "added": {"type": "string"}}}
        another = copy.deepcopy(properties["executor"]["oneOf"][0])
        another["properties"]["name"]["const"] = "added"
        choices = [*properties["executor"]["oneOf"], another]
        a_driver = {**schema, "properties": {**properties, "executor": {"oneOf": choices}}}
        required = {**fixed.REQUEST_FIELDS, "ticket": ("ticket", "always")}
        not_the_lock = "is not the locked shape"
        cases = [
            ("a field with no row", {"schema": a_field}, not_the_lock),
            ("a driver with no row", {"schema": a_driver}, not_the_lock),
            ("a removed row", {"fields": {}}, not_the_lock),
            (
                "a row dated above the current version",
                {"schema": a_driver, "drivers": {"added": current + 1}},
                "added: added in",
            ),
            (
                "a row dated at the oldest version",
                {"fields": {**fields, "thread": fixed.OLDEST_INPUT_VERSION}},
                "thread: added in",
            ),
            ("a dated field that is required", {"table": required}, "must be optional"),
        ]
        for label, stand_in, said in cases:
            with self.subTest(label):
                self.assertTrue(
                    any(said in problem for problem in problems(**stand_in)), problems(**stand_in)
                )


class TheReadme(unittest.TestCase):
    def test_it_tells_a_caller_where_everything_is_and_how_the_versions_move(self):
        text = read("README.md")
        for needle in (
            "request.schema.json",
            "outcome.schema.json",
            "request-record.schema.json",
            "exit-codes.json",
            "lock.json",
            "CHANGELOG.md",
            "samples/",
            "fingerprint_after",
            "refs/shuttle/freeze/<request id>",
            "asked_for_a_human",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_every_file_in_the_folder_is_one_the_readme_names_or_a_sample(self):
        text = read("README.md")
        for name in os.listdir(CONTRACT):
            if name in ("README.md", "samples", "__pycache__"):
                continue
            with self.subTest(file=name):
                self.assertIn(name, text)


if __name__ == "__main__":
    unittest.main()
