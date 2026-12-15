"""By value, on the simulated world: a run that sees a stop record wherever it sees a signal, and
with the same result, the reason `stop_record` where a signal gives `signal`.

Each table is the twin of one that holds for a signal: test_injection.py (a signal during each
step), test_closing_call.py (the waits, the closing call, the freeze, delivery). The stop record is
put in place by the same hook that delivers the signal there. Nothing here starts a process.
"""

import importlib
import os
import sys
import unittest

from shuttle.core import stop as core
from shuttle.shell import run, stop_record

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat
inj = importlib.import_module("by_value.test_injection")
tcc = importlib.import_module("by_value.test_closing_call")

STOP = f"{scenes.RECORDS}/inj-1.stop.json"


def stopped(world):
    world.put_file(STOP, "{}")


def signalled(world):
    world.deliver("SIGTERM")


def as_a_stop_record(ending):
    """What a signal's ending says, with the stop record's reason where it says `signal`."""
    return tuple("stop_record" if word == "signal" else word for word in ending)


def ending_of(world):
    ending = flat(scenes.outcome(world)["receipt"])["ending"]
    return ending["ending"], ending["reason"]


class AStopRecordGivesWhatASignalGivesBeforeEachStep(unittest.TestCase):
    def test_each_step_after_the_claim_ends_the_run_as_the_signal_does(self):
        for name in inj.AFTER_THE_CLAIM:
            with self.subTest(name):
                world = inj.a_scene(name)
                steps = None
                if name in inj.WAY_IN:
                    operation, call = inj.WAY_IN[name]
                    world.on_call(operation, lambda world=world: stopped(world), nth=call)
                else:
                    real = dict(run.STEPS)[name]

                    def put_then_run(state, real=real, world=world):
                        stopped(world)
                        real(state)

                    steps = inj.replaced(name, put_then_run)
                scenes.run_in(world, steps)
                ending, reason, _ = inj.IF_SIGNALLED[name]
                self.assertEqual(ending_of(world), as_a_stop_record((ending, reason)))

    def test_a_stop_record_there_before_the_run_ends_it_before_launch_with_no_executor(self):
        world = scenes.scene()
        stopped(world)
        code, lines, err = scenes.run_in(world)
        self.assertEqual((code, err), (2, ""))
        self.assertEqual(ending_of(world), ("could_not_start", "stopped"))
        self.assertEqual([call for call, _ in world.started if "tool" in call], [])


class AStopRecordGivesWhatASignalGivesWhileWaiting(unittest.TestCase):
    def run_it(self, world):
        code, lines, err = scenes.run_in(world)
        self.assertEqual(err, "")
        return code, scenes.outcome(world)["receipt"]

    def test_during_the_setup_call(self):
        results = []
        for stimulus in (signalled, stopped):
            world = tcc.asked_thrice(setup={"hangs": True})
            world.on_call("processes.poll", lambda world=world, s=stimulus: s(world), nth=1)
            _, receipt = self.run_it(world)
            self.assertEqual(self.starts(world), 1)
            self.assertEqual(receipt["execution"]["setup_part"]["value"]["ended"], "stopped")
            results.append(ending_of(world))
        self.assertEqual(results, [("could_not_start", "stopped")] * 2)

    def test_during_the_instruction_call_the_closing_call_is_not_asked(self):
        results = []
        for stimulus in (signalled, stopped):
            world = tcc.asked_thrice(first={"hangs": True})
            world.on_call("processes.poll", lambda world=world, s=stimulus: s(world), nth=2)
            _, receipt = self.run_it(world)
            self.assertEqual(self.starts(world), 2)
            self.assertEqual(receipt["execution"]["closing_part"]["value"]["reason"], "stopped")
            results.append(ending_of(world))
        self.assertEqual(
            results, [("stopped_from_outside", "signal"), ("stopped_from_outside", "stop_record")]
        )

    def test_during_the_closing_call(self):
        results = []
        for stimulus in (signalled, stopped):
            world = tcc.asked_thrice(closing={"hangs": True})
            world.on_call("processes.poll", lambda world=world, s=stimulus: s(world), nth=3)
            _, receipt = self.run_it(world)
            part = receipt["execution"]["closing_part"]["value"]
            self.assertEqual((part["asked"], part["ended"]), (True, "stopped"))
            results.append(ending_of(world))
        self.assertEqual(
            results, [("stopped_from_outside", "signal"), ("stopped_from_outside", "stop_record")]
        )

    def starts(self, world):
        return len([a for a, _ in world.started if "bwrap" in a])


