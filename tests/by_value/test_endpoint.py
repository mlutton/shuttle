import io
import itertools
import json
import unittest

from shuttle.core import boundary, decisions
from shuttle.core.drivers import claude, command, pi
from shuttle.shell import check_form

from rehearsal import scene
from rehearsal.receipts import flat

COMMAND = {"command": "tool", "arguments": []}
PI = {"provider": "example", "model": "example", "models_file": "/test/models.json"}
FORKED = '{"child-pid": 4}\n'
SHOWN = {
    "place": "/place",
    "references": [],
    "visible": [],
    "git_folders": [],
    "resolver": None,
}
REACH = {
    **SHOWN,
    "area": "/scratch/area",
    "home": "/scratch/area/home",
    "tmp": "/scratch/area/tmp",
    "records": "/records",
    "strict_box": False,
    "place_writable": True,
}


class EndpointSettings(unittest.TestCase):
    def test_both_drivers_check_the_whole_setting(self):
        accepted = ("model.example:8086", "192.0.2.5:1024", "a:65535")
        refused = (
            "a:1023",
            "a:1020",
            "a:443",
            "a:0",
            "a:65536",
            "a:08086",
            "a:８０８６",
            "a:+8086",
            "a: 8086",
            "a",
            ":8086",
            "a,fork:8086",
            "-a:8086",
            ".a:8086",
            "a b:8086",
            "http://a:8086",
            "[::1]:8086",
            "a:8086\n",
            8086,
            ["a:8086"],
            "",
            None,
            "a" * 254 + ":8086",
        )
        drivers = ((command, COMMAND), (pi, PI))
        for (driver, settings), value in itertools.product(drivers, accepted):
            with self.subTest(driver=driver.NAME, value=value):
                self.assertIsNone(driver.settings_refusal({**settings, "endpoint": value}))
        for (driver, settings), value in itertools.product(drivers, refused):
            with self.subTest(driver=driver.NAME, value=value):
                reason, line = driver.settings_refusal({**settings, "endpoint": value})
                self.assertEqual(reason, "missing_setting")
                self.assertEqual(
                    line, "setting 'endpoint' must be a host and TCP port from 1024 to 65535"
                )

    def test_the_setting_starts_with_the_new_input_version(self):
        drivers = ((command, COMMAND), (pi, PI))
        for (driver, settings), version in itertools.product(drivers, range(2, 8)):
            with self.subTest(driver=driver.NAME, version=version):
                doc = scene.document(
                    format_version=version,
                    executor={
                        "name": driver.NAME,
                        "settings": {**settings, "endpoint": "a:8086"},
                    },
                )
                refusal = decisions.validate_document(doc)["refusal"]
                self.assertEqual(
                    None if refusal is None else refusal["reason"],
                    "unknown_setting" if version < 7 else None,
                )
        for version in (5, 6):
            with self.subTest(without_an_endpoint=version):
                unchanged = scene.document(format_version=version)
                self.assertIsNone(decisions.validate_document(unchanged)["refusal"])

    def test_the_claude_driver_still_refuses_the_setting_unchanged(self):
        settings = {"model": "example", "token_file": "/test/token", "endpoint": "a:8086"}
        self.assertEqual(claude.settings_refusal(settings)[0], "unknown_setting")

    def test_network_off_is_still_refused_by_both_drivers(self):
        for driver, settings in ((command, COMMAND), (pi, PI)):
            with self.subTest(driver=driver.NAME):
                facts = decisions.driver_facts(
                    scene.document(network="off", memory_limit_bytes=10**8), True, False
                )
                self.assertEqual(
                    driver.check({**settings, "endpoint": "a:8086"}, facts)[0], "unknown_setting"
                )

    def test_the_driver_launch_is_unchanged_by_the_setting(self):
        context = {"program": "/usr/bin/tool", "run_area": "/area", "place": "/place"}
        for driver, settings in ((command, COMMAND), (pi, PI)):
            with self.subTest(driver=driver.NAME):
                self.assertEqual(
                    driver.launch({**settings, "endpoint": "a:8086"}, context),
                    driver.launch(settings, context),
                )


