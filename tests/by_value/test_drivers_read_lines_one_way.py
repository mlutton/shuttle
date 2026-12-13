"""No driver reads a line of a tool's output with its own call to `json.loads`: they all read
through `shuttle.core.line_reader`, where the limits on a line are named once.

This is a file of its own and does not import the reader, so that it fails by assertion, not by a
missing module, on a tree that has no reader.
"""

import ast
import os
import unittest

import shuttle.core.drivers as drivers_package

FOLDER = os.path.dirname(drivers_package.__file__)
READS = ("loads", "load")


def calls_to_the_json_readers(source):
    """The line numbers of each call that reads JSON text, in any import form: `json.loads`,
    `import json as j; j.loads`, `from json import loads`, `from json import loads as read`."""
    tree = ast.parse(source)
    modules, functions = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {a.asname or a.name for a in node.names if a.name == "json"}
        elif isinstance(node, ast.ImportFrom) and node.module == "json":
            functions |= {a.asname or a.name for a in node.names if a.name in READS}
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        call = node.func
        by_module = (
            isinstance(call, ast.Attribute)
            and call.attr in READS
            and isinstance(call.value, ast.Name)
            and call.value.id in modules
        )
        by_name = isinstance(call, ast.Name) and call.id in functions
        if by_module or by_name:
            found.append(node.lineno)
    return found


class TheRuleFindsTheCalls(unittest.TestCase):
    def test_each_import_form_is_found(self):
        for source in (
            "import json\njson.loads(x)\n",
            "import json\njson.load(f)\n",
            "import json as j\nj.loads(x)\n",
            "from json import loads\nloads(x)\n",
            "from json import loads as read\nread(x)\n",
        ):
            with self.subTest(source=source):
                self.assertEqual(len(calls_to_the_json_readers(source)), 1)

    def test_writing_json_and_another_loads_are_not(self):
        for source in (
            "import json\njson.dumps(x)\n",
            "import pickle\npickle.loads(x)\n",
            "def loads(x):\n    return x\nloads(1)\n",
        ):
            with self.subTest(source=source):
                self.assertEqual(calls_to_the_json_readers(source), [])


class TheDrivers(unittest.TestCase):
    def test_none_calls_json_loads_or_json_load(self):
        names = sorted(n for n in os.listdir(FOLDER) if n.endswith(".py"))
        self.assertIn("codex.py", names)
        for name in names:
            with self.subTest(name), open(os.path.join(FOLDER, name), encoding="utf-8") as f:
                self.assertEqual(calls_to_the_json_readers(f.read()), [], "read via line_reader")