class AStopRecordAtTheClosingFreezeGivesWhatASignalGives(unittest.TestCase):
    def test_a_run_whose_statement_is_asked_for_by_the_closing_call_ends_stopped_from_outside(self):
        results = []
        for stimulus in (signalled, stopped):
            world = tcc.asked_thrice()
            world.on_call("git.freeze", lambda world=world, s=stimulus: s(world), nth=2)
            code, _, err = scenes.run_in(world)
            self.assertEqual(err, "")
            receipt = scenes.outcome(world)["receipt"]
            self.assertEqual(receipt["execution"]["closing_part"]["value"]["reason"], "stopped")
            self.assertEqual(len([a for a, _ in world.started if "bwrap" in a]), 2)
            results.append(ending_of(world))
        self.assertEqual(
            results, [("stopped_from_outside", "signal"), ("stopped_from_outside", "stop_record")]
        )

    def test_a_run_with_no_closing_call_stays_ended_by_itself(self):
        results = []
        for stimulus in (signalled, stopped):
            world = scenes.scene()
            world.on_call("git.freeze", lambda world=world, s=stimulus: s(world), nth=2)
            scenes.run_in(world)
            results.append(ending_of(world))
        self.assertEqual(results, [("ended_by_itself", "none")] * 2)


NAMED = {"kind": "branch", "branch": "work"}


def a_run_that_changed_the_place(stimulus, at):
    """The twin of the delivery cases in test_closing_call.py: a run with a named branch, whose
    place is changed, and `stimulus` at the operation `at` (the call number is the one given)."""
    world = tcc.asked_thrice(doc=tcc.document(destination=NAMED))
    head = world.make_place(scenes.PLACE, {"README": "x\n"})
    world.point_branch_at(scenes.PLACE, "work", head)
    operation, call = at
    if operation == "git.freeze":

        def changed_and_stimulated():
            world.put_file(f"{scenes.PLACE}/made.txt", "made")
            stimulus(world)

        world.on_call(operation, changed_and_stimulated, nth=call)
    else:
        world.on_call(
            "git.freeze", lambda: world.put_file(f"{scenes.PLACE}/made.txt", "made"), nth=2
        )
        world.on_call(operation, lambda: stimulus(world), nth=call)
    scenes.run_in(world)
    receipt = flat(scenes.outcome(world)["receipt"])
    return {
        "ending": (receipt["ending"]["ending"], receipt["ending"]["reason"]),
        "writes": [call[0][2:] for call in world.calls("git.update_ref")],
        "delivered": (
            receipt["execution"]["delivery_branch"],
            receipt["execution"]["delivery_branch_reason"],
        ),
        "work_branch": world.places[scenes.PLACE]["refs"]["work"] == head,
    }


