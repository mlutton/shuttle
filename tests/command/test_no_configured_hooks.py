"""Reference writes in linked working copies, against git's own configuration reader."""

import importlib
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from shuttle.core import place
from shuttle.core.shapes import LimitPassed
from shuttle.shell import the_place
from shuttle.world import git as world_git

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_place = importlib.import_module("rehearsal.real_place")
fingerprints = importlib.import_module("command.test_fingerprints")

EVENT = "reference-transaction"
AWKWARD = ("a b", "a.b", "a=b", 'a"b', "a\\b", "a\tb", "a\rb", "", os.fsdecode(b"a\xffb"))
SECONDS = 8.0
BRANCH = "refs/heads/written"
FREEZE = place.freeze_reference("hook-list")


def require_git(test):
    version = subprocess.check_output(["git", "--version"], env=real_place.environment())
    found = re.search(rb"(\d+)\.(\d+)", version)
    test.assertIsNotNone(found)
    if tuple(map(int, found.groups())) < (2, 54):
        test.skipTest("configured hooks require git 2.54")


def append(path, data):
    with Path(path).open("ab") as file:
        file.write(os.fsencode(data))


def hook(name, marker, *, fields="", command=True, old_header=False):
    subsection = name.replace("\\", "\\\\").replace('"', '\\"')
    header = f"[hook.{name}]" if old_header else f'[hook "{subsection}"]'
    script = f"\tcommand = touch {shlex.quote(str(marker))}\n" if command else ""
    return f"{header}\n\tevent = {EVENT}\n{script}{fields}"


class ALinkedPlace:
    def __init__(self, root):
        self.main = root / "repo"
        self.folder = root / "linked"
        real_place.make_checkout(self.main)
        self.opening = real_place.make_linked_checkout(self.main, self.folder)
        self.common = self.main / ".git"
        self.git_dir = self.common / "worktrees" / "linked"
        self.config = self.common / "config"
        self.marker = self.folder / "marker"
        self.included = self.folder / "included"
        self.repository = {
            "work_tree": str(self.folder),
            "common_dir": str(self.common),
            "git_dir": str(self.git_dir),
        }
        self.environment = place.git_environment(os.environ["PATH"], self.repository)
        self.from_common = {**self.environment, "GIT_DIR": str(self.common)}
        self.folder.joinpath("changed").write_text("changed\n")

    def include(self, section):
        append(self.config, f'{section}\n\tpath = "{self.included}"\n')

    def configure(self, row):
        name = "named"
        settings = hook(name, self.marker)
        if row == "repository":
            append(self.config, settings)
        elif row == "included":
            self.include("[include]")
            append(self.included, settings)
        elif row.endswith("config.worktree"):
            append(self.config, "[extensions]\n\tworktreeConfig = true\n")
            folder = self.git_dir if row.startswith("place") else self.common
            append(folder / "config.worktree", settings)
        elif row.endswith("gitdir"):
            folder = self.git_dir if row.startswith("place") else self.common
            self.include(f'[includeIf "gitdir:{folder}"]')
            append(self.included, settings)
        elif row == "onbranch":
            self.include('[includeIf "onbranch:linked-branch"]')
            append(self.included, settings)
        elif row == "event only":
            append(self.config, hook(name, self.marker, command=False))
        elif row == "enabled":
            append(self.config, hook(name, self.marker, fields="\tenabled = true\n"))
        elif row == "old header":
            append(self.config, hook("Name", self.marker, old_header=True))
            name = "name"
        elif row == "awkward names":
            append(self.config, "".join(hook(item, self.marker) for item in AWKWARD))
            return set(AWKWARD)
        else:
            raise ValueError(row)
        return {name}

    def write_environment(self):
        helper = getattr(the_place, "reference_write_environment", None)
        if helper is None:
            return self.environment
        return helper(world_git.GIT, self.repository, self.environment, lambda: SECONDS)

    def freeze(self, environment):
        return subprocess.run(
            ["sh", "-c", place.FREEZE_SCRIPT, "sh", self.folder, self.opening, FREEZE, "freeze"],
            env=environment,
            input=b"",  # the script reads its standard input to the end
            capture_output=True,
            timeout=SECONDS,
        )

    def deliver(self, environment):
        world_git.update_ref(str(self.folder), environment, BRANCH, self.opening, "", SECONDS)

    def tip(self, reference):
        return real_place.git(self.folder, "rev-parse", "--verify", "-q", reference, check=False)


