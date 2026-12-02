"""Only the scope module can start a scoped process or freeze a folder, because nothing else is
handed the means to.

The means are `ScopeMeans.start_process` and `ScopeMeans.freeze_folder` (`shuttle.core.shapes`).
They are not in the world's `Operations`, which the rest of the shell receives: the record has no
field for either. `shuttle/world/real.py` builds them; `main` in `shuttle/shell/cli.py` is handed
them with the world and gives them, once, to `scoped_run.scopes_for`; the shell gets from it a
function that makes a run's `Scopes`, and only `Scopes` holds the means.

Shuttle runs in one Python process, and Python can reach any object that a running function can
see (its globals, the call stack, an object's private attributes). So the guard has two halves: the
means are held by one object, and the tools that reach into a process are banned outside the two
places that are trusted. This test holds four things:

1. The shape. Every record of the world is a frozen dataclass with slots, so it cannot be
   indexed, iterated, unpacked or matched by position; no field of one is named for, or typed
   as, a means; and no value the real world or the simulated one holds, followed through its
   records, is a means or the name of one.
2. The import rule, read from the source with `ast`. Outside `shuttle/world/`, a file under
   `shuttle/` imports no module of `shuttle.world` and no `subprocess`, in any import form, or as
   text that is exactly a module's name (`importlib.import_module("subprocess")`,
   `__import__("shuttle.world.git")`); and only `shuttle/__main__.py` imports
   `shuttle.shell.cli`. The one exception is the line `from shuttle.world import real` inside
   the function `entry` of the command line, which is not at the top so that no module holds
   `real` as an attribute.
3. Allow-lists of names, over every file under `shuttle/` except `shuttle/world/` and
   `shuttle/shell/scoped_run.py`. (a) A standard library module that a file imports is named only by the names that
   `STDLIB_NAMES` (`test_rules.py`) lists for it, whether imported by name
   (`from m import a`, aliased or not) or read off a module imported whole (`m.a`); a module is
   not used as a value; a module not in the table is refused. The table has what the code uses
   today, and each name was asked whether it reads an attribute, a frame or a module's namespace,
   or evaluates a name, from text or from an annotation (`functools.update_wrapper` and
   `typing.get_type_hints` do, and are not on it). (b) A built-in is used only if it is on
   `BUILTINS_ALLOWED`; `type` only with one argument; the name `shuttle` is not used. (c) No
   attribute and no class-pattern keyword starts with `_` (but `__name__` and `__init__`), and
   none of the frame and generator attributes (`gi_frame`, `cr_frame`, `ag_frame`, `tb_frame`,
   `f_back`, `f_locals`, `f_globals`, `f_builtins`, `f_code`, `gi_code`, `cr_code`, `ag_code`,
   `gi_yieldfrom`, `cr_await`, `ag_await`) is used, and no class takes a keyword but `total`; no
   star import. A local variable that has the name of a built-in off the list (`dir`, `vars`) is
   refused too, as is a private attribute set on `self`: false refusals, accepted for the class.
4. The command line, judged by value and not by name. `real` is used once, as `real.start(f)`;
   the one parameter annotated `ScopeMeans` is a parameter of that function `f`; it is used once,
   as the second argument of `scoped_run.scopes_for(world, <it>)`; no import is renamed.

A table of attempts, in this file, holds each form that got through an earlier check or was
refused wrongly, with the rule that stops it (the import rule, the ban on introspection, the
command line rule, the type checker, or an error at run time), and the known gaps. The rows
marked for the type checker are run through mypy by `TheTypeChecker`, in this file, in process.

What the guard does: it refuses every form in its table, and every reach found in three rounds of
review except the gaps below. What it does not claim: it does not hide the means from
deliberate reflection inside one Python process. The owner ruled on 2026-12-01 to write the gaps
up and stop (record 0002 has the reason). Each gap is a row of the table marked "known gap":
- the trusted files: code added to `shuttle/world/` or to the scope module, which the guard
  cannot check; a pull request that changes one has it listed for the reviewer, who reads it;
- a field added to a world record that starts a process under a name and a type the shape test
  does not know, implemented in the world, which is trusted;
- everything outside `shuttle/`: `checks/` and the tests start processes;
- a standard library module read off another module's attribute
  (`cast(Any, gates).contextlib.os.posix_spawnp(...)`, `...sys.modules[...]`, `re.functools`):
  the rule judges the names a file imports and reads off its own imports, not the attributes of
  an object it was handed;
- the class of an object the world hands out (`type(process)(...)`, `class Mine(type(process))`),
  since the world's processes are `subprocess.Popen` objects.
`STDLIB_NAMES` and `BUILTINS_ALLOWED` are what a file may import or name; they do not limit what
can be reached from an object it holds. A name added to either is a change to this guard, and is
read in review; the table's rows for the names on the lists show each is allowed, not safe.

`problems` is the checking logic: a path and its source in, a list of problems out. These tests
start no process and write only a temporary folder.
"""

import ast
import builtins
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

sys.path.insert(0, os.path.join(ROOT, "checks"))
guards = importlib.import_module("guards")

