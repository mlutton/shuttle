"""By value, through the real steps on the simulated world: what a run records when a read after
a scope's stop fails.

Every site that finishes a scope (a gate, the setup call, the closing call, the instruction
call's stop step, the run's clean-up) is crossed with how its thing ended (by itself, by its
time limit, by the memory cap where the site is capped, not seen empty), with which read after
the stop fails (the wait for the exit status, the read of the report) and with what is raised (an
`OSError`, a `RuntimeError`, a `KeyboardInterrupt`, a `SystemExit`). The cells are generated from
those lists. The expected record of a cell is what Shuttle recorded before the scope module
existed for the same fault at the same point (`saved_output/late_reads_at_base.json`, made by
`python tests/by_value/test_late_reads.py --write` on that code). Two sites have no such read
before the module (a gate's and the clean-up's wait after the stop): their expected record is
that of the same run without the fault, and an interrupt or an exit must still interrupt. A
gate's read of its start report is the other kind: the code before the module made it too, before
the stop, so a gate's report-read cells have the record of that code for the same fault, and a
fault there fails the gates step with the error as it did. The two freezes make no read after
the stop, so they have no cells.

Some cells do not have that record, on purpose (`now_listed`). A setup call or a closing
call whose box was not seen empty and whose read after the stop failed: the failed read was raised
before the call's site wrote that its box was not seen empty, so nothing was listed and the run
recorded that everything was stopped; the site now writes it first, as it does with no failed read,
and a setup call's run ends as stop not confirmed where its step had failed.
A setup call whose box was not seen empty: its part's answer is "cannot tell", since its
reply was never read.
A gate whose box was not seen empty: it is listed, and still a failed gate. The instruction call's
box not seen empty: the stop step's own sentence stands (the late read's error is not why the box was not seen empty), and the box is listed once (the
guard listed it twice). The clean-up's not-seen-empty cells list it.

With no stop confirmation made, `everything_stopped` is not "none" while a box is listed: false
for a gate's, the setup call's or the instruction call's box not seen empty, and "cannot tell" for
the instruction call's box seen empty, which the failed stop step lists. A setup call whose start
was asked for and whose step failed reads asked, failed and, where its box was seen empty too, an answer that
cannot be told. Every other box seen empty keeps the record it always had, whatever read failed
after the stop.
"""

import importlib
import io
import itertools
import json
import os
import sys
import unittest

from shuttle.core import boundary
from shuttle.shell import run

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
scenes = importlib.import_module("rehearsal.scene")
receipts = importlib.import_module("rehearsal.receipts")
tcc = importlib.import_module("by_value.test_closing_call")

SAVED = os.path.join(HERE, "saved_output", "late_reads_at_base.json")
CAP = 64 * 1024 * 1024
GATE = {"name": "quota", "command": "gate", "arguments": [], "limit_seconds": 5}
STOP_STEP = "stop_everything_and_confirm_empty"

SITES = ("gate", "setup_call", "closing_call", "instruction", "clean_up")
ENDINGS = ("by_itself", "time_limit", "memory_cap", "not_seen_empty")
LATE_READS = ("wait", "report")
RAISED = {
    "OSError": lambda: OSError("injected"),
    "RuntimeError": lambda: RuntimeError("injected"),
    "KeyboardInterrupt": KeyboardInterrupt,
    "SystemExit": lambda: SystemExit(2),
}
INTERRUPTS = ("KeyboardInterrupt", "SystemExit")
NO_BASE_READ = ("gate", "clean_up")  # no wait after the stop before the module
CAPPED = ("setup_call", "closing_call", "instruction", "clean_up")  # a gate is never capped
FIRST_START = {"gate": 1, "setup_call": 1, "instruction": 1, "clean_up": 1, "closing_call": 3}


def cells():
    """Every cell as (site, ending, late read, raised); the combinations that cannot be made (a
    gate with a cap) are not in it."""
    for site, ending, late, raised in itertools.product(SITES, ENDINGS, LATE_READS, RAISED):
        if ending == "memory_cap" and site not in CAPPED:
            continue
        yield site, ending, late, raised


def has_a_base_read(cell):
    """The code before the module made the read this cell faults, at the same site: every cell
    but a gate's or the clean-up's wait (a gate's report was read, before its stop)."""
    site, _, late, _ = cell
    return site not in NO_BASE_READ or (site == "gate" and late == "report")


CALL_OF = {"gate": "gate", "setup_call": "setup", "closing_call": "closing"}