ROWS = (
    "repository",
    "included",
    "place config.worktree",
    "common config.worktree",
    "common gitdir",
    "place gitdir",
    "onbranch",
    "event only",
    "enabled",
    "old header",
    "awkward names",
)


class ReferenceWrites(unittest.TestCase):
    def setUp(self):
        require_git(self)

    def fixture(self, folder):
        return ALinkedPlace(Path(folder).resolve())

    def assert_both_writes(self, checkout):
        environment = checkout.write_environment()
        try:
            checkout.deliver(environment)
        except OSError:
            self.fail("git did not write the delivery reference")
        freeze = checkout.freeze(environment)
        self.assertEqual(freeze.returncode, 0, freeze.stderr)
        self.assertEqual(checkout.tip(BRANCH), checkout.opening)
        commit = place.parse_freeze_output(freeze.stdout)
        self.assertIsNotNone(commit)
        self.assertNotEqual(commit[0], checkout.opening)
        self.assertEqual(checkout.tip(FREEZE), commit[0])
        self.assertFalse(checkout.marker.exists())

    def assert_no_write(self, checkout):
        self.assertEqual(checkout.tip(BRANCH), "")
        self.assertEqual(checkout.tip(FREEZE), "")
        self.assertFalse(checkout.marker.exists())

    def test_both_references_are_written_without_running_configured_hooks(self):
        for row in ROWS:
            with self.subTest(row=row), tempfile.TemporaryDirectory() as folder:
                checkout = self.fixture(folder)
                checkout.configure(row)
                self.assert_both_writes(checkout)

    def test_the_reader_gives_the_names_from_each_configuration(self):
        listing = getattr(world_git, "configured_hooks", None)
        self.assertTrue(callable(listing))
        common_only = {"common config.worktree", "common gitdir"}
        place_only = {"place config.worktree", "place gitdir", "onbranch"}
        for row in ROWS:
            with self.subTest(row=row), tempfile.TemporaryDirectory() as folder:
                checkout = self.fixture(folder)
                names = checkout.configure(row)
                for environment, absent in (
                    (checkout.environment, common_only),
                    (checkout.from_common, place_only),
                ):
                    found = listing(str(checkout.folder), environment, SECONDS)
                    self.assertEqual(set(found), set() if row in absent else names)

    def test_the_reader_gives_no_names_for_no_hook_or_a_two_part_key(self):
        listing = getattr(world_git, "configured_hooks", None)
        self.assertTrue(callable(listing))
        with tempfile.TemporaryDirectory() as folder:
            checkout = self.fixture(folder)
            self.assertEqual(listing(str(checkout.folder), checkout.environment, SECONDS), [])
            append(checkout.config, "[hook]\n\tjobs = 1\n")
            self.assertEqual(listing(str(checkout.folder), checkout.environment, SECONDS), [])

    def test_an_unreadable_listing_refuses_both_writes(self):
        listing = getattr(world_git, "configured_hooks", None)
        self.assertTrue(callable(listing))
        self.assertTrue(callable(getattr(the_place, "reference_write_environment", None)))
        with tempfile.TemporaryDirectory() as folder:
            checkout = self.fixture(folder)
            append(checkout.config, "[unfinished\n")
            with self.assertRaises(OSError):
                listing(str(checkout.folder), checkout.environment, SECONDS)
            with self.assertRaises(OSError):
                checkout.write_environment()
            self.assert_no_write(checkout)

    def test_unchanged_a_hook_named_for_its_event_refuses_both_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            checkout = self.fixture(folder)
            append(checkout.config, hook(EVENT, checkout.marker))
            self.assert_both_writes_refuse(checkout)

    def test_a_name_too_long_for_the_environment_refuses_both_writes(self):
        self.assertTrue(callable(getattr(the_place, "reference_write_environment", None)))
        with tempfile.TemporaryDirectory() as folder:
            checkout = self.fixture(folder)
            name = "a" * 200_000  # characters in the hook name
            append(checkout.config, hook(name, checkout.marker))
            self.assert_both_writes_refuse(checkout)

    def assert_both_writes_refuse(self, checkout):
        environment = checkout.write_environment()
        with self.assertRaises(OSError):
            checkout.deliver(environment)
        try:
            result = checkout.freeze(environment)
        except OSError:
            pass  # The environment can exceed the size of a process argument.
        else:
            self.assertNotEqual(result.returncode, 0)
        self.assert_no_write(checkout)

    def test_unchanged_settings_without_an_event_allow_both_writes(self):
        for settings in (
            f'[hook "{EVENT}"]\n\tenabled = true\n',
            f'[hook "{EVENT}"]\n\tjobs = 1\n',
            "[hook]\n\tjobs = 1\n",
        ):
            with self.subTest(settings=settings), tempfile.TemporaryDirectory() as folder:
                checkout = self.fixture(folder)
                append(checkout.config, settings)
                self.assert_both_writes(checkout)


