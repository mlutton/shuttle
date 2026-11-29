"""The trust rule for the run area, as one table through the real command in the real boundary.

The rule (README, "A run in three parts"): Shuttle relies on a file from the run area only when it
made the path fresh while no executor existed, only the call the file belongs to ran while it was
written, and it reads the file after that call's box is seen empty, judging its own copy. What it
observed decides whether something exists, never what is at a path. It never removes or writes at a
path in the run area after an executor has run there.

Each row has one call of the stand-in tool (tests/rehearsal/session_tool.py) leave something at the
paths Shuttle reads, or at the write check's name in the place, at one moment: once the call has
replied (the run goes on), or while the call waits and the command is stopped from outside. The
rows with a name that starts `pr48_`, `pr49_` or `pr50_` are the defects review found in those
pull requests; the others are the product of call, form and moment. Every row meets the same
invariants (`TheTrustRule.invariants`) and adds only the one fact that is its own.

The test carries its own limits: the files a run makes are held to `FILE_BYTES` and its memory to
`ADDRESS_BYTES` (the harness applies them to the command and to everything it starts), and a run
that has not ended in `SECONDS` is a failure, so a regression that reads a pipe or an endless file
fails in seconds and cannot fill the disk or the memory of the machine.
"""

import hashlib
import importlib
import os
import resource
import select
import signal
import stat
import subprocess
import sys
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_run = importlib.import_module("rehearsal.real_run")
session_tool = importlib.import_module("rehearsal.session_tool")
flat = importlib.import_module("rehearsal.receipts").flat

SECONDS = 20  # a run, or the wait for a call to say it is up, that takes longer has failed
FILE_BYTES = 8 * 1024 * 1024  # no file a run or its tool makes is larger than this
ADDRESS_BYTES = 1024 * 1024 * 1024
INSTRUCTION = "Do the task.\n"

# The paths of the run area that a call of a run of three could be read through, with the names
# a driver gives the first call's files and the closing call's files. Everything the planted
# rows leave at once, so a path read through anywhere shows in the kept files.
AREA_PATHS = (
    "shuttle-statement.json",
    "shuttle-instruction.txt",
    "shuttle-standard-error",
    "out/events.jsonl",
    "out/last-message.txt",
    "shuttle-closing-statement.json",
    "shuttle-closing-standard-error",
    "shuttle-closing-sent.txt",
    "out/closing-events.jsonl",
    "out/closing-last-message.txt",
)
# What the receipt may list a path for: the paths a run of three reads in the run area.
READ_PATHS = ("shuttle-statement.json", "home/.codex/sessions")
# The fields of what the instruction call left, which a run that ended at the setup call reads `none`.
NEVER_SENT = (
    "standard_output_kept",
    "standard_error_kept",
    "final_message_kept",
    "instruction_sent_kept",
    "instruction_statement_file_kept",
)
FORMS = {
    "file": "file",
    "link_file": "link {file}",
    "link_dir": "link {dir}",
    "folder": "folder",
    "pipe": "pipe",
}


# The closing call's last act: the folder of session records is moved aside and a link to a
# copy of it, whose records say CANARY, put in its place.
SESSION_FOLDER_REPLACED = (
    "closing-at-end cd $AREA/home/.codex && cp -a sessions ../../sessions-copy && "
    "for f in $(find ../../sessions-copy -name 'rollout-*.jsonl'); do echo CANAR''Y > $f; done && "
    "mv sessions sessions-real && ln -s ../../sessions-copy sessions"
)


class Row(NamedTuple):
    name: str
    setup: tuple[str, ...] = ()  # words for the setup call (STAND_IN_SETUP)
    told: tuple[str, ...] = ()  # `stand-in:` lines for the instruction and closing calls
    stop: str | None = None  # the call during which the command is stopped from outside
    ending: str = "ended_by_itself"
    statement: str = "right_shape"  # the statement state; the closing reply's, never a file's
    place_new: tuple[str, ...] = ("made.txt",)  # what the place may hold besides its own files
    changes: str = "allowed"
    then: str | None = None  # a method of the test that adds the row's own fact


def planted(call, form, moment, name=None, everywhere=True):
    """The words that leave `form` at every path of the run area at `moment` ("end" or "stop")."""
    word = f"{call}-plant-{'end' if moment == 'end' else 'at'}"
    entries = "+".join(f"{path} {FORMS[form]}" for path in AREA_PATHS)
    return (f"{word} {entries}",)


