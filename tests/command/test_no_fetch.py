"""The command seam: Shuttle's git work fetches nothing, and a place with a `.gitattributes`
git can read no object for is not run on.

Each test makes its own repositories with the real git. A "fetch program" is a script that
writes a marker file, named by the test repository's own settings as what a fetch would use. A
git command of the test's own can run it too, so the settings are written last.
"""

import importlib
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

from shuttle.core import place
from shuttle.world import git as real

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_place = importlib.import_module("rehearsal.real_place")
fingerprints = importlib.import_module("command.test_fingerprints")
flat = importlib.import_module("rehearsal.receipts").flat
git = real_place.git

NOT_READABLE = "place_attributes_not_readable"
NAME = ".gitattributes"
NO_FILTER = "*.x text\n"
A_FILTER = "*.x filter=anything\n"
LARGE = 100 * 1024 * 1024 + 1  # git ignores an attribute file larger than 100 MiB


def environment(path=None):
    return place.git_environment(path or os.environ["PATH"])


def temporary_folder(case):
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    return os.path.realpath(tmp.name)


def oid(where, revision):
    return git(where, "rev-parse", revision)


def lose(main, made):
    """The object's loose file is removed: the repository no longer holds it."""
    os.remove(os.path.join(main, ".git", "objects", made[:2], made[2:]))


def fetch_program(folder):
    """A script that says it was run, and its marker."""
    marker = os.path.join(folder, "asked")
    program = os.path.join(folder, "asked.sh")
    with open(program, "w") as f:
        f.write(f"#!/bin/sh\necho asked >> {shlex.quote(marker)}\nexit 1\n")
    os.chmod(program, 0o755)
    return program, marker


def upload_pack(program):
    return (("remote.origin.url", "/nonexistent"), ("remote.origin.uploadpack", program))


def ssh_command(program):
    return (("remote.origin.url", "ssh://host.invalid/repo"), ("core.sshCommand", program))


def ext_url(program):
    return (("remote.origin.url", f"ext::{program}"), ("protocol.ext.allow", "always"))


def git_proxy(program):
    return (("remote.origin.url", "git://host.invalid/repo"), ("core.gitProxy", program))


def remote_helper(program):
    return (
        ("remote.origin.vcs", "ext"),
        ("remote.origin.url", program),
        ("protocol.ext.allow", "always"),
    )


def promise(main, settings):
    """The repository names a promisor remote, reached as `settings` say."""
    for name, value in (
        ("core.repositoryformatversion", "1"),
        ("extensions.partialclone", "origin"),
        ("remote.origin.promisor", "true"),
        *settings,
    ):
        git(main, "config", name, value)


class Repository:
    """A repository of the caller's and a linked working copy of it."""

    def __init__(self, case, files=None):
        self.root = temporary_folder(case)
        self.main = os.path.join(self.root, "main")
        real_place.make_checkout(self.main, files or {"README": "x\n"})
        self.place = os.path.join(self.root, "linked")
        real_place.make_linked_checkout(self.main, self.place)
        self.program, self.marker = fetch_program(self.root)

    def at(self, name):
        return os.path.join(self.place, name)

    def blob(self, text):
        """An object of the repository that no checkout holds as a file."""
        source = os.path.join(self.root, "object")
        with open(source, "w") as f:
            f.write(text)
        return git(self.main, "hash-object", "-w", source)

    def lose(self, made):
        lose(self.main, made)

    def mark(self, name):
        git(self.place, "update-index", "--skip-worktree", name)

    def promise(self, settings=upload_pack):
        promise(self.main, settings(self.program))

    def fetched(self):
        return os.path.exists(self.marker)


# ---------------------------------------------------------------- nothing is fetched


def branch_commit(repository):
    made = git(repository.main, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "side")
    git(repository.main, "update-ref", "refs/heads/side", made)
    repository.lose(made)


def referenced_blob(repository):
    made = repository.blob("elsewhere\n")
    git(repository.main, "update-ref", "refs/custom/x", made)
    repository.lose(made)