def now_listed(cell, expected):
    """What the cell records now, where it differs on purpose from what the code before the
    module recorded: the box that was not seen empty is listed. For a call its stop is not
    confirmed too, and the run ends as every box not seen empty ends it (a setup call's run ended
    before the instruction either way; its reason was a failed step). A gate stays a failed gate: its
    refusal says so in the one sentence, when the gates step gave one."""
    site, ending, _, raised = cell
    if site == "instruction":
        if ending != "not_seen_empty":  # listed by the failed stop step, though seen empty
            return stopped_reads(expected, "cannot tell")
        return stopped_reads(
            the_stop_step_says_it_in_the_one_sentence(expected, ending, raised), False
        )
    if site == "clean_up" and ending == "not_seen_empty":
        got = json.loads(json.dumps(expected))
        got["state"]["boxes_not_empty"] = ["instruction"]
        got["state"]["problems"] = sorted({*expected["state"]["problems"], "stop_not_confirmed"})
        return got
    if site == "setup_call":
        expected = the_setup_call_was_asked(expected)
    if ending != "not_seen_empty" or site not in CALL_OF:
        return expected
    call = CALL_OF[site]
    got = json.loads(json.dumps(expected))
    got["anomalies"] = {"state": "value", "value": [{"call": call, "kind": "box_not_seen_empty"}]}
    if site == "setup_call":
        got["parts"]["setup_part"]["value"]["answer"] = "cannot tell"
    if site == "gate":
        got["ending"]["everything_stopped"] = False
        got["state"]["boxes_not_empty"] = ["gate"]
        text = expected["ending"]["reason_text"]
        if text == "gate 'quota' answered failed" or text.startswith("the step run gates failed"):
            got["ending"]["reason_text"] = f"{text}; {boundary.not_seen_empty_line('gate')}"
        return got
    got["state"] = {
        "boxes_not_empty": [call],
        "problems": sorted({*expected["state"]["problems"], "stop_not_confirmed"}),
        "stop": "not_confirmed",
    }
    got["ending"] = {
        **expected["ending"],
        "ending": "execution_failed",
        "failed_step": "stop_not_confirmed",
        "reason": "stop_not_confirmed",
        "reason_text": boundary.not_seen_empty_line(call),
    }
    got["ending"]["everything_stopped"] = False
    got["lines"] = [*expected["lines"][:-1], "execution_failed"]
    return got


def stopped_reads(expected, held):
    got = json.loads(json.dumps(expected))
    got["ending"]["everything_stopped"] = held
    return got


def the_setup_call_was_asked(expected):
    """The setup step failed after it asked for the call's start: the part says so."""
    got = json.loads(json.dumps(expected))
    got["parts"]["setup_part"]["value"].update(asked=True, ended="failed", answer="cannot tell")
    return got


def the_stop_step_says_it_in_the_one_sentence(expected, ending, raised):
    """The instruction call's box was not seen empty and the stop step then failed on a read: the
    guard said only that the step failed, and now the stop step's own sentence stands, naming no
    error (the late read is not why the box was not seen empty), and the box is listed once (the guard listed it twice). Cells whose box was seen empty are not changed."""
    got = json.loads(json.dumps(expected))
    got["ending"]["reason_text"] = boundary.not_seen_empty_line("instruction")
    got["state"]["boxes_not_empty"] = ["instruction"]
    return got


def cell_id(cell):
    return "|".join(cell)


def behaviour(ending):
    return {
        "by_itself": {},
        "time_limit": {"times_out": True},
        "memory_cap": {"oom_kills": True},
        "not_seen_empty": {},
    }[ending]


def world_of(site, ending):
    doc_extra = {"memory_limit_bytes": CAP} if ending == "memory_cap" else {}
    if site in ("setup_call", "closing_call"):
        document = tcc.document(**doc_extra)
        # the first start is the setup call, the second the instruction, the third the closing call
        world = tcc.asked_thrice(
            behaviour(ending) if site == "setup_call" else None,
            None,
            behaviour(ending) if site == "closing_call" else None,
            document,
        )
    elif site == "gate":
        world = scenes.scene(scenes.document(gates=[GATE], **doc_extra))
        world.program("gate", **behaviour(ending))
    else:
        world = scenes.scene(scenes.document(**doc_extra), **behaviour(ending))
    if ending == "not_seen_empty":  # the scope's state cannot be read from the start on
        world.on_call(
            "processes.start",
            lambda: world.will_raise("boundary.show", OSError("no bus"), nth=None),
            nth=FIRST_START[site],
        )
    return world


