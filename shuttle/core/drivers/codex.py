"""The Codex driver: the executor driver for the Codex command-line tool, run in its exit-when-done mode: once, or at most three times in one session (a setup call, the instruction and a closing call: the later calls resume the first call's session).

It offers the functions of `shuttle.core.drivers.interface`. Everything here is a decision over
plain data: nothing starts the tool, opens its login or reads a file. The facts it was shaped
from (the launch settings, the sandbox settings, what the event stream and the session record
hold) are those of codex-cli 0.172.0 as of 2026-11-25; a newer tool may differ, and a field that
is not found reads "cannot tell" rather than a guess.

The instruction reaches the tool on standard input. Its statement is its final message, which
the tool writes to a file the launch command names; the driver says whether there is one and judges
nothing: a message that is not the statement's shape is the shell's to refuse, and the ending is
the decisions' to name.

What the tool leaves is read a line at a time, so nothing held grows with the file. A line the
shell had to cut, and a line that is not a JSON object (text that does not parse, such as a last
line a tool ended in the middle of writing, or one the shared line reader refuses, such as one
nested too deep: `shuttle/core/line_reader.py`), is judged by its first bytes:
when they show it was not one a field is read from, it costs nothing; otherwise what it would
have held reads "cannot tell". In the event stream a line cut for its length that names a
completed item is counted as one, while a line that is not a JSON object and names one is not
counted and makes the activity "cannot tell". A blank line holds nothing. A string that holds
half a surrogate pair is not text and is never handed on.
"""

import math
import re
from collections.abc import Iterable, Mapping
from typing import Any

from shuttle.core import line_reader, pairs
from shuttle.core.run_area import HOME_NAME, standard_error_path
from shuttle.core.shapes import (
    DriverFacts,
    ExecutorDriverGroup,
    LaunchContext,
    LaunchSpec,
    Line,
    Observed,
    OutputFiles,
    Pair,
    SavedOutput,
    SessionIdFacts,
    Settings,
    SetupRequest,
    StatementArrival,
)
from shuttle.core.tokens import MOST

NAME = "codex"
POOL: str | None = "codex"
QUOTA_WINDOW_MINUTES: int | None = 10080
VERSION = "1"
STATEMENT: StatementArrival = "reply"
READS: tuple[str, ...] = ("CODEX_HOME", "HOME")
# The tool's `exec resume <id>` asks the session again (read from the tool's documentation for
# codex-cli 0.172.0; no test of this repository starts the real tool).
RESUMES = True
# Codex's own sandbox needs a new user namespace, which a strict box refuses, so in a strict box the
# driver turns that sandbox off and the box is the only confinement of the tool and its commands.
TAKES_STRICT_BOX = True
REPLY_IN_OUTPUT = False
# The file of the words the tool is sent, under `shuttle/data/`: the setup text and the closing text.
WORDING = "codex_wording.txt"

PROGRAM = "codex"
SETTINGS = {"model": ("nonblank", True), "effort": ("nonblank", False)}
_SETTINGS = tuple(SETTINGS)
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")
_EFFORT = re.compile(r"[a-z]{1,16}")
# Where the tool keeps its own files: its default place below the executor's home, which the box
# points HOME at (shuttle.core.run_area), so the login copied in goes with the run area.
_HOME = f"{HOME_NAME}/.codex"
_CONFIG = "config.toml"
_LOGIN = "auth.json"

DECLARATIONS: dict[str, list[str]] = {
    "loads_by_itself": [
        "the copied settings file",
        "AGENTS.md in the place",
        "skills, plugins and servers the settings file names",
    ],
    "runs_by_itself": [
        "shell commands the model chooses, inside the tool's own sandbox (in a strict box, with "
        "that sandbox off and the box alone confining them)",
        "servers the settings file names",
    ],
    "needs_setup": [
        "a tool home in the executor's own home folder, in the run area",
        "the settings file copied in",
        "the login copied in; the tool may replace the copy, and the original is never changed",
        "a folder for saved output",
    ],
}


