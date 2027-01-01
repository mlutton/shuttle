"""Stand-in output and scripts for the real-run harness."""

DRIVER = "claude"
TOKEN = "made-up-7c03"
REPLY = "The stand-in's reply.\nA second line in the reply."
COUNTS = {
    "inputTokens": 1,
    "cacheReadInputTokens": 300,
    "cacheCreationInputTokens": 20,
    "outputTokens": 4000,
}
RESULT = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": REPLY,
    "modelUsage": {"example-model": COUNTS, "another-model": COUNTS},
    "session_id": "example-session",
}
LINK_REPLY = "reply found only in the link target"

_PREPARE = f"""
import hashlib
import json
import os
from pathlib import Path
import sys

result = {RESULT!r}
config = Path(os.environ["CLAUDE_CONFIG_DIR"])
area = config.parent.parent
settings = config / "settings.json"
stdout = Path(os.readlink("/proc/self/fd/1"))
token = os.environ["CLAUDE_CODE_OAUTH_TOKEN"].encode()
hits = sum(token in path.read_bytes() for path in area.rglob("*") if path.is_file())
print(json.dumps({{
    "token_hash": hashlib.sha256(token).hexdigest(),
    "files_with_token": hits,
    "arguments": sys.argv,
    "instruction": sys.stdin.read(),
    "settings": json.loads(settings.read_text()),
    "config_files": sorted(path.name for path in config.iterdir()),
    "environment": sorted(os.environ),
}}), file=sys.stderr)
"""

_PRINT = "\nprint(json.dumps(result))\n"
SUCCESS = _PREPARE + _PRINT

REWRITES_SETTINGS = _PREPARE + 'settings.write_text("{}")\n' + _PRINT
ERROR = _PREPARE + 'result.update(is_error=True, subtype="error")\n' + _PRINT


def settings_link(target):
    return _PREPARE + f"settings.unlink()\nsettings.symlink_to({target!r})\n" + _PRINT


def stdout_link(target):
    return _PREPARE + f"stdout.unlink()\nstdout.symlink_to({target!r})\n"


SETTINGS_LINK_TO_SAME = (
    _PREPARE
    + """
target = config / "same-settings"
target.write_bytes(settings.read_bytes())
settings.unlink()
settings.symlink_to(target)
"""
)

STDOUT_LINK_TO_RESULT = (
    _PREPARE
    + f"""
target = area / "own-result"
result["result"] = {LINK_REPLY!r}
target.write_text(json.dumps(result) + "\\n")
stdout.unlink()
stdout.symlink_to(target)
"""
)
