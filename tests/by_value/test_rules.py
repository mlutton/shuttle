"""Rules about the package's imports and built-ins, read from the source with `ast`.

Where a module sits is its classification. Nothing is registered anywhere:

- `shuttle/core/` (sub-folders included) decides and touches nothing. A module there may
  import only other modules under `shuttle/core/` and the short allow-list of standard
  library modules below, and may not mention the built-ins that reach the world.
- `shuttle/shell/` (sub-folders included) orchestrates: it calls the operations it is handed,
  calls the core and acts on the answer. It touches nothing itself: like the core it may import
  only the short allow-list of standard library modules below and may not mention the
  built-ins that reach the world. It may import the core and other shell modules, and only
  `shell/cli.py`, where the real operations are wired in, may import the world.
- `shuttle/world/` (sub-folders included) is the real set of operations, thin, holding no
  decisions. It is the only place that may import the libraries on the linter's banned list.
  It may import only the standard library, other world modules and `shuttle.core.shapes` (the
  type of the operations).
- At the package root only `__init__.py` (the version string; judged as core) and
  `__main__.py` (hands to the shell; judged as shell) may sit. A module anywhere else
  fails with the file's name and what to do.
- No module imports a third-party package.
- No file under shuttle/ carries a lint ignore that covers the banned-import rule (TID251):
  without this, a file could start with `# ruff: noqa: TID251` and import what it likes,
  and the linter would pass it. See `noqa_problems` for the spellings.
- No test patches anything: see `mocking_problems`. A stand-in is passed in (the simulated
  world, tests/rehearsal/), never put in by name.

`check_module` is the checking logic: source text and a module's name in, a list of
problems out. The file walking is a thin layer over it. These tests read source text; they
start no process and write nothing.
"""

