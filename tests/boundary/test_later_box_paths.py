"""What a later box, and Shuttle itself, take from paths an earlier call could write, through the
real command in the real boundary. The paths of a run's boxes are recorded before any executor,
the folders that lead to them cannot be renamed, a path that goes through the place by a link or
`..` is refused where Shuttle would follow it again, and what Shuttle starts outside the box is
not found in the place. The cases of the box's arguments and of the PATH are by value in
tests/by_value/test_held_folders.py. A test whose name starts with `unchanged` pins what the code
did before.
"""

import hashlib
import importlib
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_run = importlib.import_module("rehearsal.real_run")
session_tool = importlib.import_module("rehearsal.session_tool")
real_place = importlib.import_module("rehearsal.real_place")

LEAVES_A_WITNESS = """
import sys
open(sys.argv[1], "w").write("ran")
"""

SAYS_ITS_PATH = """
import os, sys
open(sys.argv[1], "w").write(os.environ["PATH"])
"""

# Tries to move the folder argv 1 away and to put a link to argv 2 in its place.
MOVES_A_FOLDER = """
import json, os, sys
folder, elsewhere, report = sys.argv[1:]
try:
    os.rename(folder, folder + "-moved")
except OSError:
    moved = False
else:
    moved = True
    os.symlink(elsewhere, folder)
json.dump({"moved": moved}, open(report, "w"))
"""


def read(path):
    with open(path) as f:
        return f.read()


def records_in_the_place(case):
    """Make the records folder one folder down in the place, in a folder git ignores."""
    case.records = os.path.join(case.place, "state", "records")
    case.records_folders = [case.records]
    os.makedirs(case.records)
    with open(os.path.join(case.place, ".git", "info", "exclude"), "a") as f:
        f.write("state/\n")


class ThreeCalls(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.root, "home")
        self.make_the_callers_tool_home(real_run.TOOL_DRIVER, self.home)
        self.elsewhere = os.path.join(self.root, "elsewhere")
        os.mkdir(self.elsewhere)

    def the_document(self, instruction_line, closing_line):
        text = (
            "Do the task.\n"
            f"stand-in: first-at-end {instruction_line}\n"
            f"stand-in: closing-at-end {closing_line}\n"
        )
        return self.document_for_a_tool("statement_in_closing_call", text)

    def run_it(self, doc):
        """Run the document to its end; what the closing call wrote to its standard error."""
        code, lines, err = self.run_a_stand_in_tool(doc, session_tool.SCRIPT, {"HOME": self.home})
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        return read(os.path.join(self.records, "r-1.closing-standard-error.kept")).splitlines()

    def replace_tmp(self, visible):
        doc = self.the_document(
            f'mv "$AREA/tmp" "$AREA/tmp-moved" && ln -s {self.elsewhere} "$AREA/tmp"',
            "echo said > /tmp/from-closing && echo WROTE >&2",
        )
        doc["reach"] = {"visible": list(visible)}
        said = self.run_it(doc)
        self.assertIn("WROTE", said)
        self.assertEqual(os.listdir(self.elsewhere), [])

    def test_the_executors_tmp_folder_cannot_be_replaced_for_the_closing_call(self):
        self.replace_tmp([])

    def test_it_cannot_when_the_folder_the_run_area_is_made_in_is_listed_as_visible(self):
        self.replace_tmp([self.temporary])

    def test_a_folder_that_leads_to_a_reference_or_a_visible_folder_cannot_be_renamed(self):
        reference = real_place.write(self.place, "docs/ref", "the reference\n")
        shown = os.path.dirname(real_place.write(self.place, "vendor/shown/file", "the file\n"))
        real_place.commit_everything(self.place)
        doc = self.the_document(
            "mv docs docs-moved; mkdir -p docs && echo other > docs/ref; "
            "mv vendor vendor-moved; mkdir -p vendor/shown && echo other > vendor/shown/file",
            "cat docs/ref vendor/shown/file >&2",
        )
        doc["references"] = [self.reference(reference, b"the reference\n")]
        doc["reach"] = {"visible": [shown]}
        said = self.run_it(doc)
        self.assertEqual(said[-2:], ["the reference", "the file"])

    def test_a_reference_that_is_a_link_in_the_place_does_not_show_a_new_target(self):
        first = os.path.join(self.root, "first-target")
        second = os.path.join(self.root, "second-target")
        for path, text in ((first, "the first\n"), (second, "the second\n")):
            with open(path, "w") as f:
                f.write(text)
        link = os.path.join(self.place, "ref-link")
        os.symlink(first, link)
        real_place.commit_everything(self.place)
        doc = self.the_document(
            f"ln -sfn {second} ref-link",
            'cat ref-link >&2 || echo "NOT SHOWN" >&2',
        )
        doc["references"] = [self.reference(link, b"the first\n")]
        said = self.run_it(doc)
        self.assertEqual(os.readlink(link), second)  # it was retargeted
        self.assertEqual(said[-1], "NOT SHOWN")
        self.assertNotIn("the second", said)

    @staticmethod
    def reference(path, content):
        return {
            "name": "runbook",
            "path": path,
            "hash": hashlib.sha256(content).hexdigest(),
            "size": len(content),
            "hash_source": "caller",
        }


