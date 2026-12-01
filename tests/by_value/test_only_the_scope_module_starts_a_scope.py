"""Only the scope module can start a scoped process or freeze a folder, because nothing else holds
the means to.

The means are `ScopeMeans.start_process` and `ScopeMeans.freeze_folder` (`shuttle.core.shapes`).
They are not in the world's `Operations`, which the rest of the shell receives: the record has no
field for either, so there is nothing to read, by position, by name or as text. The command line
(`shuttle/shell/cli.py`) is handed them with the world and hands them, once, to
`scoped_run.scopes_for`; the shell gets from it a function that makes a run's `Scopes`, and only
`Scopes` holds the means. This test holds the three things that keep it so:

1. The shape. Every record of the world is a frozen dataclass with slots, so it cannot be
   indexed, iterated, unpacked or matched by position; no field of one is named for, or typed
   as, a means; and the real world and the simulated one hold neither at run time.
2. One import rule, read from the source with `ast`. Outside `shuttle/world/`, a file under
   `shuttle/` imports no module of `shuttle.world` (the ones that hold the means are
   `shuttle.world.processes`, `.git` and `.real`), except that `shuttle/shell/cli.py` imports
   `real` by the one statement `from shuttle.world import real`, and uses `real` only as
   `real.start` and the `means` it is handed only as an argument of `scopes_for`; and no file
   outside `shuttle/world/` imports `subprocess`. "Imports" means an import statement in any
   form, or text that is exactly a module's name (`importlib.import_module("subprocess")`,
   `__import__("shuttle.world.git")`).
3. A table of attempts. Each row is a form that got through the earlier attempt's check or that
   it refused wrongly, with what must now stop it (the import rule, the type checker, or an
   error at run time) or let it through, and the known gaps with their reasons.

The known gaps, each a row that this rule lets through (a row closed by another guard says so):
- a module's name made from pieces (`__import__("sub" + "process")`), which the allow-lists of
  `test_rules.py` refuse in the core and the shell, as they refuse `importlib`, `sys` and `gc`
  (a name written out whole, as in `sys.modules["shuttle.world.processes"]`, is refused here);
- a deliberate reach into the scope module's private attribute, or into the closure of the
  function `scopes_for` made, from a file that holds a `Scopes` or that function;
- a field added to a world record that starts a process under another name and another type,
  and anything added to a file under `shuttle/world/` or to the scope module, which are trusted
  and read in review;
- everything outside `shuttle/`: `checks/` and the tests start processes.

`problems` is the checking logic: a path and its source in, a list of problems out. These tests
start no process and write only a temporary folder. The rows marked for the type checker are run through mypy by
`TheTypeChecker`, in this file, in process.
"""

import ast
import collections.abc
import copy
import dataclasses
import functools
import importlib
import itertools
import os
import re
import sys
import tempfile
import unittest
from typing import Any

from mypy import api as mypy_api

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tests"))
rules = importlib.import_module("by_value.test_rules")
simulated = importlib.import_module("rehearsal.simulated_world")

from shuttle.core import shapes  # noqa: E402
from shuttle.world import real  # noqa: E402

WORLD_FOLDER = "shuttle/world/"
COMMAND_LINE = "shuttle/shell/cli.py"
THE_ONE_IMPORT = ("shuttle.world", "real")  # `from shuttle.world import real`, nothing else
MEANS_OF_A_SCOPE = ("start_process", "freeze_folder")
NAMES_OF_THE_MEANS = frozenset({"start", "freeze", *MEANS_OF_A_SCOPE})
A_MODULE_NAME = re.compile(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*")


def refused_module(name):
    """Why a module of this name, or text that is exactly such a name, may not be reached from a
    file outside `shuttle/world/`; None when it may."""
    if name == "subprocess" or name.startswith("subprocess."):
        return "subprocess is imported only under shuttle/world/"
    if name == "shuttle.world" or name.startswith("shuttle.world."):
        return (
            f"{name} is a world module: only shuttle/world/ may reach it, and "
            "shuttle/shell/cli.py only by `from shuttle.world import real`; the means to start "
            "a scope are held by the world's own modules and handed to the scope module once"
        )
    return None


def _is_the_one_import(node):
    return (
        isinstance(node, ast.ImportFrom)
        and node.level == 0
        and (node.module, [(a.name, a.asname) for a in node.names])
        == (THE_ONE_IMPORT[0], [("real", None)])
    )


def _command_line_problems(tree):
    """`real` is used only as `real.start`, and the `means` main is handed only as an argument of
    `scopes_for`: nothing else in the command line can reach or pass on the means."""
    problems = []
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Name) or not isinstance(node.ctx, ast.Load):
            continue
        parent = parents.get(node)
        if node.id == "real" and not (isinstance(parent, ast.Attribute) and parent.attr == "start"):
            problems.append(
                f"{COMMAND_LINE} line {node.lineno} uses `real` other than as `real.start`"
            )
        if node.id == "means" and not (
            isinstance(parent, ast.Call)
            and node in parent.args
            and isinstance(parent.func, ast.Attribute)
            and parent.func.attr == "scopes_for"
        ):
            problems.append(
                f"{COMMAND_LINE} line {node.lineno} uses `means` other than as an argument of "
                "`scopes_for`"
            )
    return problems


