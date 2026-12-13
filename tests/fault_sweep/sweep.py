"""The fault sweep: a fault at every call position of a run on the simulated world, and a
comparison of two sweeps. A test tool run by hand; nothing in ./checks/all.sh runs it over two
commits (docs/checks.md, "The fault sweep").

    python3 tests/fault_sweep/sweep.py sweep TREE OUT.json [--scenarios NAME,...]
    python3 tests/fault_sweep/sweep.py compare BASE.json HEAD.json

`sweep` imports the package and the simulated world from TREE and runs each scenario once without
a fault, then once for every call position of every operation the scenario made and for each
fault in ERRORS. TREE is a checkout of any commit that has `tests/rehearsal/` with `scopes_for`
on the simulated world, `by_value/test_closing_call` (its `asked_thrice` and `document`) and
`shuttle.shell.check_form`; a tree without them ends in an import error. For each case it writes a record of what
Shuttle wrote and did: exit code, last output lines, the ending and reason of the receipt, the
anomalies' calls, and hashes of the receipt, the order and arguments of the calls, the starts,
the stops and the whole output. `compare` lists each case whose records differ or that only one
file has.

Each tree must be at the same path when the sweeps are made, one after the other: a record holds
text that names a source path (an error's tail), so two paths make every case differ.

Exit codes: 0 sweep finished, or compare found no difference; 1 compare found a difference;
2 the arguments were not recognised, a scenario name is unknown, or a file to compare cannot be
read, is not a sweep's JSON or holds no case (one line on standard error).
"""

import hashlib
import importlib
import io
import json
import os
import sys

GATE = {"name": "quota", "command": "gate", "arguments": [], "limit_seconds": 5}
ERRORS = {
    "RuntimeError": lambda: RuntimeError("inj"),
    "OSError": lambda: OSError("inj"),
    "KeyboardInterrupt": KeyboardInterrupt,
    "SystemExit": lambda: SystemExit(2),
}
CAP = 64 * 1024 * 1024
SCENARIOS = (
    "plain",
    "freeze_fails",
    "one_call",
    "gate_no",
    "capped",
    "capped_oom",
    "check",
    "check_gate_no",
)
USAGE = (
    "usage: sweep.py sweep TREE OUT.json [--scenarios NAME,...]   or   "
    "sweep.py compare BASE.json HEAD.json"
)


def digest(value):
    """Twelve hex digits of the text of a value: enough to tell two records apart."""
    return hashlib.sha256(value.encode()).hexdigest()[:12]


def differences(base, head):
    """One line per case whose record differs between the two sweeps or is in only one of them,
    then a last line with the count of those and of all the cases."""
    lines = []
    for key in sorted(set(base) | set(head)):
        if key not in base or key not in head:
            lines.append(f"{key} only in {'base' if key in base else 'head'}")
        elif base[key] != head[key]:
            fields = {
                f: (base[key].get(f), head[key].get(f))
                for f in sorted(set(base[key]) | set(head[key]))
                if base[key].get(f) != head[key].get(f)
            }
            lines.append(f"{key} {fields}")
    lines.append(f"{len(lines)} differences of {len(set(base) | set(head))}")
    return lines


def positions(counts):
    """(operation, call number) for every call the fault-free run made, operations in name order."""
    return [(op, n) for op, count in sorted(dict(counts).items()) for n in range(1, count + 1)]