import ast
import functools
import importlib
import io
import os
import re
import sys
import tempfile
import tokenize
import tomllib
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PACKAGE = os.path.join(ROOT, "shuttle")
sys.path.insert(0, os.path.join(ROOT, "checks"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
report = importlib.import_module("report")  # find_markers: the one definition of a marker
file_names = importlib.import_module("names")  # escape_name: a path shown as one safe line
# The reviewers' attack lists, as data (see docs/checks.md, "Hostile-case tables").
IMPORTS = importlib.import_module("hostile.imports_table").IMPORTS
SUPPRESSIONS = importlib.import_module("hostile.suppressions_table").SUPPRESSIONS

# The standard library a module of the core or the shell may use: each module with the names of
# it that may be used, which are those the code uses today, each a name that reads nothing by a
# name made at run time. A module not on this table is refused, so a module nobody thought of
# (codecs, zipfile, fcntl) fails closed; a name of a listed module not on its list is refused
# too (tests/by_value/test_only_the_scope_module_starts_a_scope.py judges the names), so that a
# helper that takes an attribute's or a module's name as text (`functools.update_wrapper`,
# `typing.get_type_hints`, `typing.get_origin`) is not reached by being in an allowed module.
# A name is added when the code needs it, after asking of it: does it read an attribute, a frame
# or a module's namespace, or evaluate a name, from text or from an annotation?
STDLIB_NAMES = {
    "collections.abc": frozenset({"Callable", "Iterable", "Iterator", "Mapping", "Sequence"}),
    "contextlib": frozenset({"suppress"}),  # control flow only; the shell's alone, see below
    "dataclasses": frozenset({"dataclass"}),  # plain records
    "hashlib": frozenset({"sha256"}),  # a hash of text it was handed
    "json": frozenset({"dumps", "loads"}),  # over values; files are the shell's
    "math": frozenset({"isfinite"}),  # arithmetic
    "re": frozenset({"compile", "escape", "fullmatch", "sub"}),  # pattern matching over text
    # Annotations and type-level forms only. None evaluates a name or returns an object built
    # from an annotation: `Any`, `Final`, `Literal`, `NotRequired`, `TypeGuard` and `TextIO` are
    # markers; `Protocol`, `TypedDict` and `NamedTuple` make a class from its own body; `cast`
    # returns its second argument; `assert_never` raises.
    "typing": frozenset(
        {
            "Any",
            "Final",
            "Literal",
            "NamedTuple",
            "NotRequired",
            "Protocol",
            "TextIO",
            "TypeGuard",
            "TypedDict",
            "assert_never",
            "cast",
        }
    ),
}
# The one module that is the shell's alone: the core is pure and has no use of it.
SHELL_ONLY = frozenset({"contextlib"})


def _tops(names):
    return frozenset(module.split(".")[0] for module in names)


CORE_STDLIB_ALLOWED = _tops(m for m in STDLIB_NAMES if m not in SHELL_ONLY)
# The shell touches nothing itself, so it gets the core's list and the one more that touches nothing.
SHELL_STDLIB_ALLOWED = _tops(STDLIB_NAMES)

# Where an allow-list holds, a standard library module not on it is refused. The world may
# import anything the linter does not ban: it is where the libraries that reach the world live.
STDLIB_ALLOWED = {"core": CORE_STDLIB_ALLOWED, "shell": SHELL_STDLIB_ALLOWED}

# Built-ins that reach the world, or reach it by import. A core or shell module may not mention
# them at all: called, assigned (f = open) or passed.
FORBIDDEN_NAMES = frozenset(
    {
        "open",
        "print",
        "input",
        "exec",
        "eval",
        "compile",
        "__import__",
        "breakpoint",
        "builtins",
        "__builtins__",
    }
)


# Classification is by the file's place, a path relative to shuttle/ with "/" separators
# ("core/decisions.py"), never by a dotted name: shuttle/core.py and shuttle/core/ share a name.
ROOT_FILES = {"__init__.py": "core", "__main__.py": "shell"}
FOLDERS = ("core", "shell", "world")
SHAPES = "shuttle.core.shapes"  # the one core module the world may import: the operations' type


def classify(path):
    """ "core", "shell", "world", or None when the file sits where no rule covers it."""
    parts = path.split("/")
    if len(parts) == 1:
        return ROOT_FILES.get(path)
    if parts[0] in FOLDERS and path.endswith(".py"):
        return parts[0]
    return None


def dotted_of(path):
    """The module a file is, for resolving its relative imports: core/m.py is shuttle.core.m."""
    parts = path[: -len(".py")].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ["shuttle", *parts]


def _resolve(prefix, name):
    """The module `from <prefix> import <name>` would actually load."""
    if name == "*" or (prefix == "shuttle" and name == "__version__"):
        return prefix
    return f"{prefix}.{name}"


def _targets(node, path):
    """The modules an import statement reaches, as dotted names; relative forms resolved."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if node.level:
        base = dotted_of(path)
        # A package's __init__ is named by the package; any other module sits one level below.
        package = base if path.endswith("__init__.py") else base[:-1]
        package = package[: len(package) - (node.level - 1)]
        prefix = ".".join(package + ([node.module] if node.module else []))
    else:
        prefix = node.module or ""
    return [_resolve(prefix, alias.name) for alias in node.names]


def _entry_problems(tree, path):
    """The root files stay thin: __main__.py hands to the shell, __init__.py holds the version."""
    body = tree.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]  # a docstring
    if path == "__main__.py":
        ok = (
            len(body) == 2
            and isinstance(body[0], ast.ImportFrom)
            and body[0].module == "shuttle.shell"
            and body[0].level == 0
            and isinstance(body[1], ast.Expr)
            and isinstance(body[1].value, ast.Call)
        )
        what = "a docstring, one import from shuttle.shell and one call"
    elif path == "__init__.py":
        ok = (
            len(body) == 1
            and isinstance(body[0], ast.Assign)
            and [t.id for t in body[0].targets if isinstance(t, ast.Name)] == ["__version__"]
            and len(body[0].targets) == 1
        )
        what = "a docstring and the __version__ assignment"
    else:
        return []
    if ok:
        return []
    return [f"shuttle/{path} holds more than {what}: move the code into shuttle/shell/"]


BANNED_IMPORT_RULE = "TID251"
# What ruff accepts as a lint ignore, found in comments only (never in a string): the
# line-level and file-level noqa (also spelled `flake8: noqa`) and the range comments
# `ruff: disable[...]` / `ruff: ignore[...]`. Case is ignored here although ruff is stricter
# about some spellings, so a misspelling that happens not to work today is still refused.
_NOQA = re.compile(r"#\s*(?:(?:ruff|flake8)\s*:\s*)?noqa\b(?P<rest>[^#]*)", re.IGNORECASE)
_RANGE = re.compile(r"#\s*ruff\s*:\s*(?:disable|ignore)\s*\[(?P<codes>[^\]]*)\]", re.IGNORECASE)
_CODE = re.compile(r"[A-Za-z]+[0-9]*")


def _covers_rule(codes):
    """Whether a list of rule codes (text) covers TID251: none named (a blanket ignore), the
    rule itself, a prefix of it (TID, TID2) or ALL."""
    named = [c.upper() for c in _CODE.findall(codes)]
    return not named or any(BANNED_IMPORT_RULE.startswith(c) or c == "ALL" for c in named)


def _leading_codes(text):
    """The rule codes (letters then digits) a noqa lists, in order, up to the first word that
    is not one: in `E501 all callers pass it` the code is E501 and the rest is prose."""
    codes = []
    for word in re.split(r"[,\s]+", text.strip()):
        if not re.fullmatch(r"[A-Za-z]+[0-9]+", word):
            break
        codes.append(word)
    return codes


def _noqa_covers_rule(rest):
    """`rest` is what follows the word noqa in a comment: nothing or other words (blanket), or
    a colon and a list of codes (a colon with no valid code is treated as blanket)."""
    stripped = rest.lstrip()
    if not stripped.startswith(":"):
        return True  # a blanket ignore covers every rule
    codes = _leading_codes(stripped[1:])
    return not codes or _covers_rule(" ".join(codes))


def noqa_problems(source, path):
    """A lint ignore that covers TID251 anywhere in the file: file-level or line-level, blanket
    or naming the rule, in any spelling ruff accepts."""
    problems = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type != tokenize.COMMENT:
            continue
        found = [m for m in _NOQA.finditer(token.string) if _noqa_covers_rule(m["rest"])]
        found += [m for m in _RANGE.finditer(token.string) if _covers_rule(m["codes"])]
        if found:
            problems.append(
                f"shuttle/{path} line {token.start[0]} carries a lint ignore ({token.string.strip()}) "
                f"that covers the banned-import rule {BANNED_IMPORT_RULE}: take it out; code that "
                "needs a banned library belongs in shuttle/world/"
            )
    return problems


def check_module(source, path):
    """Problems with one module's source, judged by where its file sits.

    path: the file's place relative to shuttle/, "/" separators, e.g. "core/decisions.py".
    """
    classification = classify(path)
    if classification is None:
        return [
            f"shuttle/{path} sits outside the three folders: move it into "
            "shuttle/core/ (it decides, touching nothing), shuttle/shell/ (it calls the "
            "operations and the core) or shuttle/world/ (it reaches the world, with no "
            "decisions). Only __init__.py and __main__.py may sit at the package root",
            *noqa_problems(source, path),
        ]
    problems = noqa_problems(source, path)
    tree = ast.parse(source)
    problems += _entry_problems(tree, path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            for target in _targets(node, path):
                problems += _import_problems(target, classification, path)
        elif (
            classification in ("core", "shell")
            and isinstance(node, ast.Name)
            and node.id in FORBIDDEN_NAMES
        ):
            problems.append(
                f"the {classification} mentions {node.id}, which reaches the world: "
                "move that code to the world and reach it through the operations"
            )
    return sorted(set(problems))


def _place(target):
    """Where the module a dotted target names sits: root, core, shell, world, entry or other."""
    parts = target.split(".")
    if len(parts) == 1:
        return "root"
    return {"core": "core", "shell": "shell", "world": "world", "__main__": "entry"}.get(
        parts[1], "other"
    )


def _core_target_problems(target, classification):
    if classification == "world" and not (target + ".").startswith(SHAPES + "."):
        return [
            f"the world imports {target}, a core module: the world holds no decisions and "
            f"may import only {SHAPES} (the type of the operations)"
        ]
    return []


def _world_target_problems(target, classification, path):
    if classification == "world" or path == "shell/cli.py":
        return []
    if classification == "core":
        return [
            f"the core imports {target}, a world module: the core touches nothing; "
            "ask for the value through an argument"
        ]
    return [
        f"the shell imports {target}, a world module: only shell/cli.py (where the real "
        "operations are wired in) may; everything else takes the operations as an argument"
    ]


def _shell_target_problems(target, classification):
    if classification == "shell":
        return []
    if classification == "world":
        return [
            f"the world imports {target}, a shell module: the world holds no decisions and "
            "never calls up into the shell"
        ]
    return [
        f"the core imports {target}, a shell module: "
        "move the code that needs it into the shell and pass the value in"
    ]


def _package_import_problems(target, classification, path):
    """What a module of the package may import from the package itself."""
    place = _place(target)
    if place == "core":
        return _core_target_problems(target, classification)
    if place == "world":
        return _world_target_problems(target, classification, path)
    if place == "shell":
        return _shell_target_problems(target, classification)
    if place == "entry":
        if classification == "shell":
            return []
        return [
            f"the {classification} imports {target}, the entry file, which belongs to the shell "
            "(a shell module): move the code that needs it into the shell"
        ]
    if place == "other":
        return [
            f"imports {target}, which is in neither shuttle/core/, shuttle/shell/ nor "
            "shuttle/world/: import from one of the three folders"
        ]
    return []


def _import_problems(target, classification, path):
    top = target.split(".")[0]
    if top == "shuttle":
        return _package_import_problems(target, classification, path)
    if top not in sys.stdlib_module_names:
        return [f"imports {top}, a third-party package: the package uses the standard library only"]
    allowed = STDLIB_ALLOWED.get(classification)
    if allowed is not None and top not in allowed:
        return [
            f"the {classification} imports {top}, which is not on the allow-list of standard "
            "library modules that touch nothing: move that code to the world and reach it through the "
            f"operations, or justify the module in {classification.upper()}_STDLIB_ALLOWED"
        ]
    return []


# ----------------------------------------------------------- tests patch nothing

# A test file that still patches, and why. The test fails if a file here stops patching, so a
# mark cannot go stale. Key: the file's place under tests/.
MOCKING_EXEMPT = {
    "by_value/test_names_table.py": (
        "it tests checks/report.py's main(), which takes no arguments and reaches its `run` and "
        "the standard streams as module-level names; passing them in is a change to checks/, not "
        "to the package"
    ),
    "by_value/test_later_input_version.py": (
        "it stands in for a later input version, and the document check reads the version, the "
        "table of added drivers and the driver table as module-level names when it runs"
    ),
}


def _imported_names(nodes):
    """Names a file binds by importing: a module, or what `from m import x` takes."""
    names = set()
    for node in nodes:
        if isinstance(node, ast.Import):
            names |= {a.asname or a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            names |= {a.asname or a.name for a in node.names}
        elif isinstance(node, ast.Assign) and _is_import_module(node.value):
            names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
    return names


def _is_import_module(node):
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "import_module"
    )


def _leftmost(node):
    while isinstance(node, ast.Attribute | ast.Subscript | ast.Call):
        node = node.value if not isinstance(node, ast.Call) else node.func
    return node.id if isinstance(node, ast.Name) else None


def _names_in_chain(node):
    """Every name along a call's function: `mock.patch.object` gives mock, patch, object."""
    found = []
    while isinstance(node, ast.Attribute):
        found.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        found.append(node.id)
    return found


def _mock_imports(node):
    if isinstance(node, ast.Import):
        return [
            a.name
            for a in node.names
            if a.name.split(".")[0] in ("mock", "unittest.mock")
            or a.name.startswith("unittest.mock")
        ]
    if isinstance(node, ast.ImportFrom):
        module = node.module or ""
        if module.split(".")[0] == "mock" or module.startswith("unittest.mock"):
            return [module]
        if module == "unittest" and any(a.name == "mock" for a in node.names):
            return ["unittest.mock"]
    return []


def _attribute_stores(node):
    """The attribute targets of an assignment, deletion or augmented assignment, or []."""
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, ast.AugAssign | ast.AnnAssign | ast.For | ast.AsyncFor):
        targets = [node.target]
    elif isinstance(node, ast.Delete):
        targets = node.targets
    elif isinstance(node, ast.With | ast.AsyncWith):
        targets = [item.optional_vars for item in node.items if item.optional_vars]
    else:
        return []
    return [
        x
        for t in targets
        for x in ast.walk(t)
        if isinstance(x, ast.Attribute) and not isinstance(x.ctx, ast.Load)
    ]


def mocking_problems(source, path):
    """How a test file puts a stand-in in by name rather than being handed it: it imports
    unittest.mock (or mock), calls patch (any `patch` or `patch.object`, as a call or a
    decorator), or assigns to, deletes or setattr()s an attribute of something it imported.
    Setting an item (`os.environ[name] = value`) is not an attribute and is not refused."""
    nodes = list(ast.walk(ast.parse(source)))  # once: this runs over every test file
    imported = _imported_names(nodes)
    problems = []
    for node in nodes:
        for module in _mock_imports(node):
            problems.append(f"tests/{path} line {node.lineno} imports {module}")
        if isinstance(node, ast.Call):
            chain = _names_in_chain(node.func)
            if "patch" in chain:
                problems.append(f"tests/{path} line {node.lineno} calls patch")
            if chain == ["setattr"] and node.args and _leftmost(node.args[0]) in imported:
                problems.append(f"tests/{path} line {node.lineno} setattr()s on something imported")
        for target in _attribute_stores(node):
            if _leftmost(target) in imported:
                problems.append(
                    f"tests/{path} line {node.lineno} assigns to {ast.unparse(target)}, an "
                    "attribute of something it imported"
                )
    return sorted(set(problems))


def test_files(root=None):
    """(path relative to tests/, source) for every .py file under tests/."""
    root = root or os.path.join(ROOT, "tests")
    return [
        (os.path.relpath(path, root).replace(os.sep, "/"), _read(path))
        for path in python_files(root)
    ]


@functools.cache
def files_that_patch():
    """path -> problems, for each file under tests/ that puts a stand-in in by name. Read once."""
    found = {path: mocking_problems(source, path) for path, source in test_files()}
    return {path: problems for path, problems in found.items() if problems}


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def python_files(root):
    """Every .py file under root, recursively, sorted. No folder is skipped by name: a source
    file inside a folder called __pycache__ is still a module Python can import (as a
    namespace package), and a folder whose name merely contains that text is just a folder.
    The interpreter's own files there end in .pyc and are not .py files."""
    return sorted(
        os.path.join(folder, name)
        for folder, _, files in os.walk(root)
        for name in files
        if name.endswith(".py")
    )


def package_files(root=PACKAGE):
    """(path relative to shuttle/, source) for every .py file under shuttle/, recursively."""
    return [
        (os.path.relpath(path, root).replace(os.sep, "/"), _read(path))
        for path in python_files(root)
    ]


def check_package(files):
    """Problems across a whole package: files is what package_files returns."""
    problems = []
    for path, source in files:
        problems += [f"{path}: {p}" for p in check_module(source, path)]
    return problems


# ------------------------------------------ by-value tests start no process

PROCESS_FIX = (
    "use the simulated world (tests/rehearsal/simulated_world.py), or move a test that needs a "
    "real process to tests/command or tests/boundary"
)
REHEARSAL_FIX = (
    "import only a reviewed rehearsal module (REVIEWED_REHEARSAL); a new helper is reviewed "
    "first and then added there"
)
# Modules whose import is refused whole, even when nothing is called: each starts a process or
# exposes the raw calls that do (posix and _posixsubprocess are what os and subprocess wrap).
PROCESS_MODULES = frozenset({"subprocess", "multiprocessing", "pty", "posix", "_posixsubprocess"})
OS_PROCESS_NAMES = (
    ("system", "popen", "fork", "forkpty", "posix_spawn", "posix_spawnp")
    + ("execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp", "execvpe")
    + ("spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe")
)
# What is refused where it is read or imported. Each spelling comes from Python's documentation of
# process management (os), subprocesses (asyncio) and process pools (concurrent.futures).
PROCESS_NAMES = frozenset(
    {
        *(f"os.{name}" for name in OS_PROCESS_NAMES),
        *(
            f"{place}.create_subprocess_{kind}"
            for place in ("asyncio", "asyncio.subprocess")
            for kind in ("exec", "shell")
        ),
        "concurrent.futures.ProcessPoolExecutor",
        "concurrent.futures.process.ProcessPoolExecutor",
    }
)
# A star import from these exposes names on the list above.
STAR_REFUSED = frozenset(
    {"os", "asyncio", "asyncio.subprocess", "concurrent.futures", "concurrent.futures.process"}
)
# Called on any receiver: no type inference says what an object is.
RESERVED_CALLS = frozenset({"subprocess_exec", "subprocess_shell"})
# The rehearsal modules the by-value tests use today: the simulated world and the data built for
# it. None starts a process. Any other (real_run, pool_launcher, real_place, session_tool,
# the_boundary) can, so a test that wants one is reviewed, then the module is added here.
REVIEWED_REHEARSAL = frozenset(
    {
        "caller_environment",
        "contract",
        "driver_fixtures",
        "pi_tool",
        "published_samples",
        "receipts",
        "scene",
        "simulated_world",
        "statements",
    }
)
DYNAMIC_IMPORTS = ("builtins.__import__", "importlib.import_module", "importlib.__import__")


def _rehearsal_parts(dotted):
    """What follows `rehearsal` in a dotted name, `tests.rehearsal` included; None when the name
    is not under rehearsal. An empty list is the package itself."""
    parts = dotted.split(".")
    if parts[0] == "tests":
        parts = parts[1:]
    return parts[1:] if parts[:1] == ["rehearsal"] else None


def _local_names(body):
    """The names a function body binds itself, so they shadow an import of the same name. A
    nested function or class binds only its own name here; a comprehension binds none."""
    found = set()
    stack = list(body)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            found.add(node.name)
            continue
        if isinstance(node, ast.Lambda | ast.ListComp | ast.SetComp | ast.DictComp):
            continue
        if isinstance(node, ast.GeneratorExp):
            continue
        found |= _names_bound_by(node)
        stack.extend(ast.iter_child_nodes(node))
    return found


def _names_bound_by(node):
    if isinstance(node, ast.Import):
        return {a.asname or a.name.split(".")[0] for a in node.names}
    if isinstance(node, ast.ImportFrom):
        return {a.asname or a.name for a in node.names if a.name != "*"}
    if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
        return {node.id}
    if isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and node.name:
        return {node.name}
    if isinstance(node, ast.MatchMapping) and node.rest:
        return {node.rest}
    return set()


def _literal(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _argument_names(args):
    every = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
    return {a.arg for a in every if a is not None}


def _stored_names(target):
    return {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}


class _Scope:
    def __init__(self, kind, names=None, declared=()):
        self.kind = kind
        self.names = dict(names or {})  # name -> dotted path it holds; None is an ordinary value
        self.declared = set(declared)  # `global` and `nonlocal` names: bound elsewhere


_UNBOUND = object()


class _Scan:
    """One source file's walk. Reads the tree, reports findings, touches nothing else."""

    def __init__(self, path):
        self.path = path
        self.found = set()
        self.scopes = [_Scope("module")]

    def report(self, line, what, fix=PROCESS_FIX):
        self.found.add((line, what, fix))

    # ---- names and what they hold

    def lookup(self, name):
        for depth, scope in enumerate(reversed(self.scopes)):
            if scope.kind == "class" and depth:
                continue  # a class body's names are not seen from the functions inside it
            if name in scope.names:
                return scope.names[name]
        return _UNBOUND

    def resolve(self, node):
        """The dotted path an expression holds, when it is a tracked import: `m.path` after
        `import os as m` is `os.path`. None for anything else."""
        if isinstance(node, ast.Name):
            held = self.lookup(node.id)
            if held is _UNBOUND:
                return "builtins.__import__" if node.id == "__import__" else None
            return held
        if isinstance(node, ast.Attribute):
            base = self.resolve(node.value)
            return None if base is None else f"{base}.{node.attr}"
        if isinstance(node, ast.Call):
            return self.imported_by(node)
        return None

    def literal_name(self, call):
        """The module name a call of __import__ or import_module spells out, or None. A name
        with leading dots is resolved against a literal package argument, as import_module does."""
        if self.resolve(call.func) not in DYNAMIC_IMPORTS:
            return None
        named = call.args[:1] or [k.value for k in call.keywords if k.arg == "name"]
        name = _literal(named[0]) if named else None
        if not name or not name.startswith("."):
            return name
        given = call.args[1:2] or [k.value for k in call.keywords if k.arg == "package"]
        package = _literal(given[0]) if given else None
        if not package:
            return None
        dots = len(name) - len(name.lstrip("."))
        base = package.split(".")
        if dots - 1 > len(base) - 1:
            return None
        return ".".join([*base[: len(base) - (dots - 1)], name.lstrip(".")]).strip(".") or None

    def imported_by(self, call):
        """The module such a call hands back: __import__ returns the top package unless it is
        given a fromlist, import_module the module itself."""
        name = self.literal_name(call)
        if name is None:
            return None
        whole = len(call.args) > 3 or any(k.arg == "fromlist" for k in call.keywords)
        if self.resolve(call.func) == "builtins.__import__" and not whole:
            return name.split(".")[0]
        return name

    def held_by(self, value):
        path = self.resolve(value)
        return None if path in PROCESS_NAMES else path  # a refused name is reported where read

    def bind(self, name, path):
        scope = self.scopes[-1]
        if name not in scope.declared:
            scope.names[name] = path

    def assign(self, name, path, straight):
        """A path is always kept; an ordinary value clears the name only where the assignment
        surely ran (straight-line code), so a conditional rebinding leaves the binding."""
        if path is not None or straight:
            self.bind(name, path)

    # ---- findings

    def check_module(self, dotted, line):
        top = dotted.split(".")[0]
        if top in PROCESS_MODULES:
            self.report(line, f"imports {top}, which starts processes")
        self.check_rehearsal(dotted, line)

    def check_rehearsal(self, dotted, line):
        parts = _rehearsal_parts(dotted)
        if parts is None or (parts and parts[0] in REVIEWED_REHEARSAL):
            return
        what = f"imports rehearsal.{parts[0]}" if parts else "imports the whole rehearsal package"
        self.report(line, f"{what}, which is not a reviewed rehearsal module", REHEARSAL_FIX)

    def check_path(self, path, line):
        if path in PROCESS_NAMES:
            self.report(line, f"uses {path}, which starts a process")
        elif _rehearsal_parts(path or ""):
            self.check_rehearsal(
                path, line
            )  # a module read through a name; the package alone is not

    # ---- statements

    def body(self, statements, straight):
        for statement in statements:
            self.statement(statement, straight)

    def statement(self, node, straight):
        handler = getattr(self, "do_" + type(node).__name__, None)
        if handler is not None:
            handler(node, straight)
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.stmt):
                self.statement(child, False)
            else:
                self.expr(child)

    def do_Import(self, node, straight):
        for alias in node.names:
            self.check_module(alias.name, alias.lineno)
            if alias.asname:
                self.bind(alias.asname, alias.name)
            else:
                top = alias.name.split(".")[0]
                self.bind(top, top)

    def absolute(self, node):
        if not node.level:
            return node.module
        folder = self.path.split("/")[:-1]
        if node.level - 1 > len(folder):
            return None
        package = folder[: len(folder) - (node.level - 1)]
        return ".".join([*package, *([node.module] if node.module else [])]) or None

    def do_ImportFrom(self, node, straight):
        module = self.absolute(node)
        if module is None:
            for alias in node.names:
                self.bind(alias.asname or alias.name, None)
            return
        if module.split(".")[0] in PROCESS_MODULES:
            self.report(node.lineno, f"imports {module.split('.')[0]}, which starts processes")
        for alias in node.names:
            self.from_name(module, alias)

    def from_name(self, module, alias):
        full = f"{module}.{alias.name}"
        if alias.name == "*" and module in STAR_REFUSED:
            self.report(alias.lineno, f"imports * from {module}, which exposes process starts")
        if full in PROCESS_NAMES:
            self.report(alias.lineno, f"imports {full}, which starts a process")
        self.check_rehearsal(full, alias.lineno)
        if alias.name != "*":
            self.bind(alias.asname or alias.name, None if full in PROCESS_NAMES else full)

    def do_Assign(self, node, straight):
        self.expr(node.value)
        for target in node.targets:
            self.target(target, node.value, straight)

    def do_AnnAssign(self, node, straight):
        self.expr(node.annotation)
        if node.value is not None:
            self.expr(node.value)
            self.target(node.target, node.value, straight)

    def do_AugAssign(self, node, straight):
        self.expr(node.value)
        self.expr(node.target)

    def do_Delete(self, node, straight):
        for target in node.targets:
            self.expr(target)  # a deleted name keeps its binding: the conservative answer

    def target(self, target, value, straight):
        if isinstance(target, ast.Name):
            self.assign(target.id, self.held_by(value), straight)
        elif isinstance(target, ast.Tuple | ast.List):
            self.unpack(target, value, straight)
        else:
            self.leave(target)

    def unpack(self, target, value, straight):
        """Pair `a, b = x, y` element by element; any other unpacking keeps what names hold."""
        pairs = isinstance(value, ast.Tuple | ast.List) and len(value.elts) == len(target.elts)
        starred = any(
            isinstance(e, ast.Starred) for e in [*target.elts, *getattr(value, "elts", [])]
        )
        if not pairs or starred:
            self.leave(target)
            return
        for sub, element in zip(target.elts, value.elts, strict=True):
            self.target(sub, element, straight)

    def leave(self, target):
        """A target whose value is not known: its names keep what they hold; its parts are read."""
        if isinstance(target, ast.Name):
            return
        if isinstance(target, ast.Tuple | ast.List):
            for sub in target.elts:
                self.leave(sub)
        elif isinstance(target, ast.Starred):
            self.leave(target.value)
        else:
            self.expr(target)

    def do_If(self, node, straight):
        self.expr(node.test)
        self.body(node.body, False)
        self.body(node.orelse, False)

    def do_While(self, node, straight):
        self.expr(node.test)
        self.body(node.body, False)
        self.body(node.orelse, False)

    def do_For(self, node, straight):
        self.expr(node.iter)
        self.leave(node.target)
        self.body(node.body, False)
        self.body(node.orelse, False)

    do_AsyncFor = do_For

    def do_Try(self, node, straight):
        self.body(node.body, False)
        for handler in node.handlers:
            if handler.type is not None:
                self.expr(handler.type)
            self.body(handler.body, False)
        self.body(node.orelse, False)
        self.body(node.finalbody, False)

    do_TryStar = do_Try

    def do_Match(self, node, straight):
        self.expr(node.subject)
        for case in node.cases:
            self.expr(case.pattern)
            if case.guard is not None:
                self.expr(case.guard)
            self.body(case.body, False)

    def do_With(self, node, straight):
        for item in node.items:
            self.expr(item.context_expr)
            if item.optional_vars is not None:
                self.target(item.optional_vars, item.context_expr, straight)
        self.body(node.body, straight)

    do_AsyncWith = do_With

    def do_FunctionDef(self, node, straight):
        for decorator in node.decorator_list:
            self.expr(decorator)
        self.arguments(node.args)
        if node.returns is not None:
            self.expr(node.returns)
        self.assign(node.name, None, straight)
        declared = {
            n for s in ast.walk(node) if isinstance(s, ast.Global | ast.Nonlocal) for n in s.names
        }
        own = (_local_names(node.body) | _argument_names(node.args)) - declared
        held = self.default_paths(node.args)
        self.scopes.append(_Scope("function", {**dict.fromkeys(own), **held}, declared))
        self.body(node.body, True)
        self.scopes.pop()

    do_AsyncFunctionDef = do_FunctionDef

    def do_ClassDef(self, node, straight):
        for expression in [*node.decorator_list, *node.bases, *(k.value for k in node.keywords)]:
            self.expr(expression)
        self.assign(node.name, None, straight)
        self.scopes.append(_Scope("class"))
        self.body(node.body, True)
        self.scopes.pop()

    def default_paths(self, args):
        """A parameter whose default is a tracked import holds it inside the function."""
        positional = [*args.posonlyargs, *args.args]
        pairs = list(
            zip(positional[len(positional) - len(args.defaults) :], args.defaults, strict=True)
        )
        pairs += [
            (a, d) for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True) if d is not None
        ]
        return {a.arg: self.held_by(d) for a, d in pairs if self.held_by(d) is not None}

    def arguments(self, args):
        for default in [*args.defaults, *(d for d in args.kw_defaults if d is not None)]:
            self.expr(default)
        every = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
        for argument in every:
            if argument is not None and argument.annotation is not None:
                self.expr(argument.annotation)

    # ---- expressions

    def expr(self, node):
        handler = getattr(self, "see_" + type(node).__name__, None)
        if handler is not None:
            handler(node)
            return
        for child in ast.iter_child_nodes(node):
            self.expr(child)

    def see_Attribute(self, node):
        self.check_path(self.resolve(node), node.lineno)
        self.expr(node.value)

    def see_Call(self, node):
        if isinstance(node.func, ast.Attribute) and node.func.attr in RESERVED_CALLS:
            self.report(node.lineno, f"calls .{node.func.attr}(), which starts a process")
        name = self.literal_name(node)
        if name is not None:
            self.check_module(name, node.lineno)
        for child in ast.iter_child_nodes(node):
            self.expr(child)

    def see_NamedExpr(self, node):
        self.expr(node.value)
        path = self.held_by(node.value)
        if path is not None and isinstance(node.target, ast.Name):
            scope = next(s for s in reversed(self.scopes) if s.kind != "comprehension")
            if node.target.id not in scope.declared:
                scope.names[node.target.id] = path

    def see_Lambda(self, node):
        self.arguments(node.args)
        held = self.default_paths(node.args)
        self.scopes.append(
            _Scope("function", {**dict.fromkeys(_argument_names(node.args)), **held})
        )
        self.expr(node.body)
        self.scopes.pop()

    def comprehension(self, node, parts):
        first = node.generators[0]
        self.expr(first.iter)  # the one part evaluated outside the comprehension's own scope
        own = set().union(*(_stored_names(g.target) for g in node.generators))
        self.scopes.append(_Scope("comprehension", dict.fromkeys(own)))
        for index, generator in enumerate(node.generators):
            if index:
                self.expr(generator.iter)
            for condition in generator.ifs:
                self.expr(condition)
        for part in parts:
            self.expr(part)
        self.scopes.pop()

    def see_ListComp(self, node):
        self.comprehension(node, [node.elt])

    see_SetComp = see_GeneratorExp = see_ListComp

    def see_DictComp(self, node):
        self.comprehension(node, [node.key, node.value])