def declare() -> dict[str, list[str]]:
    return DECLARATIONS


def settings_refusal(settings: Settings) -> tuple[str, str] | None:
    unknown = ", ".join(sorted(set(settings) - set(_SETTINGS)))
    if unknown:
        return "unknown_setting", f"unknown setting: {unknown}"
    model = settings.get("model")
    if not isinstance(model, str) or _MODEL.fullmatch(model) is None:
        return "missing_setting", "setting 'model' is missing or is not a model's name"
    effort = settings.get("effort")
    if "effort" in settings and (not isinstance(effort, str) or _EFFORT.fullmatch(effort) is None):
        return "missing_setting", "setting 'effort' is not a word of lower-case letters"
    return None


def endpoint(settings: Settings) -> tuple[str, int] | None:
    return None


def program(settings: Settings) -> str:
    return PROGRAM


def _tool_home(environment: Mapping[str, str]) -> str | None:
    """The caller's own tool home: where the tool looks for its files unless told."""
    named = environment.get("CODEX_HOME")
    held = named or (environment["HOME"] + "/.codex" if environment.get("HOME") else None)
    return held if held and held.startswith("/") and "\0" not in held else None


def login_path(environment: Mapping[str, str]) -> str | None:
    home = _tool_home(environment)
    return None if home is None else f"{home}/{_LOGIN}"


def check(settings: Settings, facts: DriverFacts) -> tuple[str, str] | None:
    refusal = settings_refusal(settings)
    if refusal:
        return refusal
    strict = bool(facts.get("strict_box"))
    if facts["network"] is None:
        words = "say 'on'" if strict else "say 'on' or 'off'"
        return "missing_setting", f"network is not in the document: {words}"
    if facts["changes_allowed"] is None:
        return "missing_setting", "changes_to_place is not in the document: say 'allowed' or 'not'"
    if strict and not facts["network"]:
        return (
            "unknown_setting",
            "network off in a strict box: this driver turns the tool's own sandbox off there, "
            "so nothing else enforces network off",
        )
    if not strict and facts["network"] and not facts["changes_allowed"]:
        return (
            "unknown_setting",
            "this driver cannot offer the network without changes to the place (its read-only "
            "sandbox has no network setting): set network off, or changes_to_place allowed",
        )
    if not facts["tool_found"]:
        return (
            "tool_not_installed",
            f"the program {PROGRAM!r} was not found; install it or name another executor",
        )
    if not facts["login_found"]:
        return "no_login", "no login was found for the tool; log in with it once, then run again"
    return None


def _keep(name: str) -> SetupRequest:
    """A request that only makes the folder `name`, by writing an empty file in it."""
    return {"action": "write", "name": f"{name}/keep.txt", "text": ""}


def setup_requests(settings: Settings, environment: Mapping[str, str]) -> list[SetupRequest]:
    """A tool home inside the executor's home that names only what the tool needs of the
    caller's: its history, sessions and caches are left behind because they are never named. Its
    temporary and cache folders are the executor's own `/tmp` and home."""
    home = _tool_home(environment)
    if home is None:
        return []
    return [
        {
            "action": "copy",
            "name": f"{_HOME}/{_CONFIG}",
            "source": f"{home}/{_CONFIG}",
            "optional": True,  # the tool starts without one, as it does in an empty tool home
        },
        # A copy, not a link: the box hides the caller's own folders, and the tool saves a
        # refreshed login by writing a file beside it and renaming over it, which needs a
        # writable folder of its own. Nothing is copied back.
        {
            "action": "copy",
            "name": f"{_HOME}/{_LOGIN}",
            "source": f"{home}/{_LOGIN}",
            "follow": True,  # a login kept elsewhere and linked to is copied as the file it is
        },
        _keep("out"),
        {"action": "variable", "variable": "CODEX_HOME", "in_run_area": _HOME},
    ]