class Tree:
    """The parts of one checkout the sweep drives, imported from that checkout."""

    def __init__(self, path):
        sys.path[:0] = [path, os.path.join(path, "tests")]
        self.scenes = importlib.import_module("rehearsal.scene")
        self.closing = importlib.import_module("by_value.test_closing_call")
        self.check = importlib.import_module("shuttle.shell.check_form").check

    def build(self, scenario):
        scenes, closing = self.scenes, self.closing
        if scenario == "one_call":  # no setup call, no closing call: the instruction call only
            world = scenes.scene(scenes.document(gates=[GATE]))
            world.program("gate", exit_code=0)
            return world
        if scenario in ("check", "check_gate_no"):
            world = scenes.scene(scenes.document(gates=[GATE, dict(GATE, name="second")]))
            world.program("gate", exit_code=0 if scenario == "check" else 1)
            return world
        if scenario in ("capped", "capped_oom"):
            return self.capped(scenario == "capped_oom")
        world = closing.asked_thrice(doc=closing.document(gates=[GATE]))
        world.program("gate", exit_code=1 if scenario == "gate_no" else 0)
        if scenario == "freeze_fails":
            world.the_freeze = "fails"
        return world

    def capped(self, oom):
        closing = self.closing
        kills = {"oom_kills": True}
        extra = {"first": kills, "closing": kills, "setup": kills} if oom else {}
        world = closing.asked_thrice(
            doc=closing.document(gates=[GATE], memory_limit_bytes=CAP), **extra
        )
        world.program("gate", exit_code=0)
        return world

    def go(self, scenario, world):
        """(exit code, output lines, error text) of the command the scenario drives."""
        if scenario.startswith("check"):
            out, err = io.StringIO(), io.StringIO()
            code = self.check(self.scenes.DOCUMENT, out, err, world.operations, world.scopes_for)
            return code, out.getvalue().splitlines(), err.getvalue()
        return self.scenes.run_in(world)

    def receipt_fields(self, world):
        """What the receipt says, or the one word NO_OUTCOME when the run left none to read."""
        try:
            result = self.scenes.outcome(world)
            flat = {
                group: {
                    k: (v["value"] if v["state"] == "value" else v["state"]) for k, v in f.items()
                }
                for group, f in result["receipt"].items()
            }
        except BaseException:
            return {"ending": "NO_OUTCOME"}
        calls = flat["execution"].get("anomalies") or []
        return {
            "ending": [flat["ending"].get("ending"), flat["ending"].get("reason")],
            "call": sorted({(a.get("kind"), a.get("call")) for a in calls})
            if isinstance(calls, list)
            else [str(calls)],
            "sentence": flat["ending"].get("reason_text"),
            "full": digest(json.dumps(result, sort_keys=True, default=str)),
        }

    def case(self, scenario, fault=None):
        """(record, world) of one run; `fault` is (operation, call number, error name)."""
        world = self.build(scenario)
        if fault:
            world.will_raise(fault[0], ERRORS[fault[2]](), nth=fault[1])
        try:
            code, out, err = self.go(scenario, world)
        except BaseException as escaped:
            code, out, err = "ESCAPED:" + type(escaped).__name__, [], ""
        record = {"code": code, "err": err[-300:], "out": out[-2:]}
        if not scenario.startswith("check"):  # a check writes no receipt
            record.update(self.receipt_fields(world))
        else:
            record["ending"] = "NO_OUTCOME"
        calls = [(op, repr(args)) for op, args, _ in world.log]
        stops = [(op, a) for op, a, _ in world.log if op == "boundary.stop"]
        record["order"] = digest(json.dumps([op for op, _ in calls]))
        record["args"] = digest(json.dumps(calls))
        record["starts"] = digest(repr(world.started))
        record["nops"] = len(calls)
        record["units"] = sorted(world.units)
        record["stops"] = digest(repr(stops))
        record["checkout"] = digest(json.dumps([code, out, err], default=str))
        return record, world

    def sweep(self, scenarios):
        records = {}
        for scenario in scenarios:
            records[f"{scenario}|none"], world = self.case(scenario)
            for op, n in positions(world.counts):
                for error in ERRORS:
                    records[f"{scenario}|{op}|{n}|{error}"], _ = self.case(scenario, (op, n, error))
        return records


def read_sweep(path):
    """(records, None), or (None, the one line that says why the file is no sweep to compare)."""
    try:
        with open(path, encoding="utf-8") as f:
            records = json.load(f)
    except (OSError, ValueError) as error:
        return None, f"cannot read {path} as a sweep: {type(error).__name__}"
    if not isinstance(records, dict) or not records:
        return None, f"{path} holds no case, so nothing can be compared; make it with sweep"
    return records, None


def compare(paths, out, err):
    base, why = read_sweep(paths[0])
    head, why_head = read_sweep(paths[1])
    if base is None or head is None:
        err.write((why or why_head) + "\n")
        return 2
    lines = differences(base, head)
    out.write("\n".join(lines) + "\n")
    return 0 if lines[-1].startswith("0 differences") else 1


def main(argv, out, err):
    if len(argv) == 3 and argv[0] == "compare":
        return compare(argv[1:], out, err)
    scenarios = SCENARIOS
    if len(argv) == 5 and argv[0] == "sweep" and argv[3] == "--scenarios":
        scenarios = tuple(argv[4].split(","))
        argv = argv[:3]
    if len(argv) != 3 or argv[0] != "sweep":
        err.write(USAGE + "\n")
        return 2
    unknown = [s for s in scenarios if s not in SCENARIOS]
    if unknown:
        err.write(f"unknown scenario {unknown[0]}; the scenarios are {', '.join(SCENARIOS)}\n")
        return 2
    records = Tree(os.path.abspath(argv[1])).sweep(scenarios)
    with open(argv[2], "w", encoding="utf-8") as f:
        json.dump(records, f, indent=0, sort_keys=True)
    out.write(f"{len(records)} cases\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdout, sys.stderr))