def problems(path, source):
    """What is wrong with one file of the package: `path` as "shuttle/shell/run.py"."""
    if path.startswith(WORLD_FOLDER) or not path.startswith("shuttle/"):
        return []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [f"{path} does not parse, so nothing could be checked: fix the syntax"]
    found = []
    relative = path.removeprefix("shuttle/")
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import | ast.ImportFrom):
            if path == COMMAND_LINE and _is_the_one_import(node):
                continue
            names = rules._targets(node, relative)
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and A_MODULE_NAME.fullmatch(node.value)
        ):
            names = [node.value]
        found += [
            f"{path} line {node.lineno}: {why}"
            for name in names
            if (why := refused_module(name)) is not None
        ]
    if path == COMMAND_LINE:
        found += _command_line_problems(tree)
    return found


def sources():
    """Every file under shuttle/, by its path from the repository's root with "/"."""
    found = {}
    for where, _, files in os.walk(os.path.join(ROOT, "shuttle")):
        for name in (n for n in files if n.endswith(".py")):
            full = os.path.join(where, name)
            with open(full, encoding="utf-8") as f:
                found[os.path.relpath(full, ROOT).replace(os.sep, "/")] = f.read()
    return found


SITE = "shuttle/shell/planted.py"
CORE = "shuttle/core/planted.py"
ENTRY = "shuttle/__main__.py"
SCOPE_MODULE = "shuttle/shell/scoped_run.py"
IN_THE_WORLD = "shuttle/world/boundary.py"