def output_files(run_area: str) -> OutputFiles:
    events = f"{run_area}/out/events.jsonl"
    return {
        "events": events,
        "standard_output": events,  # the event stream is what the tool prints
        "standard_error": standard_error_path(run_area),
        "last_message": f"{run_area}/out/last-message.txt",
    }


def session_record_path() -> tuple[str, ...]:
    """Where the tool writes its session record, below the run area: a pattern for each name on
    the way, the last for the file
    (`<tool home>/sessions/<year>/<month>/<day>/rollout-<text>.jsonl`, the text anything but a
    slash)."""
    home = [re.escape(name) for name in _HOME.split("/")]
    return (*home, "sessions", "[0-9]{4}", "[0-9]{2}", "[0-9]{2}", r"rollout-[^/]+\.jsonl")


def _exec_argv(settings: Settings, context: LaunchContext, last_message: str | None) -> list[str]:
    """The command up to its output options, shared by the first call and the resumed one: `exec`
    mode, the sandbox, the event stream on standard output and, for the first call, the final
    message in a file. The resumed call is given no such file: its reply is read from its own
    event stream."""
    argv = [context["program"], "exec", "-C", context["place"], "-m", settings["model"]]
    if "effort" in settings:
        argv += ["-c", f'model_reasoning_effort="{settings["effort"]}"']
    if context["strict_box"]:
        argv += ["-s", "danger-full-access"]
    else:
        argv += ["-s", "workspace-write" if context["changes_allowed"] else "read-only"]
        argv += ["-c", "sandbox_workspace_write.exclude_slash_tmp=true"]
        network = "true" if context["network"] else "false"
        argv += ["-c", f"sandbox_workspace_write.network_access={network}"]
    argv += ["--json"]
    if last_message is not None:
        argv += ["-o", last_message]
    return argv


def launch(settings: Settings, context: LaunchContext) -> LaunchSpec:
    """`exec` mode with the event stream on standard output and the final message in a file.

    In an ordinary box, changes to the place allowed is the tool's workspace-write sandbox, not
    allowed its read-only one. The network is a setting of the workspace-write sandbox only, so
    network on with changes not allowed is refused by `check` (and the launch is never asked for
    it); with changes allowed the network is that setting, true or false. That the read-only
    sandbox has no network setting is not yet confirmed by a real run. In a strict box the tool's
    sandbox is off (`-s danger-full-access`) and what the box allows is all that holds.
    """
    files = output_files(context["run_area"])
    return {"argv": [*_exec_argv(settings, context, files["last_message"]), "-"]}


# The shape of the tool's session ids: a UUID, lower or upper case. Nothing else is resumed by.
_SESSION_ID = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def is_session_id(text: str) -> bool:
    return _SESSION_ID.fullmatch(text) is not None


def resume_launch(settings: Settings, context: LaunchContext, session_id: str) -> LaunchSpec:
    """The same command asking the session `session_id` again: every option before `resume` and
    the id (the place and the sandbox are options of `exec`, so they are given again, and the
    sandbox is the one `context` says), the prompt read from standard input, and no file to leave
    the reply in: the reply is read from the call's event stream (`closing_reply`). The id is the
    one the first call's output gave; no other way of naming a session is offered."""
    argv = _exec_argv(settings, context, None)
    return {"argv": [*argv, "resume", session_id, "-"]}


def setup_launch(settings: Settings, context: LaunchContext) -> LaunchSpec:
    """The first call of a run of three: the same command as the first call of a run of one, with
    no file for the final message (its reply is read from its own event stream) and the prompt on
    standard input."""
    return {"argv": [*_exec_argv(settings, context, None), "-"]}


def closing_output_files(folder: str) -> OutputFiles:
    """Where the closing call's standard output (its event stream) and standard error go: files
    in `folder`, which is Shuttle's own and is never in any box."""
    events = f"{folder}/events.jsonl"
    return {
        "events": events,
        "standard_output": events,
        "standard_error": f"{folder}/standard-error.txt",
    }


