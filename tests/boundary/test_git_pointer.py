"""The place's `.git` in the real box: it names the repository, so the executor cannot change it.

In a linked working copy `.git` is a file, and it is in the place, which the executor can write.
The box makes it read-only: it cannot be written, removed or renamed, nor another file renamed
over it, and the closing freeze's commit is in the caller's repository.
"""

import importlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_run = importlib.import_module("rehearsal.real_run")
real_place = importlib.import_module("rehearsal.real_place")
flat = importlib.import_module("rehearsal.receipts").flat

# Tries each way of changing the name `.git` in the place (argv 1) and says which were allowed.
CHANGES_DOT_GIT = """
import json, os, sys
place = sys.argv[1]
name = os.path.join(place, ".git")
other = os.path.join(place, "other")
open(other, "w").write("gitdir: /nowhere\\n")
def allowed(attempt):
    try:
        attempt()
    except OSError:
        return False
    return True
seen = {
    "write": allowed(lambda: open(name, "a").write("more\\n")),
    "rename over": allowed(lambda: os.replace(other, name)),
    "rename": allowed(lambda: os.rename(name, os.path.join(place, "moved"))),
    "unlink": allowed(lambda: os.unlink(name)),
}
json.dump(seen, open(os.path.join(place, "seen.json"), "w"))
"""


class TheGitPointer(real_run.RealRun):
    def test_the_pointer_file_cannot_be_changed_and_the_freeze_commit_is_the_callers(self):
        origin = os.path.join(self.root, "callers-repo")
        real_place.make_checkout(origin)
        place = os.path.join(self.root, "linked-place")
        real_place.make_linked_checkout(origin, place)
        pointer = os.path.join(place, ".git")
        with open(pointer, "rb") as f:
            before = f.read()
        doc = self.document(self.script("changes-dot-git.py", CHANGES_DOT_GIT), [place])
        doc["place"] = place

        code, lines, err = self.run_to_the_end(doc)

        with open(os.path.join(place, "seen.json")) as f:
            seen = json.load(f)
        self.assertEqual(
            seen, {"write": False, "rename over": False, "rename": False, "unlink": False}
        )
        with open(pointer, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        execution = flat(self.outcome()["receipt"])["execution"]
        self.assertEqual(
            real_place.git(origin, "rev-parse", execution["closing_reference"]),
            execution["fingerprint_after"],
        )
