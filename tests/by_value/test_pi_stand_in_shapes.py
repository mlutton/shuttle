"""Compare rehearsal output with the independently captured examples for the same two scenarios."""

import importlib
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TESTS))
pi_tool = importlib.import_module("rehearsal.pi_tool")
COUNTS = ("input", "output", "cacheRead", "cacheWrite")


def kind(value):
    return "number" if type(value) in (int, float) else type(value).__name__


def variant(message):
    role = message.get("role")
    return (role, message.get("stopReason") if role == "assistant" else None)


def mismatch(actual, saved, path):
    """Return a path that a single saved occurrence cannot support."""
    if kind(actual) != kind(saved):
        return path
    if isinstance(actual, dict):
        if variant(actual) != variant(saved):
            return path
        for key, value in actual.items():
            child = f"{path}.{key}"
            difference = mismatch(value, saved[key], child) if key in saved else child
            if difference:
                return difference
    if isinstance(actual, list):
        for index, element in enumerate(actual):
            child = f"{path}[{index}]"
            if all(mismatch(element, candidate, child) for candidate in saved):
                return child
    return None


def reply_errors(message, reason):
    counts = dict.fromkeys((*COUNTS, "totalTokens"), 0)
    cost = dict.fromkeys((*COUNTS, "total"), 0)
    required = {"usage": {**counts, "cost": cost}}
    if reason == "error":
        required["errorMessage"] = ""
    else:
        required["usage"]["reasoning"] = 0
        cost["totalFromProvider"] = False
    # The actual reply can contain other captured fields besides the required ones.
    difference = mismatch({**required, "role": "assistant", "stopReason": reason}, message, reason)
    return [difference] if difference else []


def required_errors(events, reasons):
    seen = set()
    errors = []
    for event in events:
        if event["type"] == "message_end":
            messages = [event["message"]]
        elif event["type"] == "agent_end":
            messages = event["messages"]
        else:
            continue
        for message in messages:
            role, reason = variant(message)
            if role != "assistant" or reason not in reasons:
                continue
            errors.extend(reply_errors(message, reason))
            if event["type"] == "message_end":
                seen.add(reason)
    return errors + [f"missing message_end/assistant/{reason}" for reason in sorted(reasons - seen)]


def stream_errors(actual, saved, reasons):
    errors = [f"emitter: {error}" for error in required_errors(actual, reasons)]
    errors.extend(f"capture: {error}" for error in required_errors(saved, reasons))
    for event in actual:
        name = event["type"]
        candidates = [other for other in saved if other["type"] == name]
        differences = [mismatch(event, other, name) for other in candidates]
        if None not in differences:
            errors.extend(differences or [f"unknown event {name}"])
    return sorted(set(errors))


class Comparison(unittest.TestCase):
    def test_unknown_event_and_missing_required_reply(self):
        self.assertEqual(
            stream_errors([{"type": "extra"}], [], {"error"}),
            [
                "capture: missing message_end/assistant/error",
                "emitter: missing message_end/assistant/error",
                "unknown event extra",
            ],
        )

    def test_extra_key_and_boolean_for_number(self):
        self.assertEqual(mismatch({"extra": 1}, {}, "event"), "event.extra")
        self.assertEqual(mismatch(True, 0, "count"), "count")

    def test_capture_only_data_and_changed_scalar_value_pass(self):
        self.assertEqual(
            stream_errors(
                [{"type": "a", "x": 2}], [{"type": "a", "x": 1, "y": []}, {"type": "b"}], set()
            ),
            [],
        )

    def test_list_element_needs_one_matching_message_of_the_same_role(self):
        saved = [{"role": "user", "a": 1}, {"role": "assistant", "stopReason": "stop", "b": 2}]
        self.assertEqual(mismatch([{"role": "user", "b": 2}], saved, "messages"), "messages[0]")
        self.assertEqual(mismatch([{"a": 1, "b": 2}], [{"a": 0}, {"b": 0}], "list"), "list[0]")

    def test_malformed_summary_reply_beside_intact_sibling(self):
        reply = pi_tool.FAILED_REPLY
        summary = {
            "type": "agent_end",
            "messages": [
                {"role": "user"},
                reply,
                {key: value for key, value in reply.items() if key != "usage"},
            ],
        }
        errors = required_errors([{"type": "message_end", "message": reply}, summary], {"error"})
        self.assertIn("error.usage", errors)