# The reply of the resumed call is its last agent message, when its turn completed.
_AGENT_MESSAGE = "agent_message"


class _Reply:
    """The closing call's event stream, folded a line at a time for its reply."""

    def __init__(self) -> None:
        self.message: str | None = None  # the last agent message so far
        self.completed: str | None = None  # the last agent message when the turn completed
        self.done = False  # a turn completed
        self.failed = False  # the stream says the turn failed
        self.unreadable = False  # something that could not be read, or was not understood

    def add(self, line: bytes, cut: bool) -> None:
        event = None if cut else line_reader.read_object(line)
        if event is None:
            self.unreadable = self.unreadable or cut or bool(line.strip())
            return
        kind = event.get("type")
        if kind == "item.completed":
            self.note_item(event.get("item"))
        elif kind == "turn.completed":
            self.done, self.completed = True, self.message
        elif kind in ("turn.failed", "error"):
            self.failed = True

    def note_item(self, item: object) -> None:
        if not isinstance(item, dict) or item.get("type") != _AGENT_MESSAGE:
            return
        if self.done:
            self.unreadable = True  # a message after the turn ended: not understood
        text = item.get("text")
        self.message = text if isinstance(text, str) else None
        if self.message is not None and not _encodes(self.message):
            self.unreadable = True

    def result(self) -> tuple[str, str | None]:
        if self.unreadable:
            return "unreadable", None
        if self.failed or not self.done or self.completed is None or not self.completed.strip():
            return "none", None
        return "replied", self.completed


def closing_reply(lines: Iterable[Line] | None) -> tuple[str, str | None]:
    """(what was found, the reply) in the closing call's own event stream, read a line at a time:

    "replied" with the text of the last agent message of the call's turn, when a turn completed
    after it and the stream held nothing it could not read; "none" when the stream is whole and
    holds no reply (no turn completed, or the turn failed, or no agent message, or an empty one);
    "unreadable" when a line was cut for its length or was not a JSON object, a message held half
    a surrogate pair, or a message came after the turn completed: the reply may have been in what
    could not be read, so none is taken (a partial or a guessed reply is never given). The longest
    reply this can carry is one whose JSON line (the text with its quotes and escapes, and the
    event around it) is within the line limit (`LINE_LIMIT` in `shuttle/core/line_reader.py`)."""
    if lines is None:
        return "unreadable", None
    folded = _Reply()
    for line, cut in lines:
        folded.add(line, cut)
    return folded.result()


# The same reading serves the reply of any call that is captured into a folder of Shuttle's own.
call_reply = closing_reply

_COMMAND_ITEM = "command_execution"


class _Commands:
    """A call's event stream, folded a line at a time for one command that completed."""

    def __init__(self, command: str) -> None:
        self.command = command
        self.unreadable = False
        self.found: tuple[str, str | None] | None = None

    def add(self, line: bytes, cut: bool) -> None:
        event = None if cut else line_reader.read_object(line)
        if event is None:
            self.unreadable = self.unreadable or cut or bool(line.strip())
            return
        item = event.get("item")
        if event.get("type") != "item.completed" or not isinstance(item, dict):
            return
        named = item.get("command")
        if item.get("type") != _COMMAND_ITEM or not isinstance(named, str):
            return
        if self.command not in named or self.found is not None and self.found[0] == "ran":
            return
        output, code = item.get("aggregated_output"), item.get("exit_code")
        if code == 0 and isinstance(output, str):
            self.unreadable = self.unreadable or not _encodes(output)
            self.found = ("ran", output)
        else:
            self.found = ("failed", None)

    def result(self) -> tuple[str, str | None]:
        if self.unreadable:
            return "unreadable", None
        return self.found or ("not_seen", None)