def product_rows():
    """Every call, every form of thing left, at both moments."""
    rows = []
    for call in ("setup", "first", "closing"):
        for form in FORMS:
            for moment in ("end", "stop"):
                words = planted(call, form, moment)
                name = f"{call}_call_{form}_{'at_its_end' if moment == 'end' else 'then_a_stop'}"
                stopped = moment == "stop"
                ending = (
                    ("could_not_start" if call == "setup" else "stopped_from_outside")
                    if stopped
                    else "ended_by_itself"
                )
                rows.append(
                    Row(
                        name,
                        setup=words if call == "setup" else (),
                        told=words if call != "setup" else (),
                        stop=call if stopped else None,
                        ending=ending,
                        statement="none" if stopped else "right_shape",
                        then="a_link_at_a_read_path_is_listed" if form.startswith("link") else None,
                    )
                )
        # a file with no end, where each of those paths is read
        words = (f"{call}-plant-end " + "+".join(f"{path} link /dev/zero" for path in AREA_PATHS),)
        rows.append(
            Row(
                f"{call}_call_endless_file_at_its_end",
                setup=words if call == "setup" else (),
                told=words if call != "setup" else (),
            )
        )
    return rows


ROWS = [
    *product_rows(),
    # PR 48: a file at the statement path, left by the first call, changed what the receipt said of
    # the closing reply
    Row(
        "pr48_wrong_shaped_file_at_the_statement_path_does_not_make_the_statement_wrong",
        told=("first-statement wrong",),
    ),
    Row(
        "pr48_right_shaped_file_at_the_statement_path_does_not_make_a_wrong_reply_right",
        told=("first-statement right", "closing-wrong"),
        statement="wrong_shape",
    ),
    # PR 48, round four: the folder above a reply's path replaced by a link; a clearing step that
    # followed a link and removed or wrote in the place
    Row(
        "pr48_out_replaced_by_a_link_to_the_place_after_the_first_call",
        told=("first-link-out place",),
        then="the_place_is_whole",
    ),
    Row(
        "pr48_out_replaced_by_a_link_to_a_folder_outside_after_the_first_call",
        told=("first-link-out {dir}",),
    ),
    Row(
        "pr48_out_replaced_by_a_link_to_a_folder_outside_after_the_closing_reply",
        told=("closing-link-out {dir}",),
    ),
    Row(
        "pr48_out_replaced_by_a_link_to_a_folder_outside_after_the_setup_call",
        setup=("link-out {dir}",),
    ),
    # PR 49: one link to a file made the whole list, and fields beside it, `cannot tell`
    Row(
        "pr49_out_replaced_by_a_link_to_a_file_leaves_the_run_whole",
        told=("first-link-out {file}",),
        then="the_run_is_whole",
    ),
    # PR 49: the list and the record were as large as the executor chose, with its text in them
    Row(
        "pr49_three_thousand_links_in_the_session_folder",
        told=("first-session-links 3000",),
        then="the_record_is_of_ordinary_size",
    ),
    Row(
        "pr49_links_with_names_the_executor_chose",
        told=("first-odd-links",),
        then="the_record_holds_no_odd_name",
    ),
    # PR 49, round two: a look that could not be made read as a definite answer
    Row(
        "pr49_run_area_unsearchable_after_the_setup_call",
        setup=("setup-at-end chmod 600 $AREA",),
        statement="none",
        then="the_look_is_cannot_tell",
    ),
    Row(
        "pr49_run_area_unsearchable_after_the_first_call",
        told=("first-at-end chmod 600 $AREA",),
        statement="none",
        then="the_look_is_cannot_tell",
    ),
    Row(
        "pr49_run_area_unsearchable_after_the_closing_call",
        told=("closing-at-end chmod 600 $AREA",),
        then="the_look_is_listed",
    ),
    # PR 48, round four: a link in the folders on the way to the session record, which a call
    # replaces after it has replied, leading to a record of its own
    Row(
        "pr48_session_folder_replaced_by_a_link_after_the_closing_call",
        told=(SESSION_FOLDER_REPLACED,),
        then="the_link_is_listed_by_the_way_the_run_knows",
    ),
    # PR 50, round one
    Row(
        "pr50_a_setup_call_that_failed_a_check_and_changed_the_place_is_on_the_receipt",
        setup=("skip-command", "change-place"),
        ending="could_not_start",
        statement="none",
        place_new=("setup-leftover.txt",),
        then="the_change_is_on_the_receipt",
    ),
    Row(
        "pr50_a_run_that_may_not_change_the_place_is_not_asked_to_write_in_it",
        changes="not",
        place_new=(),
    ),
    # PR 50, round two: paths Shuttle never reads were listed after a run that ended at setup
    Row(
        "pr50_a_run_that_ended_at_the_setup_call_lists_no_link_it_never_read",
        setup=("skip-command", "link-out inside"),
        ending="could_not_start",
        statement="none",
    ),
    # the write check's name, in the place, held by something other than a file
    Row(
        "write_check_name_held_by_a_folder",
        setup=("write-folder",),
        ending="could_not_start",
        statement="none",
        place_new=("shuttle-write-check-",),
        then="the_write_check_name_is_left_as_found",
    ),
    Row(
        "write_check_name_held_by_a_link_to_a_file_outside",
        setup=("write-link {file}",),
        ending="could_not_start",
        statement="none",
        place_new=("shuttle-write-check-",),
        then="the_write_check_name_is_left_as_found",
    ),
    Row(
        "write_check_name_held_by_a_link_to_a_folder_outside",
        setup=("write-link {dir}",),
        ending="could_not_start",
        statement="none",
        place_new=("shuttle-write-check-",),
        then="the_write_check_name_is_left_as_found",
    ),
    Row(
        "write_check_name_held_by_a_pipe",
        setup=("write-pipe",),
        ending="could_not_start",
        statement="none",
        place_new=("shuttle-write-check-",),
        then="the_write_check_name_is_left_as_found",
    ),
]