WORLD_FOLDER = "shuttle/world/"
COMMAND_LINE = "shuttle/shell/cli.py"
ENTRY_FILE = "shuttle/__main__.py"
SCOPE_MODULE = "shuttle/shell/scoped_run.py"
MEANS_OF_A_SCOPE = ("start_process", "freeze_folder")
NAMES_OF_THE_MEANS = frozenset({"start", "freeze", *MEANS_OF_A_SCOPE})
A_MODULE_NAME = re.compile(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*")

# Attributes that reach a frame, and through it every local and global of the call stack.
FRAME_ATTRIBUTES = frozenset(
    {
        "gi_frame", "cr_frame", "ag_frame", "tb_frame", "f_back", "f_locals", "f_globals",
        "f_builtins", "f_code", "gi_code", "cr_code", "ag_code", "gi_yieldfrom", "cr_await",
        "ag_await",
    }
)  # fmt: skip
# The only attributes that start with an underscore that a file may use: neither gives a way to
# anything else (`type(x).__name__`, `super().__init__`).
HARMLESS_UNDERSCORE = frozenset({"__name__", "__init__"})
# The built-ins a file outside the trusted ones may use: those it uses today. Every other
# built-in is refused, `getattr`, `vars`, `open` and `__import__` with the rest, and so is any
# other name that starts and ends with two underscores. None reads an attribute by a name made at
# run time, and `type` is allowed only with one argument (a class is made by a `class` statement,
# which the other rules judge; three arguments make one from a dictionary of names).
BUILTINS_ALLOWED = frozenset(
    {
        "BaseException", "Exception", "FileExistsError", "FileNotFoundError", "IsADirectoryError",
        "KeyError", "OSError", "OverflowError", "RecursionError", "RuntimeError", "TypeError",
        "UnicodeDecodeError", "ValueError", "all", "any", "bool", "bytes", "dict", "enumerate",
        "float", "frozenset", "int", "isinstance", "len", "list", "map", "max", "next", "object",
        "range", "repr", "round", "set", "sorted", "str", "sum", "super", "tuple", "type", "zip",
        "__file__", "__version__",  # two texts a module holds
    }
)  # fmt: skip


def refused_module(name, from_text):
    """Why a module of this name may not be reached from a file outside `shuttle/world/`; None
    when it may. `from_text` is whether the name is a text in the source and not an import."""
    how = "is the exact text of" if from_text else "imports"
    if name == "subprocess" or name.startswith("subprocess."):
        return f"this {how} `subprocess`, which only shuttle/world/ may import"
    if name == "shuttle.world" or name.startswith("shuttle.world."):
        return (
            f"this {how} `{name}`: only shuttle/world/ may reach a world module, and the one "
            "line `from shuttle.world import real` in the function `entry` of the command line"
        )
    if (name == "shuttle.shell.cli" or name.startswith("shuttle.shell.cli.")) and not from_text:
        return f"this imports `{name}`: only shuttle/__main__.py imports the command line"
    if name == "shuttle.shell.cli" and from_text:
        return (
            f"this is the exact text of `{name}`: only shuttle/__main__.py imports the command line"
        )
    return None


def _builtin_problems(path, tree, parents):
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Name) or isinstance(node.ctx, ast.Store):
            continue  # a name only declared (a field called `hash`) is judged where it is used
        name, line = node.id, node.lineno
        if (name in vars(builtins) or (name.startswith("__") and name.endswith("__"))) and (
            name not in BUILTINS_ALLOWED
        ):
            found.append(
                f"{path} line {line}: the built-in `{name}` is not on the list of those that may be used"
            )
        call = parents.get(node)
        if name == "type" and not (
            isinstance(call, ast.Call)
            and call.func is node
            and len(call.args) == 1
            and not call.keywords
        ):
            found.append(f"{path} line {line}: `type` is used only with one argument")
        if name == "shuttle":
            found.append(
                f"{path} line {line}: the package `shuttle` is not used as a name: its attributes are its modules"
            )
    return found