def ran_command(lines: Iterable[Line] | None, command: str) -> tuple[str, str | None]:
    """(what was found, the output) for a command named in a call's own event stream: a completed
    command item whose command holds `command` (the tool runs it through a shell, so the text is
    inside a longer one) and whose exit code is 0 is "ran" with its output; one whose exit code
    is anything else is "failed", unless another that ran is also there; none is "not_seen". A
    line cut for its length or that is not a JSON object, or output to be handed on that holds
    half a surrogate pair, makes it "unreadable": what is looked for may have been in what could
    not be read, so nothing is taken."""
    if lines is None:
        return "unreadable", None
    folded = _Commands(command)
    for line, cut in lines:
        folded.add(line, cut)
    return folded.result()


# ---------------------------------------------------------------------------- observing

# The events a number or an id is read from. A cut line of another kind that its first bytes name
# is no loss; one whose kind they do not name may have been one of these.
_READ_FROM = ("turn.completed", "thread.started")
_KIND = re.compile(rb'\{\s*"type"\s*:\s*"([A-Za-z0-9_.]+)"')
_COUNTS = {
    "tokens_in": "input_tokens",
    "tokens_out": "output_tokens",
    "tokens_cached": "cached_input_tokens",
}


def _encodes(text: str) -> bool:
    """Whether a string the tool gave can be written out as text."""
    try:
        text.encode()
    except ValueError:  # half a surrogate pair
        return False
    return True


def _kind_of_cut(prefix: bytes) -> str | None:
    """The type a cut line opens with, when its first bytes say."""
    found = _KIND.match(prefix)
    return found.group(1).decode() if found else None


def _count(held: object) -> int | None:
    """A token count the tool gave: a whole number from 0 to the largest that is used; anything
    else is not one."""
    return (
        held if isinstance(held, int) and not isinstance(held, bool) and 0 <= held <= MOST else None
    )


class _Events:
    """What the event stream says, folded one line at a time."""

    def __init__(self) -> None:
        self.completed_items = 0
        self.turns = 0
        self.counts: dict[str, int | None] = {name: 0 for name in _COUNTS}
        self.started = False
        self.thread_id: str | None = None
        self.named = 0  # how many `thread.started` lines named a session
        self.unshaped = False  # one named something that is not an id of the tool's shape
        self.conflict = False  # the stream named more than one session
        self.lost = False  # a line not whole that may have held something the driver reads
        self.count_lost = False  # a line not whole that may have been an item, uncounted

    def add(self, line: bytes, cut: bool) -> None:
        """A line cut for its length that names a completed item is counted. When it is the file's
        last line and the tool was ended while writing it, the item may not have completed and the
        count is one too many. A line that is not a JSON object (and not blank) may be one a tool
        ended mid-write, so an item it names is not counted and the count reads "cannot tell"."""
        event = None if cut else line_reader.read_object(line)
        if event is None and not cut and not line.strip():
            return
        kind = _kind_of_cut(line) if event is None else None
        if event is not None:
            kind = event.get("type") if isinstance(event.get("type"), str) else None
        if event is None and (kind is None or kind in _READ_FROM):
            self.lost = True
        if kind == "item.completed":
            if cut or event is not None:
                self.completed_items += 1
            else:
                self.count_lost = True
        if event is None:
            return
        if kind == "thread.started":
            self.note_session_named(event.get("thread_id"))
        elif kind == "turn.completed":
            self.turns += 1
            held_usage = event.get("usage")
            usage: dict[str, Any] = held_usage if isinstance(held_usage, dict) else {}
            for name, key in _COUNTS.items():
                added, had = _count(usage.get(key)), self.counts[name]
                self.counts[name] = None if added is None or had is None else _count(had + added)

    def note_session_named(self, held: object) -> None:
        named = held if isinstance(held, str) and held and _encodes(held) else None
        self.named += 1
        self.unshaped = self.unshaped or named is None or not is_session_id(named)
        if self.started and named != self.thread_id:
            self.conflict = True  # a second, different session id: none is to be resumed by
        self.started = True
        self.thread_id = named

    def session_ids(self) -> SessionIdFacts:
        return {"named": self.named, "differ": self.conflict, "unshaped": self.unshaped}

    def tokens(self) -> dict[str, Pair]:
        """A count is a value only when every finished turn gave it; it is never made up as zero."""
        if self.lost:
            return {name: pairs.cannot_tell() for name in _COUNTS}
        if self.turns == 0:
            return {name: pairs.none() for name in _COUNTS}
        return {
            name: pairs.cannot_tell() if held is None else pairs.value(held)
            for name, held in self.counts.items()
        }

    def session(self) -> Pair:
        """The session id the stream names; several different ones cannot be told."""
        if self.lost or self.conflict:
            return pairs.cannot_tell()
        if not self.started:
            return pairs.none()
        return pairs.cannot_tell() if self.thread_id is None else pairs.value(self.thread_id)

    def activity(self) -> Pair:
        """Every `item.completed` line, whatever the item: a rough count for telemetry. What the
        tool never wrote to the stream is not in it (docs/runs.md, "Executor drivers")."""
        lost = self.lost or self.count_lost
        return pairs.cannot_tell() if lost else pairs.value(self.completed_items)