def _parse_problem(shown, error):
    where = f" line {error.lineno}" if getattr(error, "lineno", None) else ""
    reason = getattr(error, "msg", None) or str(error)
    return (
        f"{shown}{where}: cannot be parsed ({file_names.escape_name(reason)}), so it cannot be "
        "checked for a process start: fix the syntax"
    )


def process_problems(source, path):
    """What in one by-value source file could start a process, as sorted lines naming the path,
    the 1-based line, what was found and the fix. Source text and the file's path relative to
    the repository in; nothing else read, nothing run.

    The claim is the static one: the process APIs listed in PROCESS_MODULES and PROCESS_NAMES
    and the two reserved loop calls, named by imports, aliases (`import os as m`, `o = m`) and
    literal __import__ or import_module calls, and rehearsal imports outside REVIEWED_REHEARSAL.
    Bindings are followed in straight-line code with Python's own scopes; where a rebinding is
    conditional (if, try, for, while, match, `del`, `+=`) the earlier binding is kept, so the
    access is refused. Computed names, other libraries and native code are not examined.

    Outside the claim, by design: what a helper does once a test calls it. Imports of
    shuttle.world modules and of the checks/ helpers (report, guards and the like, which some of
    them import subprocess for) are not findings, and nor is a call through them; the allowed
    rehearsal modules are an import policy, not a proof about their code. A string, a comment
    and a docstring are data and are never findings.
    """
    shown = file_names.escape_name(path)
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
        return [_parse_problem(shown, error)]
    scan = _Scan(path)
    try:
        scan.body(tree.body, True)
    except RecursionError:
        return [f"{shown}: nested too deeply to check for a process start: flatten the code"]
    return [f"{shown} line {line}: {what}: {fix}" for line, what, fix in sorted(scan.found)]