def head_tree(repository):
    repository.lose(oid(repository.place, "HEAD^{tree}"))


def head_commit(repository):
    repository.lose(oid(repository.place, "HEAD"))


def left_out(repository, name):
    """The file is marked and absent, as in a sparse place, and its object is gone."""
    made = oid(repository.place, f"HEAD:{name}")
    repository.mark(name)
    os.remove(repository.at(name))
    repository.lose(made)


def sparse_attributes(repository):
    left_out(repository, NAME)


def sparse_ignore(repository):
    left_out(repository, ".gitignore")
    real_place.write(repository.place, "ignored.tmp", "i\n")


def ref_tips(repository, env):
    return real.ref_tips(repository.place, env)


def look(repository, env):
    return real.look_at_place(repository.place, env, place.PLAIN_MODES)


def raised(call, repository, env):
    """What the call gave: its answer, or the OSError it raised."""
    try:
        return call(repository, env)
    except OSError as error:
        return error


def is_an_error(case, got):
    case.assertIsInstance(got, OSError)


def has_no_head(case, got):
    case.assertIsNone(got["head"])


def names_the_attribute_file(case, got):
    case.assertEqual(got.get("attributes_missing"), [NAME])


def lists_the_ignored_file(case, got):
    case.assertIn("ignored.tmp", got["unclean"])


FILES = {"README": "x\n", NAME: NO_FILTER, ".gitignore": "ignored.tmp\n"}

# (what is missing, how it is asked about, what reaches the remote, what the call gives)
MISSING = (
    ("a branch's commit", branch_commit, ref_tips, upload_pack, is_an_error),
    ("a blob a reference leads to", referenced_blob, ref_tips, upload_pack, is_an_error),
    ("HEAD's tree", head_tree, look, upload_pack, is_an_error),
    ("HEAD's commit", head_commit, look, upload_pack, has_no_head),
    ("a sparse .gitattributes", sparse_attributes, look, upload_pack, names_the_attribute_file),
    ("a sparse .gitignore", sparse_ignore, look, upload_pack, lists_the_ignored_file),
    ("a blob, by ssh", referenced_blob, ref_tips, ssh_command, is_an_error),
    ("a blob, by an ext URL", referenced_blob, ref_tips, ext_url, is_an_error),
    ("a blob, by a git proxy", referenced_blob, ref_tips, git_proxy, is_an_error),
    ("a blob, by a remote helper", referenced_blob, ref_tips, remote_helper, is_an_error),
)


class AMissingObjectIsNotFetched(unittest.TestCase):
    def test_each_call_runs_no_fetch_program_and_says_what_it_could_not_read(self):
        for label, remove, call, settings, expected in MISSING:
            with self.subTest(label):
                repository = Repository(self, FILES)
                remove(repository)
                repository.promise(settings)
                got = raised(call, repository, environment())
                self.assertFalse(repository.fetched(), "a fetch program ran")
                expected(self, got)

    def test_no_transport_is_used_by_a_git_that_does_not_know_the_no_fetch_variable(self):
        rows = [row for row in MISSING if row[1] is referenced_blob]
        rows.append(MISSING[4])
        for label, remove, call, settings, _ in rows:
            with self.subTest(label, settings=settings.__name__):
                repository = Repository(self, FILES)
                remove(repository)
                repository.promise(settings)
                env = environment()
                env.pop("GIT_NO_LAZY_FETCH", None)
                raised(call, repository, env)
                self.assertFalse(repository.fetched(), "a fetch program ran")


# ---------------------------------------------------------------- through the command