def _fold_events(lines: Iterable[Line] | None) -> _Events | None:
    if lines is None:
        return None
    folded = _Events()
    for line, cut in lines:
        folded.add(line, cut)
    return folded


# What the session record is read for: the last record of each of these types, or that it was lost.
_RECORD_KINDS = ("session_meta", "turn_context", "token_count")


def _fold_record(lines: Iterable[Line] | None) -> tuple[dict[str, dict[str, Any]], set[str]] | None:
    """The payload of the last record of each kind that is read, and the kinds a cut line may
    have held: a field the driver reads that such a line may have held is "cannot tell". A line
    that is not whole is one that was cut by the shell for its length, or that is not a JSON
    object: text that does not parse (a tool ended mid-line leaves one as the file's last) or JSON
    of another kind. Both are judged by their first bytes. A blank line holds nothing."""
    if lines is None:
        return None
    found: dict[str, dict[str, Any]] = {}
    lost: set[str] = set()
    for line, cut in lines:
        entry = None if cut else line_reader.read_object(line)
        if cut or (entry is None and line.strip()):
            kind = _kind_of_cut(line)
            lost |= {k for k in _RECORD_KINDS if kind in (None, "event_msg", k)}
            continue
        held = entry.get("payload") if entry else None
        if not isinstance(entry, dict) or not isinstance(held, dict):
            continue
        for kind in _RECORD_KINDS:
            if kind in (entry.get("type"), held.get("type")):
                found[kind] = held
    return found, lost


def _from_record(
    record: tuple[dict[str, dict[str, Any]], set[str]] | None, kind: str, key: str
) -> Pair:
    if record is None or kind in record[1]:
        return pairs.cannot_tell()
    held = record[0].get(kind, {}).get(key)
    usable = isinstance(held, str) and held and _encodes(held)
    return pairs.value(held) if usable else pairs.cannot_tell()


def _number(held: object) -> int | float | None:
    """A number the tool gave that a record can hold: a finite one (`NaN`, `Infinity` and a
    value such as 1e999 parse as numbers but cannot be written as JSON)."""
    if isinstance(held, bool) or not isinstance(held, int | float):
        return None
    return held if isinstance(held, int) or math.isfinite(held) else None


def _window_minutes(window: object) -> int | None:
    if not isinstance(window, dict):
        return None
    minutes = _number(window.get("window_minutes"))
    return int(minutes) if minutes is not None and int(minutes) == minutes else None


def _reset_time(window: object) -> Pair:
    """When the quota resets, whenever the tool reports a time, reached or not: "none" only when
    the record names no time; a time that is not a number, or a window that is not an object,
    cannot be told."""
    if window is None:
        return pairs.none()
    if not isinstance(window, dict):
        return pairs.cannot_tell()
    held = window.get("resets_at")
    if held is None:
        return pairs.none()
    reset = _number(held)
    return pairs.cannot_tell() if reset is None else pairs.value(reset)


