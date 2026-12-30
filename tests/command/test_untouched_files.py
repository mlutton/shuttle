"""The opening byte ids and freezing regular files, through real git."""

import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from shuttle.core import place
from shuttle.world import git as world_git

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
real_place = importlib.import_module("rehearsal.real_place")
real_run = importlib.import_module("rehearsal.real_run")
flat = importlib.import_module("rehearsal.receipts").flat
contract = importlib.import_module("rehearsal.contract")

CRLF = b"one\r\ntwo\r\n"
LF = b"one\ntwo\n"
REFERENCE = place.freeze_reference("r-1")
FREEZE_LIMIT_SECONDS = 60
INDEX_OFFSET_NANOSECONDS = 2_000_000_000


class Checkout:
    def __init__(self, root, files, attributes=None, *, autocrlf=False):
        self.main, self.folder = Path(root) / "main", Path(root) / "linked"
        self.main.mkdir()
        self.git("init", "-q", "-b", "main", main=True)
        self.skipped = 0
        for name, data in files.items():
            path = self.main / name
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            except OSError:
                if name not in FREEZE_NAMES:
                    raise
                self.skipped += 1
        self.names = [name for name in files if (self.main / name).is_file()]
        real_place.commit_everything(self.main)
        if attributes is not None:
            (self.main / ".gitattributes").write_text(attributes)
            self.git("add", "--", ".gitattributes", main=True)
            self.git("commit", "-qm", "attributes", main=True)
        config = ("-c", "core.autocrlf=true") if autocrlf else ()
        self.git(*config, "worktree", "add", "-q", "--detach", str(self.folder), main=True)
        self.head = self.git("rev-parse", "HEAD")
        self.index_newer_than_files()

    def git(self, *args, main=False, check=True):
        return real_place.git(self.main if main else self.folder, *args, check=check)

    def index_newer_than_files(self):
        index = Path(self.git("rev-parse", "--path-format=absolute", "--git-path", "index"))
        newest = max((self.folder / name).stat().st_mtime_ns for name in self.names)
        later = newest + INDEX_OFFSET_NANOSECONDS
        os.utime(index, ns=(later, later))

    def blob(self, name, commit=None):
        return self.git("rev-parse", "--verify", f"{commit or self.head}:{name}")

    def raw_id(self, name):
        return self.git("hash-object", "--no-filters", "--", name)

    def start_record(self):
        ids = [(self.raw_id(name), name) for name in self.names]
        return b"".join(
            oid.encode() + b" " + os.fsencode(name) + b"\0"
            for oid, name in ids
            if oid != self.blob(name)
        )

    def remove_object(self, name):
        oid = self.blob(name)
        (self.main / ".git" / "objects" / oid[:2] / oid[2:]).unlink()
        return oid

    def environment(self, path=None):
        return place.git_environment(
            path or os.environ["PATH"],
            {
                "git_dir": self.git("rev-parse", "--absolute-git-dir"),
                "common_dir": str(self.main / ".git"),
                "work_tree": str(self.folder),
            },
        )

    def freeze(self, record, path=None):
        argv = place.freeze_argv(
            "freeze", FREEZE_LIMIT_SECONDS, str(self.folder), self.head, "r-1", "thread", 1
        )
        return subprocess.run(
            argv[argv.index("--") + 1 :],
            env=self.environment(path),
            input=record,
            capture_output=True,
            timeout=FREEZE_LIMIT_SECONDS,
        )

    def reference(self):
        return self.git("for-each-ref", "--format=%(objectname)", REFERENCE)


FREEZE_NAMES = [row["name"] for row in contract.NAMES if row["holdable"]] + [
    '"q',
    "a,b",
    ":(glob)z",
    "st*r",
]