def read_source(path):
    """A Python file's text, decoded as Python would (a coding line or a byte order mark)."""
    with open(path, "rb") as f:
        data = f.read()
    return data.decode(tokenize.detect_encoding(io.BytesIO(data).readline)[0])


def process_scan(root, base, walk=os.walk, read=read_source):
    """The problems of every .py file under root (shown relative to base), recursively. Fails
    closed: a root that is missing or not a folder, a folder that cannot be listed, a link to a
    folder the walk does not enter, and a file that cannot be read or decoded are each a problem
    that names the path, so an incomplete scan is never an empty one. The walk and the reader
    are passed in so a test can make either fail."""

    def shown(path):
        return file_names.escape_name(os.path.relpath(path, base).replace(os.sep, "/"))

    if not os.path.isdir(root):
        return [
            f"{shown(root)}: the by-value folder is missing or not a folder, so nothing was scanned"
        ]
    problems, files = [], []

    def unlistable(error):
        problems.append(
            f"{shown(error.filename or root)}: cannot be listed ({error.strerror or 'error'}): "
            "the scan is incomplete; make the folder readable"
        )

    for folder, folders, names in walk(root, onerror=unlistable):
        problems += [
            f"{shown(os.path.join(folder, f))}: a link to a folder, which the scan does not enter"
            for f in folders
            if os.path.islink(os.path.join(folder, f))
        ]
        files += [os.path.join(folder, n) for n in names if n.endswith(".py")]
    for path in sorted(files):
        relative = os.path.relpath(path, base).replace(os.sep, "/")
        try:
            problems += process_problems(read(path), relative)
        except Exception as error:  # any failure of the rule is a failed scan
            reason = file_names.escape_name(
                getattr(error, "strerror", None) or type(error).__name__
            )
            problems.append(f"{shown(path)}: cannot be checked ({reason}): the scan is incomplete")
    return problems


# ----------------------------------------------------------------- the checking logic

CORE = "core/decisions.py"
SHELL = "shell/run.py"
WORLD = "world/files.py"


def problems_of(source, path=CORE):
    return check_module(source, path)


class TestClassification(unittest.TestCase):
    def test_the_three_folders_and_the_two_entry_files_are_classified_by_path(self):
        self.assertEqual(classify("core/decisions.py"), "core")
        self.assertEqual(classify("core/drivers/command.py"), "core")
        self.assertEqual(classify("core/__init__.py"), "core")
        self.assertEqual(classify("__init__.py"), "core")
        self.assertEqual(classify("shell/run.py"), "shell")
        self.assertEqual(classify("shell/deep/er/thing.py"), "shell")
        self.assertEqual(classify("world/files.py"), "world")
        self.assertEqual(classify("world/deep/er/thing.py"), "world")
        self.assertEqual(classify("world/__init__.py"), "world")
        self.assertEqual(classify("__main__.py"), "shell")

    def test_a_new_file_in_each_folder_is_covered_with_nothing_to_register(self):
        self.assertEqual(problems_of("import math", "core/brand_new.py"), [])
        self.assertTrue(problems_of("import os", "core/brand_new.py"))
        self.assertEqual(problems_of("import os", "world/brand_new.py"), [])
        self.assertTrue(problems_of("import yaml", "world/brand_new.py"))
        self.assertTrue(problems_of("import yaml", "shell/brand_new.py"))

    def test_a_new_sub_folder_in_each_folder_is_covered_with_nothing_to_register(self):
        self.assertTrue(problems_of("import os", "core/drivers/nested/thing.py"))
        self.assertTrue(problems_of("print(1)", "core/fresh/thing.py"))
        self.assertEqual(problems_of("import math", "core/fresh/thing.py"), [])
        self.assertTrue(problems_of("from shuttle.shell import run", "core/fresh/thing.py"))
        self.assertEqual(problems_of("import os\nprint(1)", "world/fresh/thing.py"), [])
        self.assertTrue(problems_of("import yaml", "world/fresh/thing.py"))
        self.assertTrue(problems_of("import yaml", "shell/fresh/thing.py"))

    def test_a_stray_module_at_the_package_root_is_refused_naming_the_file_and_the_fix(self):
        (problem,) = problems_of("x = 1", "stray.py")
        self.assertIn("shuttle/stray.py sits outside the three folders", problem)
        self.assertIn("move it into shuttle/core/", problem)
        self.assertIn("shuttle/shell/", problem)
        self.assertIn("shuttle/world/", problem)

    def test_a_root_file_named_like_a_folder_is_refused_whatever_its_name(self):
        for name in ("core.py", "shell.py", "world.py", "decisions.py", "cli.py", "__version__.py"):
            with self.subTest(name=name):
                (problem,) = problems_of("X = 1", name)
                self.assertIn(f"shuttle/{name} sits outside the three folders", problem)

    def test_a_module_in_a_third_folder_is_refused_naming_the_file_and_the_fix(self):
        (problem,) = problems_of("import yaml", "extra/thing.py")
        self.assertIn("shuttle/extra/thing.py sits outside the three folders", problem)
        (problem,) = problems_of("", "extra/__init__.py")
        self.assertIn("shuttle/extra/__init__.py sits outside the three folders", problem)

    def test_where_a_name_is_not_a_place(self):
        # A folder named like a module, or a folder name only starting like a classified one.
        self.assertIsNone(classify("core.py/x.py"))
        self.assertIsNone(classify("shell.py/x.py"))
        self.assertIsNone(classify("core_extras/thing.py"))
        self.assertIsNone(classify("shellac/thing.py"))
        # A module that merely has a folder's name inside a folder is judged by the folder.
        self.assertEqual(classify("core/shell.py"), "core")
        self.assertTrue(problems_of("import os", "core/shell.py"))
        self.assertEqual(classify("shell/core/x.py"), "shell")
        self.assertTrue(problems_of("import os", "shell/core/x.py"))
        self.assertEqual(problems_of("import os", "world/shell/x.py"), [])
        self.assertEqual(classify("shell/core.py"), "shell")
        self.assertEqual(classify("world/core.py"), "world")
        self.assertIsNone(classify("worlds/thing.py"))
        self.assertIsNone(classify("world.py/x.py"))
        # A root __init__.py or __main__.py in a sub-folder is not the package's own entry file.
        self.assertEqual(classify("extra/__main__.py"), None)
        # Only exactly __init__.py and __main__.py sit at the root.
        self.assertIsNone(classify("__main__2.py"))
        self.assertIsNone(classify("__init__.pyc.py"))

    def test_the_package_init_is_judged_as_core(self):
        self.assertTrue(problems_of("import os", "__init__.py"))

    def test_main_is_judged_as_shell(self):
        self.assertEqual(
            problems_of("import os", "__main__.py")[0].startswith("shuttle/__main__.py"), True
        )


class TestTheRootFilesStayThin(unittest.TestCase):
    MAIN = "from shuttle.shell import cli\n\ncli.entry()\n"

    def test_the_thin_main_is_fine_with_or_without_a_docstring(self):
        self.assertEqual(problems_of(self.MAIN, "__main__.py"), [])
        self.assertEqual(problems_of('"""Hands over."""\n' + self.MAIN, "__main__.py"), [])

    def test_main_with_anything_more_is_refused_saying_the_code_belongs_in_the_shell(self):
        for source in (
            self.MAIN + "x = 1\n",
            "import sys\n" + self.MAIN,
            "from shuttle.shell import cli\nif True:\n    cli.entry()\n",
            "from shuttle.shell import cli\ndef f():\n    cli.entry()\ncli.entry()\n",
            "from shuttle.shell import cli\n",
            "cli.entry()\n",
            "from shuttle.core import decisions\ndecisions.x()\n",
            "from shuttle.shell import cli\nx = cli.entry()\n",
            "from shuttle.shell import cli\ncli.entry()\ncli.entry()\n",
            "",
        ):
            with self.subTest(source=source):
                problems = [p for p in problems_of(source, "__main__.py") if "holds more" in p]
                self.assertEqual(len(problems), 1, source)
                self.assertIn("move the code into shuttle/shell/", problems[0])

    def test_the_init_holds_a_docstring_and_the_version_and_nothing_else(self):
        self.assertEqual(problems_of('__version__ = "1"', "__init__.py"), [])
        self.assertEqual(problems_of('"""Doc."""\n\n__version__ = "1"\n', "__init__.py"), [])
        for source in (
            '__version__ = "1"\nOTHER = 2\n',
            '__version__ = "1"\ndef f():\n    return 1\n',
            "OTHER = 2\n",
            "",
            '__version__ = other = "1"\n',
            "import math\n" + '__version__ = "1"\n',
        ):
            with self.subTest(source=source):
                problems = [p for p in problems_of(source, "__init__.py") if "holds more" in p]
                self.assertEqual(len(problems), 1, source)
                self.assertIn("move the code into shuttle/shell/", problems[0])

    def test_other_files_are_not_held_to_the_thin_rule(self):
        self.assertEqual(problems_of("x = 1\ny = 2\n", "core/__init__.py"), [])
        self.assertEqual(problems_of("x = 1\ny = 2\n", "shell/__init__.py"), [])
        self.assertEqual(problems_of("x = 1\ny = 2\n", "world/__init__.py"), [])


class TestTheCoreImportsOnlyTheCoreAndAnAllowList(unittest.TestCase):
    def test_core_importing_a_shell_module_in_any_form_is_refused(self):
        for source in (
            "from shuttle import shell",
            "import shuttle.shell.run",
            "from shuttle.shell import run",
            "from shuttle.shell.run import run_steps",
            "from .. import shell",
            "from ..shell import run",
            "from ..shell.run import run_steps",
            "def f():\n    from shuttle.shell import records\n    return records",
            "def f():\n    from ..shell import cli\n    return cli",
        ):
            with self.subTest(source=source):
                problems = problems_of(source)
                self.assertEqual(len(problems), 1, problems)
                self.assertIn("the core imports shuttle.shell", problems[0])
                self.assertIn("a shell module", problems[0])

    def test_core_importing_the_entry_file_in_any_form_is_refused(self):
        for source in (
            "from shuttle import __main__",
            "from shuttle import __main__ as entry",
            "from .. import __main__",
            "import shuttle.__main__",
            "import shuttle.__main__ as entry",
            "from shuttle.__main__ import anything",
            "def f():\n    from shuttle import __main__\n    return __main__",
            "def f():\n    import shuttle.__main__\n",
            "from shuttle import __version__, __main__",
        ):
            with self.subTest(source=source):
                problems = problems_of(source, "core/new.py")
                self.assertEqual(len(problems), 1, problems)
                self.assertIn("the entry file", problems[0])
                self.assertIn("belongs to the shell", problems[0])

    def test_a_relative_form_from_a_sub_folder_reaches_the_entry_file_too(self):
        (problem,) = problems_of("from ... import __main__", "core/drivers/new.py")
        self.assertIn("belongs to the shell", problem)

    def test_the_only_dunder_the_core_may_take_from_the_package_is_the_version(self):
        self.assertEqual(problems_of("from shuttle import __version__"), [])
        self.assertEqual(problems_of("from shuttle import __version__ as v"), [])
        for name in ("__main__", "__path__", "__file__", "__doc__", "__anything__"):
            with self.subTest(name=name):
                (problem,) = problems_of(f"from shuttle import {name}")
                self.assertIn(f"shuttle.{name}", problem)

    def test_core_importing_a_module_outside_both_folders_is_refused(self):
        for source in ("from shuttle import run", "import shuttle.stray"):
            with self.subTest(source=source):
                (problem,) = problems_of(source)
                self.assertIn("neither shuttle/core/", problem)

    def test_a_relative_import_from_a_sub_folder_resolves_to_its_real_module(self):
        drivers = "core/drivers/command.py"
        self.assertEqual(problems_of("from .. import fixed", drivers), [])
        self.assertEqual(problems_of("from ..shapes import StepResult", drivers), [])
        self.assertEqual(problems_of("from . import sibling", drivers), [])
        self.assertTrue(problems_of("from ... import shell", drivers))
        self.assertTrue(problems_of("from ...shell import run", drivers))

    def test_core_importing_a_standard_library_module_off_the_allow_list_is_refused(self):
        for name in ("codecs", "zipfile", "tarfile", "fcntl", "gzip", "os", "sys", "builtins"):
            with self.subTest(name=name):
                problems = problems_of(f"import {name}")
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(f"the core imports {name}", problems[0])
                self.assertIn("allow-list", problems[0])


