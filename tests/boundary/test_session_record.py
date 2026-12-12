"""The tool's session record, kept through the real command in the real boundary.

A stand-in tool (`run_a_stand_in_tool`, tests/rehearsal/real_run.py) writes a session record where
the real tool does, under its own home (the folder the run points the tool at) in the shape of the
hand-made fixture the by-value tests read (tests/by_value/saved_output/session-record.jsonl). The
test asserts only what a caller can see: the file in the records folder, its permissions, and the
receipt. The decision and the other readings are in tests/by_value/test_session_record.py.
"""

import hashlib
import importlib
import os
import stat
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
real_run = importlib.import_module("rehearsal.real_run")

FIXTURE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..",
    "by_value",
    "saved_output",
    "session-record.jsonl",
)

# Leaves a session record where the tool does, below the tool home it was pointed at, and a final
# message at the name given after "-o".
STAND_IN_TOOL = r"""
import os, sys
arguments = sys.argv[1:]
sys.stdin.read()
folder = os.path.join(os.environ["CODEX_HOME"], "sessions", "2026", "11", "28")
os.makedirs(folder)
name = "rollout-2026-11-28T10-00-00-00000000-0000-0000-0000-000000000001.jsonl"
open(os.path.join(folder, name), "w").write(%r)
open(arguments[arguments.index("-o") + 1], "w").write("Made-up final message.")
"""


class TheSessionRecordIsKept(real_run.RealRun):
    def test_the_record_the_tool_wrote_is_kept_whole_and_read_for_the_receipt(self):
        with open(FIXTURE, encoding="utf-8") as f:
            text = f.read()
        driver = real_run.TOOL_DRIVER
        home = os.path.join(self.root, "home")
        login = real_run.table.DRIVERS[driver].login_path({"HOME": home})
        os.makedirs(os.path.dirname(login))
        for name in (login, os.path.join(os.path.dirname(login), "config.toml")):
            with open(name, "w") as f:
                f.write("a made-up stand-in, not a login\n")
        doc = self.document(self.script("unused.py", ""))
        doc["executor"] = {"name": driver, "settings": {"model": "example-model"}}
        doc["network"], doc["changes_to_place"] = "off", "allowed"
        code, lines, err = self.run_a_stand_in_tool(doc, STAND_IN_TOOL % text, {"HOME": home})
        self.assertEqual((code, err, lines[-1]), (0, "", "ended_by_itself"))
        kept = os.path.join(self.records, "r-1.session-file.kept")
        with open(kept, encoding="utf-8") as f:
            self.assertEqual(f.read(), text)
        self.assertEqual(stat.S_IMODE(os.stat(kept).st_mode), 0o600)
        receipt = self.outcome()["receipt"]
        digest = hashlib.sha256(text.encode()).hexdigest()
        self.assertEqual(
            receipt["execution"]["session_file_kept_at"],
            {"state": "value", "value": {"kept_at": kept, "hash": digest}},
        )
        group = receipt["executor_driver"]
        for field, value in (
            ("tool_version", "9.9.9"),
            ("model", "example-model"),
            ("effort", "low"),
            ("quota_level", 12.5),
            ("quota_window_minutes", 300),
        ):
            self.assertEqual(group[field], {"state": "value", "value": value}, field)