class AStopRecordBeforeDeliveryChoosesTheTargetASignalChooses(unittest.TestCase):
    def test_before_delivery_the_work_goes_to_the_request_id_branch_not_the_named_one(self):
        by_signal = a_run_that_changed_the_place(signalled, ("git.freeze", 2))
        by_record = a_run_that_changed_the_place(stopped, ("git.freeze", 2))
        self.assertEqual(by_signal["ending"], ("stopped_from_outside", "signal"))
        self.assertEqual(by_record["ending"], ("stopped_from_outside", "stop_record"))
        for key in ("writes", "delivered", "work_branch"):
            self.assertEqual(by_record[key], by_signal[key], key)
        self.assertEqual(len(by_record["writes"]), 1)
        self.assertEqual(by_record["writes"][0][0], "refs/heads/shuttle/inj-1")
        self.assertEqual(by_record["delivered"], ("shuttle/inj-1", "ending_not_ended_by_itself"))
        self.assertTrue(by_record["work_branch"], "the named branch was not written")

    def test_one_that_comes_during_the_delivery_write_leaves_the_named_branch_written(self):
        by_signal = a_run_that_changed_the_place(signalled, ("git.update_ref", 1))
        by_record = a_run_that_changed_the_place(stopped, ("git.update_ref", 1))
        self.assertEqual(by_signal["ending"], ("stopped_from_outside", "signal"))
        self.assertEqual(by_record["ending"], ("stopped_from_outside", "stop_record"))
        for key in ("writes", "delivered", "work_branch"):
            self.assertEqual(by_record[key], by_signal[key], key)
        self.assertEqual(by_record["delivered"], ("work", "asked_branch"))
        self.assertFalse(by_record["work_branch"], "the named branch was written")

    def test_one_that_comes_before_the_closing_call_but_after_delivery_writes_the_named_branch(
        self,
    ):
        by_signal = a_run_that_changed_the_place(signalled, ("processes.start", 3))
        by_record = a_run_that_changed_the_place(stopped, ("processes.start", 3))
        for key in ("writes", "delivered", "work_branch"):
            self.assertEqual(by_record[key], by_signal[key], key)
        self.assertEqual(by_record["delivered"], ("work", "asked_branch"))
        self.assertEqual(by_record["ending"][0], by_signal["ending"][0])

    def test_no_stop_at_all_writes_the_named_branch_and_ends_by_itself(self):
        world = tcc.asked_thrice(doc=tcc.document(destination=NAMED))
        head = world.make_place(scenes.PLACE, {"README": "x\n"})
        world.point_branch_at(scenes.PLACE, "work", head)
        world.on_call("git.freeze", lambda: world.put_file(f"{scenes.PLACE}/m.txt", "m"), nth=2)
        scenes.run_in(world)
        self.assertEqual(ending_of(world), ("ended_by_itself", "none"))
        self.assertEqual([c[0][2] for c in world.calls("git.update_ref")], ["refs/heads/work"])


class OnlyARegularFileTheUserOwnsIsAStopRecord(unittest.TestCase):
    def put(self, world, kind):
        if kind == "link to a file":
            world.put_file("/elsewhere", "{}")
            world.put_link(STOP, "/elsewhere")
        elif kind == "link to nothing":
            world.put_link(STOP, "/nowhere")
        elif kind == "folder":
            world.make_folder(STOP)
        elif kind == "pipe":
            world.put_pipe(STOP)
        elif kind == "device":
            world.put_device(STOP)
        elif kind == "a file another user owns":
            world.put_file(STOP, "{}")
            world.put_foreign(STOP)

    def test_anything_else_at_the_name_is_ignored_and_never_opened(self):
        for kind in (
            "link to a file",
            "link to nothing",
            "folder",
            "pipe",
            "device",
            "a file another user owns",
        ):
            with self.subTest(kind):
                world = scenes.scene()
                self.put(world, kind)
                code, _, err = scenes.run_in(world)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(ending_of(world), ("ended_by_itself", "none"))
                for operation in ("files.read", "files.hash", "files.copy"):
                    opened = [
                        a for a, *_ in map(lambda c: c[0], world.calls(operation)) if STOP in a
                    ]
                    self.assertEqual(opened, [], operation)

    def test_the_stop_record_is_never_opened_when_it_is_one_either(self):
        world = scenes.scene()
        stopped(world)
        scenes.run_in(world)
        for operation in ("files.read", "files.read_in_held", "files.hash", "files.copy"):
            self.assertEqual(
                [c for c in world.calls(operation) if STOP in map(str, c[0])], [], operation
            )

    def test_a_look_that_raises_is_not_a_stop_record_and_the_run_goes_on(self):
        world = scenes.scene()
        world.will_raise("files.look_at", PermissionError("injected"), nth=1)
        code, _, err = scenes.run_in(world)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(ending_of(world), ("ended_by_itself", "none"))

    def test_a_cause_once_seen_stays_when_the_record_is_taken_away(self):
        world = scenes.scene()
        stopped(world)
        state = {
            "world": world.operations,
            "facts": {
                "id_claim": "ok",
                "header_source": {"records_location": scenes.RECORDS, "request_id": "inj-1"},
            },
            "signal": None,
        }
        self.assertEqual(stop_record.cause(state), "stop_record")
        world.files.pop(STOP)
        self.assertEqual(stop_record.cause(state), "stop_record")

    def test_a_signal_first_stays_the_cause_when_a_record_comes_after(self):
        world = scenes.scene()
        state = {
            "world": world.operations,
            "facts": {
                "id_claim": "ok",
                "header_source": {"records_location": scenes.RECORDS, "request_id": "inj-1"},
            },
            "signal": "SIGINT",
        }
        self.assertEqual(stop_record.cause(state), "signal")
        stopped(world)
        self.assertEqual(stop_record.cause(state), "signal")