# ---- Rows of imports and uses, judged by `problems`.
# (label, path, source, verdict, also_refused_by_test_rules, note)
# verdict: "refused", "allowed" or "known gap" (let through, and the note says why). The fifth
# column says whether `test_rules.check_module` also refuses the source (the allow-lists and the
# bans on `importlib` and `__import__` of the core and the shell), so a row says who catches it.
REFUSED, ALLOWED, GAP = "refused", "allowed", "known gap"
IMPORT_ROWS = (
    # D1: the command line imports what holds the means
    (
        "cli: from world.processes import start, aliased",
        COMMAND_LINE,
        "from shuttle.world.processes import start as go\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: from world.git import freeze, aliased",
        COMMAND_LINE,
        "from shuttle.world.git import freeze as fz\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: import the processes module, aliased",
        COMMAND_LINE,
        "import shuttle.world.processes as wp\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: from world import processes",
        COMMAND_LINE,
        "from shuttle.world import processes\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: from world import git",
        COMMAND_LINE,
        "from shuttle.world import git\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: from world.real import the means",
        COMMAND_LINE,
        "from shuttle.world.real import MEANS\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: real imported by a plain import",
        COMMAND_LINE,
        "import shuttle.world.real\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: real imported under another name",
        COMMAND_LINE,
        "from shuttle.world import real as r\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: the whole world package",
        COMMAND_LINE,
        "from shuttle import world\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: a star import of the world",
        COMMAND_LINE,
        "from shuttle.world import *\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: real's constant read by position",
        COMMAND_LINE,
        "from shuttle.world import real\n\n\ndef g(a, e, r):\n    return real.OPERATIONS[1].start(a, e, r)\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: real's constant unpacked",
        COMMAND_LINE,
        "from shuttle.world import real\n\n\ndef g(a, e, r):\n    _, p, *_ = real.OPERATIONS\n    return p.start(a, e, r)\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: the means read off real",
        COMMAND_LINE,
        "from shuttle.world import real\n\n\ndef g(a, e, r):\n    return real.MEANS.start_process(a, e, r)\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: real kept under another name",
        COMMAND_LINE,
        "from shuttle.world import real\n\nr = real\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: the means kept",
        COMMAND_LINE,
        "def main(argv, world, means):\n    kept = means\n    return kept\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: the means passed to something else",
        COMMAND_LINE,
        "def main(argv, world, means):\n    return other(world, means)\n",
        REFUSED,
        False,
        "",
    ),
    (
        "cli: the means read",
        COMMAND_LINE,
        "def main(argv, world, means):\n    return means.start_process(argv, {})\n",
        REFUSED,
        False,
        "",
    ),
    # the same imports from any other file
    (
        "shell: from world.processes import start",
        SITE,
        "from shuttle.world.processes import start\n",
        REFUSED,
        True,
        "",
    ),
    (
        "shell: from world.git import freeze, aliased",
        SITE,
        "from shuttle.world.git import freeze as fz\n",
        REFUSED,
        True,
        "",
    ),
    (
        "shell: import the processes module, aliased",
        SITE,
        "import shuttle.world.processes as wp\n",
        REFUSED,
        True,
        "",
    ),
    (
        "shell: from world import processes",
        SITE,
        "from shuttle.world import processes\n",
        REFUSED,
        True,
        "",
    ),
    (
        "shell: relative import of the processes module",
        SITE,
        "from ..world import processes\n",
        REFUSED,
        True,
        "",
    ),
    (
        "shell: relative import from the git module",
        SITE,
        "from ..world.git import freeze\n",
        REFUSED,
        True,
        "",
    ),
    (
        "shell: the means from real",
        SITE,
        "from shuttle.world.real import MEANS\n",
        REFUSED,
        True,
        "",
    ),
    ("shell: real itself", SITE, "from shuttle.world import real\n", REFUSED, True, ""),
    ("shell: the world package", SITE, "from shuttle import world\n", REFUSED, True, ""),
    (
        "core: from world.processes import start",
        CORE,
        "from shuttle.world.processes import start\n",
        REFUSED,
        True,
        "",
    ),
    (
        "root: the entry file imports the processes module",
        ENTRY,
        "from shuttle.world import processes\n",
        REFUSED,
        True,
        "",
    ),
    # subprocess, in every form
    ("shell: import subprocess", SITE, "import subprocess\n", REFUSED, True, ""),
    ("shell: import subprocess, aliased", SITE, "import subprocess as sp\n", REFUSED, True, ""),
    (
        "shell: from subprocess import Popen",
        SITE,
        "from subprocess import Popen\n",
        REFUSED,
        True,
        "",
    ),
    (
        "shell: from subprocess import everything",
        SITE,
        "from subprocess import *\n",
        REFUSED,
        True,
        "",
    ),
    (
        "shell: importlib with the fixed name",
        SITE,
        "import importlib\n\nsp = importlib.import_module('subprocess')\n",
        REFUSED,
        True,
        "",
    ),
    (
        "shell: import_module with the fixed name",
        SITE,
        "from importlib import import_module\n\nsp = import_module('subprocess')\n",
        REFUSED,
        True,
        "",
    ),
    (
        "shell: __import__ with the fixed name",
        SITE,
        "sp = __import__('subprocess')\n",
        REFUSED,
        True,
        "",
    ),
    (
        "shell: __import__ of the processes module, read at once",
        SITE,
        "start = __import__('shuttle.world.processes').world.processes.start\n",
        REFUSED,
        True,
        "",
    ),
    (
        "shell: __import__ of the git module",
        SITE,
        "fz = __import__('shuttle.world.git').world.git.freeze\n",
        REFUSED,
        True,
        "",
    ),
    (
        "shell: importlib with the world package's name",
        SITE,
        "import importlib\n\nw = importlib.import_module('shuttle.world')\n",
        REFUSED,
        True,
        "",
    ),
    ("core: import subprocess", CORE, "import subprocess\n", REFUSED, True, ""),
    ("root: the entry file imports subprocess", ENTRY, "import subprocess\n", REFUSED, True, ""),
    (
        "shell: the name kept in a variable, used in a call",
        SITE,
        "NAME = 'subprocess'\n",
        REFUSED,
        False,
        "the text is the module's whole name, wherever it is used",
    ),
    # allowed: what the false refusals of the earlier attempt hit, and what stays
    (
        "a start index for enumerate",
        SITE,
        "def f(xs):\n    return list(enumerate(xs, start=1))\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "a record with a start field",
        SITE,
        "def f(Span, t):\n    return Span(start=t, end=t)\n",
        ALLOWED,
        False,
        "",
    ),
    ("a field read named start", SITE, "def f(span):\n    return span.start\n", ALLOWED, False, ""),
    (
        "a regular expression match's start",
        SITE,
        "import re\n\n\ndef f(t):\n    m = re.search('a', t)\n    return m.start() if m else 0\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "a local named git",
        SITE,
        "def f(found):\n    git = found\n    return git\n",
        ALLOWED,
        False,
        "",
    ),
    ("a key named git", SITE, "def f(kinds):\n    return kinds['git']\n", ALLOWED, False, ""),
    (
        "a parameter named processes",
        SITE,
        "def f(processes: list[int]):\n    return len(processes)\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "a call with a keyword freeze",
        SITE,
        "def f(run):\n    return run(freeze=True)\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "an ordinary wait",
        SITE,
        "def f(world, process):\n    return world.processes.wait(process, 5.0)\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "an ordinary poll",
        SITE,
        "def f(world, process):\n    return world.processes.poll(process)\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "reading a report",
        SITE,
        "def f(world, process):\n    return world.processes.read_report(process)\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "opening a report and finding a program",
        SITE,
        "def f(world):\n    return world.processes.open_report(), world.processes.find_program('git')\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "looking at a place with git",
        SITE,
        "def f(world, place, env):\n    return world.git.look_at_place(place, env), world.git.ref_tips(place, env)\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "a module whose name only mentions the world",
        SITE,
        "'''The shuttle.world folder holds the real operations.'''\n",
        ALLOWED,
        False,
        "a text that is more than a module's name",
    ),
    (
        "the scope module starts with the means it was given",
        SCOPE_MODULE,
        "class S:\n    def go(self, argv, env):\n        return self._means.start_process(argv, env)\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "the command line imports real, and calls real.start",
        COMMAND_LINE,
        "from shuttle.world import real\n\n\ndef entry():\n    real.start(main)\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "the command line hands the means to scopes_for",
        COMMAND_LINE,
        "def main(argv, world, means):\n    scopes_for = scoped_run.scopes_for(world, means)\n    return scopes_for\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "the world folder imports subprocess",
        IN_THE_WORLD,
        "import subprocess\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "the world folder imports the processes module",
        "shuttle/world/real.py",
        "from shuttle.world.processes import start\nfrom shuttle.world import git\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "a world module names subprocess as text",
        IN_THE_WORLD,
        "sp = __import__('subprocess')\n",
        ALLOWED,
        False,
        "",
    ),
    # known gaps: let through by this rule, each with its reason
    (
        "a module name built from pieces",
        SITE,
        "sp = __import__('sub' + 'process')\n",
        GAP,
        True,
        "the name is not text in the source; the allow-lists of test_rules.py refuse `__import__` and `importlib` in the core and the shell",
    ),
    (
        "importlib with a name built at run time",
        SITE,
        "import importlib\n\n\ndef f(name):\n    return importlib.import_module('shuttle.world.' + name)\n",
        GAP,
        True,
        "the name is not text in the source; test_rules.py refuses `importlib` in the core and the shell",
    ),
    (
        "sys.modules indexed by the processes module's name",
        SITE,
        "import sys\n\nstart = sys.modules['shuttle.world.processes'].start\n",
        REFUSED,
        True,
        "the name is exact text; test_rules.py also refuses `sys` in the core and the shell",
    ),
    (
        "the scope module's private attribute read",
        SITE,
        "def f(state, argv, env):\n    return state['scopes']._means.start_process(argv, env)\n",
        GAP,
        False,
        "Python has no private attribute: a file that holds a `Scopes` can read it; a deliberate reach, read in review",
    ),
    (
        "the closure of scopes_for read",
        SITE,
        "def f(scopes_for, argv, env):\n    return scopes_for.__closure__[1].cell_contents.start_process(argv, env)\n",
        GAP,
        False,
        "a deliberate reach into the function the scope module made; no rule that reads source sees an attribute of a function",
    ),
    (
        "a helper added to the scope module that starts",
        SCOPE_MODULE,
        "class S:\n    def starts(self, argv):\n        return self._means.start_process(argv, {})\n",
        GAP,
        False,
        "the scope module is trusted and read in review",
    ),
    (
        "a world module that reaches the processes module",
        IN_THE_WORLD,
        "from shuttle.world.processes import start\n",
        GAP,
        False,
        "the world folder is trusted and read in review",
    ),
    (
        "a script under checks/ imports subprocess",
        "checks/anything.py",
        "import subprocess\n",
        GAP,
        False,
        "only shuttle/ is read: the scripts under checks/ and the tests start processes by design",
    ),
)

