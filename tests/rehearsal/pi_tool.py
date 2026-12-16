"""A stand-in for the pi tool, for `run_a_stand_in_tool` (rehearsal/real_run.py).

The form of what it prints is that of pi's documentation for its JSON mode, as of 2026-12-11, and of
the cleaned copies of streams pi 1.8.0 printed on a real run, saved in `driver_fixtures/`
(`pi-1.8.0-*.jsonl`). Shuttle has not itself run the real tool.

Each stand-in reads its instruction from standard input and its model servers from
`$PI_CODING_AGENT_DIR/models.json`, and writes what it saw into the place, as `SAW`: the hash of
the models file, never its text. `PRINTS_THE_ADDRESS` is the control: it does show the address.
`FAILS_TO_REACH_THE_MODEL` is a call that failed: every reply is an error, and the tool still
settles and exits well, as the real one did with no server to reach.
"""

import json

# The driver's name, held here so a test that can start a process does not hold it itself
# (by_value/test_no_pi_in_the_suite.py).
DRIVER = "pi"
SAW = "pi-saw.json"

# A failed reply as the real one was printed: usage of zeros beside the error, so a driver that took
# `error` for a finished reply would read zero counts. The text is made up; it is not the caller's
# models-file text, so a test can tell it from that.
ERROR_TEXT = "made-up failure text 6c1d: no model answered"
ZERO_COST = dict.fromkeys(("input", "output", "cacheRead", "cacheWrite", "total"), 0)
FAILED_REPLY = {
    "role": "assistant",
    "content": [],
    "usage": {
        "input": 0,
        "output": 0,
        "cacheRead": 0,
        "cacheWrite": 0,
        "totalTokens": 0,
        "cost": ZERO_COST,
    },
    "stopReason": "error",
    "errorMessage": ERROR_TEXT,
}
FAILED_REPLIES = 4

TOKENS_IN, TOKENS_OUT, TOKENS_CACHED = 144, 13, 32
ACTIVITY = 1

_READS = f"""
import hashlib, json, os, sys

instruction = sys.stdin.read()
folder = os.environ["PI_CODING_AGENT_DIR"]
with open(os.path.join(folder, "models.json"), "rb") as f:
    models = f.read()
with open(os.path.join(folder, "settings.json")) as f:
    settings = json.load(f)
with open({SAW!r}, "w") as f:
    json.dump(
        {{
            "arguments": sys.argv[1:],
            "instruction": instruction,
            "models_sha256": hashlib.sha256(models).hexdigest(),
            "settings": settings,
            "tool_folder": sorted(os.listdir(folder)),
        }},
        f,
    )


def say(**event):
    print(json.dumps(event), flush=True)


def reply(stop, **counts):
    usage = {{**counts, "totalTokens": sum(counts.values())}}
    usage["reasoning"] = 0
    usage["cost"] = {{**{ZERO_COST!r}, "totalFromProvider": False}}
    return {{"role": "assistant", "content": [], "stopReason": stop, "usage": usage}}
"""

_WORKS = """
first = reply("toolUse", input=100, output=10, cacheRead=30, cacheWrite=5)
last = reply("stop", input=7, output=3, cacheRead=2, cacheWrite=0)
user = {"role": "user", "content": [{"type": "text", "text": instruction}]}
say(type="session", version=3, id="made-up", cwd=os.getcwd())
say(type="agent_start")
say(type="turn_start")
say(type="message_start", message=user)
say(type="message_end", message=user)
say(type="message_end", message=first)
say(type="tool_execution_start", toolCallId="call_1", toolName="bash", args={})
say(type="tool_execution_end", toolCallId="call_1", toolName="bash", result={}, isError=False)
say(type="message_end", message={"role": "toolResult", "content": []})
say(type="turn_end", message=first, toolResults=[])
say(type="turn_start")
say(type="message_end", message=last)
say(type="turn_end", message=last, toolResults=[])
say(type="agent_end", messages=[], willRetry=False)
"""

_SETTLES = """
say(type="agent_settled", aborted=False)
"""

_SHOWS = """
address = json.loads(models)["providers"]["example"]["baseUrl"]
print(address, file=sys.stderr)
with open("shown.txt", "w") as f:
    f.write(address)
"""

_FAILS = f"""
failed = json.loads({json.dumps(FAILED_REPLY)!r})
user = {{"role": "user", "content": [{{"type": "text", "text": instruction}}]}}
say(type="session", version=3, id="made-up", cwd=os.getcwd())
say(type="agent_start")
say(type="turn_start")
say(type="message_end", message=user)
for _ in range({FAILED_REPLIES}):
    say(type="message_end", message=failed)
say(type="agent_end", messages=[], willRetry=False)
"""

# The same stream with its last reply cut off at the output cap: pi then settled and exited well.
_WORKS_CUT = _WORKS.replace('last = reply("stop"', 'last = reply("length"')
assert _WORKS_CUT != _WORKS

SETTLED = _READS + _WORKS + _SETTLES
LAST_REPLY_STOPPED_AT_LENGTH = _READS + _WORKS_CUT + _SETTLES
ENDS_UNSETTLED = _READS + _WORKS
PRINTS_THE_ADDRESS = _READS + _WORKS + _SETTLES + _SHOWS
FAILS_TO_REACH_THE_MODEL = _READS + _FAILS + _SETTLES