class ThroughTheCommand(fingerprints.FingerprintCase):
    def setUp(self):
        super().setUp()
        self.program, self.marker = fetch_program(self.root)

    def promise(self):
        promise(self.main, upload_pack(self.program))

    def doc(self):
        return self.document_for(fingerprints.WRITES_NOTHING_IN_THE_PLACE)

    def checked(self, doc):
        proc = self.start(doc, form="check")
        stdout, stderr = proc.communicate(timeout=120)
        return proc.returncode, stdout.splitlines(), stderr

    def ran(self, doc):
        code, lines, err = self.run_to_the_end(doc)
        self.assertFalse(os.path.exists(self.marker), "a fetch program ran")
        return code, lines, err

    def test_a_run_meeting_a_missing_blob_only_when_counting_commits_cannot_tell(self):
        source = os.path.join(self.root, "object")
        with open(source, "w") as f:
            f.write("elsewhere\n")
        made = git(self.main, "hash-object", "-w", source)
        git(self.main, "update-ref", "refs/custom/x", made)
        lose(self.main, made)
        doc = self.doc()
        self.promise()
        code, lines, err = self.ran(doc)
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        saw = fingerprints.outcome_fields(self)["executor_driver"]
        self.assertEqual(saw["tool_made_own_commits"], "cannot tell")

    def test_a_branch_destination_beside_a_branch_to_a_missing_commit_cannot_start(self):
        made = git(self.main, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "side")
        git(self.main, "update-ref", "refs/heads/side", made)
        lose(self.main, made)
        doc = self.doc()
        doc["destination"] = {"kind": "branch", "branch": "work"}
        self.promise()
        code, lines, _ = self.ran(doc)
        self.assertEqual((code, lines[-1]), (2, "could_not_start"))
        ending = fingerprints.outcome_fields(self)["ending"]
        self.assertEqual(ending["failed_step"], "executor_driver_check")

    def test_check_cannot_be_completed_on_a_place_lacking_the_tree_of_head(self):
        lose(self.main, oid(self.place, "HEAD^{tree}"))
        doc = self.doc()
        self.promise()
        code, lines, err = self.checked(doc)
        self.assertFalse(os.path.exists(self.marker), "a fetch program ran")
        self.assertEqual(code, 1, (lines, err))

    def test_a_sparse_place_lacking_the_attribute_object_is_refused_in_both_forms(self):
        real_place.write(self.place, NAME, NO_FILTER)
        real_place.commit_everything(self.place)
        made = oid(self.place, f"HEAD:{NAME}")
        git(self.place, "update-index", "--skip-worktree", NAME)
        os.remove(os.path.join(self.place, NAME))
        lose(self.main, made)
        doc = self.doc()
        self.promise()
        code, lines, err = self.checked(doc)
        self.assertFalse(os.path.exists(self.marker), "a fetch program ran")
        self.assertEqual(code, 0, (lines, err))
        self.assertIn(f"check: refused: {NOT_READABLE}", lines)
        code, lines, err = self.ran(doc)
        self.assertEqual((code, err, lines[-1]), (2, "", "could_not_start"))
        ending = fingerprints.outcome_fields(self)["ending"]
        self.assertEqual((ending["reason"], ending["failed_step"]), (NOT_READABLE, "input_check"))
        self.assertIn(repr(NAME), ending["reason_text"])
        self.assertFalse(os.path.exists(self.witness), "the executor started")


class APartialCloneThatHoldsWhatIsRead(fingerprints.FingerprintCase):
    def setUp(self):
        super().setUp()
        source = os.path.join(self.root, "source")
        real_place.make_checkout(source, {"file": "first\n"})
        real_place.write(source, "file", "second\n")
        real_place.commit_everything(source)
        git(source, "config", "uploadpack.allowFilter", "true")
        self.main = os.path.join(self.root, "partial")
        git(self.root, "clone", "-q", "--filter=blob:none", f"file://{source}", self.main)
        self.place = os.path.join(self.root, "partial-linked")
        self.head = real_place.make_linked_checkout(self.main, self.place)
        self.witness = os.path.join(self.place, "witness")
        self.ignore_the_witness()

    def test_an_ordinary_partial_clone_runs_as_before_unchanged_behaviour(self):
        listed = git(self.main, "rev-list", "--objects", "--all", "--missing=print")
        self.assertTrue(any(line.startswith("?") for line in listed.splitlines()), listed)
        doc = self.document_for(fingerprints.WRITES_NOTHING_IN_THE_PLACE)
        code, lines, err = self.run_to_the_end(doc)
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        fields = fingerprints.outcome_fields(self)
        self.assertIs(fields["executor_driver"]["tool_made_own_commits"], False)
        self.assertIs(fields["execution"]["changed_nothing"], True)


