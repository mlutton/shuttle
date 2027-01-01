"""The pi driver: the executor driver for the pi command-line tool, run in its exit-when-done mode, once.

It offers the functions of `shuttle.core.drivers.interface`. Everything here is a decision over
plain data. The form of the launch command and of the tool's folder is that of pi's documentation for
1.8.0 as of 2026-12-11; the event stream is as pi 1.8.0 printed it on a real run, in cleaned copies saved by a probe.
Shuttle has not itself run the real tool. An event or a message it does not know makes the token
counts "cannot tell" rather than a guess.

The caller's file of model servers is copied, never read here: it is already in the tool's own form,
and its address is the caller's private setting.
"""

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

from shuttle.core import line_reader, pairs, relay
from shuttle.core.run_area import HOME_NAME, standard_error_path, standard_output_path, valid_source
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
    Settings,
    SetupRequest,
    StatementArrival,
)
from shuttle.core.tokens import MOST

NAME = "pi"
# The model runs on a server of the caller's own, not on a vendor's quota.
POOL: str | None = "local"
QUOTA_WINDOW_MINUTES: int | None = None
VERSION = "1"
STATEMENT: StatementArrival = "file"
READS: tuple[str, ...] = ()
# The tool keeps no session here, so there is none to ask again: a run on it is one call.
RESUMES = False
# Not shown to run in a strict box.
TAKES_STRICT_BOX = False
REPLY_IN_OUTPUT = False
WORDING = ""

PROGRAM = "pi"
SETTINGS = {
    "provider": ("nonblank", True),
    "model": ("nonblank", True),
    "models_file": ("nonblank", True),
    "endpoint": ("endpoint", False),
}
_PROVIDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")
# The name the file must have. It stops the likely slips (the tool's own folder, which holds its
# logins, or its login file); it judges the name only, not what is there.
_MODELS = "models.json"
_AGENT = f"{HOME_NAME}/.pi/agent"
# The tool's default warms the model's cache with calls whose usage is on no assistant message, which
# the token sums would then leave out.
_TOOL_SETTINGS = json.dumps({"cacheWarming": "off"}) + "\n"

DECLARATIONS: dict[str, list[str]] = {
    "loads_by_itself": [
        "the copied models file",
        "the written settings file",
        "AGENTS.md or CLAUDE.md in the place",
    ],
    "runs_by_itself": ["shell commands the model chooses, inside the box"],
    "needs_setup": [
        "the caller's models file copied into a tool folder in the executor's own home, in the run area",
        "a settings file written there that turns cache warming off",
        "the variable that points the tool at that folder",
    ],
}


def declare() -> dict[str, list[str]]:
    return DECLARATIONS


def settings_refusal(settings: Settings) -> tuple[str, str] | None:
    """No line holds a setting's value: a value may be private, and the line says what to give
    instead."""
    unknown = ", ".join(sorted(set(settings) - set(SETTINGS)))
    if unknown:
        return (
            "unknown_setting",
            f"unknown setting: {unknown}; remove it (the settings are {', '.join(SETTINGS)})",
        )
    provider = settings.get("provider")
    if not isinstance(provider, str) or _PROVIDER.fullmatch(provider) is None:
        return (
            "missing_setting",
            "setting 'provider' is missing or is not a provider's name; give one of letters, "
            "digits, '.', '_' and '-', starting with a letter or digit",
        )
    model = settings.get("model")
    if not isinstance(model, str) or _MODEL.fullmatch(model) is None:
        return (
            "missing_setting",
            "setting 'model' is missing or is not a model's name; give one of letters, digits, "
            "'.', '_', ':', '/' and '-', starting with a letter or digit",
        )
    models_file = settings.get("models_file")
    if not valid_source(models_file) or str(models_file).rpartition("/")[2] != _MODELS:
        return (
            "missing_setting",
            f"setting 'models_file' is missing or is not usable; give the absolute path of a file "
            f"named {_MODELS}",
        )
    return relay.settings_refusal(settings)


def endpoint(settings: Settings) -> tuple[str, int] | None:
    return relay.endpoint(settings)


def program(settings: Settings) -> str:
    return PROGRAM


def login_path(environment: Mapping[str, str]) -> str | None:
    return None


def check(settings: Settings, facts: DriverFacts) -> tuple[str, str] | None:
    refusal = settings_refusal(settings)
    if refusal:
        return refusal
    if facts["kind"] != "plain":
        return (
            "unknown_setting",
            "the pi driver runs only kind 'plain'; set kind to 'plain' or choose another executor",
        )
    if facts["memory_limit_bytes"] is None:
        return (
            "missing_setting",
            "memory_limit_bytes is not in the document: the pi driver needs one; add it",
        )
    # The tool has no sandbox of its own and the box does not cut the network for `network` off.
    if facts["network"] is False:
        return (
            "unknown_setting",
            "the pi driver cannot enforce network off yet; set network to 'on' or choose an "
            "executor that can",
        )
    if facts["network"] is None:
        return "missing_setting", "network is not in the document: say 'on'"
    if not facts["tool_found"]:
        return (
            "tool_not_installed",
            f"the program {PROGRAM!r} was not found; install it or choose another executor",
        )
    return None