class ARecordForAnotherIdIsNotThisRunsStop(unittest.TestCase):
    def test_the_names_of_other_ids_and_other_kinds_stop_nothing(self):
        for name in (
            "inj.stop.json",
            "inj-10.stop.json",
            "inj-1x.stop.json",
            "inj-1.stop.json.tmp-abc",
            "inj-1.stop",
            "inj-1.liveness.json",
            "INJ-1.stop.json",
            "xinj-1.stop.json",
        ):
            with self.subTest(name):
                world = scenes.scene()
                world.put_file(f"{scenes.RECORDS}/{name}", "{}")
                code, _, err = scenes.run_in(world)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(ending_of(world), ("ended_by_itself", "none"))


class NoLookIsMadeAtThePathBeforeTheClaimHolds(unittest.TestCase):
    def looks_at_the_stop_record(self, world):
        return [a for op, a, _ in world.log if op == "files.look_at" and a and STOP in a]

    def test_a_run_whose_request_id_is_used_looks_at_no_stop_record(self):
        world = scenes.scene()
        world.put_file(f"{scenes.RECORDS}/inj-1.outcome.json", "{}")
        stopped(world)
        code, _, err = scenes.run_in(world)
        self.assertEqual(code, 1)
        self.assertEqual(self.looks_at_the_stop_record(world), [])

    def test_a_document_that_cannot_be_read_looks_at_no_stop_record(self):
        world = scenes.scene()
        world.put_file(scenes.DOCUMENT, "{nope")
        stopped(world)
        code, _, _ = scenes.run_in(world)
        self.assertEqual(code, 1)
        self.assertEqual(self.looks_at_the_stop_record(world), [])

    def test_a_run_that_is_claimed_looks_before_each_step_that_follows_the_claim(self):
        world = scenes.scene()
        scenes.run_in(world)
        # at least one look for each of the steps after the claim (the wait looks again each time
        # it polls, so the count is not exact)
        self.assertGreaterEqual(len(self.looks_at_the_stop_record(world)), len(run.STEPS) - 2)


class TheCoreChoosesTheCause(unittest.TestCase):
    def test_the_first_cause_seen_wins_and_stays(self):
        for latched, signal_name, record, expected in (
            (None, None, False, None),
            (None, "SIGINT", False, "signal"),
            (None, None, True, "stop_record"),
            (None, "SIGINT", True, "signal"),
            ("stop_record", "SIGINT", False, "stop_record"),
            ("signal", None, True, "signal"),
            ("stop_record", None, False, "stop_record"),
        ):
            with self.subTest(latched=latched, signal=signal_name, record=record):
                self.assertEqual(core.cause(latched, signal_name, record), expected)

    def test_a_record_is_looked_for_only_when_nothing_is_known_and_the_id_is_claimed(self):
        for latched, signal_name, claim, expected in (
            (None, None, "ok", True),
            (None, None, "used", False),
            (None, None, "unusable", False),
            (None, None, None, False),
            (None, "SIGINT", "ok", False),
            ("stop_record", None, "ok", False),
        ):
            with self.subTest(latched=latched, signal=signal_name, claim=claim):
                self.assertEqual(core.must_look(latched, signal_name, claim), expected)


if __name__ == "__main__":
    unittest.main()