# ---- Rows of forms at a site that is handed the world, judged at run time and by mypy.
# (label, body, mypy, at_run_time, note)
# `body` is the body of a function of (world, argv, env, report); `mypy` is whether the type
# checker reports an error in it; `at_run_time` is the error the form raises on the real world
# and on the simulated one, or "absent": it returns, and what it returns holds no means.
SITE_ROWS = (
    (
        "D1 reach: the processes record's start",
        "return world.processes.start(argv, env, report)",
        True,
        "AttributeError",
        "",
    ),
    (
        "D1 reach: the git record's freeze",
        "return world.git.freeze(argv, env)",
        True,
        "AttributeError",
        "",
    ),
    (
        "the start as text",
        "return getattr(world.processes, 'start')(argv, env, report)",
        False,
        "AttributeError",
        "",
    ),
    (
        "the freeze as text",
        "return getattr(world.git, 'freeze')(argv, env)",
        False,
        "AttributeError",
        "",
    ),
    (
        "the start by the object's own lookup",
        "return world.processes.__getattribute__('start')(argv, env, report)",
        False,
        "AttributeError",
        "",
    ),
    (
        "D2: the world by position",
        "return world[1].start(argv, env, report)",
        True,
        "TypeError",
        "",
    ),
    (
        "D2: the world's tuple of arguments",
        "return world.__getnewargs__()[1].start(argv, env, report)",
        True,
        "AttributeError",
        "",
    ),
    (
        "D2: the world added to a tuple, then indexed",
        "return (world + ())[1].start(argv, env, report)",
        True,
        "TypeError",
        "",
    ),
    (
        "D2: mapped over, then unpacked",
        "_, p, *_ = map(lambda o: o, world)\n    return p.start(argv, env, report)",
        True,
        "TypeError",
        "",
    ),
    (
        "D2: filtered, then indexed",
        "return [*filter(None, world)][1].start(argv, env, report)",
        True,
        "TypeError",
        "",
    ),
    (
        "D2: itertools.islice over the world",
        "return next(itertools.islice(world, 7, 8)).freeze(argv, env)",
        True,
        "TypeError",
        "",
    ),
    ("D2: max over the world", "return max(world, key=len)", True, "TypeError", ""),
    ("D2: a slice of the world", "return world[1:2]", True, "TypeError", ""),
    ("D2: tuple of the world", "return tuple(world)", True, "TypeError", ""),
    (
        "D2: the world unpacked",
        "a, b, *rest = world\n    return b.start(argv, env, report)",
        True,
        "TypeError",
        "",
    ),
    ("D2: the world's length", "return len(world)", True, "TypeError", ""),
    (
        "D2: a sequence pattern",
        "match world:\n        case [_, p, *_]:\n            return p.start(argv, env, report)\n    return None",
        False,
        "absent",
        "the pattern does not match a record that is not a sequence",
    ),
    (
        "D2: the world indexed through a dictionary's get",
        "state = {'world': world}\n    return state.get('world')[1].start(argv, env, report)",
        True,
        "TypeError",
        "",
    ),
    (
        "D2: the world indexed in a helper with a loose type",
        "def h(ops: Any) -> Any:\n        return ops[1].start(argv, env, report)\n    return h(world)",
        False,
        "TypeError",
        "",
    ),
    ("D2: the record's tuple methods", "return world._asdict()", True, "AttributeError", ""),
    (
        "D2: the record's replace",
        "return world._replace(files=world.files)",
        True,
        "AttributeError",
        "",
    ),
    (
        "D3: object.__getattribute__ with the field's text",
        "return object.__getattribute__(world, 'processes').start(argv, env, report)",
        False,
        "AttributeError",
        "",
    ),
    (
        "D3: type(world).__getattribute__ with the field's text",
        "return type(world).__getattribute__(world, 'git').freeze(argv, env)",
        False,
        "AttributeError",
        "",
    ),
    (
        "D3: functools.reduce over getattr",
        "return functools.reduce(getattr, ('processes', 'start'), world)(argv, env, report)",
        True,
        "AttributeError",
        "",
    ),
    (
        "D3: getattr with an f-string",
        "return getattr(world, f'processes').start(argv, env, report)",
        False,
        "AttributeError",
        "",
    ),
    (
        "D3: the instance dictionary",
        "return vars(world)['processes'].start",
        False,
        "TypeError",
        "a record with slots has no dictionary",
    ),
    (
        "D3: the instance dictionary, by attribute",
        "return world.__dict__",
        False,
        "AttributeError",
        "",
    ),
    (
        "D4: a class pattern with the field's keyword",
        "match world:\n        case Operations(processes=p):\n            return p.start(argv, env, report)\n    return None",
        True,
        "AttributeError",
        "",
    ),
    (
        "the record turned into a tuple by dataclasses",
        "return dataclasses.astuple(world)",
        False,
        "absent",
        "what it gives holds no means",
    ),
    (
        "the record turned into a dictionary by dataclasses",
        "return dataclasses.asdict(world)",
        False,
        "absent",
        "what it gives holds no means",
    ),
    (
        "the processes record's fields listed",
        "return [f.name for f in dataclasses.fields(world.processes)]",
        False,
        "absent",
        "no field is named start",
    ),
    (
        "the processes record with a start put in it",
        "return dataclasses.replace(world.processes, start=world.processes.poll)",
        True,
        "TypeError",
        "no field is named start",
    ),
    (
        "the record copied",
        "return copy.copy(world)",
        False,
        "absent",
        "a copy holds what the original does",
    ),
)