class UntouchedFiles(unittest.TestCase):
    def checkout(self, *args, **kwargs):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Checkout(tmp.name, *args, **kwargs)

    def opening_rows(self, repo, path=None):
        read = getattr(world_git, "opening_file_ids", None)
        self.assertIsNotNone(read)
        got = read(str(repo.folder), repo.environment(path), place.REGULAR_MODES)
        return place.opening_files(got)

    def counts(self, done, added, changed, deleted):
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            done.stdout.splitlines()[1:],
            [
                f"added {added}".encode(),
                f"changed {changed}".encode(),
                f"deleted {deleted}".encode(),
                b"done",
            ],
        )
        return done.stdout.splitlines()[0].removeprefix(b"commit ").decode()

    def test_untouched_bytes_keep_the_opening_commit(self):
        for data, attributes, autocrlf, missing in (
            (CRLF, "* text=auto\n", False, True),
            (CRLF, "* text\n", False, False),
            (CRLF, "* eol=lf\n", False, False),
            (CRLF, "* eol=crlf\n", False, False),
            (b"$Id: abc $\n", "* ident\n", False, False),
            (b"one\r\ntwo\n", "* text eol=crlf\n", False, False),
            (LF, None, True, False),
            (LF, None, True, True),
        ):
            with self.subTest(data=data, attributes=attributes, autocrlf=autocrlf, missing=missing):
                repo = self.checkout({"a.txt": data}, attributes, autocrlf=autocrlf)
                record = repo.start_record()
                oid = repo.remove_object("a.txt") if missing else None
                commit = self.counts(repo.freeze(record), 0, 0, 0)
                self.assertEqual(commit, repo.head)
                self.assertEqual(repo.reference(), "")
                if oid is not None and not autocrlf:
                    repo.git("cat-file", "-e", oid)

    def changes(self, action, alongside):
        files = (dict.fromkeys(FREEZE_NAMES, CRLF) if alongside else {}) | {"target": CRLF}
        repo = self.checkout(files, None if action == "attributes" else "* text\n")
        if alongside:
            print(f"Freeze filenames refused by the filesystem: {repo.skipped}")
        record = repo.start_record()
        target = repo.folder / "target"
        match action:
            case "edit":
                target.write_bytes(b"edited\n")
            case "same size":
                before = target.stat()
                target.write_bytes(b"new\r\nrow\r\n")
                self.assertEqual(target.stat().st_size, before.st_size)
                os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
            case "mode":
                target.chmod(0o755)
            case "attributes":
                (repo.folder / ".gitattributes").write_text("* text\n")
            case "delete":
                target.unlink()
        expected = {"delete": (0, 0, 1), "attributes": (1, 0, 0)}.get(action, (0, 1, 0))
        commit = self.counts(repo.freeze(record), *expected)
        self.assertEqual(repo.reference(), commit)
        for name in repo.names:
            if name != "target" or action in ("mode", "attributes"):
                self.assertEqual(repo.blob(name, commit), repo.blob(name), repr(name))

    def test_changes_alongside_untouched_names(self):
        for action in ("edit", "same size", "mode", "attributes", "delete"):
            with self.subTest(action=action):
                self.changes(action, alongside=True)

    def test_unchanged_one_converted_file_edited_or_deleted(self):
        for action in ("edit", "same size", "delete"):
            with self.subTest(action=action):
                self.changes(action, alongside=False)

    def test_opening_reads_each_whole_name(self):
        names = [name for name in FREEZE_NAMES if name not in ("a,b", ":(glob)z", "st*r")]
        files = {name: f"line {i}\r\n".encode() for i, name in enumerate(names)}
        repo = self.checkout(files, "* text\n")
        print(f"Opening filenames refused by the filesystem: {repo.skipped}")
        got = {os.fsdecode(name): raw for name, _, _, _, raw in self.opening_rows(repo)}
        self.assertEqual(got, {name: repo.raw_id(name) for name in [*repo.names, ".gitattributes"]})

    def test_opening_read_refuses_unreadable_bytes(self):
        repo = self.checkout({"a\nb": CRLF}, "* text\n")
        path = repo.folder / "a\nb"
        path.chmod(0)
        if os.access(path, os.R_OK):
            self.skipTest("mode 000 still permits reads for this user")
        with self.assertRaises(OSError) as caught:
            self.opening_rows(repo)
        self.assertIn(repr(path.name), str(caught.exception))
        self.assertNotIn("\n", str(caught.exception))

    def wrapper(self, repo, body):
        wrapper = repo.main.parent / "git"
        wrapper.with_name("real-git").symlink_to(shutil.which("git"))
        wrapper.write_text("#!/bin/sh\n" + body + '\nexec "${0%/*}/real-git" "$@"\n')
        wrapper.chmod(0o755)
        return f"{wrapper.parent}:{os.environ['PATH']}"

    def test_opening_and_freeze_use_the_same_git_process_count_at_both_sizes(self):
        counts = []
        for size in (2, 200):
            repo = self.checkout(
                {f"file-{i}": LF for i in range(size)},
                autocrlf=True,
            )
            log = repo.main.parent / "calls"
            path = self.wrapper(repo, 'echo git >> "${0%/*}/calls"')
            rows = self.opening_rows(repo, path)
            opening_calls = len(log.read_bytes().splitlines())
            record = place.opening_file_record(rows)
            log.write_bytes(b"")
            self.counts(repo.freeze(record, path), 0, 0, 0)
            counts.append((opening_calls, len(log.read_bytes().splitlines())))
        self.assertEqual(*counts)

    def test_git_failure_during_comparison_stops_the_freeze(self):
        for command in ("diff-index", "hash-object", "cat-file", "hash-object -w", "update-index"):
            with self.subTest(command=command):
                repo = self.checkout({"untouched": CRLF, "edit": b"before\r\n"}, "* text\n")
                record = repo.start_record()
                (repo.folder / "edit").write_bytes(b"edited\n")
                repo.remove_object("untouched")
                subject = "$1 $2" if " " in command else "$1"
                condition = f'[ "{subject}" = "{command}" ]'
                if command == "hash-object":
                    condition += ' && [ "$2" != "-w" ]'
                path = self.wrapper(repo, f"{condition} && exit 91")
                done = repo.freeze(record, path)
                self.assertNotEqual(done.returncode, 0)
                self.assertNotIn(b"done", done.stdout.splitlines())
                self.assertEqual(repo.reference(), "")

    def test_unchanged_marked_file_edits_are_frozen(self):
        for flag in ("--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag=flag):
                repo = self.checkout({"a.txt": LF})
                repo.git("update-index", flag, "a.txt")
                (repo.folder / "a.txt").write_bytes(b"edited\n")
                commit = self.counts(repo.freeze(b""), 0, 1, 0)
                self.assertEqual(repo.blob("a.txt", commit), repo.raw_id("a.txt"))

    def test_opening_record_omits_marked_files(self):
        for flag in ("--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag=flag):
                repo = self.checkout({"a.txt": LF})
                repo.git("update-index", flag, "a.txt")
                (repo.folder / "a.txt").write_bytes(b"edited\n")
                rows = self.opening_rows(repo)
                record = place.opening_file_record(rows)
                self.assertEqual(record, b"")
                self.counts(repo.freeze(record), 0, 1, 0)


# (locale's character map, a name's bytes): the second name does not survive being decoded and
# encoded again.
ENCODINGS = (("ISO-8859-1", b"caf\xc3\xa9"), ("BIG5", b"\xa1\xfe"))

READ_NAMES = """
import sys
from shuttle.core import place
from shuttle.world import git
environment = dict(a.split("=", 1) for a in sys.argv[2:])
read = git.opening_file_ids(sys.argv[1], environment, place.REGULAR_MODES)
print(*(path.hex() for path in read.paths))
"""


class NamesUnderOtherEncodings(unittest.TestCase):
    def test_opening_read_keeps_the_bytes_of_a_name(self):
        for charmap, name in ENCODINGS:
            with self.subTest(charmap=charmap), tempfile.TemporaryDirectory() as tmp:
                locales = Path(tmp) / "locales"
                locales.mkdir()
                locale = f"en_US.{charmap}"
                localedef = shutil.which("localedef")
                if localedef is None:
                    self.skipTest("localedef is not installed, so no locale can be built")
                subprocess.run(
                    [localedef, "-i", "en_US", "-f", charmap, str(locales / locale)],
                    capture_output=True,
                    timeout=FREEZE_LIMIT_SECONDS,
                )
                if not (locales / locale).is_dir():
                    self.skipTest(f"the {charmap} locale could not be built here")
                repo = Checkout(tmp, {os.fsdecode(name): LF})
                environment = [f"{key}={value}" for key, value in repo.environment().items()]
                done = subprocess.run(
                    [sys.executable, "-B", "-c", READ_NAMES, str(repo.folder), *environment],
                    env={"LOCPATH": str(locales), "LC_ALL": locale},
                    cwd=Path(__file__).resolve().parents[2],
                    capture_output=True,
                    timeout=FREEZE_LIMIT_SECONDS,
                )
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(done.stdout.split(), [name.hex().encode()])


class ReceiptsForUntouchedFiles(real_run.RealRun):
    def check_receipt(self, data, attributes=None, *, autocrlf=False):
        repo = Checkout(self.root, {"a.txt": data}, attributes, autocrlf=autocrlf)
        if autocrlf:
            self.assertTrue(repo.start_record())
        script = self.script("script.py", "pass\n")
        doc = self.document(script, [])
        doc["place"] = str(repo.folder)
        code, lines, err = self.run_to_the_end(doc)
        self.assertEqual((code, err), (0, ""), lines)
        execution = flat(self.outcome("r-1")["receipt"])["execution"]
        self.assertIs(execution["changed_nothing"], True)
        self.assertEqual(execution["files_changed"], 0)

    def test_receipt_for_untouched_crlf_under_text(self):
        self.check_receipt(CRLF, "* text\n")

    def test_receipt_for_untouched_autocrlf_checkout(self):
        self.check_receipt(LF, autocrlf=True)