# ---------------------------------------------------------------- the attribute file


def absent(path):
    os.remove(path)


def a_link(path):
    os.remove(path)
    os.symlink("elsewhere", path)


def mode_zero(path):
    os.chmod(path, 0)


def too_large(path):
    os.truncate(path, LARGE)


def a_folder(path):
    os.remove(path)
    os.mkdir(path)


def readable(path):
    pass


NOT_READ_FROM_THE_FILES = (absent, a_link, mode_zero, too_large)


def holding(case, name=NAME, text=NO_FILTER):
    return Repository(case, {"README": "x\n", "a.x": "a\n", name: text})


def with_the_file(case, make, marked, *, name=NAME, text=NO_FILTER, missing=True):
    repository = holding(case, name, text)
    made = oid(repository.place, f"HEAD:{name}")
    if marked:
        repository.mark(name)
    make(repository.at(name))
    if missing:
        repository.lose(made)
    return repository


def conflicted(case, *, file_there, missing):
    """An index with three stages for the attribute file, none naming a filter."""
    repository = holding(case)
    blobs = [repository.blob(f"*.{n} text\n") for n in (1, 2, 3)]
    lines = [f"0 {'0' * 40}\t{NAME}"]
    lines += [f"100644 {blob} {stage}\t{NAME}" for stage, blob in enumerate(blobs, 1)]
    listing = os.path.join(repository.root, "index-info")
    with open(listing, "w") as f:
        f.write("".join(f"{line}\n" for line in lines))
    with open(listing) as f:
        subprocess.run(
            ["git", "-C", repository.place, "update-index", "--index-info"],
            env=real_place.environment(),
            stdin=f,
            check=True,
        )
    if not file_there:
        os.remove(repository.at(NAME))
    if missing:
        repository.lose(blobs[1])
    return repository


def overwritten(case):
    repository = holding(case)
    made = oid(repository.place, f"HEAD:{NAME}")
    path = os.path.join(repository.main, ".git", "objects", made[:2], made[2:])
    os.chmod(path, 0o644)
    with open(path, "wb") as f:
        f.write(b"not a zlib stream\n")
    return repository