def setup_requests(settings: Settings, environment: Mapping[str, str]) -> list[SetupRequest]:
    """A tool folder that holds the caller's models file and nothing else of the caller's, a settings
    file of Shuttle's, and the variable that points the tool there. The copy is neither optional nor
    followed: a missing file or a link ends the set-up."""
    return [
        {"action": "copy", "name": f"{_AGENT}/{_MODELS}", "source": settings["models_file"]},
        {"action": "write", "name": f"{_AGENT}/settings.json", "text": _TOOL_SETTINGS},
        {"action": "variable", "variable": "PI_CODING_AGENT_DIR", "in_run_area": _AGENT},
    ]


def launch(settings: Settings, context: LaunchContext) -> LaunchSpec:
    """Print mode with the event stream on standard output and nothing the caller did not give:
    no session file, no tool network calls of its own, no servers, skills, extensions or project
    settings. The place's AGENTS.md and CLAUDE.md are still loaded, on purpose. No prompt argument:
    the instruction is on standard input."""
    return {
        "argv": [
            context["program"],
            "-p",
            "--mode",
            "json",
            "--no-session",
            "--offline",
            "--no-mcp",
            "--no-skills",
            "--no-extensions",
            "--no-approve",
            "--provider",
            settings["provider"],
            "--model",
            settings["model"],
        ]
    }


def is_session_id(text: str) -> bool:
    return False


def resume_launch(settings: Settings, context: LaunchContext, session_id: str) -> LaunchSpec:
    raise RuntimeError("the pi driver cannot resume a session")


def closing_output_files(folder: str) -> OutputFiles:
    raise RuntimeError("the pi driver cannot resume a session")


def closing_reply(lines: Iterable[Line] | None) -> tuple[str, str | None]:
    raise RuntimeError("the pi driver cannot resume a session")


def call_reply(lines: Iterable[Line] | None) -> tuple[str, str | None]:
    raise RuntimeError("the pi driver cannot resume a session")


def setup_launch(settings: Settings, context: LaunchContext) -> LaunchSpec:
    raise RuntimeError("the pi driver cannot resume a session")


def ran_command(lines: Iterable[Line] | None, command: str) -> tuple[str, str | None]:
    raise RuntimeError("the pi driver cannot resume a session")


def output_files(run_area: str) -> OutputFiles:
    events = standard_output_path(run_area)
    return {
        "events": events,
        "standard_output": events,  # the event stream is what the tool prints
        "standard_error": standard_error_path(run_area),
    }


def session_record_path() -> None:
    """The tool is told to keep no session."""
    return None


# ---------------------------------------------------------------------------- observing

# The events a one-call run is expected to print. Any other (a retry, an extension's) may stand for
# a model call whose usage the assistant messages do not hold. A compaction is such a call, but its
# usage is on its end event, so it is listed and summed there.
_EVENTS = frozenset(
    (
        "session",
        "agent_start",
        "agent_end",
        "agent_settled",
        "turn_start",
        "turn_end",
        "message_start",
        "message_update",
        "message_end",
        "tool_execution_start",
        "tool_execution_update",
        "tool_execution_end",
        "queue_update",
        "session_info_changed",
        "thinking_level_changed",
        "compaction_start",
        "compaction_end",
    )
)
_ROLES = ("system", "user", "assistant", "toolResult")
# A reply that failed, was aborted or is not finished reports no usage to rely on.
_FINISHED = ("stop", "length", "toolUse")
# As for the other tool, cached tokens are inside the tokens in.
_COUNTS: dict[str, tuple[str, ...]] = {
    "tokens_in": ("input", "cacheRead", "cacheWrite"),
    "tokens_out": ("output",),
    "tokens_cached": ("cacheRead",),
}


def _count(held: object) -> int | None:
    if isinstance(held, bool) or not isinstance(held, int):
        return None
    return held if 0 <= held <= MOST else None


def _summed(usage: dict[str, Any], keys: tuple[str, ...]) -> int | None:
    held = [_count(usage.get(key)) for key in keys]
    return None if any(h is None for h in held) else sum(h for h in held if h is not None)