def _limits(
    record: tuple[dict[str, dict[str, Any]], set[str]] | None,
) -> tuple[Pair, Pair, Pair, Pair]:
    """The paced window when the tool gives one, in primary or secondary; else the primary."""
    unknown = (pairs.cannot_tell(),) * 4
    if record is None or "token_count" in record[1]:
        return unknown
    limits = record[0].get("token_count", {}).get("rate_limits")
    if not isinstance(limits, dict):
        return unknown
    held = limits.get("primary")
    secondary = limits.get("secondary")
    minutes = _window_minutes(held)
    if minutes != QUOTA_WINDOW_MINUTES and _window_minutes(secondary) == QUOTA_WINDOW_MINUTES:
        held, minutes = secondary, QUOTA_WINDOW_MINUTES
    used = _number(held.get("used_percent")) if isinstance(held, dict) else None
    reached = limits.get("rate_limit_reached_type") is not None
    return (
        pairs.cannot_tell() if used is None else pairs.value(used),
        pairs.value(reached),
        _reset_time(held),
        pairs.cannot_tell() if minutes is None else pairs.value(minutes),
    )


def _read_last_message(lines: Iterable[Line] | None) -> tuple[bool, Pair]:
    """(whether the tool gave a final message, the waiting question): the message's last line
    that is not blank when that line ends in a question mark. A last line that was cut, or is not
    text, cannot be told."""
    if lines is None:
        return False, pairs.cannot_tell()
    given = False
    last: Line | None = None
    for line, cut in lines:
        given = True
        if line.strip() or cut:
            last = (line, cut)
    if last is None:
        return given, pairs.none()
    try:
        text = last[0].decode("utf-8")
    except UnicodeDecodeError:
        return given, pairs.cannot_tell()
    if last[1]:
        return given, pairs.cannot_tell()
    return given, pairs.value(text.strip()) if text.rstrip().endswith("?") else pairs.none()


def observe(settings: Settings, saved: SavedOutput) -> Observed:
    """The driver group from the saved event stream, last message and session record, each read
    once, a line at a time. A field the output lacks reads "cannot tell"; it is never invented.

    Time is not here: the tool writes none, and the run's own clock measures it.
    """
    events, record = _fold_events(saved["events"]), _fold_record(saved["session_record"])
    given, question = _read_last_message(saved["last_message"])
    unknown = pairs.cannot_tell()
    tokens = events.tokens() if events else {name: unknown for name in _COUNTS}
    quota, reached, reset, window = _limits(record)
    group: ExecutorDriverGroup = {
        "executor_driver_name": pairs.value(NAME),
        "executor_driver_version": pairs.value(VERSION),
        "tool_version": _from_record(record, "session_meta", "cli_version"),
        "model": _from_record(record, "turn_context", "model"),
        "effort": _from_record(record, "turn_context", "effort"),
        "tokens_in": tokens["tokens_in"],
        "tokens_out": tokens["tokens_out"],
        "tokens_cached": tokens["tokens_cached"],
        "activity": events.activity() if events else unknown,
        "session_id": events.session() if events else unknown,
        "refused_actions": unknown,  # the tool marks a refused action only in the text it prints
        "quota_level": quota,
        "quota_window_minutes": window,
        "vendor_limit_reached": reached,
        "vendor_limit_reset": reset,
        # No tool says this: the run looks at the place itself and fills it (shuttle.shell.own_commits).
        "tool_made_own_commits": unknown,
        "load_lists_differ": unknown,
        "load_lists_kept_file": unknown,
        "changed_self_loaded_file": unknown,
        "waiting_question": question,
    }
    ids: SessionIdFacts = (
        events.session_ids() if events else {"named": 0, "differ": False, "unshaped": False}
    )
    return {"group": group, "reply_given": given, "session_ids": ids, "length_stops": 0}