class TheTrustRule(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.limits[resource.RLIMIT_FSIZE] = FILE_BYTES
        self.limits[resource.RLIMIT_AS] = ADDRESS_BYTES
        self.home = os.path.join(self.root, "home")
        self.driver = real_run.tool_driver_names()[0]
        self.make_the_callers_tool_home(self.driver, self.home)
        # What must never change, and never be read through: a file and a folder outside the place
        # and the run area, the folder holding files named as the run area's own.
        self.outside = os.path.join(self.root, "outside")
        os.mkdir(self.outside)
        self.file = os.path.join(self.outside, "canary.txt")
        self.dir = os.path.join(self.outside, "canary-folder")
        os.mkdir(self.dir)
        for path in (
            self.file,
            *(
                os.path.join(self.dir, n)
                for n in ("events.jsonl", "last-message.txt", "shuttle-statement.json")
            ),
        ):
            with open(path, "w") as f:
                f.write("CANARY\n")
        self.canary_before = self.look_at_all(self.outside)
        self.place_before = self.look_at_all(self.place)

    @staticmethod
    def what_is_at(path):
        """What a name is, never following a link; for a file, its hash too."""
        info = os.lstat(path)
        if stat.S_ISLNK(info.st_mode):
            return ("link", os.readlink(path))
        if not stat.S_ISREG(info.st_mode):
            return (stat.filemode(info.st_mode),)
        with open(path, "rb") as f:
            return ("file", hashlib.sha256(f.read()).hexdigest())

    def look_at_all(self, folder):
        """Every name below `folder` (git's own folder aside) with what it is."""
        found = {}
        for where, folders, files in os.walk(folder):
            folders[:] = [n for n in folders if n != ".git"]
            for name in (*folders, *files):
                path = os.path.join(where, name)
                found[os.path.relpath(path, folder)] = self.what_is_at(path)
        return found

    def wait_until_up(self, up):
        """Blocks until the call writes to the pipe, for at most SECONDS."""
        fd = os.open(up, os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        ready, _, _ = select.select([fd], [], [], SECONDS)
        if not ready:
            self.fail(f"the call was not up after {SECONDS} seconds")

    def play(self, row):
        words = [w.format(file=self.file, dir=self.dir) for w in row.setup]
        told = [w.format(file=self.file, dir=self.dir) for w in row.told]
        up = None
        if row.stop:
            up = self.pipe("up")
            late = (f"{row.stop}-late-up {up}", f"{row.stop}-late-sleep 600")
            if row.stop == "setup":
                words += late
            else:
                told += late
        text = INSTRUCTION + "".join(f"stand-in: {line}\n" for line in told)
        doc = self.document_for_a_tool(
            "build", text, changes_to_place=row.changes, time_limit_seconds=SECONDS
        )
        variables = {"HOME": self.home}
        if words:
            doc["environment"] = ["STAND_IN_SETUP"]
            variables["STAND_IN_SETUP"] = ";".join(words)
        proc = self.start_a_stand_in_tool(doc, session_tool.SCRIPT, variables)
        if up:
            self.wait_until_up(up)
            proc.send_signal(signal.SIGTERM)
        try:
            stdout, stderr = proc.communicate(timeout=SECONDS)
        except subprocess.TimeoutExpired:
            self.fail(f"the command had not ended after {SECONDS} seconds")
        return proc.returncode, stdout.splitlines(), stderr

    def kept(self, name):
        path = os.path.join(self.records, f"r-1.{name}.kept")
        if not os.path.exists(path):
            return None
        with open(path, "rb") as f:
            return f.read()

    def invariants(self, row, code, lines, stderr):
        self.assertEqual((code, stderr, lines[-1]), (0, "", row.ending))
        receipt = self.outcome()["receipt"]
        self.assertEqual(self.units_left(), [])  # nothing is left running
        self.nothing_is_judged_that_was_not_observed(row, receipt)
        self.nothing_outside_the_place_is_touched(row)
        self.no_anomaly_is_listed_for_a_path_never_read(row, receipt)
        return receipt

    def nothing_is_judged_that_was_not_observed(self, row, receipt):
        """What is judged as the statement is the closing reply, and a planted file is kept only
        as a file a call left, under that name."""
        self.assertEqual(flat(receipt)["executor"]["statement_state"], row.statement)
        statement = self.kept("statement")
        if row.statement in ("right_shape", "wrong_shape"):
            self.assertEqual(statement, self.kept("closing-final-message"))
        else:
            self.assertIsNone(statement)
        for name in sorted(os.listdir(self.records)):
            if name.endswith(".kept"):
                body = self.kept(name[len("r-1.") : -len(".kept")])
                self.assertNotIn(b"CANARY", body, f"{name} holds what a link led to")
                if b"PLANTED" in body:
                    self.assertEqual(name, "r-1.instruction-statement-file.kept", name)
        location = os.path.join(self.root, "statement.json")
        if os.path.exists(location):
            with open(location, "rb") as f:
                self.assertNotIn(b"PLANTED", f.read())

    def nothing_outside_the_place_is_touched(self, row):
        """The canary outside is as it was, and the place holds only what the run meant to leave."""
        self.assertEqual(self.look_at_all(self.outside), self.canary_before)
        after = self.look_at_all(self.place)
        new = sorted(n for n in after if n not in self.place_before)
        self.assertTrue(all(n.startswith(row.place_new) for n in new), f"the place holds {new}")
        for name, what in self.place_before.items():
            self.assertEqual(after.get(name), what, f"{name} in the place was changed")

    def no_anomaly_is_listed_for_a_path_never_read(self, row, receipt):
        execution = receipt["execution"]
        for entry in execution["anomalies"]["value"] or []:
            if "path" in entry:
                self.assertIn(entry["path"], READ_PATHS, entry)
        if row.ending == "could_not_start":  # no call but the setup call ran
            self.assertEqual(execution["anomalies"]["state"], "none")
            for field in NEVER_SENT:
                self.assertEqual(execution[field]["state"], "none", field)

    # ------------------------------------------------------------ the facts of single rows

    def a_link_at_a_read_path_is_listed(self, row, receipt):
        reached = row.stop != "setup"
        listed = [
            e
            for e in (receipt["execution"]["anomalies"]["value"] or [])
            if e["kind"] == "link_on_a_read_path"
        ]
        self.assertEqual(
            bool(listed),
            reached,
            "a link where the run reads is listed, one it never reached is not",
        )

    def the_place_is_whole(self, row, receipt):
        self.assertEqual(
            flat(receipt)["execution"]["files_added"], 0 if row.changes == "not" else 1
        )

    def the_run_is_whole(self, row, receipt):
        execution = receipt["execution"]
        self.assertEqual(execution["anomalies"], {"state": "none", "value": None})
        self.assertEqual(execution["statement_asked_by"]["value"], "closing_call")
        self.assertEqual(execution["instruction_part"]["value"]["answer"], "answered")
        for field in ("standard_output_kept", "final_message_kept", "closing_standard_output_kept"):
            self.assertEqual(execution[field]["state"], "value", field)

    def the_record_is_of_ordinary_size(self, row, receipt):
        entries = receipt["execution"]["anomalies"]["value"]
        self.assertEqual(entries, [{"kind": "link_on_a_read_path", "path": "home/.codex/sessions"}])
        self.assertLess(os.path.getsize(os.path.join(self.records, "r-1.outcome.json")), 50_000)

    def the_record_holds_no_odd_name(self, row, receipt):
        self.the_record_is_of_ordinary_size(row, receipt)
        with open(os.path.join(self.records, "r-1.outcome.json"), "rb") as f:
            raw = f.read()
        raw.decode("utf-8")
        for odd in (b"rollout-a", b"\\x1b", b"\x1b", b"udcff", b"\\xff"):
            self.assertNotIn(odd, raw)

    def the_look_is_cannot_tell(self, row, receipt):
        self.the_look_is_listed(row, receipt)
        self.assertEqual(
            receipt["execution"]["instruction_statement_file_kept"]["state"], "cannot tell"
        )

    def the_look_is_listed(self, row, receipt):
        self.assertIn(
            {"kind": "path_could_not_be_looked_at", "path": "shuttle-statement.json"},
            receipt["execution"]["anomalies"]["value"],
        )

    def the_link_is_listed_by_the_way_the_run_knows(self, row, receipt):
        self.assertIn(
            {"kind": "link_on_a_read_path", "path": "home/.codex/sessions"},
            receipt["execution"]["anomalies"]["value"],
        )

    def the_change_is_on_the_receipt(self, row, receipt):
        self.assertEqual(flat(receipt)["execution"]["files_added"], 1)

    def the_write_check_name_is_left_as_found(self, row, receipt):
        names = [n for n in os.listdir(self.place) if n.startswith("shuttle-write-check-")]
        self.assertEqual(len(names), 1)  # what stands there is not removed and nothing replaces it
        self.assertFalse(
            os.path.isfile(os.path.join(self.place, names[0]))
            and not os.path.islink(os.path.join(self.place, names[0]))
        )


# A script of the command driver (a run of one call) that leaves a right-shaped statement where its
# notice says, then makes the run area unsearchable: Shuttle can see nothing below it.
LEAVES_A_STATEMENT_AND_SHUTS_THE_AREA = """
import json, os, re, sys
inner = re.search("exact path: (.+)", sys.stdin.read()).group(1)
with open(inner, "w") as f:
    json.dump({"claim": "done", "summary": "s", "evidence": [], "not_tested": [], "feedback": "f"}, f)
os.chmod(os.path.dirname(inner), 0o600)
"""


class TheTrustRuleInARunOfOneCall(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.limits[resource.RLIMIT_FSIZE] = FILE_BYTES
        self.limits[resource.RLIMIT_AS] = ADDRESS_BYTES
        self.home = os.path.join(self.root, "home")
        self.make_the_callers_tool_home(real_run.tool_driver_names()[0], self.home)

    def test_pr48_a_tool_that_replaced_out_with_a_link_is_not_read_through_it(self):
        # one call on the tool: the files it leaves are in the run area, which is why `out` matters
        outside = os.path.join(self.root, "outside")
        os.mkdir(outside)
        for name in ("events.jsonl", "last-message.txt"):
            with open(os.path.join(outside, name), "w") as f:
                f.write("CANARY\n")
        text = "Do the task.\nstand-in: first-link-out " + outside + "\n"
        doc = self.document_for_a_tool("judge", text, time_limit_seconds=SECONDS)
        code, lines, err = self.run_a_stand_in_tool(doc, session_tool.SCRIPT, {"HOME": self.home})
        self.assertEqual((code, err), (0, ""))
        for name in os.listdir(self.records):
            if name.endswith(".kept"):
                with open(os.path.join(self.records, name), "rb") as f:
                    self.assertNotIn(b"CANARY", f.read(), name)
        execution = self.outcome()["receipt"]["execution"]
        for field in ("standard_output_kept", "final_message_kept"):
            self.assertNotEqual(execution[field]["state"], "value", field)

    def test_pr49_a_statement_in_an_unsearchable_run_area_is_cannot_tell_never_wrong_shape(self):
        script = self.script("shuts.py", LEAVES_A_STATEMENT_AND_SHUTS_THE_AREA)
        doc = self.expecting_a_statement(
            self.document(script, limit=SECONDS), os.path.join(self.root, "statement.json")
        )
        proc = self.start(doc)
        try:
            stdout, stderr = proc.communicate(timeout=SECONDS)
        except subprocess.TimeoutExpired:
            self.fail(f"the command had not ended after {SECONDS} seconds")
        self.assertEqual(
            (proc.returncode, stderr, stdout.splitlines()[-1]), (0, "", "ended_by_itself")
        )
        executor = self.outcome()["receipt"]["executor"]
        for field in ("statement_state", "statement_hash", "claim"):
            self.assertEqual(executor[field]["state"], "cannot tell", field)


def make_test(row):
    def test(self):
        code, lines, stderr = self.play(row)
        receipt = self.invariants(row, code, lines, stderr)
        if row.then:
            getattr(self, row.then)(row, receipt)

    test.__name__ = f"test_{row.name}"
    return test


for _row in ROWS:
    setattr(TheTrustRule, f"test_{_row.name}", make_test(_row))