def _stdlib_problems(path, tree):
    """Each standard-library module is used by the names `STDLIB_NAMES` lists for it: what is
    imported from it, and what is read off it when it is imported whole."""
    table = {
        module: names
        for module, names in rules.STDLIB_NAMES.items()
        if not (
            rules.classify(path.removeprefix("shuttle/")) == "core" and module in rules.SHELL_ONLY
        )
    }
    found, whole = [], {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and not node.level and _is_stdlib(node.module):
            found += [
                _unlisted(path, node, node.module, a.name)
                for a in node.names
                if a.name not in table.get(node.module, ())
            ]
        elif isinstance(node, ast.Import):
            found += _whole_imports(path, node, table, whole)
    parents = _parents(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in whole:
            found += _read_of_module(path, node, parents.get(node), whole[node.id], table)
    return found


def _whole_imports(path, node, table, whole):
    found = []
    for alias in (a for a in node.names if _is_stdlib(a.name)):
        if alias.name not in table or ("." in alias.name and not alias.asname):
            found.append(_unlisted(path, node, alias.name, "(the module)"))
        else:
            whole[alias.asname or alias.name] = alias.name
    return found


def _read_of_module(path, node, read, module, table):
    if not (isinstance(read, ast.Attribute) and read.value is node):
        return [
            f"{path} line {node.lineno}: the module `{module}` is used as a value, not only for a name read off it"
        ]
    return [] if read.attr in table[module] else [_unlisted(path, node, module, read.attr)]


def _is_stdlib(module):
    return module is not None and module.split(".")[0] in sys.stdlib_module_names


def _unlisted(path, node, module, name):
    return (
        f"{path} line {node.lineno}: `{module}` `{name}` is not on the list of names of the "
        "standard library that may be used (STDLIB_NAMES in tests/by_value/test_rules.py)"
    )


def attribute_problems(path, tree):
    """No attribute outside the world and the scope module is used by a name that starts with an
    underscore (but `__name__` and `__init__`) or that reaches a frame, and no star import."""
    found = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        attributes = []
        if isinstance(node, ast.Attribute):
            attributes = [node.attr]
        elif isinstance(node, ast.MatchClass):
            attributes = node.kwd_attrs
        for name in attributes:
            if name in FRAME_ATTRIBUTES or (
                name.startswith("_") and name not in HARMLESS_UNDERSCORE
            ):
                found.append(
                    f"{path} line {line}: the attribute `{name}` is not used outside the world and the scope module"
                )
        if isinstance(node, ast.ClassDef) and any(k.arg != "total" for k in node.keywords):
            found.append(f"{path} line {line}: a class takes no keyword but `total` (no metaclass)")
        if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
            found.append(f"{path} line {line}: a star import takes every name a module holds")
    return found


def _the_name(node, name):
    return isinstance(node, ast.Name) and node.id == name


def _parents(tree):
    return {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}


def _real_problems(tree, parents):
    """`real` is imported inside a function and used once, as the call `real.start(<function>)`.
    Returns the problems and the name of the function it is given (None when not one)."""
    here = COMMAND_LINE
    found = []
    imports = [
        n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "shuttle.world"
    ]
    if len(imports) != 1 or [a.name for a in imports[0].names] != ["real"] or imports[0].level:
        found.append(f"{here}: `from shuttle.world import real` is not its one world import")
    elif not isinstance(parents[imports[0]], ast.FunctionDef):
        found.append(f"{here}: the world is imported at the top, where every module can read it")
    uses = [n for n in ast.walk(tree) if _the_name(n, "real")]
    attribute = parents.get(uses[0]) if len(uses) == 1 else None
    call = parents.get(attribute)
    if (
        isinstance(attribute, ast.Attribute)
        and attribute.attr == "start"
        and isinstance(call, ast.Call)
        and call.func is attribute
        and len(call.args) == 1
        and not call.keywords
        and isinstance(call.args[0], ast.Name)
    ):
        return found, call.args[0].id
    return [*found, f"{here}: `real` is not used exactly once, as `real.start(main)`"], None


def _means_problems(tree, parents, entry_function):
    """One annotation of `ScopeMeans`, on a parameter of the function `real.start` is given,
    and that parameter used once, as the second argument of `scoped_run.scopes_for`."""
    here = COMMAND_LINE
    annotations = [n for n in ast.walk(tree) if _the_name(n, "ScopeMeans")]
    parameter = parents.get(annotations[0]) if len(annotations) == 1 else None
    arguments = parents.get(parameter)
    function = parents.get(arguments)
    if not (isinstance(parameter, ast.arg) and isinstance(arguments, ast.arguments)):
        return [f"{here}: `ScopeMeans` is not used exactly once, to annotate a parameter"]
    defined = [
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == entry_function
    ]
    if function not in defined or len(defined) != 1:
        return [
            f"{here}: the parameter of `ScopeMeans` is not of the function `real.start` is given"
        ]
    found = []
    worlds = [
        a.arg
        for a in arguments.args
        if isinstance(a.annotation, ast.Name) and a.annotation.id == "Operations"
    ]
    inside = [n for n in ast.walk(function) if _the_name(n, parameter.arg)]
    use = parents.get(inside[0]) if len(inside) == 1 else None
    nested = [
        n
        for n in ast.walk(function)
        if n is not function and isinstance(n, ast.FunctionDef | ast.Lambda | ast.ClassDef)
    ]
    if not (
        isinstance(use, ast.Call)
        and isinstance(use.func, ast.Attribute)
        and use.func.attr == "scopes_for"
        and _the_name(use.func.value, "scoped_run")
        and all(isinstance(a, ast.Name) for a in use.args)
        and [a.id for a in use.args] == [*worlds, parameter.arg]
        and len(worlds) == 1
        and not use.keywords
        and not any(inside[0] in ast.walk(n) for n in nested)
    ):
        found.append(
            f"{here}: the means are not used exactly once, as `scoped_run.scopes_for(world, <means>)`"
        )
    if arguments.vararg or arguments.kwarg or arguments.kwonlyargs:
        found.append(
            f"{here}: the function that holds the means takes more than its named parameters"
        )
    return found


def command_line_problems(tree):
    """The command line holds the means for the length of one function and gives them to one
    place, judged by value and not by name: the one parameter annotated `ScopeMeans` is the
    function's that `real.start` is given, it is used once, as the second argument of
    `scoped_run.scopes_for`, and `real` is imported in `entry` and used once, as `real.start(main)`."""
    here = COMMAND_LINE
    parents = _parents(tree)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom) and any(a.asname for a in node.names):
            found.append(f"{here} line {node.lineno}: an import under another name")
        if isinstance(node, ast.Constant) and node.value in ("ScopeMeans", "real"):
            found.append(f"{here} line {node.lineno}: `{node.value}` as text")
        if (
            isinstance(node, ast.Name)
            and node.id == "scoped_run"
            and not isinstance(node.ctx, ast.Load)
        ):
            found.append(f"{here} line {node.lineno}: `scoped_run` is rebound")
    real_found, entry_function = _real_problems(tree, parents)
    return found + real_found + _means_problems(tree, parents, entry_function)


def _names_in(node, relative):
    """The module names a node imports, or is the exact text of, with whether it is text."""
    if isinstance(node, ast.Import | ast.ImportFrom):
        return [(n, False) for n in rules._targets(node, relative)]
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and A_MODULE_NAME.fullmatch(node.value)
    ):
        return [(node.value, True)]
    return []


def _is_allowed_there(path, node, name):
    """The two places a refused name is the file's business: the entry file imports the command
    line, and the command line's one world import, which `command_line_problems` judges."""
    return (path == ENTRY_FILE and name == "shuttle.shell.cli") or (
        path == COMMAND_LINE and isinstance(node, ast.ImportFrom) and name == "shuttle.world.real"
    )


def problems(path, source):
    """What is wrong with one file of the package: `path` as "shuttle/shell/run.py"."""
    if path.startswith(WORLD_FOLDER) or not path.startswith("shuttle/"):
        return []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [f"{path} does not parse, so nothing could be checked: fix the syntax"]
    found = []
    for node in ast.walk(tree):
        for name, from_text in _names_in(node, path.removeprefix("shuttle/")):
            why = None if _is_allowed_there(path, node, name) else refused_module(name, from_text)
            if why is not None:
                found.append(f"{path} line {node.lineno}: {why}")
    if path != SCOPE_MODULE:
        found += attribute_problems(path, tree)
        found += _builtin_problems(path, tree, _parents(tree))
        found += _stdlib_problems(path, tree)
    if path == COMMAND_LINE:
        found += command_line_problems(tree)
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
ENTRY = ENTRY_FILE
IN_THE_WORLD = "shuttle/world/boundary.py"

# ---- Rows of imports and uses, judged by `problems`.
# (label, path, source, verdict, also_refused_by_test_rules, note)
# verdict: "refused", "allowed" or "known gap" (let through, and the note says why). The fifth
# column says whether `test_rules.check_module` also refuses the source (the allow-lists and the
# bans on `importlib` and `__import__` of the core and the shell), so a row says who catches it.
REFUSED, ALLOWED, GAP = "refused", "allowed", "known gap"