class TestTheWorldHoldsNoDecisionsAndTheShellReachesItOnlyWhereItIsWiredIn(unittest.TestCase):
    def test_the_world_may_import_the_standard_library_its_siblings_and_the_shapes_alone(self):
        for source in (
            "import os, subprocess, socket, signal",
            "from shuttle.core.shapes import Operations",
            "from shuttle.core import shapes",
            "import shuttle.core.shapes",
            "from shuttle.world import files",
            "from . import files",
            "from .files import FILES",
            "from shuttle import __version__",
            "print(open('f').read())",
        ):
            with self.subTest(source=source):
                self.assertEqual(problems_of(source, "world/real.py"), [])

    def test_the_world_importing_any_other_core_module_is_refused(self):
        for source in (
            "from shuttle.core import decisions",
            "from shuttle.core.decisions import build_header",
            "import shuttle.core.fixed",
            "from shuttle.core.drivers import command",
            "from ..core import fixed",
            "from ..core.decisions import conclude",
        ):
            with self.subTest(source=source):
                (problem,) = problems_of(source, "world/files.py")
                self.assertIn("the world imports shuttle.core", problem)
                self.assertIn("holds no decisions", problem)

    def test_the_world_importing_the_shell_or_the_entry_file_is_refused(self):
        for source in (
            "from shuttle.shell import run",
            "import shuttle.shell.records",
            "from shuttle import shell",
            "from ..shell import run",
            "from shuttle import __main__",
        ):
            with self.subTest(source=source):
                (problem,) = problems_of(source, "world/files.py")
                self.assertIn("the world imports shuttle.", problem)
                self.assertIn("a shell module", problem)

    def test_the_core_importing_the_world_in_any_form_is_refused(self):
        for source in (
            "from shuttle import world",
            "import shuttle.world.files",
            "from shuttle.world import real",
            "from shuttle.world.real import OPERATIONS",
            "from ..world import real",
            "def f():\n    from shuttle.world import files\n    return files",
        ):
            with self.subTest(source=source):
                (problem,) = problems_of(source, "core/new.py")
                self.assertIn("the core imports shuttle.world", problem)
                self.assertIn("a world module", problem)

    def test_the_shell_importing_the_world_is_refused_except_in_the_command_line_module(self):
        for source in (
            "from shuttle.world import real",
            "import shuttle.world.files",
            "from shuttle import world",
            "from ..world import real",
            "from shuttle.world.real import OPERATIONS",
        ):
            with self.subTest(source=source):
                (problem,) = problems_of(source, "shell/run.py")
                self.assertIn("the shell imports shuttle.world", problem)
                self.assertIn("only shell/cli.py", problem)
        self.assertEqual(problems_of("from shuttle.world import real", "shell/cli.py"), [])
        self.assertEqual(problems_of("from ..world import real", "shell/cli.py"), [])
        self.assertTrue(problems_of("from shuttle.world import real", "shell/deep/cli.py"))
        self.assertTrue(problems_of("from shuttle.world import real", "shell/x.py"))
        self.assertTrue(problems_of("from shuttle.world import real", "__main__.py"))


class TestNoLintIgnoreCoversTheBannedImportRule(unittest.TestCase):
    # Every spelling the rule test must refuse, from the suppression table
    # (tests/hostile/suppressions_table.py): all that ruff honours and the ones it does not.
    SPELLINGS = tuple(source for _, source, _, refused in SUPPRESSIONS if refused)

    def test_every_spelling_is_refused_naming_the_file_and_where_the_code_belongs(self):
        for source in self.SPELLINGS:
            for path in (CORE, "core/drivers/x.py", SHELL, WORLD, "__main__.py", "stray.py"):
                with self.subTest(source=source, path=path):
                    problems = [p for p in problems_of(source, path) if "lint ignore" in p]
                    self.assertEqual(len(problems), 1, problems)
                    self.assertIn(f"shuttle/{path} line ", problems[0])
                    self.assertIn("TID251", problems[0])
                    self.assertIn("belongs in shuttle/world/", problems[0])

    def test_the_line_number_is_the_comments(self):
        (problem,) = noqa_problems("x = 1\ny = 2\nimport os  # noqa: TID251\n", CORE)
        self.assertIn("shuttle/core/decisions.py line 3 ", problem)

    def test_each_comment_is_one_problem(self):
        self.assertEqual(len(noqa_problems("a = 1  # noqa\nb = 2  # noqa: TID251\n", CORE)), 2)

    def test_ignores_of_other_rules_and_words_that_only_look_alike_are_fine(self):
        for source in (
            "x = 1  # noqa: E501",
            "x = 1  # noqa: E501, F401",
            "x = 1  # noqa: E501 all callers pass it",
            "x = 1  # noqa: E501 t",
            "x = 1  # noqa: E501,F401 ti and tid are words",
            "# ruff: noqa: F401\nx = 1",
            "# ruff: disable[E501]\nx = 1",
            "x = 1  # a noqa mention in prose is not an ignore",
            "x = 'import os  # noqa'",
            'x = """\n# noqa\n"""',
            "x = 1  # nota bene",
            "x = 1  # noqanything",
            "x = 1  # type: ignore",
        ):
            with self.subTest(source=source):
                self.assertEqual(noqa_problems(source, CORE), [])

    def test_the_package_as_it_stands_carries_none(self):
        for path, source in package_files():
            with self.subTest(path=path):
                self.assertEqual(noqa_problems(source, path), [])