def arm(world, site, late, error):
    """Make the first read after the stop of this site's scope raise `error`."""
    op = "processes.wait" if late == "wait" else "processes.read_report"
    seen = [0]
    # of the reads after a stop, the instruction call's is the second of a run of three calls
    target = {"closing_call": 3}.get(site, 1)

    def maybe():
        _, args, _ = world.log[-1]
        if late == "wait" and not (len(args) > 1 and args[1] == boundary.GRACE_SECONDS):
            return
        seen[0] += 1
        if seen[0] == target:
            raise error

    world.on_call(op, maybe, nth=None)


def view(world, lines, state):
    receipt = scenes.outcome(world)["receipt"]
    execution = receipt["execution"]
    return {
        "lines": lines,
        # without the wait a full pool gives, which the saved cells have no pool to fill
        "ending": {
            name: pair
            for name, pair in receipts.flat(receipt)["ending"].items()
            if name != "retry_after_seconds"
        },
        "parts": {
            name: execution.get(name) for name in ("setup_part", "instruction_part", "closing_part")
        },
        "anomalies": execution.get("anomalies"),
        # what the run held when it concluded, which a clean-up after the record can change
        "state": {
            "stop": state["facts"].get("stop"),
            "boxes_not_empty": state.get("boxes_not_empty"),
            "problems": sorted(state["problems"]),
        },
    }


def record_of(cell, inject=True):
    site, ending, late, raised = cell
    world = world_of(site, ending)
    if inject:
        arm(world, site, late, RAISED[raised]())
    steps = run.STEPS
    if site == "clean_up":  # the stop step never runs, so the run's clean-up stops the scope
        steps = [step for step in run.STEPS if step[0] != STOP_STEP]
    out, err = io.StringIO(), io.StringIO()
    state = {
        "document_path": scenes.DOCUMENT,
        "out": out,
        "err": err,
        "world": world.operations,
        "scopes_for": world.scopes_for,
        "facts": {},
        "stand_ins": {},
        "problems": {},
        "signal": None,
    }
    run._the_run(steps, state)
    return json.loads(
        json.dumps(view(world, out.getvalue().splitlines(), state), sort_keys=True, default=str)
    )


def now_unread(expected):
    """A part whose call's end was not read says so."""
    for part in expected["parts"].values():
        held = (part or {}).get("value")
        if isinstance(held, dict) and held.get("ended") == "failed":
            held["ended"] = "cannot tell"
    return expected


class WhatARunRecordsWhenAReadAfterTheStopFails(unittest.TestCase):
    def test_the_table_has_the_cells_it_was_made_for(self):
        self.assertEqual(len(list(cells())), 3 * 2 * 4 + 4 * (4 * 2 * 4))

    def test_every_cell_records_what_the_code_before_the_module_recorded(self):
        with open(SAVED, encoding="utf-8") as f:
            expected = json.load(f)
        self.assertEqual(sorted(expected), sorted(cell_id(c) for c in cells()))
        for cell in cells():
            with self.subTest(cell=cell_id(cell)):
                wanted = now_unread(now_listed(cell, expected[cell_id(cell)]))
                self.check(cell, record_of(cell), wanted)

    def check(self, cell, got, expected):
        site, ending, _, raised = cell
        if has_a_base_read(cell) or raised not in INTERRUPTS:
            self.assertEqual(got, expected)
            return
        if (site, ending) == ("clean_up", "not_seen_empty"):
            # the run without the fault already records an unconfirmed stop, listed and said, so
            # the interrupt shows in nothing else
            self.assertEqual(got["state"]["stop"], "not_confirmed")
            return
        self.assertNotEqual(got, expected)  # the interrupt interrupts
        if site == "gate":
            self.assertEqual(got["ending"]["failed_step"], "gates")
        else:
            self.assertEqual(got["state"]["stop"], "not_confirmed")


def write():
    """Make the saved records: run on the code before the scope module, where a gate's and the
    clean-up's waits after the stop do not exist, so those cells are made without the fault."""
    saved = {cell_id(c): record_of(c, inject=has_a_base_read(c)) for c in cells()}
    with open(SAVED, "w", encoding="utf-8") as f:
        f.write("{\n")
        f.write(
            ",\n".join(
                f"{json.dumps(k)}: {json.dumps(v, sort_keys=True)}"
                for k, v in sorted(saved.items())
            )
        )
        f.write("\n}\n")


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        write()
    else:
        unittest.main()
