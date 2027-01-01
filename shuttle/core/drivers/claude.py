"""The executor driver for a single read-only Claude Code call."""

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any, cast

from shuttle.core import line_reader, pairs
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

NAME = "claude"
POOL: str | None = "claude"
QUOTA_WINDOW_MINUTES: int | None = None
VERSION = "1"
STATEMENT: StatementArrival = "reply"
READS: tuple[str, ...] = ()
RESUMES = False
# Not shown to run in a strict box.
TAKES_STRICT_BOX = False
REPLY_IN_OUTPUT = True
WORDING = ""

SETTINGS = {"model": ("nonblank", True), "token_file": ("nonblank", True)}
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")
_CONFIG = f"{HOME_NAME}/.claude"
_SETTINGS_FILE = f"{_CONFIG}/settings.json"
_SETTINGS_TEXT = json.dumps({"disableAllHooks": True, "enableArtifact": False}) + "\n"


def declare() -> dict[str, list[str]]:
    return {
        "loads_by_itself": [
            "the machine's managed settings files (unverified)",
            "the place's own instruction files (unverified)",
        ],
        "runs_by_itself": [],
        "needs_setup": [
            "a private tool folder in the executor's own home and CLAUDE_CONFIG_DIR pointing to it",
            "a written settings file disabling hooks and artifacts (unverified)",
            "CLAUDE_CODE_OAUTH_TOKEN read from a file holding only the token",
        ],
    }


def settings_refusal(settings: Settings) -> tuple[str, str] | None:
    unknown = ", ".join(sorted(set(settings) - SETTINGS.keys()))
    if unknown:
        return (
            "unknown_setting",
            f"unknown setting: {unknown}; remove it (the settings are {', '.join(SETTINGS)})",
        )
    model = settings.get("model")
    if not isinstance(model, str) or _MODEL.fullmatch(model) is None:
        return (
            "missing_setting",
            "setting 'model' is missing or is not a model's name; give one of letters, digits, "
            "'.', '_', ':', '/' and '-', starting with a letter or digit",
        )
    token_file = settings.get("token_file")
    if not valid_source(token_file) or str(token_file).rstrip("/").endswith("/.credentials.json"):
        return (
            "missing_setting",
            "setting 'token_file' is missing or is not usable; give the absolute path of a file "
            "holding only the token",
        )
    return None


def endpoint(settings: Settings) -> tuple[str, int] | None:
    return None


def program(settings: Settings) -> str:
    return NAME


def login_path(environment: Mapping[str, str]) -> str | None:
    return None


def check(settings: Settings, facts: DriverFacts) -> tuple[str, str] | None:
    refusal = settings_refusal(settings)
    if refusal:
        return refusal
    if facts["kind"] != "plain":
        return (
            "unknown_setting",
            "the claude driver runs only kind 'plain'; set kind to 'plain' or choose another executor",
        )
    if facts["changes_allowed"] is None:
        return "missing_setting", "changes_to_place is not in the document: say 'not'"
    if facts["changes_allowed"]:
        return (
            "unknown_setting",
            "the claude driver runs only with changes_to_place 'not'; choose another executor "
            "for changes to the place",
        )
    if facts["network"] is None:
        return "missing_setting", "network is not in the document: say 'on'"
    if facts["network"] is False:
        return (
            "unknown_setting",
            "the claude driver needs network 'on'; choose another executor for network off",
        )
    if facts.get("names_environment"):
        return "unknown_setting", "the claude driver takes no named environment variables"
    if facts.get("names_references"):
        return "unknown_setting", "the claude driver takes no named references"
    if not facts["tool_found"]:
        return (
            "tool_not_installed",
            f"the program {NAME!r} was not found; install it or choose another executor",
        )
    return None


def setup_requests(settings: Settings, environment: Mapping[str, str]) -> list[SetupRequest]:
    return [
        {
            "action": "write",
            "name": _SETTINGS_FILE,
            "text": _SETTINGS_TEXT,
            "check_after_run": True,
        },
        {"action": "variable", "variable": "CLAUDE_CONFIG_DIR", "in_run_area": _CONFIG},
        {
            "action": "variable",
            "variable": "CLAUDE_CODE_OAUTH_TOKEN",
            "from_file": settings["token_file"],
        },
    ]


def launch(settings: Settings, context: LaunchContext) -> LaunchSpec:
    return {
        "argv": [
            context["program"],
            "-p",
            "--model",
            settings["model"],
            "--restricted",
            "--strict-mcp-config",
            "--tools",
            "Read,Grep,Glob",
            "--permission-mode",
            "dontAsk",
            "--permission-prompts",
            "none",
            "--settings",
            f"{context['run_area']}/{_SETTINGS_FILE}",
            "--no-session-persistence",
            "--output-format",
            "json",
        ]
    }


