"""A program in a folder the caller listed under `reach.visible`, through the real command in the
real box: the check accepts it and the run starts it inside the box.

The same program in a folder that is not listed is refused by the check and the run before
anything starts (tests/command/test_refusals.py); here the folder is listed and the program runs.
"""

import importlib
import os
import stat
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_run = importlib.import_module("rehearsal.real_run")

# Writes what only the box can say: it ran, and its own name for the folder it was found in.
WRITES_WHERE_IT_RAN = """import os, sys
open(sys.argv[1], "w").write(os.path.dirname(os.path.abspath(sys.argv[0])))
"""


class AProgramInAListedFolder(real_run.RealRun):
    def program(self):
        folder = os.path.join(self.root, "elsewhere")  # not the support folder, not listed
        os.mkdir(folder)
        path = os.path.join(folder, "the-program")
        with open(path, "w") as f:
            f.write(f"#!{real_run.INTERPRETER}\n{WRITES_WHERE_IT_RAN}")
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        return folder, path

    def document_naming(self, program, listed):
        witness = os.path.join(self.place, "witness.txt")
        doc = self.document("unused", [witness])
        doc["executor"]["settings"] = {"command": program, "arguments": [witness]}
        doc["reach"]["visible"] = [*doc["reach"]["visible"], *listed]
        return doc, witness

    def test_the_folder_listed_makes_the_program_accepted_by_the_check_and_started_by_the_run(self):
        folder, program = self.program()
        doc, witness = self.document_naming(program, [folder])
        checked, _ = self.start(doc, form="check").communicate(timeout=120)
        self.assertEqual(checked.splitlines()[-2], "check: no refusal found")
        code, lines, err = self.run_to_the_end(doc)
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        with open(witness) as f:
            self.assertEqual(f.read(), folder)  # it ran in the box, at its own path

    def test_the_same_document_without_the_listing_is_refused_and_nothing_runs(self):
        _, program = self.program()
        doc, witness = self.document_naming(program, [])
        code, lines, _ = self.run_to_the_end(doc)
        self.assertEqual((code, lines[-1]), (2, "could_not_start"))
        self.assertFalse(os.path.exists(witness))


class AProgramNamedBare(real_run.RealRun):
    def put_program(self, folder, name, says, witness):
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            f.write(f"#!{real_run.INTERPRETER}\nopen({witness!r}, 'w').write({says!r})\n")
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        return path

    def test_is_the_one_found_before_the_gates_though_a_gate_puts_another_earlier_on_path(self):
        # both folders are under the support folder, which the document lists as visible
        earlier, later = (os.path.join(self.support, n) for n in ("earlier", "later"))
        os.mkdir(earlier)
        os.mkdir(later)
        witness = os.path.join(self.place, "witness.txt")
        found = self.put_program(later, "the-program", "found at the check", witness)
        spare = self.put_program(self.support, "spare", "put there by the gate", witness)
        copies = self.script(
            "gate.py", "import shutil, sys\nshutil.copy(sys.argv[1], sys.argv[2])\n"
        )
        doc = self.document("unused")
        doc["executor"]["settings"] = {"command": "the-program", "arguments": []}
        doc["gates"] = [
            {
                "name": "puts-another",
                "command": real_run.INTERPRETER,
                "arguments": [copies, spare, os.path.join(earlier, "the-program")],
                "limit_seconds": 30,
            }
        ]
        path = os.pathsep.join([earlier, later, *real_run.SYSTEM_PATH])
        code, lines, err = self.run_to_the_end(doc, variables={"PATH": path})
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        self.assertTrue(os.path.exists(os.path.join(earlier, "the-program")))  # the gate did it
        with open(witness) as f:
            self.assertEqual(f.read(), "found at the check")
        execution = self.outcome("r-1")["receipt"]["execution"]
        self.assertEqual(execution.get("program_found_at"), {"state": "value", "value": found})
