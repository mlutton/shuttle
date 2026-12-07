"""The outcome records the usage tests make: the published sample with the fields a case cares
about changed. Not a test."""

import copy
import json
import os

from shuttle.core import pairs

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
with open(os.path.join(ROOT, "contract", "samples", "outcomes", "plain-ended-by-itself.json")) as f:
    SAMPLE = json.load(f)

EARLY = "2026-03-01T00:00:00.000+00:00"
MIDDLE = "2026-03-02T12:00:00.000+00:00"
LATE = "2026-03-03T00:00:00.000+00:00"
V = pairs.value
NONE, CANNOT, NOT_BUILT = pairs.none(), pairs.cannot_tell(), pairs.not_built()


def record(request_id="run-1", version=13, ended=MIDDLE, driver="codex", model="gpt-x", **fields):
    """An outcome: `fields` gives a token field's pair by its receipt name (`tokens_in`, or
    `setup_tokens_out`); every other token field reads `none`."""
    made = copy.deepcopy(SAMPLE)
    made["header"].update(request_id=request_id, record_version=version)
    receipt = made["receipt"]
    receipt["execution"]["ended_at"] = V(ended) if isinstance(ended, str) else ended
    receipt["executor_driver"]["executor_driver_name"] = V(driver)
    receipt["executor_driver"]["model"] = V(model)
    for name in ("tokens_in", "tokens_out", "tokens_cached"):
        receipt["executor_driver"][name] = fields.pop(name, NONE)
    for group in ("setup", "instruction", "closing", "framework"):
        for count in ("tokens_in", "tokens_out", "tokens_cached"):
            receipt["execution"][f"{group}_{count}"] = fields.pop(f"{group}_{count}", NONE)
    assert not fields, fields
    return made