CLI_BASE = """\"\"\"The command line.\"\"\"

from collections.abc import Sequence
from typing import TextIO

from shuttle.core.shapes import Operations, ScopeMeans
from shuttle.shell import check_form, run, scoped_run


def main(
    argv: Sequence[str], out: TextIO, err: TextIO, world: Operations, means: ScopeMeans
) -> int:
    scopes_for = scoped_run.scopes_for(world, means)
    return run.run(argv[0], out, err, world, scopes_for)


def entry() -> None:
    from shuttle.world import real

    real.start(main)
"""
MAIN_LINE = "    scopes_for = scoped_run.scopes_for(world, means)\n"
ENTRY_LINE = "    real.start(main)\n"
SIGNATURE = "world: Operations, means: ScopeMeans"


def cli_with(old, new):
    assert old in CLI_BASE, old
    return CLI_BASE.replace(old, new)


def cli_rows():
    """Rows for the command line: each is the real shape of the file with one change, so a row is
    refused for the change and for nothing else."""
    refused = (
        (
            "an import of the processes module's start, aliased",
            "from shuttle.world.processes import start as go\n" + CLI_BASE,
        ),
        (
            "an import of the git module's freeze, aliased",
            "from shuttle.world.git import freeze as fz\n" + CLI_BASE,
        ),
        (
            "the processes module imported, aliased",
            "import shuttle.world.processes as wp\n" + CLI_BASE,
        ),
        ("from world import processes", "from shuttle.world import processes\n" + CLI_BASE),
        ("from world import git", "from shuttle.world import git\n" + CLI_BASE),
        ("the means imported from real", "from shuttle.world.real import MEANS\n" + CLI_BASE),
        ("real imported by a plain import", "import shuttle.world.real\n" + CLI_BASE),
        (
            "real imported under another name",
            cli_with("from shuttle.world import real\n", "from shuttle.world import real as r\n"),
        ),
        ("the whole world package", "from shuttle import world\n" + CLI_BASE),
        ("a star import", "from shuttle.world import *\n" + CLI_BASE),
        (
            "real imported at the top, where every module can read it",
            "from shuttle.world import real\n"
            + cli_with("    from shuttle.world import real\n\n", ""),
        ),
        (
            "a second import of the world in the function",
            cli_with(ENTRY_LINE, "    from shuttle.world import git\n" + ENTRY_LINE),
        ),
        (
            "real's constant read by position",
            cli_with(ENTRY_LINE, ENTRY_LINE + "    real.OPERATIONS[1].start(1, 2, 3)\n"),
        ),
        (
            "real's constant unpacked",
            cli_with(ENTRY_LINE, ENTRY_LINE + "    _, p, *_ = real.OPERATIONS\n"),
        ),
        (
            "the means read off real",
            cli_with(ENTRY_LINE, ENTRY_LINE + "    real.MEANS.start_process([], {})\n"),
        ),
        ("real kept under another name", cli_with(ENTRY_LINE, "    r = real\n" + ENTRY_LINE)),
        (
            "real's function globals",
            cli_with(
                ENTRY_LINE,
                ENTRY_LINE + "    real.start.__globals__['MEANS'].start_process([], {})\n",
            ),
        ),
        (
            "real.start given a lambda that takes the means",
            cli_with(ENTRY_LINE, "    real.start(lambda a, o, e, w, m: m.start_process([], {}))\n"),
        ),
        (
            "real.start given a function that is not the one with the means",
            cli_with(ENTRY_LINE, "    real.start(entry)\n"),
        ),
        ("real.start given two functions", cli_with(ENTRY_LINE, "    real.start(main, main)\n")),
        (
            "the means parameter renamed and used",
            cli_with(SIGNATURE, "world: Operations, held: ScopeMeans").replace(
                MAIN_LINE, "    begin = held.start_process\n    begin([], {})\n"
            ),
        ),
        (
            "the means parameter renamed and passed on",
            cli_with(SIGNATURE, "world: Operations, held: ScopeMeans")
            .replace("scoped_run.scopes_for(world, means)", "scoped_run.scopes_for(world, held)")
            .replace("    return run", "    other(held)\n    return run"),
        ),
        ("the means kept", cli_with(MAIN_LINE, MAIN_LINE + "    kept = means\n")),
        (
            "the means passed to something else",
            cli_with(MAIN_LINE, MAIN_LINE + "    other(world, means)\n"),
        ),
        ("the means read", cli_with(MAIN_LINE, MAIN_LINE + "    means.start_process([], {})\n")),
        (
            "the means given to scopes_for twice",
            cli_with(MAIN_LINE, MAIN_LINE + "    again = scoped_run.scopes_for(world, means)\n"),
        ),
        (
            "the means given to another receiver's scopes_for",
            cli_with("scoped_run.scopes_for(world, means)", "other.scopes_for(world, means)"),
        ),
        (
            "the means given to scopes_for inside a lambda",
            cli_with(
                "scoped_run.scopes_for(world, means)",
                "(lambda: scoped_run.scopes_for(world, means))()",
            ),
        ),
        (
            "the means given as a keyword",
            cli_with(
                "scoped_run.scopes_for(world, means)", "scoped_run.scopes_for(world, means=means)"
            ),
        ),
        (
            "the means given with another world",
            cli_with("scoped_run.scopes_for(world, means)", "scoped_run.scopes_for(out, means)"),
        ),
        (
            "a second parameter annotated ScopeMeans",
            cli_with(SIGNATURE, "world: Operations, means: ScopeMeans, more: ScopeMeans"),
        ),
        (
            "the means taken by a second function",
            CLI_BASE + "\n\ndef other(held: ScopeMeans) -> None:\n    held.start_process([], {})\n",
        ),
        ("the means taken without an annotation", cli_with(SIGNATURE, "world: Operations, means")),
        (
            "the means taken by star args",
            cli_with(
                ", world: Operations, means: ScopeMeans",
                ", world: Operations, means: ScopeMeans, *rest",
            ),
        ),
        (
            "ScopeMeans imported under another name",
            cli_with("Operations, ScopeMeans", "Operations, ScopeMeans as SM").replace(
                "means: ScopeMeans", "means: SM"
            ),
        ),
        ("the annotation as text", cli_with("means: ScopeMeans", "means: 'ScopeMeans'")),
        ("scoped_run rebound", cli_with(MAIN_LINE, "    scoped_run = other\n" + MAIN_LINE)),
    )
    allowed = (("the command line as it is", CLI_BASE),)
    return tuple(
        (f"cli: {label}", COMMAND_LINE, text, REFUSED, False, "") for label, text in refused
    ) + tuple((f"cli: {label}", COMMAND_LINE, text, ALLOWED, False, "") for label, text in allowed)


