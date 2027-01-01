"""The coding tools' folders in the place, looked at through the real command and the real
boundary: what `execution.tool_folders_changed` says after a command wrote there."""

import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_place = importlib.import_module("rehearsal.real_place")
real_run = importlib.import_module("rehearsal.real_run")
flat = importlib.import_module("rehearsal.receipts").flat

# argv: each one a file to write below the folder the program starts in (the place).
WRITES = """
import os, sys
for name in sys.argv[1:]:
    os.makedirs(os.path.dirname(name) or ".", exist_ok=True)
    with open(name, "w") as stream:
        stream.write("written")
"""

# argv: 1 the folder `.aws` is to lead to.
LINKS_AWS = """
import os, sys
os.symlink(sys.argv[1], ".aws")
"""


class ToolFolders(real_run.RealRun):
    def commit(self, name, text):
        path = os.path.join(self.place, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as stream:
            stream.write(text)
        real_place.commit_everything(self.place, name)

    def ran(self, script, *arguments):
        """The `execution` group of the receipt of a run of `script` that ended by itself."""
        doc = self.document(self.script("writes.py", script), list(arguments))
        code, lines, err = self.run_to_the_end(doc)
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        return flat(self.outcome()["receipt"])["execution"]


class WhatTheReceiptSays(ToolFolders):
    def setUp(self):
        super().setUp()
        self.commit(".gitignore", ".codex/\n")

    def test_writes_under_two_names_are_listed_sorted(self):
        saw = self.ran(WRITES, ".codex/made", "sub/.agents/x")
        self.assertEqual(saw["tool_folders_changed"], [".agents", ".codex"])

    def test_an_ignored_file_is_listed_though_git_sees_no_change(self):
        saw = self.ran(WRITES, ".codex/made")
        self.assertIs(saw["changed_nothing"], True)
        self.assertEqual(saw["tool_folders_changed"], [".codex"])

    def test_a_write_elsewhere_reads_none(self):
        self.assertEqual(self.ran(WRITES, "other.txt")["tool_folders_changed"], "none")

    def test_a_link_out_of_the_place_is_listed_and_its_target_is_not_read(self):
        closed = os.path.join(self.root, "closed")
        os.mkdir(closed, 0)
        self.addCleanup(os.chmod, closed, 0o700)
        self.assertEqual(self.ran(LINKS_AWS, closed)["tool_folders_changed"], [".aws"])

    def test_a_named_pipe_is_listed_and_never_waited_on(self):
        saw = self.ran("import os\nos.makedirs('.codex')\nos.mkfifo('.codex/pipe')\n")
        self.assertEqual(saw["tool_folders_changed"], [".codex"])


class ATrackedLink(ToolFolders):
    def test_a_write_to_its_target_is_listed_under_the_name_that_has_the_link(self):
        self.commit("skills/x", "before")
        os.makedirs(os.path.join(self.place, ".agents", "skills"))
        os.symlink("../../skills/x", os.path.join(self.place, ".agents", "skills", "x"))
        real_place.commit_everything(self.place, "link")
        saw = self.ran(WRITES, "skills/x")
        self.assertEqual(saw["tool_folders_changed"], [".agents"])