class AnAttributeFileGitCanReadNoObjectFor(unittest.TestCase):
    def looked(self, repository):
        got = look(repository, environment())
        self.assertFalse(repository.fetched(), "a fetch program ran")
        return got

    def test_the_look_names_it_whatever_is_in_the_working_files(self):
        rows = [
            (f"marked, {make.__name__}", lambda make=make: with_the_file(self, make, True), NAME)
            for make in (*NOT_READ_FROM_THE_FILES, a_folder)
        ]
        rows += [
            (
                f"not marked, {make.__name__}",
                lambda make=make: with_the_file(self, make, False),
                NAME,
            )
            for make in (*NOT_READ_FROM_THE_FILES, a_folder, readable)
        ]
        rows += [
            (
                "marked and absent, in a folder",
                lambda: with_the_file(self, absent, True, name=f"sub/{NAME}"),
                f"sub/{NAME}",
            ),
            ("a conflict", lambda: conflicted(self, file_there=True, missing=True), NAME),
            ("a damaged object", lambda: overwritten(self), NAME),
        ]
        for label, make, name in rows:
            with self.subTest(label):
                repository = make()
                repository.promise()
                self.assertEqual(self.looked(repository).get("attributes_missing"), [name])

    def test_an_entry_of_that_name_that_is_not_a_blob_is_an_error(self):
        repository = holding(self)
        tree = oid(repository.place, "HEAD^{tree}")
        git(repository.place, "update-index", "--add", "--cacheinfo", f"100644,{tree},{NAME}")
        with self.assertRaises(OSError):
            look(repository, environment())

    def test_a_readable_attribute_is_reported_as_before_unchanged_behaviour(self):
        for marked in (True, False):
            for make in NOT_READ_FROM_THE_FILES:
                with self.subTest(marked=marked, state=make.__name__):
                    repository = with_the_file(self, make, marked, text=A_FILTER, missing=False)
                    self.assertEqual(self.looked(repository)["filtered"], ["a.x"])
        with self.subTest("object gone, a readable file names the filter"):
            repository = holding(self, text=A_FILTER)
            repository.lose(oid(repository.place, f"HEAD:{NAME}"))
            self.assertEqual(self.looked(repository)["filtered"], ["a.x"])

    def test_the_other_states_are_answered_as_before_unchanged_behaviour(self):
        for file_there in (True, False):
            with self.subTest("a conflict", file_there=file_there):
                repository = conflicted(self, file_there=file_there, missing=False)
                self.assertIn(NAME, self.looked(repository)["unclean"])
        with self.subTest("a submodule entry of that name"):
            repository = Repository(self)
            head = oid(repository.place, "HEAD")
            git(repository.place, "update-index", "--add", "--cacheinfo", f"160000,{head},{NAME}")
            self.assertEqual(self.looked(repository)["submodule_entries"], [NAME])
        for marked in (True, False):
            with self.subTest("a folder in its place", marked=marked):
                repository = with_the_file(self, a_folder, marked, missing=False)
                unclean = self.looked(repository)["unclean"]
                self.assertEqual(unclean, [] if marked else [NAME])
        with self.subTest("a name that only ends the same way"):
            repository = holding(self, name=f"x{NAME}")
            repository.lose(oid(repository.place, f"HEAD:x{NAME}"))
            got = self.looked(repository)
            found = {**got, "at": repository.place, "git_link": False, "git_folders": ["/g"]}
            self.assertIsNone(place.check_place(repository.place, found))


# ---------------------------------------------------------------- one reader of the listing


def stand_in(case, body):
    """A folder to put first on PATH, whose `git` runs `body` and then the real git."""
    folder = temporary_folder(case)
    path = os.path.join(folder, "git")
    with open(path, "w") as f:
        f.write(f'#!/bin/sh\n{body}\nexec {shlex.quote(shutil.which("git"))} "$@"\n')
    os.chmod(path, 0o755)
    return environment(folder + os.pathsep + os.environ["PATH"])


# `ls-files -s`, with or without `-v`, and not the `ls-files -z` that lists names only
LISTING = 'case " $* " in *" ls-files "*"-s "*)'

PACKAGE = {"kept/__init__.py": "x = 1\n"}

HEX = "0" * 40
OTHER_SHAPES = (
    ("no tag", f"100644 {HEX} 0\tkept/__init__.py"),
    ("a three-digit id", "H 100644 abc 0\tkept/__init__.py"),
    ("an empty path", f"H 100644 {HEX} 0\t"),
    ("a field too many", f"H 100644 {HEX} 0 more\tkept/__init__.py"),
)


def both_looks(repository, env):
    yield "the place", lambda: real.look_at_place(repository.place, env, place.PLAIN_MODES)
    yield "the package", lambda: real.look_at_package(repository.at("kept"), env)