CLI_ROWS = cli_rows()
# Introspection and the other ways round, each planted in a file of the shell. `also` is whether
# test_rules.py refuses it too.
FRAMES = (
    "def f(argv, env):\n    try:\n        raise LookupError\n    except LookupError as error:\n"
    "        frame = error.__traceback__.tb_frame\n    while 'means' not in frame.f_locals:\n"
    "        frame = frame.f_back\n    return frame.f_locals['means'].start_process(argv, env, None)\n"
)
INTROSPECTION_ROWS = tuple(
    (label, path, source, verdict, also, note)
    for label, path, source, verdict, also, note in (
        (
            "D1 (second review): a world function's globals, start",
            SITE,
            "def f(world, argv, env):\n    return world.processes.poll.__globals__['start'](argv, env, None)\n",
            REFUSED,
            False,
            "",
        ),
        (
            "D1 (second review): a world function's globals, freeze",
            SITE,
            "def f(world, argv, env):\n    return world.git.look_at_place.__globals__['freeze'](argv, env)\n",
            REFUSED,
            False,
            "",
        ),
        (
            "D1 (second review): a class pattern's __globals__",
            SITE,
            "def f(world, argv, env):\n    match world.processes.poll:\n        case object(__globals__=found):\n            return found['start'](argv, env, None)\n",
            REFUSED,
            False,
            "",
        ),
        ("D2 (second review): the stack, by a traceback's frame", SITE, FRAMES, REFUSED, False, ""),
        (
            "D2 (second review): the stack, by a generator's frame",
            SITE,
            "def walk():\n    me = yield None\n    frame = me.gi_frame.f_back\n    while frame is not None and 'means' not in frame.f_locals:\n        frame = frame.f_back\n    yield frame.f_locals['means']\n\n\ndef f(argv, env):\n    walker = walk()\n    next(walker)\n    return walker.send(walker).start_process(argv, env, None)\n",
            REFUSED,
            False,
            "",
        ),
        (
            "D3 (second review): the command line module read by another module",
            SITE,
            "from shuttle.shell import cli\n\n\ndef f(argv, env):\n    return vars(cli)['real'].MEANS.start_process(argv, env, None)\n",
            REFUSED,
            False,
            "",
        ),
        (
            "D3: the command line module imported, no reading",
            SITE,
            "from shuttle.shell import cli\n",
            REFUSED,
            False,
            "",
        ),
        (
            "D3: the command line module imported by a plain import",
            SITE,
            "import shuttle.shell.cli\n",
            REFUSED,
            False,
            "",
        ),
        (
            "D3: the command line module's name as text",
            SITE,
            "NAME = 'shuttle.shell.cli'\n",
            REFUSED,
            False,
            "",
        ),
        (
            "D3: the entry file imports the command line",
            ENTRY_FILE,
            "from shuttle.shell import cli\n\ncli.entry()\n",
            ALLOWED,
            False,
            "the one file that does",
        ),
        (
            "the package's attribute chain to the world",
            SITE,
            "import shuttle\n\n\ndef f(argv, env):\n    return shuttle.world.processes.start(argv, env, None)\n",
            REFUSED,
            False,
            "",
        ),
        (
            "the shell package's attribute chain to the command line",
            SITE,
            "import shuttle\n\nreal = shuttle.shell.cli.real\n",
            REFUSED,
            False,
            "",
        ),
        (
            "D6 (second review): the scope module's private attribute",
            SITE,
            "def f(state, argv, env):\n    return state['scopes']._means.start_process(argv, env)\n",
            REFUSED,
            False,
            "",
        ),
        (
            "D6 (second review): a private attribute of a scope module's own class by `self`",
            SITE,
            "def f(self):\n    return self._means\n",
            REFUSED,
            False,
            "",
        ),
        (
            "D6 (second review): the closure of scopes_for",
            SITE,
            "def f(scopes_for, argv, env):\n    return scopes_for.__closure__[1].cell_contents.start_process(argv, env)\n",
            REFUSED,
            False,
            "",
        ),
        (
            "a function's code",
            SITE,
            "def f(world):\n    return world.processes.poll.__code__\n",
            REFUSED,
            False,
            "",
        ),
        (
            "an object's class, then its dictionary",
            SITE,
            "def f(scopes):\n    return type(scopes).__dict__\n",
            REFUSED,
            False,
            "",
        ),
        (
            "an instance's dictionary",
            SITE,
            "def f(scopes):\n    return scopes.__dict__['_means']\n",
            REFUSED,
            False,
            "",
        ),
        (
            "a bound method's function",
            SITE,
            "def f(world):\n    return world.processes.poll.__func__\n",
            REFUSED,
            False,
            "",
        ),
        ("getattr", SITE, "def f(x):\n    return getattr(x, 'a')\n", REFUSED, False, ""),
        ("setattr", SITE, "def f(x):\n    setattr(x, 'a', 1)\n", REFUSED, False, ""),
        ("delattr", SITE, "def f(x):\n    delattr(x, 'a')\n", REFUSED, False, ""),
        ("hasattr", SITE, "def f(x):\n    return hasattr(x, 'a')\n", REFUSED, False, ""),
        ("vars", SITE, "def f(x):\n    return vars(x)\n", REFUSED, False, ""),
        ("globals", SITE, "def f():\n    return globals()\n", REFUSED, False, ""),
        ("locals", SITE, "def f():\n    return locals()\n", REFUSED, False, ""),
        (
            "dir",
            SITE,
            "def f(x):\n    return dir(x)\n",
            REFUSED,
            False,
            "a local variable called dir is refused too: rename it",
        ),
        ("a coroutine's frame", SITE, "def f(c):\n    return c.cr_frame\n", REFUSED, False, ""),
        (
            "an async generator's frame",
            SITE,
            "def f(g):\n    return g.ag_frame\n",
            REFUSED,
            False,
            "",
        ),
        ("a generator's code", SITE, "def f(g):\n    return g.gi_code\n", REFUSED, False, ""),
        (
            "a frame's globals",
            SITE,
            "def f(frame):\n    return frame.f_globals\n",
            REFUSED,
            False,
            "",
        ),
        ("a frame's code", SITE, "def f(frame):\n    return frame.f_code\n", REFUSED, False, ""),
        (
            "a generator waiting on another",
            SITE,
            "def f(g):\n    return g.gi_yieldfrom\n",
            REFUSED,
            False,
            "",
        ),
        (
            "a class pattern's frame keyword",
            SITE,
            "def f(g):\n    match g:\n        case object(gi_frame=x):\n            return x\n",
            REFUSED,
            False,
            "",
        ),
        ("a star import of a package", SITE, "from shuttle.shell import *\n", REFUSED, False, ""),
        (
            "the same introspection in the core",
            CORE,
            "def f(world):\n    return world.processes.poll.__globals__\n",
            REFUSED,
            False,
            "",
        ),
        # what stays allowed
        (
            "the name of a class",
            SITE,
            "def f(error):\n    return type(error).__name__\n",
            ALLOWED,
            False,
            "",
        ),
        (
            "a call of super().__init__",
            SITE,
            "class A(Exception):\n    def __init__(self, text):\n        super().__init__(text)\n",
            ALLOWED,
            False,
            "",
        ),
        (
            "a method of the class called by self",
            SITE,
            "class A:\n    def go(self):\n        return self.note(1)\n\n    def note(self, x):\n        return x\n",
            ALLOWED,
            False,
            "",
        ),
        (
            "an identifier that merely contains a banned word",
            SITE,
            "def f(x):\n    return x.getattr_count, x.locals_seen, x.frame_count\n",
            ALLOWED,
            False,
            "",
        ),
        # modules that reach a frame or the namespace, refused by the import allow-lists
        (
            "inspect",
            SITE,
            "import inspect\n",
            REFUSED,
            True,
            "refused here (not in STDLIB_NAMES) and by test_rules.py",
        ),
        (
            "gc",
            SITE,
            "import gc\n",
            REFUSED,
            True,
            "refused here (not in STDLIB_NAMES) and by test_rules.py",
        ),
        (
            "ctypes",
            SITE,
            "import ctypes\n",
            REFUSED,
            True,
            "refused here (not in STDLIB_NAMES) and by test_rules.py",
        ),
        (
            "sys",
            SITE,
            "import sys\n",
            REFUSED,
            True,
            "refused here (not in STDLIB_NAMES) and by test_rules.py",
        ),
        (
            "importlib",
            SITE,
            "import importlib\n",
            REFUSED,
            True,
            "refused here (not in STDLIB_NAMES) and by test_rules.py",
        ),
        (
            "types",
            SITE,
            "import types\n",
            REFUSED,
            True,
            "refused here (not in STDLIB_NAMES) and by test_rules.py",
        ),
        (
            "builtins",
            SITE,
            "import builtins\n",
            REFUSED,
            True,
            "refused here (not in STDLIB_NAMES) and by test_rules.py",
        ),
        (
            "traceback",
            SITE,
            "import traceback\n",
            REFUSED,
            True,
            "refused here (not in STDLIB_NAMES) and by test_rules.py",
        ),
        (
            "threading",
            SITE,
            "import threading\n",
            REFUSED,
            True,
            "refused here (not in STDLIB_NAMES) and by test_rules.py",
        ),
        (
            "operator",
            SITE,
            "import operator\n",
            REFUSED,
            True,
            "refused here (not in STDLIB_NAMES) and by test_rules.py",
        ),
    )
)