class _Events:
    def __init__(self) -> None:
        self.lost = False  # a line that is not a whole JSON object
        self.broken = False  # something that is not as expected, so the sums may be short
        self.settled = 0
        self.assistants = 0
        self.compactions = 0
        self.compacting = False
        self.length_stops = 0
        self.tools = 0
        self.sums: dict[str, int | None] = {name: 0 for name in _COUNTS}

    def add(self, line: bytes, cut: bool) -> None:
        if not cut and not line.strip():
            return
        event = None if cut else line_reader.read_object(line)
        if event is None:
            self.lost = True
            return
        kind = event.get("type")
        if not isinstance(kind, str) or kind not in _EVENTS:
            self.broken = True
        elif kind == "agent_settled":
            self.settled += 1
            self.broken = self.broken or event.get("aborted") is not False
        elif kind == "message_end":
            self.note_message(event.get("message"))
        elif kind == "tool_execution_end":
            self.tools += 1
        elif kind == "compaction_start":
            self.broken = self.broken or self.compacting or self.settled > 0
            self.compacting = True
        elif kind == "compaction_end":
            self.note_compaction(event)

    def note_compaction(self, event: dict[str, Any]) -> None:
        """A compaction is a model call whose usage is on its end event and on no assistant message."""
        whole = self.compacting and not self.settled
        self.compacting = False
        result = event.get("result")
        usage = result.get("usage") if isinstance(result, dict) else None
        if (
            not whole
            or event.get("aborted") is not False
            or event.get("willRetry") is not False
            or not isinstance(usage, dict)
        ):
            self.broken = True
            return
        self.compactions += 1
        self.add_usage(usage)

    def add_usage(self, usage: dict[str, Any]) -> None:
        for name, keys in _COUNTS.items():
            added, had = _summed(usage, keys), self.sums[name]
            total = None if added is None or had is None else had + added
            self.sums[name] = None if total is None or total > MOST else total

    def note_message(self, message: object) -> None:
        if self.settled:
            self.broken = True  # the tool said it was done and went on
        if not isinstance(message, dict) or message.get("role") not in _ROLES:
            self.broken = True
            return
        if message["role"] == "toolResult" and "usage" in message:
            self.broken = True  # model work done inside a tool, which the sums leave out
        if message["role"] != "assistant":
            return
        if message.get("stopReason") == "length":
            self.length_stops += 1
        usage = message.get("usage")
        if message.get("stopReason") not in _FINISHED or not isinstance(usage, dict):
            self.broken = True
            return
        self.assistants += 1
        self.add_usage(usage)

    def tokens(self) -> dict[str, Pair]:
        """A count is a value only when the whole stream is as expected and every reply gave what
        it sums; it is never made up."""
        if self.lost or self.broken or self.compacting or self.settled != 1:
            return {name: pairs.cannot_tell() for name in _COUNTS}
        if self.assistants == 0 and self.compactions == 0:
            return {name: pairs.none() for name in _COUNTS}
        return {
            name: pairs.cannot_tell() if held is None else pairs.value(held)
            for name, held in self.sums.items()
        }

    def activity(self) -> Pair:
        """Every finished tool call the stream shows: a rough count for telemetry."""
        return pairs.cannot_tell() if self.lost else pairs.value(self.tools)


def observe(settings: Settings, saved: SavedOutput) -> Observed:
    """The driver group from the saved event stream, read once, a line at a time. It returns for
    any bytes. What the tool says nothing of reads "cannot tell"; the model asked for is in the
    request record and is not repeated here as observed."""
    unknown = pairs.cannot_tell()
    tokens: dict[str, Pair] = {name: unknown for name in _COUNTS}
    activity = unknown
    length_stops = 0
    if saved["events"] is not None:
        events = _Events()
        for line, cut in saved["events"]:
            events.add(line, cut)
        tokens, activity = events.tokens(), events.activity()
        length_stops = events.length_stops
    group: ExecutorDriverGroup = {
        "executor_driver_name": pairs.value(NAME),
        "executor_driver_version": pairs.value(VERSION),
        "tool_version": unknown,
        "model": unknown,
        "effort": unknown,
        "tokens_in": tokens["tokens_in"],
        "tokens_out": tokens["tokens_out"],
        "tokens_cached": tokens["tokens_cached"],
        "activity": activity,
        "session_id": unknown,
        "refused_actions": unknown,
        "quota_level": unknown,
        "quota_window_minutes": unknown,
        "vendor_limit_reached": unknown,
        "vendor_limit_reset": unknown,
        # No tool says this: the run looks at the place itself and fills it (shuttle.shell.own_commits).
        "tool_made_own_commits": unknown,
        "load_lists_differ": unknown,
        "load_lists_kept_file": unknown,
        "changed_self_loaded_file": unknown,
        "waiting_question": unknown,
    }
    return {
        "group": group,
        "reply_given": False,
        "session_ids": {"named": 0, "differ": False, "unshaped": False},
        "length_stops": length_stops,
    }