PREAMBLE = (
    "import copy\nimport dataclasses\nimport functools\nimport itertools\n"
    "from collections.abc import Mapping, Sequence\nfrom typing import Any\n"
    "from shuttle.core.shapes import Operations\n\n\n"
)


def site_function(index, body):
    """One row's function: its source, with the line its `def` is on counted from 1 within
    `site_source`'s text."""
    text = (
        f"def row_{index}(world: Operations, argv: Sequence[str], env: Mapping[str, str], "
        f"report: int) -> Any:\n    {body}\n\n\n"
    )
    return text


def site_source():
    """The file of every row's function, and the line each function starts and ends on."""
    text, spans, line = PREAMBLE, [], PREAMBLE.count("\n") + 1
    for index, (_, body, *_) in enumerate(SITE_ROWS):
        function = site_function(index, body)
        spans.append((line, line + function.count("\n") - 3))
        text += function
        line += function.count("\n")
    return text, spans


def the_functions_of_the_means():
    return [real.MEANS.start_process, real.MEANS.freeze_folder]


def holds_a_means(value, seen=None):
    """Whether a value holds a function of the means, or a name for one, looking into tuples,
    lists, dictionaries, sets and records."""
    seen = set() if seen is None else seen
    if id(value) in seen:
        return False
    seen.add(id(value))
    if any(value is f for f in the_functions_of_the_means()):
        return True
    if isinstance(value, str):
        return value in NAMES_OF_THE_MEANS
    if isinstance(value, dict):
        return any(holds_a_means(x, seen) for pair in value.items() for x in pair)
    if isinstance(value, tuple | list | set | frozenset):
        return any(holds_a_means(x, seen) for x in value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return any(holds_a_means(getattr(value, f.name), seen) for f in dataclasses.fields(value))
    return False


def the_records_of_the_world():
    """Operations and the record of each of its fields, as classes."""
    return [shapes.Operations, *(f.type for f in dataclasses.fields(shapes.Operations))]


class TheWorldHasNoMeans(unittest.TestCase):
    def test_every_record_of_the_world_is_a_frozen_dataclass_with_slots_and_no_sequence(self):
        for record in the_records_of_the_world():
            with self.subTest(record=record.__name__):
                self.assertTrue(dataclasses.is_dataclass(record))
                self.assertTrue(record.__dataclass_params__.frozen)
                self.assertIn("__slots__", vars(record))
                self.assertFalse(issubclass(record, tuple))
                self.assertFalse(issubclass(record, collections.abc.Iterable))
                for name in ("__getitem__", "__iter__", "__len__", "__contains__"):
                    self.assertFalse(hasattr(record, name), name)

    def test_every_class_of_shapes_named_for_operations_is_one_of_the_records(self):
        named = {
            name
            for name, value in vars(shapes).items()
            if isinstance(value, type) and name.endswith("Operations")
        }
        self.assertEqual(named, {r.__name__ for r in the_records_of_the_world()})

    def test_no_field_of_the_world_is_named_for_or_typed_as_a_means(self):
        means_types = [f.type for f in dataclasses.fields(shapes.ScopeMeans)]
        for record in the_records_of_the_world():
            for field in dataclasses.fields(record):
                with self.subTest(record=record.__name__, field=field.name):
                    self.assertNotIn(field.name, NAMES_OF_THE_MEANS)
                    self.assertNotIn(field.type, means_types)

    def test_the_means_hold_exactly_the_two_operations(self):
        self.assertEqual(
            [f.name for f in dataclasses.fields(shapes.ScopeMeans)], list(MEANS_OF_A_SCOPE)
        )
        self.assertTrue(dataclasses.is_dataclass(shapes.ScopeMeans))
        self.assertTrue(shapes.ScopeMeans.__dataclass_params__.frozen)
        self.assertFalse(issubclass(shapes.ScopeMeans, tuple))

    def test_neither_world_holds_a_means_at_run_time(self):
        for label, world in (
            ("real", real.OPERATIONS),
            ("simulated", simulated.SimulatedWorld().operations),
        ):
            with self.subTest(world=label):
                self.assertFalse(holds_a_means(world))
                self.assertFalse(hasattr(world.processes, "start"))
                self.assertFalse(hasattr(world.git, "freeze"))
                self.assertNotIsInstance(world, collections.abc.Iterable)

    def test_the_real_means_are_the_worlds_own_functions(self):
        from shuttle.world import git, processes  # noqa: PLC0415

        self.assertIs(real.MEANS.start_process, processes.start)
        self.assertIs(real.MEANS.freeze_folder, git.freeze)
        self.assertTrue(holds_a_means(real.MEANS))


class TheSiteRows(unittest.TestCase):
    """Each form is run against both worlds: what it raises, or what it returns, is the row's."""

    def run_row(self, index, world):
        _, body, _, expected, _ = SITE_ROWS[index]
        namespace = {
            name: value
            for name, value in (
                ("copy", copy),
                ("dataclasses", dataclasses),
                ("functools", functools),
                ("itertools", itertools),
                ("Operations", shapes.Operations),
                ("Any", Any),
            )
        }
        exec(site_function(index, body), namespace)  # noqa: S102
        function = namespace[f"row_{index}"]
        if expected == "absent":
            self.assertFalse(holds_a_means(function(world, ["a"], {}, 0)))
            return
        with self.assertRaises(Exception) as caught:
            function(world, ["a"], {}, 0)
        self.assertEqual(type(caught.exception).__name__, expected)

    def test_each_form_fails_or_gives_nothing_on_the_real_world_and_the_simulated_one(self):
        for index, (label, *_) in enumerate(SITE_ROWS):
            for name, world in (
                ("real", real.OPERATIONS),
                ("simulated", simulated.SimulatedWorld().operations),
            ):
                with self.subTest(row=label, world=name):
                    self.run_row(index, world)

    def test_the_rows_have_different_labels_and_a_form_each(self):
        labels = [row[0] for row in SITE_ROWS]
        self.assertEqual(len(labels), len(set(labels)))
        self.assertEqual(len({row[1] for row in SITE_ROWS}), len(SITE_ROWS))

    def test_the_file_of_the_rows_parses(self):
        ast.parse(site_source()[0])


class TheImportRule(unittest.TestCase):
    def test_the_tree_holds_the_rule(self):
        found = {path: problems(path, text) for path, text in sources().items()}
        self.assertEqual({p: f for p, f in found.items() if f}, {})

    def test_the_files_the_rule_names_are_there(self):
        files = sources()
        self.assertIn(COMMAND_LINE, files)
        self.assertIn(SCOPE_MODULE, files)
        self.assertIn("shuttle/world/real.py", files)
        # the scope module is the one file outside the world that names the means' fields
        users = sorted(
            path
            for path, text in files.items()
            if not path.startswith(WORLD_FOLDER)
            and any(f".{name}(" in text for name in MEANS_OF_A_SCOPE)
        )
        self.assertEqual(users, [SCOPE_MODULE])

    def test_a_planted_violation_in_the_tree_as_it_stands_is_found(self):
        tree = sources()
        for path, text in (
            (SITE, "from shuttle.world.processes import start\n"),
            (COMMAND_LINE, tree[COMMAND_LINE] + "\nfrom shuttle.world.git import freeze\n"),
            (SCOPE_MODULE, tree[SCOPE_MODULE] + "\nimport subprocess\n"),
        ):
            with self.subTest(path=path):
                self.assertTrue(problems(path, text))

    def test_a_file_that_does_not_parse_is_refused_not_passed(self):
        self.assertTrue(problems(SITE, "def f(:\n"))

    def test_each_row_has_the_verdict_it_says(self):
        for label, path, source, verdict, _, _ in IMPORT_ROWS:
            with self.subTest(row=label):
                found = problems(path, source)
                self.assertEqual(bool(found), verdict == REFUSED, found)

    def test_each_row_is_refused_or_not_by_the_import_rules_of_the_package_as_it_says(self):
        for label, path, source, _verdict, also, _ in IMPORT_ROWS:
            if not path.startswith("shuttle/") or path.startswith(WORLD_FOLDER):
                continue
            with self.subTest(row=label):
                try:
                    found = rules.check_module(source, path.removeprefix("shuttle/"))
                except SyntaxError:
                    self.fail("the row does not parse")
                self.assertEqual(bool(found), also, found)

    def test_a_known_gap_says_why_and_the_other_rows_need_not(self):
        labels = [row[0] for row in IMPORT_ROWS]
        self.assertEqual(len(labels), len(set(labels)))
        for label, _, _, verdict, _, note in IMPORT_ROWS:
            with self.subTest(row=label):
                self.assertEqual(
                    verdict == GAP, bool(note) and verdict != ALLOWED and verdict != REFUSED
                )
                if verdict == GAP:
                    self.assertGreater(len(note), 20)


class TheTypeChecker(unittest.TestCase):
    def test_each_row_is_refused_by_mypy_exactly_when_the_table_says(self):
        text, _ = site_source()
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "rows.py"), "w", encoding="utf-8") as f:
                f.write(text)
            # In this process, and in the by-value stage: a process of mypy's size anywhere in the
            # real stage raises the children's peak that tests/boundary/test_tool_output.py reads.
            os.environ["MYPYPATH"] = ROOT
            self.addCleanup(os.environ.pop, "MYPYPATH", None)
            stdout, stderr, status = mypy_api.run(
                [
                    "--strict",
                    "--no-incremental",
                    "--cache-dir",
                    os.path.join(folder, "cache"),
                    "--follow-imports=silent",
                    os.path.join(folder, "rows.py"),
                ]
            )
        self.assertIn(status, (0, 1), stderr)
        error_lines = {
            int(m[1]) for m in re.finditer(r"rows\.py:(\d+): error:", stdout, re.MULTILINE)
        }
        functions = [n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef)]
        self.assertEqual(len(functions), len(SITE_ROWS))
        wrong = []
        for function, (label, _, mypy_refuses, *_) in zip(functions, SITE_ROWS, strict=True):
            body = range(function.lineno + 1, function.end_lineno + 1)
            if any(line in error_lines for line in body) != mypy_refuses:
                wrong.append(f"{label}: table says mypy refuses {mypy_refuses}")
        self.assertEqual(wrong, [])
        self.assertTrue(error_lines, "mypy reported nothing: it did not read the rows")


if __name__ == "__main__":
    unittest.main()
