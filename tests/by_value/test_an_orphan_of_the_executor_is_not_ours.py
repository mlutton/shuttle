"""The condition the anomaly `child_not_started_by_the_scope_module` rests on to name no command
line the executor chose: an orphan of the executor is never reparented to Shuttle's process. Two
facts hold it, and this test fails if either goes: the executor runs inside bubblewrap's own
process space (`--unshare-pid`), where an orphan goes to bubblewrap's init and not outside; and
no code of Shuttle makes its process a child subreaper (the call that would send orphans to it).
"""

import ast
import os
import unittest

from shuttle.core import boundary

PACKAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "shuttle")
REACH: boundary.Reach = {
    "place": "/work/place",
    "area": "/scratch/area",
    "home": "/scratch/area/home",
    "tmp": "/scratch/area/tmp",
    "references": [],
    "visible": [],
    "git_folders": [],
    "place_writable": True,
    "resolver": None,
    "records": "/records",
    "strict_box": False,
}


class OrphansOfTheExecutor(unittest.TestCase):
    def test_the_executor_runs_in_its_own_process_space(self):
        argv = boundary.launch_argv("n", 1, ["t"], [], REACH, 3)
        self.assertIn("--unshare-pid", argv)

    def test_nothing_makes_the_process_a_child_subreaper(self):
        for name, word in words_of_the_package():
            for banned in ("subreaper", "prctl"):
                self.assertNotIn(banned, word.lower(), f"{name} uses {word}")


def words_of_the_package():
    """(file, word) for every word the code of the package uses, docstrings left out."""
    for where, _, names in os.walk(PACKAGE):
        for name in [n for n in names if n.endswith(".py")]:
            yield from ((name, word) for word in words_of(os.path.join(where, name)))


def words_of(path):
    with open(path) as f:
        return list(used_words(ast.parse(f.read())))


def docstring_ids(tree):
    holders = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    return {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, holders)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }


def used_words(tree):
    """The names, attributes, imports and strings of a module, its docstrings left out."""
    docstrings = docstring_ids(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            yield node.id
        elif isinstance(node, ast.Attribute):
            yield node.attr
        elif isinstance(node, ast.alias):
            yield node.name
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
        ):
            yield node.value


if __name__ == "__main__":
    unittest.main()