def top_modules_imported(source):
    """The top-level modules a source text imports, by parsing it (never by matching text)."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.add(node.module.split(".")[0])
    return found


class TestTheImportTable(unittest.TestCase):
    """tests/hostile/imports_table.py: the forms the reviews tried, each with its verdict."""

    @staticmethod
    def place(index, folder):
        return folder if folder.endswith(".py") else f"{folder}/row_{index:03d}.py"

    def test_the_rule_test_refuses_each_row_marked_both_or_rule_test_for_the_stated_reason(self):
        for index, (label, source, folder, caught_by, _, problem) in enumerate(IMPORTS):
            with self.subTest(label=label, source=source):
                self.assertIn(caught_by, ("both", "rule test", "lint", None))
                problems = check_module(source, self.place(index, folder))
                if caught_by in ("both", "rule test"):
                    self.assertTrue(problem, "a refused row says what the refusal must say")
                    self.assertTrue(
                        any(problem in p for p in problems),
                        f"refused, but not for that reason ({problem!r}): {problems}",
                    )
                else:
                    self.assertEqual(problem, "")
                    self.assertEqual(problems, [])

    def test_every_standard_library_module_on_the_allow_list_has_an_allowed_row(self):
        imported = {"core": set(), "shell": set()}
        for _, source, folder, caught_by, *_ in IMPORTS:
            if caught_by is None and folder.split("/")[0] in imported:
                imported[folder.split("/")[0]] |= top_modules_imported(source)
        self.assertEqual(CORE_STDLIB_ALLOWED - imported["core"], set())
        # the shell's list is the core's and one more; the one more has a row
        self.assertEqual((SHELL_STDLIB_ALLOWED - CORE_STDLIB_ALLOWED) - imported["shell"], set())

    def test_the_table_has_each_kind_of_row_and_no_row_twice(self):
        kinds = {caught for _, _, _, caught, *_ in IMPORTS}
        self.assertEqual(kinds, {"both", "rule test", "lint", None})
        labels = [label for label, *_ in IMPORTS]
        self.assertEqual(len(labels), len(set(labels)))
        places = [(source, folder) for _, source, folder, *_ in IMPORTS]
        self.assertEqual(len(places), len(set(places)))

    def test_a_known_gap_says_why_in_words(self):
        for label, _, _, caught_by, note, _ in IMPORTS:
            if "known gap" in note:
                with self.subTest(label=label):
                    self.assertIsNone(caught_by)
                    self.assertGreaterEqual(len(note.split()), 8, "say why, in a sentence")


class TestTheSuppressionTable(unittest.TestCase):
    """tests/hostile/suppressions_table.py: what the rule test must do with each spelling."""

    def test_the_rule_test_refuses_exactly_the_spellings_the_table_says_it_refuses(self):
        for label, source, _, refused in SUPPRESSIONS:
            with self.subTest(label=label, source=source):
                problems = [p for p in check_module(source, CORE) if "lint ignore" in p]
                self.assertEqual(bool(problems), refused)

    def test_the_rule_test_refuses_every_spelling_the_table_says_ruff_honours(self):
        # the table's column is checked against the real ruff in tests/command/
        # test_hostile_tables.py, which also derives "honoured" from ruff's own answer
        for label, source, honoured, _ in SUPPRESSIONS:
            if honoured:
                with self.subTest(label=label, source=source):
                    problems = [p for p in check_module(source, CORE) if "lint ignore" in p]
                    self.assertTrue(problems, "ruff honours it and the rule test lets it by")

    def test_the_table_holds_each_kind_of_spelling_once(self):
        sources = [source for _, source, _, _ in SUPPRESSIONS]
        self.assertEqual(len(sources), len(set(sources)))
        self.assertTrue(any(h for _, _, h, _ in SUPPRESSIONS))
        self.assertTrue(any(r and not h for _, _, h, r in SUPPRESSIONS))
        self.assertTrue(any(not r for _, _, _, r in SUPPRESSIONS))


class TestTheCoreMentionsNoBuiltinThatReachesTheWorld(unittest.TestCase):
    def test_every_form_of_mentioning_one_is_refused(self):
        for source in (
            "x = open('f')",
            "print('x')",
            "f = open\nf('x')",
            "g = print",
            "run(open)",
            "input()",
            "exec('1')",
            "eval('1')",
            "compile('1', 'f', 'eval')",
            "__import__('os')",
            "breakpoint()",
            "x = builtins",
            "f = __builtins__",
            "def f(open=1):\n    return open",
        ):
            with self.subTest(source=source):
                problems = problems_of(source)
                self.assertTrue(problems, source)
                self.assertIn("the core mentions", problems[0])
                self.assertIn("move that code to the world", problems[0])

    def test_builtins_open_is_refused_by_the_import_and_by_the_name(self):
        problems = problems_of("import builtins\nbuiltins.open('f')")
        self.assertTrue(any("the core imports builtins" in p for p in problems))
        self.assertTrue(any("the core mentions builtins" in p for p in problems))

    def test_a_name_that_only_looks_similar_is_fine(self):
        self.assertEqual(problems_of("opened = 1\nprinter = 2\nx = {'open': 1}['open']"), [])
        self.assertEqual(problems_of("def f(record):\n    return record.open"), [])

    def test_the_shell_may_not_either_and_the_world_may(self):
        for source in ("print(open('f').read())", "x = open('f')", "f = print", "input()"):
            with self.subTest(source=source):
                problems = problems_of(source, SHELL)
                self.assertTrue(problems, source)
                self.assertIn("the shell mentions", problems[0])
                self.assertIn("move that code to the world", problems[0])
                self.assertEqual(problems_of(source, WORLD), [])


class TestStandardLibraryOnly(unittest.TestCase):
    def test_a_third_party_import_is_refused_in_the_core_the_shell_and_sub_folders(self):
        for name in (CORE, SHELL, WORLD, "core/drivers/command.py", "shell/deep/thing.py"):
            for source in ("import requests", "from yaml import safe_load", "import numpy.linalg"):
                with self.subTest(name=name, source=source):
                    problems = problems_of(source, name)
                    self.assertTrue(
                        any("third-party" in p and "standard library only" in p for p in problems),
                        problems,
                    )

    def test_a_third_party_import_inside_a_function_is_refused(self):
        self.assertTrue(problems_of("def f():\n    import yaml", SHELL))

    def test_the_standard_library_and_the_package_itself_are_fine(self):
        self.assertEqual(problems_of("import json\nfrom shuttle.core import fixed", SHELL), [])
        self.assertEqual(problems_of("import json\nfrom shuttle.core import shapes", WORLD), [])

    def test_an_import_of_a_package_module_in_neither_folder_is_refused(self):
        problems = problems_of("from shuttle.ghost import x", SHELL)
        self.assertIn("neither shuttle/core/", problems[0])


class TestThePackageWalk(unittest.TestCase):
    def test_a_stray_module_and_a_third_folder_fail_the_walk(self):
        files = [(CORE, "x = 1"), ("stray.py", "x = 1"), ("extra/thing.py", "import yaml")]
        problems = check_package(files)
        self.assertTrue(any(p.startswith("stray.py: shuttle/stray.py sits") for p in problems))
        self.assertTrue(any("shuttle/extra/thing.py sits outside" in p for p in problems))
        self.assertEqual(len(problems), 2)

    def test_a_root_file_named_core_or_shell_fails_the_walk_beside_the_real_folder(self):
        files = [("core/__init__.py", ""), ("core.py", "X = 1"), ("shell.py", "X = 1")]
        problems = check_package(files)
        self.assertEqual(len(problems), 2)
        self.assertTrue(all("sits outside the three folders" in p for p in problems))

    def test_a_new_file_and_a_new_sub_folder_fail_the_walk_when_they_break_a_rule(self):
        files = [
            ("core/new_file.py", "import os"),
            ("core/fresh/thing.py", "import os"),
            ("shell/fresh/thing.py", "import os"),
            ("world/fresh/thing.py", "import os"),
        ]
        problems = check_package(files)
        self.assertEqual(len(problems), 3)
        self.assertEqual(
            sorted(p.split(":")[0] for p in problems),
            ["core/fresh/thing.py", "core/new_file.py", "shell/fresh/thing.py"],
        )
        self.assertTrue(all(" imports os" in p for p in problems))

    def test_the_walk_names_files_by_their_path_under_the_package(self):
        names = [path for path, _ in package_files()]
        self.assertIn("core/decisions.py", names)
        self.assertIn("core/drivers/command.py", names)
        self.assertIn("__main__.py", names)
        self.assertTrue(all("\\" not in n for n in names))


# ------------------------------------------------------------------ the real package


class TestThePackageItself(unittest.TestCase):
    def test_the_whole_package_tree_obeys_the_rules(self):
        files = package_files()
        self.assertGreater(len(files), 8)
        self.assertEqual(check_package(files), [])

    def test_the_walk_sees_every_python_file_under_the_package(self):
        counted = sum(name.endswith(".py") for _, _, files in os.walk(PACKAGE) for name in files)
        self.assertEqual(len(package_files()), counted)

    def test_a_folder_with_the_text_pycache_in_its_name_is_walked_and_so_is_a_real_one(self):
        with tempfile.TemporaryDirectory() as root:
            for place in ("core/p__pycache__q", "core/__pycache__", "core/__pycache__/deep"):
                os.makedirs(os.path.join(root, place))
                with open(os.path.join(root, place, "m.py"), "w") as f:
                    f.write("# ruff: noqa\nimport os\n")
            with open(os.path.join(root, "core", "__pycache__", "m.cpython-312.pyc"), "wb") as f:
                f.write(b"\0")
            found = [path for path, _ in package_files(root)]
            self.assertEqual(
                found,
                ["core/__pycache__/deep/m.py", "core/__pycache__/m.py", "core/p__pycache__q/m.py"],
            )
            problems = check_package(package_files(root))
            self.assertEqual(len(problems), 6, problems)  # a lint ignore and the import, each
            self.assertTrue(all(p.startswith("core/") for p in problems))


class TestNoTestPatchesAnything(unittest.TestCase):
    """A stand-in is passed in, never put in by name. By value, over source text."""

    REFUSED = (
        "import unittest.mock",
        "import unittest.mock as m",
        "from unittest import mock",
        "from unittest.mock import patch",
        "from unittest.mock import MagicMock",
        "import mock",
        "from mock import patch",
        "from unittest import mock as m",
        "x = patch('a.b')",
        "import x\nx.patch('a')",
        "@patch('a.b')\ndef t(m): pass",
        "@mock.patch.object(a, 'b')\ndef t(m): pass",
        "with x.patch.object(a, 'b'): pass",
        "with patch.dict(os.environ, {}): pass",
        "import os\nos.getcwd = lambda: '/'",
        "import sys\nsys.stdout = None",
        "import os\nos.environ.clear_hook = 1",
        "from shuttle.shell import run\nrun.STEPS = ()",
        "from shuttle.shell import run\nrun.STEPS += ()",
        "from shuttle.shell import run\ndel run.STEPS",
        "from shuttle.shell import run\nrun.a.b.c = 1",
        "from shuttle.shell import run\nrun.f().x = 1",
        "from shuttle.shell import run as r\nr.STEPS = ()",
        "import importlib\nm = importlib.import_module('x')\nm.y = 1",
        "import os.path\nos.path.join = None",
        "import os\nsetattr(os, 'getcwd', None)",
        "import os\nsetattr(os.path, 'join', None)",
        "import os\nfor os.name in (1, 2): pass",
        "import os\nos.x: int = 1",
        "import os\nwith x() as os.y: pass",
    )
    ALLOWED = (
        "import os\nos.environ['X'] = '1'",
        "import os\nos.environ.pop('X', None)",
        "import sys\nsys.path.insert(0, '.')",
        "import unittest\nclass T(unittest.TestCase):\n    def setUp(self):\n        self.x = 1",
        "class A: pass\na = A()\na.x = 1",
        "state = {}\nstate['signal'] = 'SIGINT'",
        "def f(world):\n    world.t = 1.0",
        "import os\nx = os.path.join('a', 'b')",
        "import os\nwith open('f') as handle:\n    handle.x = 1",
        "import os\nfor name in os.listdir('.'):\n    pass",
        "patched = 1\nx = patched + 1",
        "import re\nre.compile('patch')",
        "def patch_up(): pass\npatch_up()",
        "import os\nsetattr(object(), 'x', 1)",
        "from dataclasses import dataclass\n@dataclass\nclass C:\n    x: int = 1",
    )

    def test_each_way_of_putting_a_stand_in_in_by_name_is_refused(self):
        for source in self.REFUSED:
            with self.subTest(source=source):
                self.assertTrue(mocking_problems(source, "x/test_y.py"), source)

    def test_passing_things_in_and_setting_items_and_look_alikes_are_fine(self):
        for source in self.ALLOWED:
            with self.subTest(source=source):
                self.assertEqual(mocking_problems(source, "x/test_y.py"), [])

    def test_a_refusal_names_the_file_the_line_and_what_was_done(self):
        (problem,) = mocking_problems("x = 1\nimport sys\nsys.stdout = None\n", "by_value/t.py")
        self.assertIn("tests/by_value/t.py line 3", problem)
        self.assertIn("sys.stdout", problem)

    def test_no_test_under_tests_patches_anything_except_the_ones_named_with_a_reason(self):
        self.assertEqual(set(files_that_patch()), set(MOCKING_EXEMPT))

    def test_every_exempt_file_exists_has_a_reason_and_still_patches(self):
        for path, reason in MOCKING_EXEMPT.items():
            with self.subTest(path=path):
                self.assertTrue(os.path.exists(os.path.join(ROOT, "tests", path)))
                self.assertGreaterEqual(len(reason.split()), 8, "say why, in a sentence")
                self.assertIn(path, files_that_patch(), "no longer patches: remove it")


class TestNotTestedMarkers(unittest.TestCase):
    """A line left deliberately untested says why: `# not tested: <reason>` (see report.py)."""

    def test_a_marker_with_a_reason_is_fine_and_one_without_fails_naming_the_file(self):
        self.assertEqual(report.find_markers("shuttle/a.py", "x = 1  # not tested: why\n")[1], [])
        problems = report.find_markers("shuttle/a.py", "x = 1  # not tested:\n")[1]
        self.assertEqual(len(problems), 1)
        self.assertIn("shuttle/a.py line 1", problems[0])
        self.assertIn("no reason", problems[0])

    def test_every_marker_in_the_package_and_the_checks_has_a_reason(self):
        paths = [
            os.path.join(where, name)
            for folder in ("shuttle", "checks")
            for where, _, names in os.walk(os.path.join(ROOT, folder))
            for name in sorted(names)
            if name.endswith(".py")
        ]
        problems = []
        for path in paths:
            rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
            problems += report.find_markers(rel, _read(path))[1]
        self.assertEqual(problems, [])


class TestTheLinterAgreesWithTheFolders(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "pyproject.toml"), "rb") as f:
            config = tomllib.load(f)["tool"]
        self.lint = config["ruff"]["lint"]
        self.assertNotIn("shuttle", config, "the folders are the classification: no table")

    def test_the_one_ban_list_bans_the_entry_file_and_no_other_part_of_the_package(self):
        banned = set(self.lint["flake8-tidy-imports"]["banned-api"])
        ours = {m for m in banned if m.split(".")[0] == "shuttle"}
        self.assertEqual(ours, {"shuttle.__main__"})

    def test_ban_messages_name_the_world_folder_for_a_library_and_the_shell_for_the_package(self):
        banned = self.lint["flake8-tidy-imports"]["banned-api"]
        for name, entry in banned.items():
            with self.subTest(name=name):
                where = "shuttle/shell/" if name.split(".")[0] == "shuttle" else "shuttle/world/"
                self.assertIn(where, entry["msg"])
                self.assertNotIn("per-file-ignores", entry["msg"])

    def test_only_the_world_and_the_tests_are_exempt_from_the_ban(self):
        exempt = {
            path for path, rules in self.lint["per-file-ignores"].items() if "TID251" in rules
        }
        self.assertEqual(exempt, {"shuttle/world/**", "tests/**"})

    def test_relative_imports_are_banned_so_the_ban_cannot_be_walked_around(self):
        self.assertEqual(self.lint["flake8-tidy-imports"]["ban-relative-imports"], "all")

    def test_every_standard_library_module_the_linter_bans_is_off_both_allow_lists(self):
        banned = {m for m in self.lint["flake8-tidy-imports"]["banned-api"] if "." not in m}
        self.assertEqual(banned & CORE_STDLIB_ALLOWED, set())
        self.assertEqual(banned & SHELL_STDLIB_ALLOWED, set())


# ------------------------------------------ by-value tests start no process

BY_VALUE = os.path.join(ROOT, "tests", "by_value")
EXAMPLE = "tests/by_value/test_example.py"
_FINDING = re.compile(r"^.* line (\d+): (.*?), which ")


def found(source, path=EXAMPLE):
    """(line, what) of each finding, in the order the rule gives them."""
    return [
        (int(m[1]), m[2])
        for m in (_FINDING.match(p) for p in process_problems(source, path))
        if m is not None
    ]


def _refused_rows():
    """(label, source, expected findings, path): one row per spelling the rule promises to refuse."""
    rows = []

    def add(label, source, *expected, path=EXAMPLE):
        rows.append((label, source, list(expected), path))

    for module in ("subprocess", "multiprocessing", "pty", "posix", "_posixsubprocess"):
        add(f"import {module}", f"import {module}\n", (1, f"imports {module}"))
        add(f"aliased {module}", f"import {module} as m\n", (1, f"imports {module}"))
        add(f"from {module}", f"from {module} import thing\n", (1, f"imports {module}"))
        add(f"{module} in a function", f"def f():\n    import {module}\n", (2, f"imports {module}"))
        add(
            f"{module} multiline",
            f"from {module} import (\n    a,\n    b,\n)\n",
            (1, f"imports {module}"),
        )
    add(
        "a submodule of multiprocessing",
        "import multiprocessing.pool\n",
        (1, "imports multiprocessing"),
    )
    add(
        "a from-import of its submodule",
        "from multiprocessing.pool import Pool\n",
        (1, "imports multiprocessing"),
    )
    add(
        "subprocess wrappers",
        "from subprocess import run, Popen, check_output\n",
        (1, "imports subprocess"),
    )
    add("star import from asyncio", "from asyncio import *\n", (1, "imports * from asyncio"))
    add(
        "star import from concurrent.futures",
        "from concurrent.futures import *\n",
        (1, "imports * from concurrent.futures"),
    )
    add("star import from os", "from os import *\n", (1, "imports * from os"))
    for name in OS_PROCESS_NAMES:
        add(f"os.{name} read", f"import os\nos.{name}(a)\n", (2, f"uses os.{name}"))
        add(f"os.{name} through an alias", f"import os as m\nm.{name}(a)\n", (2, f"uses os.{name}"))
        add(f"os.{name} imported", f"from os import {name}\n", (1, f"imports os.{name}"))
        add(
            f"os.{name} imported as",
            f"from os import {name} as run\nrun(a)\n",
            (1, f"imports os.{name}"),
        )
        add(
            f"os.{name} by a literal import",
            f'__import__("os").{name}(a)\n',
            (1, f"uses os.{name}"),
        )
    for kind in ("exec", "shell"):
        call = f"create_subprocess_{kind}"
        add(f"asyncio.{call}", f"import asyncio\nasyncio.{call}(a)\n", (2, f"uses asyncio.{call}"))
        add(
            f"asyncio.{call} imported",
            f"from asyncio import {call}\n",
            (1, f"imports asyncio.{call}"),
        )
        add(
            f"asyncio.subprocess.{call}",
            f"import asyncio\nasyncio.subprocess.{call}(a)\n",
            (2, f"uses asyncio.subprocess.{call}"),
        )
        add(
            f"asyncio.subprocess.{call} imported",
            f"from asyncio.subprocess import {call}\n",
            (1, f"imports asyncio.subprocess.{call}"),
        )
        add(
            f"{call} through the subprocess module of asyncio",
            f"from asyncio import subprocess\nsubprocess.{call}(a)\n",
            (2, f"uses asyncio.subprocess.{call}"),
        )
        add(
            f"loop.subprocess_{kind}",
            f"async def f(loop):\n    await loop.subprocess_{kind}(a)\n",
            (2, f"calls .subprocess_{kind}()"),
        )
    pool = "concurrent.futures.ProcessPoolExecutor"
    add("the pool class", f"import concurrent.futures\n{pool}()\n", (2, f"uses {pool}"))
    add(
        "the pool imported",
        "from concurrent.futures import ProcessPoolExecutor\n",
        (1, f"imports {pool}"),
    )
    add(
        "the pool from its process module",
        "from concurrent.futures.process import ProcessPoolExecutor\n",
        (1, "imports concurrent.futures.process.ProcessPoolExecutor"),
    )
    add(
        "the pool through its process module",
        "import concurrent.futures.process as p\np.ProcessPoolExecutor()\n",
        (2, "uses concurrent.futures.process.ProcessPoolExecutor"),
    )
    add(
        "the pool through futures",
        "from concurrent import futures\nfutures.ProcessPoolExecutor()\n",
        (2, f"uses {pool}"),
    )
    add("a literal __import__", '__import__("subprocess")\n', (1, "imports subprocess"))
    add(
        "a literal import_module",
        'import importlib\nimportlib.import_module("multiprocessing.pool")\n',
        (2, "imports multiprocessing"),
    )
    add(
        "an aliased import_module",
        'from importlib import import_module as im\nim("pty")\n',
        (2, "imports pty"),
    )
    add(
        "a module made by import_module, then used",
        'import importlib\nm = importlib.import_module("os")\nm.fork()\n',
        (3, "uses os.fork"),
    )
    add(
        "star import from asyncio.subprocess",
        "from asyncio.subprocess import *\n",
        (1, "imports * from asyncio.subprocess"),
    )
    add(
        "star import from the process pool module",
        "from concurrent.futures.process import *\n",
        (1, "imports * from concurrent.futures.process"),
    )
    add(
        "importlib.__import__",
        'import importlib\nimportlib.__import__("subprocess")\n',
        (2, "imports subprocess"),
    )
    add(
        "a relative literal import_module with a literal package",
        "import importlib\nimportlib.import_module('.real_run', 'rehearsal')\n",
        (2, "imports rehearsal.real_run"),
    )
    add(
        "a relative literal with the package as a keyword",
        "import importlib\nimportlib.import_module('.real_run', package='tests.rehearsal')\n",
        (2, "imports rehearsal.real_run"),
    )
    add(
        "a two-dot relative literal",
        "import importlib\nimportlib.import_module('..real_run', 'tests.rehearsal.sub')\n",
        (2, "imports rehearsal.real_run"),
    )
    return rows


def _rehearsal_rows():
    rows = []
    for module in ("real_run", "pool_launcher", "real_place", "session_tool", "the_boundary"):
        what = f"imports rehearsal.{module}"
        rows += [
            (f"import {module}", f"import rehearsal.{module}\n", [(1, what)], EXAMPLE),
            (
                f"from rehearsal import {module}",
                f"from rehearsal import {module}\n",
                [(1, what)],
                EXAMPLE,
            ),
            (
                f"from its module {module}",
                f"from rehearsal.{module} import x\n",
                [(1, what)],
                EXAMPLE,
            ),
            (
                f"under tests: {module}",
                f"from tests.rehearsal import {module}\n",
                [(1, what)],
                EXAMPLE,
            ),
            (f"relative {module}", f"from ..rehearsal import {module}\n", [(1, what)], EXAMPLE),
            (f"literal {module}", f'__import__("rehearsal.{module}")\n', [(1, what)], EXAMPLE),
        ]
    whole = "imports the whole rehearsal package"
    rows += [
        ("the package", "import rehearsal\n", [(1, whole)], EXAMPLE),
        ("the package from tests", "from tests import rehearsal\n", [(1, whole)], EXAMPLE),
        ("the package, relative", "from .. import rehearsal\n", [(1, whole)], EXAMPLE),
        (
            "the package, literal",
            'import importlib\nimportlib.import_module("tests.rehearsal")\n',
            [(2, whole)],
            EXAMPLE,
        ),
        (
            "a star import from the package",
            "from rehearsal import *\n",
            [(1, "imports rehearsal.*")],
            EXAMPLE,
        ),
        (
            "one bad name among good ones",
            "from rehearsal import scene, real_run, receipts\n",
            [(1, "imports rehearsal.real_run")],
            EXAMPLE,
        ),
        (
            "read through the package after a submodule import",
            "import rehearsal.scene\nrehearsal.real_run.start()\n",
            [(2, "imports rehearsal.real_run")],
            EXAMPLE,
        ),
        (
            "multiline",
            "from rehearsal import (\n    scene,\n    real_run,\n)\n",
            [(3, "imports rehearsal.real_run")],
            EXAMPLE,
        ),
    ]
    return rows


def _passed_rows():
    """(label, source, path): what the rule lets through."""
    rows = [
        (
            "ordinary os and path use",
            'import os\nos.path.join("a", "b")\nos.getcwd()\nos.environ["X"]\n',
        ),
        (
            "an os-like method on another object",
            'thing.system("x")\nself.fork()\nobj.popen()\nloop.run()\n',
        ),
        ("comments", "# import subprocess\n# os.system('x')\nx = 1\n"),
        ("a docstring", '"""Runs import subprocess and os.system(1) in the example."""\n'),
        (
            "the launch text quoted as fixture data",
            'SOURCE = "import subprocess\\nresult = subprocess.run(CMD)\\n"\n',
        ),
        ("a command list used as data", 'CMD = ["echo", "hi", "os.system"]\nrun = print\n'),
        (
            "a product import and identity check",
            "from shuttle.world import processes\nfrom shuttle import world\nassert MEANS.start_process is processes.start\n",
        ),
        (
            "a call through a product helper",
            'from shuttle.world import processes\nprocesses.start(["x"])\n',
        ),
        (
            "a checks helper loaded by name",
            'import importlib\nreport = importlib.import_module("report")\nreport.find_markers("x")\n',
        ),
        ("a relative import of a sibling helper", "from . import box_calls\n"),
        (
            "a call into the simulated world",
            "from rehearsal import simulated_world as sim\nworld = sim.SimulatedWorld()\nworld.start(a)\n",
        ),
        ("a name made at run time", 'import os\nname = "sys" + "tem"\ngetattr(os, name)\n'),
        (
            "a literal import of an ordinary module",
            'import importlib\nimportlib.import_module("by_value.test_waiting")\n',
        ),
        ("os.path imported as p", 'import os.path as p\np.join("a")\n'),
        (
            "a threads-only executor",
            "from concurrent.futures import ThreadPoolExecutor\nfrom asyncio import sleep\n",
        ),
    ]
    for module in sorted(REVIEWED_REHEARSAL):
        rows += [
            (f"import {module}", f"import rehearsal.{module}\nrehearsal.{module}.x\n"),
            (f"from rehearsal import {module}", f"from rehearsal import {module}\n"),
            (f"{module} under tests", f"from tests.rehearsal import {module}\n"),
            (f"{module}, relative", f"from ..rehearsal import {module}\n"),
            (f"a symbol of {module}", f"from rehearsal.{module} import x, y\n"),
            (
                f"{module}, literal",
                f'import importlib\nimportlib.import_module("rehearsal.{module}")\n',
            ),
        ]
    rows += [
        (
            "a reviewed module read through its full tests name",
            "import tests.rehearsal.scene\ntests.rehearsal.scene.x\n",
        ),
        (
            "a reviewed module by a relative literal",
            "import importlib\nimportlib.import_module('.scene', 'rehearsal')\n",
        ),
        (
            "a relative literal with no literal package",
            "import importlib\nimportlib.import_module('.real_run', pkg)\n",
        ),
        ("an alias for a reviewed module", "from rehearsal import scene as scenes\nscenes.x\n"),
    ]
    return rows


# What a name holds, by scope. Each row is a source and what the rule finds; the cases the
# scope leaves open take the conservative answer, a binding kept, so the access is refused.
_BINDING_ROWS = [
    (
        "a local ordinary value shadows the import",
        'import os\ndef f():\n    os = object()\n    os.system("x")\n',
        [],
    ),
    ("a parameter shadows the import", 'import os\ndef f(os):\n    os.system("x")\n', []),
    ("a lambda parameter shadows it", 'import os\nf = lambda os: os.system("x")\n', []),
    (
        "a copy of the import is still the import",
        'import os\no = os\no.system("x")\n',
        [(3, "uses os.system")],
    ),
    (
        "rebinding the original leaves the copy",
        'import os as m\no = m\nm = object()\nm.system("x")\no.system("y")\n',
        [(5, "uses os.system")],
    ),
    (
        "a copy, then the original is read",
        'import os\no = os\nos.system("x")\n',
        [(3, "uses os.system")],
    ),
    ("os.path then an ordinary use", 'import os.path\nos.path.join("a")\n', []),
    ("os.path then os.system", 'import os.path\nos.system("x")\n', [(2, "uses os.system")]),
    ("os.path as p, then p.join", 'import os.path as p\np.join("a")\n', []),
    (
        "an import inside a function",
        'def f():\n    import os\n    os.system("x")\n',
        [(3, "uses os.system")],
    ),
    (
        "an import in a function is not seen outside it",
        'def f():\n    import os\nos.system("x")\n',
        [],
    ),
    ("a binding made inside if", 'if c:\n    import os\nos.system("x")\n', [(3, "uses os.system")]),
    (
        "a rebinding inside if keeps the binding",
        'import os\nif c:\n    os = 1\nos.system("x")\n',
        [(4, "uses os.system")],
    ),
    (
        "a rebinding in an except block keeps the binding",
        'try:\n    import os\nexcept ImportError:\n    os = None\nos.system("x")\n',
        [(5, "uses os.system")],
    ),
    (
        "a rebinding in a for loop keeps the binding",
        'import os\nfor os in xs:\n    pass\nos.system("x")\n',
        [(4, "uses os.system")],
    ),
    (
        "a binding made inside with",
        'with c():\n    import os\nos.system("x")\n',
        [(3, "uses os.system")],
    ),
    (
        "with ... as an ordinary value clears it",
        'import os\nwith c() as os:\n    pass\nos.system("x")\n',
        [],
    ),
    (
        "a pair assignment copies the import",
        'import os\nm, n = os, 1\nm.system("x")\n',
        [(3, "uses os.system")],
    ),
    ("a pair assignment clears it", 'import os\nos, n = 1, 2\nos.system("x")\n', []),
    (
        "an unpacking of unknown values keeps it",
        'import os\nos, n = pair()\nos.system("x")\n',
        [(3, "uses os.system")],
    ),
    (
        "a starred unpacking keeps it",
        'import os\nos, *n = 1, 2\nos.system("x")\n',
        [(3, "uses os.system")],
    ),
    ("del keeps the binding", 'import os\ndel os\nos.system("x")\n', [(3, "uses os.system")]),
    (
        "a walrus copy is the import",
        'import os\nif (o := os):\n    o.system("x")\n',
        [(3, "uses os.system")],
    ),
    (
        "a walrus with an ordinary value keeps it",
        'import os\n(os := 5)\nos.system("x")\n',
        [(3, "uses os.system")],
    ),
    (
        "an augmented assignment keeps it",
        'import os\nos += 1\nos.system("x")\n',
        [(3, "uses os.system")],
    ),
    (
        "a class body name shadows within the class",
        'import os\nclass C:\n    os = object()\n    os.system("x")\n',
        [],
    ),
    (
        "a class body copy is the import",
        'import os\nclass C:\n    o = os\n    o.system("x")\n',
        [(4, "uses os.system")],
    ),
    (
        "a class body name is not seen from its methods",
        'import os\nclass C:\n    os = object()\n    def f(self):\n        os.system("x")\n',
        [(5, "uses os.system")],
    ),
    (
        "a comprehension variable shadows the import",
        "import os\nxs = [os.system(c) for os in cs]\n",
        [],
    ),
    (
        "a comprehension over another variable does not",
        "import os\nxs = [os.system(c) for c in cs]\n",
        [(2, "uses os.system")],
    ),
    (
        "a default that is the import is the import inside the function",
        'import os\ndef f(o=os):\n    o.system("x")\n',
        [(3, "uses os.system")],
    ),
    (
        "a keyword-only default is too",
        'import os\ndef f(*, o=os):\n    o.system("x")\n',
        [(3, "uses os.system")],
    ),
    (
        "a lambda default is too",
        'import os\nf = lambda o=os: o.system("x")\n',
        [(2, "uses os.system")],
    ),
    ("an ordinary default is not", 'import os\ndef f(o=1):\n    o.system("x")\n', []),
    ("a def of the same name shadows it", 'import os\ndef os():\n    pass\nos.system("x")\n', []),
]


class TestNoByValueProcess(unittest.TestCase):
    """The by-value rule, by value: source text and a path in, findings out."""

    def check_rows(self, rows):
        for label, source, expected, path in rows:
            with self.subTest(label):
                problems = process_problems(source, path)
                self.assertEqual(found(source, path), expected, problems)
                self.assertEqual(len(problems), len(expected), problems)
                for (line, _), problem in zip(expected, problems, strict=True):
                    self.assertTrue(problem.startswith(f"{path} line {line}: "), problem)
                    fix = REHEARSAL_FIX if "rehearsal" in problem.split(":")[1] else PROCESS_FIX
                    self.assertTrue(problem.endswith(f": {fix}"), problem)

    def test_each_refused_spelling_is_found_with_its_path_line_capability_and_fix(self):
        self.check_rows(_refused_rows())

    def test_an_unreviewed_rehearsal_module_or_the_whole_package_is_refused(self):
        self.check_rows(_rehearsal_rows())

    def test_each_spelling_the_rule_lets_through_gives_nothing(self):
        for label, source in _passed_rows():
            with self.subTest(label):
                self.assertEqual(process_problems(source, EXAMPLE), [])

    def test_what_a_name_holds_follows_the_scope_it_is_read_in(self):
        for label, source, expected in _BINDING_ROWS:
            with self.subTest(label):
                self.assertEqual(found(source), expected, process_problems(source, EXAMPLE))

    def test_two_findings_on_different_lines_come_in_source_order(self):
        source = "\n" * 8 + "import pty\nimport subprocess\n"
        problems = process_problems(source, EXAMPLE)
        self.assertEqual(
            [(line, w.split(",")[0]) for line, w in found(source)],
            [(9, "imports pty"), (10, "imports subprocess")],
        )
        self.assertTrue(problems[0].startswith(f"{EXAMPLE} line 9: "))
        self.assertTrue(problems[1].startswith(f"{EXAMPLE} line 10: "))

    def test_two_findings_on_one_line_are_each_named(self):
        problems = process_problems("import pty, subprocess\n", EXAMPLE)
        self.assertEqual(
            [w for _, w in found("import pty, subprocess\n")], ["imports pty", "imports subprocess"]
        )
        self.assertEqual(len(problems), 2)

    def test_a_source_that_does_not_parse_is_a_finding_with_the_parsers_line(self):
        (problem,) = process_problems("x = 1\ny = (\n", EXAMPLE)
        self.assertTrue(problem.startswith(f"{EXAMPLE} line 2: cannot be parsed ("), problem)
        (problem,) = process_problems("x = 1\0\n", EXAMPLE)
        self.assertIn("cannot be parsed", problem)

    def test_a_source_nested_past_what_can_be_walked_is_a_finding_not_a_crash(self):
        (problem,) = process_problems("x = " + "+".join(["1"] * 30000) + "\n", EXAMPLE)
        self.assertTrue("nested too deeply" in problem or "cannot be parsed" in problem, problem)

    def test_a_path_is_shown_with_its_control_characters_escaped(self):
        (problem,) = process_problems("import pty\n", "tests/by_value/a\nb\x1b.py")
        self.assertTrue(problem.startswith("tests/by_value/a\\nb\\x1b.py line 1: "), problem)
        self.assertNotIn("\n", problem)

    def test_the_docstring_states_what_is_outside_the_claim(self):
        doc = process_problems.__doc__
        for phrase in ("shuttle.world", "checks/", "computed names", "not a proof"):
            with self.subTest(phrase):
                self.assertIn(phrase, doc.replace("Computed", "computed"))

    def test_the_reviewed_rehearsal_modules_are_the_nine_the_by_value_tests_use(self):
        nine = ["caller_environment", "contract", "driver_fixtures", "pi_tool", "published_samples"]
        nine += ["receipts", "scene", "simulated_world", "statements"]
        self.assertEqual(sorted(REVIEWED_REHEARSAL), sorted(nine))
        for name in nine:
            folder = os.path.join(ROOT, "tests", "rehearsal")
            with self.subTest(name):
                self.assertTrue(
                    os.path.exists(os.path.join(folder, name + ".py"))
                    or os.path.isdir(os.path.join(folder, name))
                )


# The shape of an old test that put a real process in the by-value stage: the import on line 5 and
# the call on line 96, in a source text only. Nothing here is imported or run.
HISTORICAL = "\n" * 4 + "import subprocess\n" + "\n" * 90 + "result = subprocess.run(CMD)\n"


class TestNoByValueProcessScan(unittest.TestCase):
    """The shell around the rule: which files it reads and what it does when it cannot."""

    def scratch(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.join(folder.name, "tests", "by_value")
        os.makedirs(root)
        return folder.name, root

    def only(self, problems):
        """The one problem expected; a different count fails by assertion, with the list."""
        self.assertEqual(len(problems), 1, problems)
        return problems[0]

    def put(self, root, name, text, mode="w"):
        path = os.path.join(root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, mode) as f:
            f.write(text)
        return path

    def test_the_fixture_is_the_old_shape(self):
        lines = HISTORICAL.split("\n")
        self.assertEqual(lines[4], "import subprocess")
        self.assertEqual(lines[95], "result = subprocess.run(CMD)")

    def test_the_old_shape_is_refused_at_line_5_by_value_and_through_the_scan(self):
        base, root = self.scratch()
        (problem,) = process_problems(HISTORICAL, EXAMPLE)
        self.assertTrue(problem.startswith(f"{EXAMPLE} line 5: imports subprocess"), problem)
        self.put(root, "nested/deeper/test_old.py", HISTORICAL)
        problem = self.only(process_scan(root, base))
        self.assertTrue(
            problem.startswith(
                "tests/by_value/nested/deeper/test_old.py line 5: imports subprocess"
            ),
            problem,
        )
        self.assertIn(PROCESS_FIX, problem)

    def test_a_clean_file_and_a_file_that_is_not_python_pass(self):
        base, root = self.scratch()
        self.put(root, "test_clean.py", "import os\nos.getcwd()\n")
        self.put(root, "notes.txt", "import subprocess\nos.system(1)\n")
        self.put(root, "sub/data.json", "{}")
        self.assertEqual(process_scan(root, base), [])

    def test_every_offending_file_is_reported_in_path_order(self):
        base, root = self.scratch()
        self.put(root, "b.py", "import pty\n")
        self.put(root, "a/c.py", "import posix\n")
        problems = process_scan(root, base)
        self.assertEqual(
            [p.split(" line ")[0] for p in problems],
            ["tests/by_value/a/c.py", "tests/by_value/b.py"],
        )

    def test_a_missing_root_and_a_root_that_is_a_file_fail_naming_the_path(self):
        base, root = self.scratch()
        problem = self.only(process_scan(os.path.join(root, "absent"), base))
        self.assertTrue(
            problem.startswith("tests/by_value/absent: the by-value folder is missing"), problem
        )
        path = self.put(root, "afile.py", "x = 1\n")
        problem = self.only(process_scan(path, base))
        self.assertTrue(
            problem.startswith("tests/by_value/afile.py: the by-value folder is missing"), problem
        )

    def test_a_folder_that_cannot_be_listed_fails_naming_it_whoever_runs_the_test(self):
        base, root = self.scratch()
        self.put(root, "sub/test_a.py", "x = 1\n")
        sub = os.path.join(root, "sub")

        def walker(top, onerror):
            onerror(PermissionError(13, "Permission denied", sub))
            return iter(())

        problem = self.only(process_scan(root, base, walk=walker))
        self.assertTrue(
            problem.startswith("tests/by_value/sub: cannot be listed (Permission denied)"), problem
        )

    def test_a_mode_000_folder_fails_the_scan_where_the_user_cannot_read_it(self):
        base, root = self.scratch()
        self.put(root, "sub/test_a.py", "import pty\n")
        sub = os.path.join(root, "sub")
        os.chmod(sub, 0)
        self.addCleanup(os.chmod, sub, 0o700)
        if os.access(sub, os.R_OK | os.X_OK):
            self.skipTest("this user can read a mode 000 folder; the injected walker covers it")
        problem = self.only(process_scan(root, base))
        self.assertTrue(problem.startswith("tests/by_value/sub: cannot be listed"), problem)

    def test_a_file_that_cannot_be_read_fails_naming_it(self):
        base, root = self.scratch()
        os.symlink(os.path.join(root, "nowhere"), os.path.join(root, "gone.py"))
        self.put(root, "test_ok.py", "x = 1\n")
        problem = self.only(process_scan(root, base))
        self.assertTrue(problem.startswith("tests/by_value/gone.py: cannot be checked ("), problem)
        self.assertTrue(problem.endswith("the scan is incomplete"), problem)

        def reader(path):
            raise OSError(5, "Input/output error")

        problems = process_scan(root, base, read=reader)
        self.assertEqual(len(problems), 2)
        self.assertTrue(all(": cannot be checked (" in p for p in problems), problems)

    def test_a_file_that_is_not_text_python_can_read_fails_naming_it(self):
        base, root = self.scratch()
        self.put(root, "test_bytes.py", b"x = '\xff'\n", mode="wb")
        problem = self.only(process_scan(root, base))
        self.assertTrue(
            problem.startswith("tests/by_value/test_bytes.py: cannot be checked ("), problem
        )

    def test_a_failure_of_the_rule_itself_is_a_failed_scan_naming_the_file(self):
        base, root = self.scratch()
        self.put(root, "test_a.py", "x = 1\n")
        problem = self.only(process_scan(root, base, read=lambda path: 5))
        self.assertTrue(
            problem.startswith("tests/by_value/test_a.py: cannot be checked (TypeError)")
        )

    def test_a_file_with_a_syntax_error_fails_naming_it_and_the_line(self):
        base, root = self.scratch()
        self.put(root, "test_bad.py", "x = 1\ny = (\n")
        problem = self.only(process_scan(root, base))
        self.assertTrue(
            problem.startswith("tests/by_value/test_bad.py line 2: cannot be parsed"), problem
        )

    def test_a_link_to_a_folder_is_named_because_the_walk_does_not_enter_it(self):
        base, root = self.scratch()
        elsewhere = os.path.join(base, "elsewhere")
        os.makedirs(elsewhere)
        self.put(elsewhere, "test_x.py", "import pty\n")
        os.symlink(elsewhere, os.path.join(root, "linked"))
        problem = self.only(process_scan(root, base))
        self.assertTrue(problem.startswith("tests/by_value/linked: a link to a folder"), problem)

    def test_a_path_with_a_newline_in_it_is_shown_escaped(self):
        base, root = self.scratch()
        self.put(root, "a\nb.py", "import pty\n")
        problem = self.only(process_scan(root, base))
        self.assertTrue(problem.startswith("tests/by_value/a\\nb.py line 1: "), problem)

    def test_the_by_value_folder_takes_no_capability_the_rule_lists(self):
        self.assertEqual(process_scan(BY_VALUE, ROOT), [])


if __name__ == "__main__":
    unittest.main()