def is_session_id(text: str) -> bool:
    return False


def resume_launch(settings: Settings, context: LaunchContext, session_id: str) -> LaunchSpec:
    raise RuntimeError("the claude driver cannot resume a session")


def closing_output_files(folder: str) -> OutputFiles:
    raise RuntimeError("the claude driver cannot resume a session")


def closing_reply(lines: Iterable[Line] | None) -> tuple[str, str | None]:
    raise RuntimeError("the claude driver cannot resume a session")


def setup_launch(settings: Settings, context: LaunchContext) -> LaunchSpec:
    raise RuntimeError("the claude driver cannot resume a session")


def ran_command(lines: Iterable[Line] | None, command: str) -> tuple[str, str | None]:
    raise RuntimeError("the claude driver cannot resume a session")


def output_files(run_area: str) -> OutputFiles:
    output = standard_output_path(run_area)
    return {
        "events": output,
        "standard_output": output,
        "standard_error": standard_error_path(run_area),
    }


def session_record_path() -> None:
    return None


def _result(lines: Iterable[Line] | None) -> dict[str, Any]:
    result: dict[str, Any] | None = None
    for line, cut in lines or ():
        if not cut and not line.strip():
            continue
        if result is not None or cut:
            return {}
        result = line_reader.read_object(line)
        if result is None or result.get("type") != "result":
            return {}
    return result or {}


def _text(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        value.encode()
    except ValueError:
        return None
    return value


def _reply(result: Mapping[str, Any]) -> tuple[str, str | None]:
    if result.get("is_error") is True:
        return "none", None
    if result.get("is_error") is False and result.get("subtype") == "success":
        text = _text(result.get("result"))
        if text is not None and text.strip():
            return "replied", text
    return "unreadable", None


def call_reply(lines: Iterable[Line] | None) -> tuple[str, str | None]:
    return _reply(_result(lines))


_COUNTS = ("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens", "outputTokens")


def _counts(entry: object) -> list[int] | None:
    if not isinstance(entry, dict):
        return None
    values = [entry.get(key) for key in _COUNTS]
    if not all(type(count) is int and 0 <= count <= MOST for count in values):
        return None
    return cast(list[int], values)


def _tokens(usage: Mapping[str, Any]) -> tuple[Pair, Pair, Pair]:
    unknown = (pairs.cannot_tell(),) * 3
    tokens_in = tokens_out = cached = 0
    for entry in usage.values():
        counts = _counts(entry)
        if counts is None:
            return unknown
        input_tokens, read_tokens, written_tokens, output_tokens = counts
        tokens_in += input_tokens + read_tokens + written_tokens
        tokens_out += output_tokens
        cached += read_tokens
    if not usage or max(tokens_in, tokens_out, cached) > MOST:
        return unknown
    return pairs.value(tokens_in), pairs.value(tokens_out), pairs.value(cached)


def _seen_text(value: object) -> Pair:
    text = _text(value)
    return pairs.cannot_tell() if text is None else pairs.value(text)


def observe(settings: Settings, saved: SavedOutput) -> Observed:
    result = _result(saved["events"])
    models = result.get("modelUsage")
    usage = models if isinstance(models, dict) else {}
    tokens_in, tokens_out, cached = _tokens(usage)
    group: ExecutorDriverGroup = {
        "executor_driver_name": pairs.value(NAME),
        "executor_driver_version": pairs.value(VERSION),
        "tool_version": pairs.cannot_tell(),
        "model": _seen_text(tuple(usage)[0] if len(usage) == 1 else None),
        "effort": pairs.cannot_tell(),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "tokens_cached": cached,
        "activity": pairs.cannot_tell(),
        "session_id": _seen_text(result.get("session_id")),
        "refused_actions": pairs.cannot_tell(),
        "quota_level": pairs.cannot_tell(),
        "quota_window_minutes": pairs.cannot_tell(),
        "vendor_limit_reached": pairs.cannot_tell(),
        "vendor_limit_reset": pairs.cannot_tell(),
        "tool_made_own_commits": pairs.cannot_tell(),
        "load_lists_differ": pairs.cannot_tell(),
        "load_lists_kept_file": pairs.cannot_tell(),
        "changed_self_loaded_file": pairs.cannot_tell(),
        "waiting_question": pairs.cannot_tell(),
    }
    return {
        "group": group,
        "reply_given": _reply(result)[0] == "replied",
        "session_ids": {"named": 0, "differ": False, "unshaped": False},
        "length_stops": 0,
    }