class EndpointLaunch(unittest.TestCase):
    def test_an_endpoint_changes_the_executor_command_and_mounts_its_socket_read_only(self):
        from shuttle.core import relay

        argv = boundary.launch_argv(
            "scope",
            60,
            ["tool"],
            [],
            REACH,
            3,
            endpoint=relay.Relay(
                ("model.example", 8086), "/usr/bin/socat", "/usr/bin/python3", "/usr/bin/setpriv"
            ),
            mark_fd=5,
            parent_pid=7,
        )
        # the host launcher waits in a session of its own, which `setsid` gave it
        self.assertEqual(argv[argv.index("--") + 1 :][:2], ["setsid", "/usr/bin/setpriv"])
        self.assertEqual(argv.count("setsid"), 1)
        self.assertIn("--unshare-net", argv)
        self.assertEqual(argv.count("/usr/bin/socat"), 2)
        self.assertEqual(argv.count("-t"), 2)
        self.assertIn("TCP4:model.example:8086,connect-timeout=5", argv)
        self.assertIn("TCP4-LISTEN:8086,bind=127.0.0.1,reuseaddr,fork", argv)
        self.assertIn("UNIX-LISTEN:endpoint.sock,fork", argv)
        self.assertIn("UNIX-CONNECT:endpoint.sock", argv)
        self.assertIn("/usr/bin/python3", argv)
        mount = ["--ro-bind", "/scratch/area/relay", "/scratch/area/relay"]
        self.assertIn(mount, [argv[i : i + 3] for i in range(len(argv))])
        self.assertEqual(argv[-1], "tool")

    def test_the_command_without_an_endpoint_stays_the_same(self):
        expected = [
            "systemd-run",
            "--user",
            "--scope",
            "--quiet",
            "--unit=scope",
            "--expand-environment=no",
            "-p",
            "RuntimeMaxSec=60000000us",
            "-p",
            "TimeoutStopSec=3s",
            "--",
            "setsid",
            "bwrap",
            "--unshare-pid",
            "--die-with-parent",
            "--new-session",
            "--json-status-fd",
            "3",
            *boundary.box_arguments(REACH),
            "--unsetenv",
            "XDG_RUNTIME_DIR",
            "--unsetenv",
            "DBUS_SESSION_BUS_ADDRESS",
            "--chdir",
            "/place",
            "--",
            "tool",
        ]
        self.assertEqual(boundary.launch_argv("scope", 60, ["tool"], [], REACH, 3), expected)

    def test_launch_uses_both_reports_and_never_claims_the_launchers_status(self):
        for report, mark, cause, expected in (
            ("", "", "exited", ("failed", None)),
            (FORKED, "", "exited", ("failed", None)),
            (FORKED, "unknown\n", "exited", ("failed", None)),
            ("", "ready\n", "exited", ("failed", None)),
            (FORKED, "ready\nnot-executed\n", "exited", ("program_not_started", None)),
            (FORKED, "ready\n", "exited", ("ok", 127)),
            (FORKED, "", "cannot_tell", ("ok", None)),
            (FORKED, "", "time_limit", ("ok", None)),
            (FORKED, "", "stop_record", ("ok", None)),
        ):
            with self.subTest(report=report, mark=mark, cause=cause):
                self.assertEqual(boundary.relay_result(cause, report, mark, 127), expected)

    def test_helper_refusals_agree_in_the_check_form_and_run(self):
        cases = ((None, "tool_not_installed"), ("/hidden/program", "program_not_visible"))
        for helper, (path, reason) in itertools.product(("socat", "python3", "setpriv"), cases):
            with self.subTest(helper=helper, path=path):
                self.assert_helper_refused(helper, path, reason)

    def assert_helper_refused(self, helper, path, reason):
        doc = scene.document()
        doc["executor"]["settings"]["endpoint"] = "a:8086"
        world = scene.scene(doc)
        for name in {"socat", "python3", "setpriv"} - {helper}:
            world.program(name)
        if path:
            world.make_folder("/hidden")
            world.put_file(path, "")
            world.put_link(f"/usr/bin/{helper}", path)
            world.program(helper)
        out, err = io.StringIO(), io.StringIO()
        check_form.check(scene.DOCUMENT, out, err, world.operations, world.scopes_for)
        checked = next(
            json.loads(line) for line in out.getvalue().splitlines() if line.startswith("{")
        )
        scene.run_in(world)
        for receipt in (checked["receipt"], scene.outcome(world)["receipt"]):
            ending = flat(receipt)["ending"]
            self.assertEqual(ending["reason"], reason)
            self.assertNotIn("as the command", ending["reason_text"])
        self.assertEqual(world.started, [])

    def test_a_helpers_resolved_file_must_be_outside_the_place_and_run_areas(self):
        for name in ("socat", "python3", "setpriv"):
            for path in ("/place/helper", "/tmp/shuttle-run-area-run/helper"):
                with self.subTest(name=name, path=path):
                    facts = {
                        "found_at": "/usr/bin/helper",
                        "resolves_to": path,
                        "folder_leads_to": "/usr/bin",
                        "shown": SHOWN,
                        "records": "/records",
                        "runtime": None,
                        "home": None,
                    }
                    reason, _ = boundary.relay_helper_refusal(
                        name, facts, "/tmp", "shuttle-run-area-"
                    )
                    self.assertEqual(reason, "tool_not_installed")