class TheIndexListingIsReadOneWay(unittest.TestCase):
    def raises_in_both(self, repository, env):
        for label, call in both_looks(repository, env):
            with self.subTest(label), self.assertRaises(OSError):
                call()

    def test_an_entry_of_another_shape_is_an_error(self):
        repository = Repository(self, PACKAGE)
        for label, entry in OTHER_SHAPES:
            with self.subTest(label):
                source = os.path.join(repository.root, "entry")
                with open(source, "w") as f:
                    f.write(entry + "\0")
                env = stand_in(self, f"{LISTING} cat {shlex.quote(source)}; exit 0;; esac")
                self.raises_in_both(repository, env)

    def test_a_word_on_standard_error_is_an_error(self):
        repository = Repository(self, PACKAGE)
        env = stand_in(self, f"{LISTING} echo 'warning: something' >&2;; esac")
        self.raises_in_both(repository, env)

    def test_a_package_is_reported_as_before_unchanged_behaviour(self):
        odd = "a\tb\nc"

        def marked(flag):
            return lambda r: git(r.place, "update-index", flag, odd)

        def conflict(repository):
            made = oid(repository.place, f"HEAD:{odd}")
            listing = os.path.join(repository.root, "index-info")
            with open(listing, "wb") as f:
                f.write(f"0 {'0' * 40}\t{odd}\0".encode())
                f.write(b"".join(f"100644 {made} {n}\t{odd}\0".encode() for n in (1, 2, 3)))
            with open(listing) as f:
                subprocess.run(
                    ["git", "-C", repository.place, "update-index", "-z", "--index-info"],
                    env=real_place.environment(),
                    stdin=f,
                    check=True,
                )

        def submodule(repository):
            head = oid(repository.place, "HEAD")
            git(repository.place, "update-index", "--add", "--cacheinfo", f"160000,{head},dep")

        clean = {"marked": False, "submodules": False, "changed": False}
        was_marked = {"marked": True, "submodules": False, "changed": None}
        rows = (
            ("nothing done", lambda r: None, clean),
            ("skip-worktree", marked("--skip-worktree"), was_marked),
            ("assume-unchanged", marked("--assume-unchanged"), was_marked),
            ("a conflict", conflict, was_marked),
            ("a submodule", submodule, {"marked": False, "submodules": True, "changed": None}),
        )
        for label, change, expected in rows:
            with self.subTest(label):
                repository = Repository(self, {**PACKAGE, odd: "o\n"})
                change(repository)
                got = real.look_at_package(repository.at("kept"), environment())
                self.assertEqual({key: got[key] for key in expected}, expected)
                self.assertTrue(got["tracked"])


# ---------------------------------------------------------------- a sparse index


class ATreeMissingBelowALeftOutFolder(unittest.TestCase):
    def sparse(self, attributes=A_FILTER):
        repository = Repository(
            self,
            {
                "kept/f": "f\n",
                "out/x": "x\n",
                f"out/deep/{NAME}": attributes.replace("*.x", "*.big"),
                "out/deep/a.big": "big\n",
            },
        )
        git(repository.place, "sparse-checkout", "set", "--cone", "--sparse-index", "kept")
        return repository

    def without_the_tree(self, remote_answers):
        repository = self.sparse()
        tree = oid(repository.place, "HEAD:out/deep")
        if not remote_answers:
            repository.lose(tree)
            return repository
        remote = os.path.join(repository.root, "remote.git")
        git(repository.root, "clone", "-q", "--bare", repository.main, remote)
        git(remote, "config", "uploadpack.allowFilter", "true")
        git(remote, "config", "uploadpack.allowAnySHA1InWant", "true")
        repository.lose(tree)
        promise(repository.main, (("remote.origin.url", f"file://{remote}"),))
        return repository

    def test_neither_look_reports_a_listing_that_may_be_short(self):
        for answers in (True, False):
            repository = self.without_the_tree(answers)
            for label, call in both_looks(repository, environment()):
                with self.subTest(label, remote_answers=answers), self.assertRaises(OSError):
                    call()

    def test_with_the_tree_there_the_place_is_judged_as_before_unchanged_behaviour(self):
        with self.subTest("a filter"):
            got = look(self.sparse(), environment())
            self.assertEqual(got["filtered"], ["out/deep/a.big"])
        with self.subTest("no filter"):
            repository = self.sparse(NO_FILTER)
            got = look(repository, environment())
            folders = real.git_folders(repository.place, environment())
            found = {**got, "at": repository.place, "git_link": False, "git_folders": folders}
            self.assertIsNone(place.check_place(repository.place, found))


if __name__ == "__main__":
    unittest.main()