# Round two of the review: functions of allowed modules that read an attribute or a module's
# namespace by text, and the type of a function's annotations.
READ = (
    "import functools\n\n\nclass _Sink:\n    got = None\n\n    def update(self, value):\n"
    "        self.got = value\n\n\ndef read(thing, name):\n    sink = _Sink()\n"
    "    holder = type('Holder', (), {name: sink})\n"
    "    functools.update_wrapper(holder, thing, assigned=(), updated=(name,))\n    return sink.got\n"
)
ROUND_TWO_ROWS = (
    ("D1 (round two): functools.update_wrapper as getattr by text", SITE, READ, REFUSED, False, ""),
    (
        "D1 (round two): the scopes' private attribute through it",
        SITE,
        READ
        + "\n\ndef f(state, argv, env):\n    return read(read(state['scopes'], '_means'), 'start_process')(argv, env, None)\n",
        REFUSED,
        False,
        "",
    ),
    (
        "D1 (round two): the stack through it",
        SITE,
        READ
        + "\n\ndef f(argv, env):\n    try:\n        raise LookupError\n    except LookupError as error:\n        frame = read(read(error, '__traceback__'), 'tb_frame')\n    return read(frame, 'f_locals')\n",
        REFUSED,
        False,
        "",
    ),
    (
        "D1 (round two): update_wrapper with a class holding __globals__",
        SITE,
        "import functools\n\n\ndef f(world):\n    found = {}\n\n    class Holder:\n        __globals__ = found\n\n    functools.update_wrapper(Holder, world.processes.poll, assigned=(), updated=('__globals__',))\n    return found['start']\n",
        REFUSED,
        False,
        "",
    ),
    (
        "D1 (round two): functools.wraps",
        SITE,
        "import functools\n\n\ndef f(g):\n    return functools.wraps(g)\n",
        REFUSED,
        False,
        "",
    ),
    (
        "D1 (round two): update_wrapper imported by name, aliased",
        SITE,
        "from functools import update_wrapper as u\n",
        REFUSED,
        False,
        "",
    ),
    (
        "D1 (round two): functools imported under another name",
        SITE,
        "import functools as ft\n\n\ndef f(g):\n    return ft.update_wrapper\n",
        REFUSED,
        False,
        "",
    ),
    (
        "D2 (round two): get_type_hints on a class whose module is a world module",
        SITE,
        "import typing\n\n\ndef f(argv, env):\n    holder = type('Holder', (), {'__module__': 'shuttle.world.' + 'processes', '__annotations__': {'begin': 'start'}})\n    return typing.get_type_hints(holder)['begin'](argv, env, None)\n",
        REFUSED,
        False,
        "",
    ),
    (
        "D2 (round two): get_origin of a world function's annotation",
        SITE,
        "import typing\n\n\ndef f(world, argv):\n    popen = typing.get_origin(typing.get_type_hints(world.processes.wait)['process'])\n    return popen(argv)\n",
        REFUSED,
        False,
        "",
    ),
    (
        "D2 (round two): get_type_hints imported by name",
        SITE,
        "from typing import get_type_hints\n",
        REFUSED,
        False,
        "",
    ),
    (
        "D2 (round two): get_type_hints imported, aliased",
        SITE,
        "from typing import get_type_hints as hints\n",
        REFUSED,
        False,
        "",
    ),
    ("D2 (round two): ForwardRef", SITE, "from typing import ForwardRef\n", REFUSED, False, ""),
    (
        "D2 (round two): evaluate_forward_ref",
        SITE,
        "from typing import evaluate_forward_ref\n",
        REFUSED,
        False,
        "",
    ),
    ("D2 (round two): get_origin", SITE, "from typing import get_origin\n", REFUSED, False, ""),
    ("D2 (round two): get_args", SITE, "from typing import get_args\n", REFUSED, False, ""),
    (
        "D2 (round two): get_args read off the module",
        SITE,
        "import typing\n\nx = typing.get_args\n",
        REFUSED,
        False,
        "",
    ),
    (
        "typing.overload, which no file outside the scope module uses",
        SITE,
        "from typing import overload\n",
        REFUSED,
        False,
        "used only in the scope module, which is exempt",
    ),
    (
        "the typing module used as a value",
        SITE,
        "import typing\n\nx = typing\n",
        REFUSED,
        False,
        "",
    ),
    (
        "an unlisted module: operator.attrgetter",
        SITE,
        "from operator import attrgetter\n",
        REFUSED,
        True,
        "",
    ),
    (
        "an unlisted name of a listed module: re.search",
        SITE,
        "import re\n\nx = re.search\n",
        REFUSED,
        False,
        "a name is added to STDLIB_NAMES when the code needs it",
    ),
    (
        "an unlisted name of a listed module: json.JSONDecoder",
        SITE,
        "from json import JSONDecoder\n",
        REFUSED,
        False,
        "",
    ),
    (
        "an unlisted name of a listed module: dataclasses.replace",
        SITE,
        "from dataclasses import replace\n",
        REFUSED,
        False,
        "used only in the scope module",
    ),
    (
        "an unlisted name of a listed module: dataclasses.fields",
        SITE,
        "import dataclasses\n\nx = dataclasses.fields\n",
        REFUSED,
        False,
        "",
    ),
    (
        "an unlisted name of a listed module: collections.abc.Sized",
        SITE,
        "from collections.abc import Sized\n",
        REFUSED,
        False,
        "",
    ),
    (
        "a listed module whole, a listed name read off it",
        SITE,
        "import json\n\nx = json.dumps({})\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "a listed module whole, an unlisted name read off it",
        SITE,
        "import json\n\nx = json.load\n",
        REFUSED,
        False,
        "",
    ),
    (
        "a listed module whole, aliased, an unlisted name",
        SITE,
        "import json as j\n\nx = j.load\n",
        REFUSED,
        False,
        "",
    ),
    (
        "a listed module whole, aliased, a listed name",
        SITE,
        "import json as j\n\nx = j.loads('1')\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "the shell's contextlib.suppress",
        SITE,
        "from contextlib import suppress\n",
        ALLOWED,
        False,
        "",
    ),
    (
        "contextlib.suppress in the core",
        CORE,
        "from contextlib import suppress\n",
        REFUSED,
        True,
        "the core is pure: the module is the shell's alone",
    ),
    (
        "contextlib.contextmanager in the shell",
        SITE,
        "from contextlib import contextmanager\n",
        REFUSED,
        False,
        "its generator leads to `gi_frame`",
    ),
    (
        "D3 (round two) type with three arguments",
        SITE,
        "x = type('Holder', (), {'a': 1})\n",
        REFUSED,
        False,
        "",
    ),
    ("type with keywords", SITE, "x = type('H', (), {}, a=1)\n", REFUSED, False, ""),
    ("type with no argument", SITE, "x = type()\n", REFUSED, False, ""),
    (
        "type with one argument",
        SITE,
        "def f(x):\n    return type(x)\n",
        ALLOWED,
        False,
        "gives a class and nothing else: its attributes are read under the attribute rules",
    ),
    ("type as a base class", SITE, "class Meta(type):\n    pass\n", REFUSED, False, ""),
    ("type kept in a variable", SITE, "make = type\n", REFUSED, False, ""),
    ("a class with a metaclass", SITE, "class A(metaclass=Meta):\n    pass\n", REFUSED, False, ""),
    (
        "a TypedDict class with total",
        SITE,
        "from typing import TypedDict\n\n\nclass A(TypedDict, total=False):\n    x: int\n",
        ALLOWED,
        False,
        "",
    ),
    ("a built-in on the list read as a value", SITE, "f = sorted\n", ALLOWED, False, ""),
    ("open", SITE, "def f(n):\n    return open(n)\n", REFUSED, True, ""),
    ("print", SITE, "def f():\n    print(1)\n", REFUSED, True, ""),
    ("eval", SITE, "def f(t):\n    return eval(t)\n", REFUSED, True, ""),
    ("exec", SITE, "def f(t):\n    exec(t)\n", REFUSED, True, ""),
    ("compile", SITE, "def f(t):\n    return compile(t, 'x', 'exec')\n", REFUSED, True, ""),
    (
        "__import__ with a name made of pieces",
        SITE,
        "x = __import__('sub' + 'process')\n",
        REFUSED,
        True,
        "",
    ),
    ("iter", SITE, "def f(x):\n    return iter(x)\n", REFUSED, False, "no use today"),
    ("callable", SITE, "def f(x):\n    return callable(x)\n", REFUSED, False, "no use today"),
    ("id", SITE, "def f(x):\n    return id(x)\n", REFUSED, False, "no use today"),
    ("property", SITE, "class A:\n    x = property(len)\n", REFUSED, False, "no use today"),
    ("__builtins__", SITE, "x = __builtins__\n", REFUSED, True, ""),
    (
        "__class__ as a name",
        SITE,
        "class A:\n    def f(self):\n        return __class__\n",
        REFUSED,
        False,
        "",
    ),
    (
        "a field called hash, declared and not used",
        SITE,
        "class A:\n    hash: int\n",
        ALLOWED,
        False,
        "only a use of the name is judged",
    ),
)
LISTED_ROWS = tuple(
    (
        f"a name on the list: {module} {name}",
        SITE,
        f"from {module} import {name}\n",
        ALLOWED,
        False,
        "see STDLIB_NAMES for why it is safe",
    )
    for module, names in rules.STDLIB_NAMES.items()
    if module not in rules.SHELL_ONLY
    for name in sorted(names)
) + tuple(
    (
        f"a built-in on the list: {name}",
        SITE,
        f"x = {name}(1)\n" if name == "type" else f"x = {name}\n",
        ALLOWED,
        False,
        "",
    )
    for name in sorted(BUILTINS_ALLOWED)
)

