import errno
import importlib
import itertools
import json
import os
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import threading

from shuttle.core import boundary, scope_names

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
flat = importlib.import_module("rehearsal.receipts").flat
pipe_wait = importlib.import_module("rehearsal.pipe_wait")
pi_tool = importlib.import_module("rehearsal.pi_tool")
real_run = importlib.import_module("rehearsal.real_run")
the_boundary = importlib.import_module("rehearsal.the_boundary")

RELAY_WAIT_SECONDS = 10
CLEANUP_SECONDS = 20
REPLY = b"answer"
IDLE = "exec /usr/bin/python3 -I -c 'import signal; signal.pause()'"

PROBE = """
import json, os, socket, sys

results = []
port, other, udp = map(int, sys.argv[1:4])
for family, kind, address in (
    (socket.AF_INET, socket.SOCK_STREAM, ("127.0.0.1", port)),
    (socket.AF_INET, socket.SOCK_STREAM, ("127.0.0.1", other)),
    (socket.AF_INET, socket.SOCK_STREAM, ("127.0.0.2", port)),
    (socket.AF_INET, socket.SOCK_DGRAM, ("127.0.0.1", udp)),
    (socket.AF_UNIX, socket.SOCK_STREAM, "\\0" + sys.argv[4]),
):
    with socket.socket(family, kind) as sock:
        sock.settimeout(1)
        try:
            sock.connect(address)
            sock.sendall(b"box")
            results.append(sock.recv(32).decode("ascii"))
        except OSError:
            results.append(None)
try:
    os.wait()
except ChildProcessError:
    print(json.dumps(results))
else:
    raise AssertionError("the tool had a child to collect")
print("tool error stream", file=sys.stderr)
"""

CONNECT = """
import socket, sys
connection = socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=5)
connection.sendall(b"box")
assert connection.recv(32) == b"answer"
"""