class TheRecordsFolderBelowAFolderOfThePlace(real_run.RealRun):
    def test_the_script_cannot_rename_that_folder_and_the_outcome_is_at_the_callers_path(self):
        records_in_the_place(self)
        state = os.path.dirname(self.records)
        elsewhere = os.path.join(self.root, "elsewhere")
        os.makedirs(os.path.join(elsewhere, "records"))
        report = os.path.join(self.place, "report.json")
        script = self.script("moves.py", MOVES_A_FOLDER)

        code, lines, err = self.run_to_the_end(self.document(script, [state, elsewhere, report]))

        self.assertEqual(json.loads(read(report)), {"moved": False})
        self.assertEqual(os.listdir(os.path.join(elsewhere, "records")), [])
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        self.assertEqual(self.outcome()["receipt"]["ending"]["ending"]["value"], "ended_by_itself")


class APathThatGoesThroughThePlace(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.witness = os.path.join(self.place, "witness")
        self.the_script = self.script("witness.py", LEAVES_A_WITNESS)

    def a_document(self, request_id="r-1", **changed):
        doc = self.document(self.the_script, [self.witness], request_id=request_id)
        doc.update(changed)
        return doc

    def form(self, doc, form):
        proc = self.start(doc, form=form)
        stdout, stderr = proc.communicate(timeout=120)
        return proc.returncode, stdout.splitlines(), stderr

    def refused_records(self, location):
        real_place.commit_everything(self.place)  # so the place is clean, links and all
        doc = self.a_document(records_location=location)
        code, lines, err = self.form(doc, "check")
        self.assertIn("check: refused: records_location_unusable", lines, err)
        self.assertIn(repr(self.records), lines[1])  # the path to name instead
        code, lines, err = self.form(doc, "run")
        self.assertEqual((code, lines), (1, ["r-1", "could_not_start"]))
        self.assertIn(repr(self.records), err)
        self.assertEqual(os.listdir(self.records), [])  # nothing written, the id not spent
        self.assertFalse(os.path.exists(self.witness))

    def test_a_records_location_that_is_a_link_in_the_place_is_refused(self):
        link = os.path.join(self.place, "records-link")
        os.symlink(self.records, link)
        self.refused_records(link)

    def test_a_records_location_outside_the_place_that_leads_through_a_link_in_it_is_refused(self):
        hop = os.path.join(self.place, "hop")
        os.symlink(self.records, hop)
        outside = os.path.join(self.root, "outside-link")
        os.symlink(hop, outside)
        self.refused_records(outside)

    def test_a_records_location_that_leaves_a_folder_of_the_place_by_two_dots_is_refused(self):
        os.mkdir(os.path.join(self.place, "sub"))
        self.refused_records(os.path.join(self.place, "sub", "..", "..", "records"))

    def test_a_visible_folder_that_is_a_link_in_the_place_is_refused(self):
        target = os.path.join(self.root, "shown")
        os.mkdir(target)
        link = os.path.join(self.place, "shown-link")
        os.symlink(target, link)
        real_place.commit_everything(self.place)
        doc = self.a_document()
        doc["reach"]["visible"].append(link)
        _, lines, err = self.form(doc, "check")
        self.assertIn("check: refused: reach_not_valid", lines, err)
        self.assertIn(repr(target), lines[1])
        _, lines, _ = self.form(doc, "run")
        self.assertEqual(lines[-1], "could_not_start")
        self.assertEqual(self.outcome()["receipt"]["ending"]["reason"]["value"], "reach_not_valid")
        self.assertFalse(os.path.exists(self.witness))

    def test_unchanged_records_and_a_visible_folder_in_the_place_with_no_link_or_two_dots_run(self):
        records_in_the_place(self)
        shown = os.path.join(self.place, "shown")
        os.mkdir(shown)
        doc = self.a_document(records_location=self.records)
        doc["reach"]["visible"].append(shown)
        _, lines, err = self.form(doc, "check")
        self.assertEqual([line for line in lines if line.startswith("check: refused")], [], err)
        code, lines, err = self.form(doc, "run")
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        self.assertEqual(read(self.witness), "ran")


class AProgramInThePlaceNamedLikeOneShuttleStarts(real_run.RealRun):
    NAMES = ("git", "mktemp", "sh", "systemctl", "systemd-run", "bwrap")

    def setUp(self):
        super().setUp()
        self.folder = os.path.join(self.place, "ignored-bin")
        self.marker = os.path.join(self.root, "marker")
        os.mkdir(self.folder)
        with open(os.path.join(self.place, ".git", "info", "exclude"), "a") as f:
            f.write("ignored-bin\n")
        for name in self.NAMES:
            path = os.path.join(self.folder, name)
            with open(path, "w") as f:
                f.write(f'#!/bin/sh\necho "$0" >> {self.marker}\nexit 1\n')
            os.chmod(path, 0o755)

    def neither_form_runs_one(self, entries):
        path = os.pathsep.join([*entries, os.environ["PATH"]])
        said = os.path.join(self.place, "path.txt")
        for form, request_id in (("check", "r-check"), ("run", "r-1")):
            with self.subTest(form):
                doc = self.document(
                    self.script("says-path.py", SAYS_ITS_PATH), [said], request_id=request_id
                )
                proc = self.start(doc, variables={"PATH": path}, form=form)
                _, err = proc.communicate(timeout=120)
                self.assertFalse(os.path.exists(self.marker), self.ran())
                self.assertEqual((proc.returncode, err), (0, ""))
        self.assertTrue(os.path.exists(said))
        self.assertEqual(read(said), path)

    def ran(self):
        return read(self.marker) if os.path.exists(self.marker) else ""

    def test_none_is_run_when_its_folder_is_on_the_callers_path(self):
        self.neither_form_runs_one([self.folder])

    def test_none_is_run_when_the_entry_is_relative(self):
        # from the folder the command is started in, and from the place
        self.neither_form_runs_one(
            [os.path.relpath(self.folder, real_run.REPO), os.path.basename(self.folder)]
        )


if __name__ == "__main__":
    unittest.main()