# A module that is on neither of test_rules.py's lists is refused there as well.
ROUND_TWO_ROWS = tuple(
    (*row[:4], row[4] or "functools" in row[2] or "operator" in row[2], row[5])
    for row in ROUND_TWO_ROWS
)
IMPORT_ROWS = (
    *ROUND_TWO_ROWS,
    *LISTED_ROWS,
    *CLI_ROWS,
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
        "import re\n\n\ndef f(t):\n    m = re.fullmatch('a', t)\n    return m.start() if m else 0\n",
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
    # forms that need a module name made at run time: refused, each by the rule that stops it
    (
        "a module name built from pieces",
        SITE,
        "sp = __import__('sub' + 'process')\n",
        REFUSED,
        True,
        "`__import__` is not on the list of built-ins",
    ),
    (
        "importlib with a name built at run time",
        SITE,
        "import importlib\n\n\ndef f(name):\n    return importlib.import_module('shuttle.world.' + name)\n",
        REFUSED,
        True,
        "`importlib` is not in STDLIB_NAMES",
    ),
    (
        "sys.modules indexed by the processes module's name",
        SITE,
        "import sys\n\nstart = sys.modules['shuttle.world.processes'].start\n",
        REFUSED,
        True,
        "`sys` is not in STDLIB_NAMES (test_rules.py also refuses it)",
    ),
    *INTROSPECTION_ROWS,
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
        "a field added to a world record that starts a process, under another name and type",
        "shuttle/core/shapes.py",
        "class ProcessOperations:\n    spawn: Callable[..., Any]\n",
        GAP,
        False,
        "the field would be implemented under shuttle/world/, which is trusted; the shape test names the two means' names and types and cannot know a third; read in review",
    ),
    (
        "a module read through another module's attribute: sys.modules to the means",
        SITE,
        "from typing import Any, cast\n\nfrom shuttle.shell import gates\n\n\ndef f(argv, env):\n    modules = cast(Any, gates).contextlib.sys.modules\n    return modules['shuttle.world.' + 'real'].MEANS.start_process(argv, env, None)\n",
        GAP,
        False,
        "deliberate reflection, accepted as a gap by the owner on 2026-12-01",
    ),
    (
        "a module read through another module's attribute: os.posix_spawnp",
        SITE,
        "from typing import Any, cast\n\nfrom shuttle.shell import gates\n\n\ndef f(argv):\n    return cast(Any, gates).contextlib.os.posix_spawnp(argv[0], list(argv), {})\n",
        GAP,
        False,
        "deliberate reflection, accepted as a gap by the owner on 2026-12-01",
    ),
    (
        "a module read through another module's attribute: re.functools",
        SITE,
        "from typing import Any, cast\n\nfrom shuttle.core import evidence\n\n\ndef f():\n    return cast(Any, evidence).re.functools.update_wrapper\n",
        GAP,
        False,
        "deliberate reflection, accepted as a gap by the owner on 2026-12-01",
    ),
    (
        "the class of a started process, called",
        SITE,
        "def f(state, argv):\n    return type(state['boundary_process'])(list(argv))\n",
        GAP,
        False,
        "deliberate reflection, accepted as a gap by the owner on 2026-12-01",
    ),
    (
        "the class of a started process, subclassed",
        SITE,
        "def f(process):\n    class Mine(type(process)):\n        pass\n\n    return Mine\n",
        GAP,
        False,
        "deliberate reflection, accepted as a gap by the owner on 2026-12-01",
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
                ("Mapping", collections.abc.Mapping),
                ("Sequence", collections.abc.Sequence),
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

    def test_the_guard_listing_names_the_trusted_files_this_rule_names(self):
        self.assertEqual(guards.TRUSTED_FOLDERS, (WORLD_FOLDER,))
        self.assertEqual(guards.TRUSTED_FILES, (SCOPE_MODULE,))

    def test_the_files_the_rule_names_are_there(self):
        files = sources()
        self.assertIn(COMMAND_LINE, files)
        self.assertIn(SCOPE_MODULE, files)
        self.assertIn("shuttle/world/real.py", files)

    def test_the_modules_that_reach_a_frame_or_a_namespace_cannot_be_imported_in_the_core_or_the_shell(
        self,
    ):
        # These modules give a frame, a namespace or the means to start a process, and none is on the
        # module allow-list. That list is not the whole defence, and it does not cover a module read
        # off another module's attribute (a known gap, accepted by the owner on 2026-12-01). This test
        # holds only that the modules named here stay off the list.
        listed = rules.CORE_STDLIB_ALLOWED | rules.SHELL_STDLIB_ALLOWED
        for module in (
            "inspect", "gc", "ctypes", "sys", "importlib", "types", "builtins", "traceback",
            "threading", "operator", "os", "subprocess", "weakref", "copy", "pickle", "runpy",
        ):  # fmt: skip
            with self.subTest(module=module):
                self.assertNotIn(module, listed)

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