class EndpointBoundary(real_run.RealRun):
    def setUp(self):
        super().setUp()
        self.socat = shutil.which("socat", path=os.pathsep.join(real_run.SYSTEM_PATH))
        self.assertIsNotNone(self.socat, "the endpoint tests need socat")

    def socket(self, family=socket.AF_INET, kind=socket.SOCK_STREAM, address=None, backlog=8):
        sock = socket.socket(family, kind)
        self.addCleanup(sock.close)
        sock.settimeout(RELAY_WAIT_SECONDS)
        sock.bind(("127.0.0.1", 0) if address is None else address)
        if kind == socket.SOCK_STREAM:
            sock.listen(backlog)
        return sock

    def accept_ours(self, listener):
        """The next connection a test's own program made, and what it sent first. A developer's
        machine can run a watcher that asks each newly opened local port for a web page; such a
        connection is closed and the wait goes on."""
        while True:
            try:
                connection, _ = listener.accept()
            except TimeoutError:
                self.fail("no connection from the test's program reached the listener")
            connection.settimeout(RELAY_WAIT_SECONDS)
            sent = connection.recv(32)
            if not sent.startswith(b"GET "):
                return connection, sent
            connection.close()

    def answer(self, sock, count=1):
        messages = []

        def serve():
            for _ in range(count):
                if sock.type == socket.SOCK_DGRAM:
                    data, peer = sock.recvfrom(32)
                    messages.append(data)
                    sock.sendto(REPLY, peer)
                else:
                    if sock.family == socket.AF_INET:
                        client, sent = self.accept_ours(sock)
                    else:
                        client, sent = sock.accept()[0], None
                    with client:
                        client.settimeout(RELAY_WAIT_SECONDS)
                        messages.append(client.recv(32) if sent is None else sent)
                        client.sendall(REPLY)

        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        self.addCleanup(worker.join, RELAY_WAIT_SECONDS)
        return messages

    def endpoint_document(self, script, arguments=(), *, port, **document):
        doc = self.document(script, arguments, **document)
        doc["executor"]["settings"]["endpoint"] = f"127.0.0.1:{port}"
        return doc

    def executable(self, name, text, folder=None):
        path = os.path.join(folder or self.support, name)
        with open(path, "w") as stream:
            stream.write(text)
        os.chmod(path, 0o700)
        return path

    def receipt(self, doc, ending="ended_by_itself", *, process=None, **launch):
        child = self.start(doc, **launch) if process is None else process
        stdout, stderr = child.communicate(timeout=CLEANUP_SECONDS)
        self.assertEqual(stdout.splitlines()[-1:], [ending], stderr)
        receipt = flat(self.outcome(doc["request_id"])["receipt"])
        self.assertEqual(receipt["ending"]["ending"], ending)
        self.assertIs(receipt["ending"]["everything_stopped"], True)
        self.assertNotEqual(self.scope_state(doc["request_id"]), "active")
        return receipt

    def kept(self, request, stream):
        with open(os.path.join(self.records, f"{request}.{stream}.kept")) as file:
            return file.read()

    def unit(self, doc):
        request = doc["request_id"]
        return boundary.unit_of(scope_names.scope_name("executor", request, self.run_part(request)))

    def cgroup(self, doc):
        group = subprocess.check_output(
            ["systemctl", "--user", "show", "-p", "ControlGroup", "--value", self.unit(doc)],
            text=True,
            timeout=RELAY_WAIT_SECONDS,
        ).strip()
        self.assertTrue(group.startswith("/") and group != "/")
        return "/sys/fs/cgroup" + group

    def wait_empty(self, cgroup, seconds=CLEANUP_SECONDS):
        # The cgroup can disappear before either its open or its next read.
        try:
            events = open(os.path.join(cgroup, "cgroup.events"))  # noqa: SIM115
        except FileNotFoundError:
            return
        with events:
            watcher = select.poll()
            watcher.register(events, select.POLLPRI)
            events.seek(0)
            if "populated 1" not in events.read():
                return
            self.assertTrue(watcher.poll(seconds * 1000), "the scope did not empty")
            try:
                events.seek(0)
                remaining = events.read()
            except OSError as error:
                if error.errno not in (errno.ENOENT, errno.ENODEV):
                    raise
            else:
                self.assertNotIn("populated 1", remaining)

    def test_loopback_relay_and_unchanged_shared_network_without_an_endpoint(self):
        main = self.socket()
        port = main.getsockname()[1]
        other = self.socket()
        second_address = self.socket(address=("127.0.0.2", port))
        udp = self.socket(kind=socket.SOCK_DGRAM)
        label = self.marker("endpoint")
        abstract = self.socket(family=socket.AF_UNIX, address="\0" + label)
        sockets = (main, other, second_address, udp, abstract)
        logs = [self.answer(server, 2) for server in sockets]
        for server in sockets:
            with socket.socket(server.family, server.type) as outside:
                outside.settimeout(RELAY_WAIT_SECONDS)
                outside.connect(server.getsockname())
                outside.sendall(b"outside")
                self.assertEqual(outside.recv(32), REPLY)

        forbidden = os.path.join(self.place, "helper-ran")
        helpers = os.path.join(self.place, "helpers")
        os.mkdir(helpers)
        with open(os.path.join(self.place, ".git", "info", "exclude"), "a") as stream:
            stream.write("/helpers/\n")
        for name in ("socat", "sh", "setpriv", "sleep", "grep", "python3"):
            self.executable(name, f"#!/bin/sh\necho ran > {forbidden!r}\nexit 1\n", helpers)
        script = self.script("probe.py", PROBE)
        args = [str(port), str(other.getsockname()[1]), str(udp.getsockname()[1]), label]
        doc = self.endpoint_document(script, args, port=port)
        self.receipt(doc, path_first=helpers)
        self.assertFalse(os.path.exists(forbidden))
        self.assertEqual(json.loads(self.kept("r-1", "standard-output")), ["answer", *([None] * 4)])
        self.assertEqual(self.kept("r-1", "standard-error"), "tool error stream\n")
        self.assertEqual(logs, [[b"outside", b"box"], *([[b"outside"]] * 4)])

        self.answer(main)
        self.receipt(self.document(script, args, request_id="shared"))
        self.assertEqual(json.loads(self.kept("shared", "standard-output")), ["answer"] * 5)
        self.assertEqual(logs, [[b"outside", b"box"], *([[b"outside", b"box"]] * 4)])

    def test_an_answer_that_comes_after_the_caller_stopped_sending_arrives(self):
        listener = self.socket()
        port = listener.getsockname()[1]

        def answer_late():
            connection, sent = self.accept_ours(listener)
            with connection:
                while sent and connection.recv(32):
                    pass
                # longer than `socat` waits by itself for the other direction
                select.select([], [], [], 1)
                connection.sendall(REPLY)

        script = self.script(
            "half.py",
            """
import socket, sys
with socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=8) as client:
    client.sendall(b"box")
    client.shutdown(socket.SHUT_WR)
    print(client.recv(32).decode())
""",
        )
        for request, relayed in (("half-shared", False), ("half-relayed", True)):
            with self.subTest(relayed=relayed):
                worker = threading.Thread(target=answer_late, daemon=True)
                worker.start()
                doc = self.document(script, [str(port)], request_id=request)
                if relayed:
                    doc["executor"]["settings"]["endpoint"] = f"127.0.0.1:{port}"
                self.receipt(doc)
                worker.join(RELAY_WAIT_SECONDS)
                self.assertEqual(self.kept(request, "standard-output"), "answer\n")

    def test_socket_folder_is_read_only_private_to_each_live_run_and_can_have_a_long_path(self):
        listeners = [self.socket(), self.socket()]
        for listener in listeners:
            self.answer(listener)
        long_tmp = os.path.join(self.temporary, "nested-" + "a" * 110)
        os.mkdir(long_tmp)
        script = self.script(
            "folders.py",
            CONNECT
            + """
import json, os
from pathlib import Path
area = Path(os.environ["HOME"]).parent
folder = area / "relay"
results = []
for action in (
    lambda: (folder / "new").touch(),
    lambda: (folder / "endpoint.sock").unlink(),
    lambda: (folder / "endpoint.sock").rename(folder / "renamed"),
):
    try:
        action()
    except OSError:
        results.append(False)
    else:
        results.append(True)
with open(sys.argv[3]) as go:
    with open(sys.argv[2], "w") as ready:
        ready.write(str(area))
    other = go.readline().strip()
    print(json.dumps([results, os.path.exists(other + "/relay/endpoint.sock")]))
    with open(sys.argv[4], "w") as done:
        done.write("checked")
    go.readline()
""",
        )
        runs = []
        for index, listener in enumerate(listeners):
            ready, go = self.pipe(f"ready-{index}"), self.pipe(f"go-{index}")
            done = self.pipe(f"done-{index}")
            port = listener.getsockname()[1]
            doc = self.endpoint_document(
                script, [str(port), ready, go, done], port=port, request_id=f"private-{index}"
            )
            writer = os.fdopen(os.open(go, os.O_RDWR), "w")
            self.addCleanup(writer.close)
            child = self.start(doc, variables={"TMPDIR": long_tmp})
            area = pipe_wait.read_until_closed(ready, RELAY_WAIT_SECONDS).decode()
            self.assertGreater(len(os.fsencode(area)), 107)
            runs.append((doc, child, area, writer, done))
        for (_, _, _, writer, _), (_, _, other, _, _) in zip(runs, reversed(runs), strict=True):
            writer.write(other + "\n")
            writer.flush()
        for _, _, _, _, done in runs:
            self.assertEqual(pipe_wait.read_until_closed(done, RELAY_WAIT_SECONDS), b"checked")
        for doc, child, _, writer, _ in runs:
            writer.write("done\n")
            writer.flush()
            self.receipt(doc, process=child)
            self.assertEqual(
                json.loads(self.kept(doc["request_id"], "standard-output")),
                [[False, False, False], False],
            )

    def test_both_relay_failures_keep_the_tool_from_starting(self):
        # started together: each relay that never comes up takes the whole wait
        witness = os.path.join(self.place, "ran")
        script = self.script("witness.py", f"open({witness!r}, 'w').close()")
        started = []
        for side, mode in itertools.product(("host", "box"), ("exit", "idle")):
            condition = "true" if side == "host" else '[ "${3%%:*}" = TCP4-LISTEN ]'
            action = "exit 1" if mode == "exit" else IDLE
            shim = (
                f"#!/bin/sh\nif {condition}; then\n"
                f'  echo helper >&2\n  {action}\nfi\nexec {self.socat!r} "$@"\n'
            )
            folder = os.path.join(self.support, f"{side}-{mode}")
            os.mkdir(folder)
            self.executable("socat", shim, folder)
            doc = self.endpoint_document(script, port=19080, request_id=f"{side}-{mode}")
            started.append((side, mode, doc, self.start(doc, path_first=folder)))
        for side, mode, doc, child in started:
            with self.subTest(side=side, mode=mode):
                receipt = self.receipt(doc, "could_not_start", process=child)
                self.assertEqual(receipt["ending"]["reason"], "launch_failed")
                self.assertEqual(receipt["ending"]["failed_step"], "launch")
                self.assertIn("relay", receipt["ending"]["reason_text"])
                self.assertFalse(os.path.exists(witness))
                self.assertEqual(receipt["execution"]["exit_code"], "none")
                if side == "box":  # a box that was made keeps its files, with no relay text
                    self.assertEqual(self.kept(doc["request_id"], "standard-error"), "")

    def test_an_unexecutable_tool_differs_from_a_tool_that_exits_126_or_127(self):
        hidden = os.path.join(self.root, "hidden-sh")
        shutil.copy("/bin/sh", hidden)
        cases = (
            ("missing", "#!/no-such-interpreter\n", None),
            ("hidden", f"#!{hidden}\n", None),
            ("exit126", "#!/bin/sh\nexit 126\n", 126),
            ("exit127", "#!/bin/sh\nexit 127\n", 127),
            ("plain", "exit 0\n", 0),
        )
        for (key, content, expected), endpoint in itertools.product(cases, (False, True)):
            with self.subTest(key=key, endpoint=endpoint):
                tool = self.executable(key, content)
                doc = self.document("unused", request_id=f"{key}-{int(endpoint)}")
                settings = {"command": tool, "arguments": []}
                if endpoint:
                    settings["endpoint"] = "127.0.0.1:19080"
                doc["executor"]["settings"] = settings
                if expected is None:
                    receipt = self.receipt(doc, "could_not_start")
                    self.assertEqual(receipt["ending"]["reason"], "program_not_started")
                    self.assertEqual(receipt["ending"]["failed_step"], "launch")
                    self.assertEqual(receipt["execution"]["exit_code"], "none")
                    self.assertEqual(receipt["execution"]["signal"], "none")
                else:
                    self.assertEqual(self.receipt(doc)["execution"]["exit_code"], expected)

    def test_a_bare_program_name_is_found_as_it_is_without_an_endpoint(self):
        plain = os.path.join(self.support, "plain-tool")
        self.executable("plain-tool", 'echo "$0 $1"\n')
        for endpoint in (False, True):
            with self.subTest(endpoint=endpoint):
                doc = self.document("unused", request_id=f"bare-{int(endpoint)}")
                settings = doc["executor"]["settings"] = {
                    "command": "plain-tool",
                    "arguments": ["word"],
                }
                if endpoint:
                    settings["endpoint"] = "127.0.0.1:19080"
                self.receipt(doc, path_first=self.support)
                kept = self.kept(doc["request_id"], "standard-output")
                self.assertEqual(kept, f"{plain} word\n")

    def test_nothing_left_in_the_box_can_write_the_mark(self):
        script = self.script(
            "forge.py",
            """
import os
from pathlib import Path
opened = 0
for process in Path("/proc").iterdir():
    if not process.name.isdigit() or int(process.name) == os.getpid():
        continue
    try:
        names = list((process / "fd").iterdir())
    except OSError:
        continue
    for name in names:
        try:
            descriptor = os.open(name, os.O_WRONLY | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            os.write(descriptor, b"not-executed\\n")
            opened += 1
        except OSError:
            pass
        os.close(descriptor)
assert opened, "no descriptor of another process could be written"
raise SystemExit(3)
""",
        )
        receipt = self.receipt(self.endpoint_document(script, port=19080))
        self.assertEqual(receipt["execution"]["exit_code"], 3)

    def test_the_launcher_preserves_inherited_environment_cwd_signals_and_descriptors(self):
        script = self.executable(
            "inspect",
            """#!/bin/sh
pwd
/usr/bin/env | /usr/bin/sort
/usr/bin/grep '^SigIgn:' /proc/$$/status
for fd in /proc/$$/fd/*; do
    if [ -e "$fd" ]; then printf '%s\n' "${fd##*/}"; fi
done
""",
        )
        outputs = []
        for endpoint in (False, True):
            doc = self.document("unused", request_id=f"inherited-{int(endpoint)}")
            doc["environment"] = ["LANG", "PAYLOAD"]
            settings = doc["executor"]["settings"] = {"command": script, "arguments": []}
            if endpoint:
                settings["endpoint"] = "127.0.0.1:19080"
            self.receipt(doc, variables={"LANG": "C", "PAYLOAD": "some text"})
            area = os.path.join(
                self.temporary, "shuttle-run-area-" + self.run_part(doc["request_id"])
            )
            output = self.kept(doc["request_id"], "standard-output").replace(area, "<area>")
            outputs.append(re.sub(r"(?m)^INVOCATION_ID=.*$", "INVOCATION_ID=<id>", output))
        self.assertEqual(*outputs)
        self.assertIn("LANG=C\n", outputs[0])
        self.assertNotIn("LC_CTYPE=", outputs[0])

    def test_the_box_listener_has_no_inherited_report_pipe(self):
        script = self.script(
            "listener-descriptors.py",
            """
import os
from pathlib import Path
listeners = []
for process in Path("/proc").iterdir():
    try:
        if (process / "comm").read_text().strip() != "socat":
            continue
        listeners.append([
            os.readlink(fd) for fd in (process / "fd").iterdir()
        ])
    except FileNotFoundError:
        continue
assert listeners, "the box listener did not appear"
assert all(not target.startswith("pipe:") for fds in listeners for target in fds), listeners
""",
        )
        self.receipt(self.endpoint_document(script, port=19080))

    def test_the_stand_in_uses_the_models_address_and_its_tokens_are_observed(self):
        the_boundary.require_memory_cap(self)
        listener = self.socket()
        self.answer(listener)
        port = listener.getsockname()[1]
        models = os.path.join(self.root, "models.json")
        with open(models, "w") as stream:
            json.dump({"providers": {"example": {"baseUrl": f"http://127.0.0.1:{port}"}}}, stream)
        self.write_pool_limits(1)
        doc = self.document_for_a_tool(kind="plain", driver=pi_tool.DRIVER)
        doc["executor"]["settings"].update(models_file=models, endpoint=f"127.0.0.1:{port}")
        script = """
import json, os, socket
from urllib.parse import urlsplit
with open(os.path.join(os.environ["PI_CODING_AGENT_DIR"], "models.json")) as stream:
    value = urlsplit(json.load(stream)["providers"]["example"]["baseUrl"])
with socket.create_connection((value.hostname, value.port), timeout=5) as connection:
    connection.sendall(b"box")
    assert connection.recv(32) == b"answer"
"""
        code, lines, error = self.run_a_stand_in_tool(doc, script + pi_tool.SETTLED)
        self.assertEqual((code, lines[-1], error), (0, "ended_by_itself", ""))
        tokens = flat(self.outcome()["receipt"])["executor_driver"]
        self.assertEqual(
            (tokens["tokens_in"], tokens["tokens_out"], tokens["tokens_cached"]),
            (pi_tool.TOKENS_IN, pi_tool.TOKENS_OUT, pi_tool.TOKENS_CACHED),
        )

    def connected_run(self, label, mode, *, relayed=True):
        listener = self.socket()
        ready = self.pipe("ready-" + label)
        port = listener.getsockname()[1]
        tail = {
            "exit": "",
            "oom": 'held = [b"x" * (1 << 20) for _ in range(200)]',
            "stop": "select.select([], [], [], 30)",
            "time": "select.select([], [], [], 30)",
            "killed": "select.select([], [], [], 30)",
        }[mode]
        script = self.script(
            label + ".py",
            CONNECT
            + f"""
import select
import signal
with open(sys.argv[2], "w") as stream:
    stream.write("connected")
{tail}
""",
        )
        doc = self.document(
            script, [str(port), ready], request_id=label, limit=8 if mode == "time" else 45
        )
        if relayed:
            doc["executor"]["settings"]["endpoint"] = f"127.0.0.1:{port}"
        return doc, ready, listener

    def accept_and_answer(self, listener):
        connection, sent = self.accept_ours(listener)
        self.addCleanup(connection.close)
        self.assertEqual(sent, b"box")
        connection.sendall(REPLY)
        return connection

    def test_capped_runs_record_the_same_exits_limits_and_external_stop(self):
        the_boundary.require_memory_cap(self)
        modes = {
            "exit": "ended_by_itself",
            "oom": "memory_limit",
            "stop": "stopped_from_outside",
            "time": "time_limit",
        }
        # started together, so the time limit is waited out once and not once for each run
        runs = {}
        for mode, relayed in itertools.product(modes, (False, True)):
            doc, ready, listener = self.connected_run(
                f"{mode}-{int(relayed)}", mode, relayed=relayed
            )
            doc["memory_limit_bytes"] = 64 * 1024 * 1024
            runs[mode, relayed] = (doc, ready, listener, self.start(doc))
        for (mode, _), (_, ready, listener, child) in runs.items():
            self.accept_and_answer(listener)
            self.assertEqual(pipe_wait.read_until_closed(ready, RELAY_WAIT_SECONDS), b"connected")
            if mode == "stop":
                child.send_signal(signal.SIGTERM)
        records = {}
        for (mode, relayed), (doc, _, _, child) in runs.items():
            receipt = self.receipt(doc, modes[mode], process=child)
            record = receipt["ending"]
            records[mode, relayed] = (
                record["ending"],
                record["reason"],
                receipt["execution"]["anomalies"],
            )
        for mode in modes:
            with self.subTest(mode=mode):
                self.assertEqual(records[mode, True], records[mode, False])

    def test_the_scope_empties_after_shuttle_is_killed_with_a_connection_open(self):
        doc, ready, listener = self.connected_run("killed", "killed")
        child = self.start(doc)
        with self.accept_and_answer(listener):
            self.assertEqual(pipe_wait.read_until_closed(ready, RELAY_WAIT_SECONDS), b"connected")
            group = self.cgroup(doc)
            child.kill()
            child.communicate(timeout=RELAY_WAIT_SECONDS)
            # with the endpoint's side still open, so that no end from it ends the host handler
            self.wait_empty(group)
        self.assertNotEqual(self.scope_state(doc["request_id"]), "active")

    def test_the_scope_empties_if_shuttle_is_killed_waiting_for_the_host_listener(self):
        ready = self.pipe("starting")
        self.executable("socat", f"#!/bin/sh\nprintf starting > {ready!r}\n{IDLE}\n")
        script = self.script("must-not-run.py", "raise AssertionError('launched')")
        doc = self.endpoint_document(script, port=19080, limit=45)
        child = self.start(doc, path_first=self.support)
        self.assertEqual(pipe_wait.read_until_closed(ready, RELAY_WAIT_SECONDS), b"starting")
        group = self.cgroup(doc)
        child.kill()
        child.communicate(timeout=RELAY_WAIT_SECONDS)
        self.wait_empty(group)
        self.assertNotEqual(self.scope_state(doc["request_id"]), "active")

    def test_a_signal_to_shuttles_group_while_the_host_launcher_waits_is_a_stop(self):
        ready = self.pipe("starting")
        self.executable("socat", f"#!/bin/sh\nprintf starting > {ready!r}\n{IDLE}\n")
        script = self.script("must-not-run.py", "raise AssertionError('launched')")
        limited = self.limited

        def apart():
            # a group of Shuttle's own, so that the signal sent to it reaches no test
            os.setsid()
            limited()

        self.limited = apart
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(number.name):
                request = f"group-{number.name.lower()}"
                doc = self.endpoint_document(script, port=19080, limit=45, request_id=request)
                child = self.start(doc, path_first=self.support)
                self.assertEqual(
                    pipe_wait.read_until_closed(ready, RELAY_WAIT_SECONDS), b"starting"
                )
                os.killpg(child.pid, number)
                receipt = self.receipt(doc, "stopped_from_outside", process=child)
                self.assertEqual(receipt["ending"]["reason"], "signal")

    def test_a_connect_waiting_on_a_full_backlog_leaves_no_scope_processes(self):
        target = self.socket(backlog=0)
        port = target.getsockname()[1]
        filler = socket.create_connection(("127.0.0.1", port), timeout=RELAY_WAIT_SECONDS)
        self.addCleanup(filler.close)
        with self.assertRaises(TimeoutError):
            socket.create_connection(("127.0.0.1", port), timeout=0.25)
        for killed in (False, True):
            with self.subTest(killed=killed):
                self.pending_connect(port, killed)

    def pending_connect(self, port, killed):
        label = f"pending-{int(killed)}"
        release = self.pipe(label + "-release")
        ready = self.pipe(label + "-ready")
        script = self.script(
            label + ".py",
            """
import socket, sys
with socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=5) as client:
    client.sendall(b"pending")
    with open(sys.argv[3]) as release:
        with open(sys.argv[2], "w") as ready:
            ready.write("connected")
        release.readline()
""",
        )
        doc = self.endpoint_document(
            script, [str(port), ready, release], port=port, request_id=label
        )
        write = os.open(release, os.O_RDWR)
        try:
            self.finish_pending(doc, ready, killed, write)
        finally:
            os.close(write)

    def finish_pending(self, doc, ready, killed, write):
        child = self.start(doc)
        self.assertEqual(pipe_wait.read_until_closed(ready, RELAY_WAIT_SECONDS), b"connected")
        group = self.cgroup(doc)
        if killed:
            child.kill()
            child.communicate(timeout=RELAY_WAIT_SECONDS)
        else:
            os.write(write, b"done\n")
            self.receipt(doc, process=child)
        self.wait_empty(group)

    def test_a_host_handler_waiting_for_a_reader_is_ended_by_the_scope_limit(self):
        target = self.socket()
        target.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        port = target.getsockname()[1]
        ready = self.pipe("blocked")
        script = self.script(
            "blocked.py",
            """
import socket, sys
with socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=5) as client:
    client.setblocking(False)
    chunk = b"x" * (1 << 16)
    try:
        while True:
            client.send(chunk)
    except BlockingIOError:
        with open(sys.argv[2], "w") as ready:
            ready.write("blocked")
        client.setblocking(True)
        for _ in range(8192):
            client.sendall(chunk)
""",
        )
        doc = self.endpoint_document(script, [str(port), ready], port=port, limit=12)
        child = self.start(doc)
        try:
            accepted, _ = target.accept()
        except TimeoutError:
            self.fail("no connection from the test's program reached the listener")
        with accepted:
            self.assertEqual(pipe_wait.read_until_closed(ready, RELAY_WAIT_SECONDS), b"blocked")
            group = self.cgroup(doc)
            child.kill()
            child.communicate(timeout=RELAY_WAIT_SECONDS)
            self.wait_empty(group, seconds=32)
        self.assertNotEqual(self.scope_state(doc["request_id"]), "active")