class ListingProcess(unittest.TestCase):
    def setUp(self):
        require_git(self)
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        self.environment = place.git_environment(str(self.folder) + os.pathsep + os.environ["PATH"])
        self.listing = getattr(world_git, "configured_hooks", None)
        self.assertTrue(callable(self.listing))

    def stand_in(self, script):
        program = self.folder / "git"
        program.write_text("#!/bin/sh\n" + script)
        program.chmod(0o700)

    def test_a_listing_of_another_shape_raises(self):
        for script in (
            "exit 0",
            "printf 'hook.name.event'",
            "printf 'other.name.event\\000'",
            "printf 'hook.name.\\000'",
            "printf 'hook.name.event\\000\\000'",
            "exit 2",
        ):
            with self.subTest(script=script):
                self.stand_in(script)
                with self.assertRaises(OSError):
                    self.listing(str(self.folder), self.environment, SECONDS)

    def test_a_listing_that_passes_half_a_second_leaves_no_process(self):
        pid = self.folder / "pid"
        self.stand_in(f'echo $$ > "{pid}"\nexec sleep 20\n')  # seconds to wait without a stop
        with self.assertRaises(LimitPassed):
            self.listing(str(self.folder), self.environment, 0.5)
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid.read_text()), 0)


class ARunWithConfiguredHooks(fingerprints.FingerprintCase):
    def setUp(self):
        require_git(self)
        super().setUp()

    def test_the_run_freezes_and_delivers_with_hooks_in_the_repository_and_its_include(self):
        folder = Path(self.place)
        included = folder / "included"
        config = Path(self.main) / ".git" / "config"
        first = folder / "repository-marker"
        second = folder / "include-marker"
        append(config, f'[include]\n\tpath = "{included}"\n' + hook("repository", first))
        doc = self.document_for(
            "import sys\nfrom pathlib import Path\nPath(sys.argv[3]).write_text(sys.argv[4])\n",
            [str(included), hook("included", second)],
        )
        doc["destination"] = {"kind": "branch", "branch": "written"}
        self.finished(doc)
        receipt = fingerprints.outcome_fields(self)
        self.assertEqual(receipt["ending"]["ending"], "ended_by_itself")
        closing = receipt["execution"]["fingerprint_after"]
        self.assertEqual(self.git("rev-parse", place.freeze_reference("r-1")), closing)
        self.assertEqual(self.git("rev-parse", BRANCH), closing)
        self.assertFalse(first.exists())
        self.assertFalse(second.exists())
