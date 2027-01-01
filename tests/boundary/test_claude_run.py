"""The Claude driver through the real command with a stand-in and a made-up token."""

import hashlib
import importlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
flat = importlib.import_module("rehearsal.receipts").flat
real_run = importlib.import_module("rehearsal.real_run")
tool = importlib.import_module("rehearsal.claude_tool")


class ARunOnTheStandIn(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.write_pool_limits(2)
        self.token = Path(self.root, "token")
        self.token.write_text(tool.TOKEN + "\n", encoding="ascii")

    def document_with_token(self, path=None, request_id="r-1"):
        doc = self.document_for_a_tool(kind="plain", driver=tool.DRIVER, request_id=request_id)
        doc["executor"]["settings"]["token_file"] = str(path or self.token)
        return doc

    def run_it(self, script=tool.SUCCESS, path=None, request_id="r-1"):
        code, lines, err = self.run_a_stand_in_tool(
            self.document_with_token(path, request_id),
            script,
            variables={"EXAMPLE_CALLER_VARIABLE": "only in the caller"},
        )
        self.assertNotIn(tool.TOKEN, "\n".join(lines))
        self.assertNotIn(tool.TOKEN, err)
        for file in Path(self.records).rglob("*"):
            if file.is_file():
                self.assertNotIn(tool.TOKEN.encode(), file.read_bytes(), file.name)
        return code, lines, err, flat(self.outcome(request_id)["receipt"])

    def test_a_read_only_call_receives_the_token_and_keeps_only_the_reply_as_final_message(self):
        code, lines, err, receipt = self.run_it()
        self.assertEqual((code, lines[-1], err), (0, "ended_by_itself", ""))
        group = receipt["executor_driver"]
        self.assertEqual(
            (group["tokens_in"], group["tokens_out"], group["tokens_cached"]), (642, 8000, 600)
        )
        self.assertIs(group["changed_self_loaded_file"], False)
        self.assertEqual(receipt["execution"]["session_file_kept_at"], "none")
        message = receipt["execution"]["final_message_kept"]["kept_at"]
        self.assertEqual(message, str(Path(self.records, "r-1.final-message.kept")))
        self.assertEqual(Path(message).read_bytes(), tool.REPLY.encode())
        saw = json.loads(Path(self.records, "r-1.standard-error.kept").read_bytes())
        self.assertEqual(saw["token_hash"], hashlib.sha256(tool.TOKEN.encode()).hexdigest())
        self.assertEqual(saw["files_with_token"], 0)
        self.assertNotIn(tool.TOKEN, "\n".join(saw["arguments"]))
        self.assertNotIn("EXAMPLE_CALLER_VARIABLE", saw["environment"])
        self.assertNotIn("GITHUB_TOKEN", saw["environment"])
        self.assertEqual(saw["settings"], {"disableAllHooks": True, "enableArtifact": False})
        self.assertEqual(saw["config_files"], ["settings.json"])
        self.assertIn("Do the task.", saw["instruction"])
        self.assertNotIn("Do the task.", saw["arguments"])
        self.assertFalse(Path(self.records, "r-1.reply-work").exists())

    def test_settings_changes_and_links_are_reported(self):
        cases = (
            tool.REWRITES_SETTINGS,
            tool.settings_link(str(self.token)),
            tool.SETTINGS_LINK_TO_SAME,
        )
        for number, script in enumerate(cases):
            with self.subTest(number=number):
                code, lines, err, receipt = self.run_it(script, request_id=f"settings-{number}")
                self.assertEqual((code, lines[-1], err), (0, "ended_by_itself", ""))
                self.assertIs(receipt["executor_driver"]["changed_self_loaded_file"], True)

    def test_an_error_result_has_no_reply_and_standard_output_links_are_unreadable(self):
        for number, (script, expected) in enumerate(
            (
                (tool.ERROR, "none"),
                (tool.stdout_link(str(self.token)), "cannot tell"),
                (tool.STDOUT_LINK_TO_RESULT, "cannot tell"),
            )
        ):
            with self.subTest(number=number):
                request_id = f"reply-{number}"
                code, lines, err, receipt = self.run_it(script, request_id=request_id)
                self.assertEqual((code, lines[-1], err), (0, "ended_by_itself", ""))
                self.assertEqual(receipt["execution"]["final_message_kept"], expected)
                self.assertFalse(Path(self.records, f"{request_id}.final-message.kept").exists())
                for file in Path(self.records).glob("*.kept"):
                    self.assertNotIn(tool.LINK_REPLY.encode(), file.read_bytes())

    def test_a_link_to_a_regular_token_file_works(self):
        alias = Path(self.root, "token-link")
        alias.symlink_to(self.token)
        code, lines, err, receipt = self.run_it(path=alias)
        self.assertEqual((code, lines[-1], err), (0, "ended_by_itself", ""))
        self.assertIsInstance(receipt["execution"]["final_message_kept"], dict)

    def test_unusable_token_files_fail_setup_before_launch(self):
        absent, dangling, pipe, folder, unreadable, too_long = (
            Path(self.root, name)
            for name in ("absent", "dangling", "pipe", "folder", "unreadable", "long")
        )
        dangling.symlink_to(absent)
        os.mkfifo(pipe)
        folder.mkdir()
        unreadable.write_text(tool.TOKEN + "\n", encoding="ascii")
        unreadable.chmod(0)
        too_long.write_bytes(b"x" * 4096 + b"\n!")
        cases = (absent, dangling, pipe, folder, too_long)
        if os.geteuid() != 0:
            cases += (unreadable,)
        for number, path in enumerate(cases):
            with self.subTest(path=path.name):
                request_id = f"bad-token-{number}"
                code, lines, err, receipt = self.run_it(path=path, request_id=request_id)
                self.assertEqual((code, lines[-1]), (2, "could_not_start"))
                self.assertEqual(receipt["ending"]["reason"], "setup_failed")
                self.assertEqual(receipt["execution"]["final_message_kept"], "none")
                self.assertIn(repr(str(path)), err)
                self.assertIn("nothing was launched", err)
                self.assertFalse(Path(self.records, f"{request_id}.standard-error.kept").exists())

    def test_check_refuses_missing_token_files_and_accepts_a_regular_file_without_launching(self):
        folder = Path(self.support, "stand-in")
        folder.mkdir()
        program = folder / tool.DRIVER
        marker = Path(self.support, "unexpected-launch")
        program.write_text(f"#!{real_run.INTERPRETER}\nopen({str(marker)!r}, 'w').close()\n")
        program.chmod(0o700)
        absent = Path(self.root, "nonexistent")
        dangling = Path(self.root, "dangling")
        dangling.symlink_to(absent)
        launcher = ("-B", real_run.POOL_LAUNCHER, self.pool_limits, self.pool_slots)
        for number, (path, expected) in enumerate(
            (
                (self.token, "check: no refusal found"),
                (absent, "check: refused: setup_failed"),
                (dangling, "check: refused: setup_failed"),
            )
        ):
            with self.subTest(path=path.name):
                doc = self.document_with_token(path, request_id=f"check-{number}")
                doc["reach"]["visible"].append(str(folder))
                proc = self.start(doc, path_first=str(folder), form="check", command=launcher)
                out, err = proc.communicate(timeout=120)
                self.assertIn(expected, out + err)
                self.assertEqual(proc.returncode, 0)
                self.assertFalse(marker.exists())
