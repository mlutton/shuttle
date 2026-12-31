"""By value, through the whole run on the simulated world: the two fingerprints and the place.

The decisions are tested in test_place.py; here the order of a run is looked at: the place is
refused before anything starts (in a run and in the check form alike), the opening fingerprint
is taken after the gates and before the executor, the closing freeze only when the boundary was
seen empty, and each leaves the receipt's fields as the spec says.
"""

import importlib
import io
import json
import os
import sys
import unittest

from shuttle.core import boundary, place, scope_names
from shuttle.core.shapes import LimitPassed
from shuttle.shell import check_form

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
scenes = importlib.import_module("rehearsal.scene")
flat = importlib.import_module("rehearsal.receipts").flat

CNS, EF = "could_not_start", "execution_failed"
PLACE = scenes.PLACE
CAUGHT = {"README": "the place\n", "keep.txt": "kept\n", "old.txt": "old\n"}


def ending_of(world):
    ending = flat(scenes.outcome(world)["receipt"])["ending"]
    return ending["ending"], ending["reason"], ending["failed_step"]


def execution_of(world):
    return flat(scenes.outcome(world)["receipt"])["execution"]


def a_world(doc=None, files=CAUGHT, **program):
    world = scenes.scene(doc, **program)
    world.make_place(PLACE, files)
    return world


def check(world):
    out, err = io.StringIO(), io.StringIO()
    code = check_form.check(scenes.DOCUMENT, out, err, world.operations, world.scopes_for)
    return code, out.getvalue().splitlines(), err.getvalue()


def refusals_in_the_place():
    """(label, how to make the world so, reason): each refusal the place can give."""

    def not_there(world):
        world.folders.discard(PLACE)

    def not_a_checkout(world):
        del world.places[PLACE]

    def uncommitted(world):
        world.put_file(f"{PLACE}/README", "changed")

    def new_file(world):
        world.put_file(f"{PLACE}/new.txt", "new")

    def a_file_removed(world):
        del world.files[f"{PLACE}/old.txt"]

    def nested(world):
        world.places[PLACE]["nested"] = ["inner"]

    def filtered(world):
        world.places[PLACE]["filtered"] = ["data.big"]

    def attributes_gone(world):
        world.places[PLACE]["attributes_missing"] = [".gitattributes"]

    return [
        ("an attribute file cannot be read", attributes_gone, "place_attributes_not_readable"),
        ("a file has a filter attribute", filtered, "place_has_filter_attribute"),
        ("the place is not there", not_there, "place_missing"),
        ("the place is not a git checkout", not_a_checkout, "place_not_a_git_checkout"),
        ("a committed file was changed", uncommitted, "place_has_uncommitted_changes"),
        ("a new file is there", new_file, "place_has_uncommitted_changes"),
        ("a committed file was removed", a_file_removed, "place_has_uncommitted_changes"),
        ("a repository is nested", nested, "place_has_nested_repository"),
    ]


class ThePlaceIsRefusedBeforeAnythingStarts(unittest.TestCase):
    def test_each_refusal_is_a_could_not_start_at_the_input_check_and_nothing_runs(self):
        for label, prepare, reason in refusals_in_the_place():
            with self.subTest(label):
                world = a_world()
                prepare(world)
                code, lines, err = scenes.run_in(world)
                self.assertEqual((code, err, lines[-1]), (2, "", CNS))
                self.assertEqual(ending_of(world), (CNS, reason, "input_check"))
                self.assertEqual(world.started, [])
                self.assertEqual(world.counts.get("git.freeze", 0), 0)
                fields = execution_of(world)
                self.assertEqual(fields["fingerprint_before"], "none")  # a refusal carries none

    def test_a_document_with_no_place_is_refused_as_a_missing_place(self):
        doc = {k: v for k, v in scenes.document().items() if k != "place"}
        world = a_world(doc)
        scenes.run_in(world)
        self.assertEqual(ending_of(world), (CNS, "place_missing", "input_check"))

    def test_a_place_that_is_not_text_is_refused_as_a_missing_setting(self):
        for bad in (3, ["x"], None, True):
            with self.subTest(place=bad):
                world = a_world(scenes.document(place=bad))
                scenes.run_in(world)
                self.assertEqual(ending_of(world), (CNS, "missing_setting", "input_check"))

    def test_the_problem_line_names_the_place_and_what_to_do(self):
        world = a_world()
        world.put_file(f"{PLACE}/new.txt", "new")
        scenes.run_in(world)
        text = flat(scenes.outcome(world)["receipt"])["ending"]["reason_text"]
        self.assertIn(PLACE, text)
        self.assertIn("new.txt", text)

    def test_the_check_form_gives_the_same_verdict_for_each_refusal_and_changes_nothing(self):
        for label, prepare, reason in refusals_in_the_place():
            with self.subTest(label):
                world = a_world()
                prepare(world)
                before = {n: bytes(b) for n, b in world.files.items()}
                code, lines, err = check(world)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(lines[2], f"check: refused: {reason}")
                record = json.loads(lines[1])
                receipt = flat(record["receipt"])["ending"]
                self.assertEqual(
                    (receipt["ending"], receipt["reason"], receipt["failed_step"]),
                    (CNS, reason, "input_check"),
                )
                self.assertEqual(before, {n: bytes(b) for n, b in world.files.items()})
                self.assertEqual(world.started, [])
                self.assertEqual(world.counts.get("git.freeze", 0), 0)

    def test_the_check_form_passes_a_clean_place(self):
        _, lines, _ = check(a_world())
        self.assertEqual(lines[1], "check: no refusal found")

    def test_the_place_is_looked_at_with_the_environment_the_core_builds_and_nothing_of_the_callers(
        self,
    ):
        world = a_world()
        world.variables.update(
            {"PATH": "/bin", "GIT_DIR": "/elsewhere", "HOME": "/home/x", "GIT_AUTHOR_NAME": "Me"}
        )
        scenes.run_in(world)
        looks = world.calls("git.look_at_place")
        self.assertEqual(len(looks), 2)  # the input check, then the opening fingerprint
        for (where, environment), _ in looks:
            self.assertEqual(where, PLACE)
            self.assertEqual(environment, place.git_environment("/bin"))
            self.assertNotIn("GIT_DIR", environment)
            self.assertNotIn("HOME", environment)


class TheOpeningFingerprint(unittest.TestCase):
    def test_it_is_the_places_own_commit_taken_after_the_gates_and_before_the_executor(self):
        doc = scenes.document(
            gates=[{"name": "g", "command": "gate", "arguments": [], "limit_seconds": 5}]
        )
        world = a_world(doc)
        world.program("gate")
        head = world.places[PLACE]["head"]
        scenes.run_in(world)
        self.assertEqual(execution_of(world)["fingerprint_before"], head)
        names = [op for op, _, _ in world.log]
        looks = [i for i, op in enumerate(names) if op == "git.look_at_place"]
        gate = names.index("processes.start")
        executor = len(names) - 1 - names[::-1].index("processes.start")
        self.assertLess(looks[0], gate)  # the input check
        self.assertTrue(
            gate < looks[1] < executor
        )  # the fingerprint: after the gate, before the executor

    def test_it_makes_no_commit_and_no_reference(self):
        world = a_world()
        scenes.run_in(world)
        self.assertEqual(world.refs, {})

    def test_a_place_made_unclean_after_the_input_check_is_a_failed_opening_freeze(self):
        doc = scenes.document(
            gates=[{"name": "g", "command": "gate", "arguments": [], "limit_seconds": 5}]
        )
        world = a_world(doc)
        world.program("gate", creates=[f"{PLACE}/left-by-the-gate.txt"])
        code, lines, err = scenes.run_in(world)
        self.assertEqual((code, lines[-1]), (2, CNS))
        self.assertEqual(ending_of(world), (CNS, "freeze_failed", "opening_freeze"))
        text = flat(scenes.outcome(world)["receipt"])["ending"]["reason_text"]
        self.assertIn("left-by-the-gate.txt", text)
        self.assertEqual(execution_of(world)["fingerprint_before"], "cannot tell")
        self.assertEqual(
            [c.argv[0] for c in world.children], ["gate"]
        )  # the executor never started


class TheClosingFreeze(unittest.TestCase):
    def change_the_place(self, world, creates=(), changes=(), removes=()):
        def do():
            for name in creates:
                world.put_file(f"{PLACE}/{name}", "created")
            for name in changes:
                world.put_file(f"{PLACE}/{name}", "changed")
            for name in removes:
                del world.files[f"{PLACE}/{name}"]

        world.on_call("processes.wait", do, nth=1)

    def test_a_run_that_changes_nothing_has_equal_fingerprints_and_says_it_changed_nothing(self):
        world = a_world()
        head = world.places[PLACE]["head"]
        scenes.run_in(world)
        saw = execution_of(world)
        self.assertEqual((saw["fingerprint_before"], saw["fingerprint_after"]), (head, head))
        self.assertIs(saw["changed_nothing"], True)
        self.assertEqual(
            (saw["files_added"], saw["files_changed"], saw["files_deleted"]), (0, 0, 0)
        )
        self.assertEqual(world.refs, {})  # equal files: nothing was made

    def test_a_run_that_adds_changes_and_deletes_gives_matching_counts_and_one_commit(self):
        world = a_world(hangs=True)
        self.change_the_place(
            world, creates=("a", "b new"), changes=("README",), removes=("old.txt", "keep.txt")
        )
        world.on_call("processes.poll", lambda: world.deliver("SIGINT"), nth=2)
        scenes.run_in(world)
        saw = execution_of(world)
        self.assertEqual(
            (saw["files_added"], saw["files_changed"], saw["files_deleted"]), (2, 1, 2)
        )
        self.assertIs(saw["changed_nothing"], False)
        self.assertNotEqual(saw["fingerprint_after"], saw["fingerprint_before"])
        self.assertEqual(list(world.refs), ["refs/shuttle/freeze/inj-1"])
        self.assertEqual(world.refs["refs/shuttle/freeze/inj-1"], saw["fingerprint_after"])

    def test_the_freeze_runs_in_a_scope_of_its_own_named_for_the_run_with_the_runs_limit(self):
        world = a_world(scenes.document(limit=7))
        scenes.run_in(world)
        (command, _), _ = world.calls("git.freeze")[0]
        self.assertIn(
            f"--unit={scope_names.scope_name('freeze', 'inj-1', scenes.run_part(world))}", command
        )
        self.assertIn("RuntimeMaxSec=7000000us", command)

    def test_the_freeze_has_the_limit_the_document_gives_it_and_the_runs_when_it_gives_none(self):
        world = a_world(scenes.document(limit=7, freeze_limit_seconds=2.5))
        scenes.run_in(world)
        (command, _), _ = world.calls("git.freeze")[0]
        self.assertIn("RuntimeMaxSec=2500000us", command)

    def test_a_freeze_limit_that_is_not_a_usable_number_is_refused(self):
        for bad in (0, -1, "5", None, True, float("inf"), 10**12):
            with self.subTest(bad=bad):
                world = a_world(scenes.document(freeze_limit_seconds=bad))
                scenes.run_in(world)
                self.assertEqual(ending_of(world), (CNS, "missing_setting", "input_check"))

    def test_the_freeze_scope_is_stopped_by_name_and_seen_empty_after_it(self):
        world = a_world()
        scenes.run_in(world)
        unit = boundary.unit_of(scope_names.scope_name("freeze", "inj-1", scenes.run_part(world)))
        order = [
            (op, args[0]) for op, args, _ in world.log if op in ("git.freeze", "boundary.stop")
        ]
        self.assertEqual(order[-2][0], "git.freeze")
        self.assertEqual(order[-1], ("boundary.stop", unit))
        self.assertNotIn(unit, world.units)

    def test_the_freeze_is_given_the_neutral_environment_and_nothing_of_the_callers(self):
        world = a_world()
        world.variables.update(
            {
                "PATH": "/bin",
                "GIT_DIR": "/elsewhere",
                "GIT_INDEX_FILE": "/callers-index",
                "HOME": "/home/x",
                "GIT_COMMITTER_NAME": "Me",
                "XDG_RUNTIME_DIR": "/run/user/1",
            }
        )
        scenes.run_in(world)
        (_, environment), _ = world.calls("git.freeze")[0]
        recorded = {"git_dir": f"{PLACE}/.git", "common_dir": f"{PLACE}/.git", "work_tree": PLACE}
        self.assertEqual(
            environment,
            {**place.git_environment("/bin", recorded), "XDG_RUNTIME_DIR": "/run/user/1"},
        )
        self.assertEqual(environment["GIT_COMMITTER_NAME"], "Shuttle")

    def test_a_freeze_that_fails_is_execution_failed_with_the_opening_fingerprint_only(self):
        world = a_world()
        world.the_freeze = "fails"
        head = world.places[PLACE]["head"]
        code, lines, err = scenes.run_in(world)
        self.assertEqual((code, lines[-1]), (2, EF))
        self.assertEqual(ending_of(world), (EF, "closing_freeze_failed", "closing_freeze"))
        saw = execution_of(world)
        self.assertEqual(saw["fingerprint_before"], head)
        self.assertEqual(saw.get("closing_reference"), "cannot tell")
        for field in (
            "fingerprint_after",
            "changed_nothing",
            "files_added",
            "files_changed",
            "files_deleted",
        ):
            self.assertEqual(saw[field], "cannot tell", field)
        text = flat(scenes.outcome(world)["receipt"])["ending"]["reason_text"]
        self.assertIn("closing freeze failed", text)
        self.assertEqual(world.refs, {})

    def test_a_freeze_that_runs_out_of_its_limit_is_a_failed_freeze_and_its_scope_is_gone(self):
        world = a_world()
        world.the_freeze = "times_out"
        scenes.run_in(world)
        self.assertEqual(ending_of(world), (EF, "closing_freeze_failed", "closing_freeze"))
        text = flat(scenes.outcome(world)["receipt"])["ending"]["reason_text"]
        self.assertIn("limit", text)
        self.assertNotIn(
            boundary.unit_of(scope_names.scope_name("freeze", "inj-1", scenes.run_part(world))),
            world.units,
        )

    def test_a_freeze_whose_command_cannot_be_started_is_a_failed_freeze(self):
        world = a_world()
        world.will_raise("git.freeze", OSError("injected"))
        scenes.run_in(world)
        self.assertEqual(ending_of(world), (EF, "closing_freeze_failed", "closing_freeze"))

    def test_no_freeze_is_taken_when_the_stop_was_not_confirmed(self):
        world = scenes.scene(hangs=True, survives_stop=True)
        world.on_call("processes.poll", lambda: world.deliver("SIGINT"), nth=2)
        scenes.run_in(world)
        self.assertEqual(ending_of(world), (EF, "stop_not_confirmed", "stop_not_confirmed"))
        self.assertEqual(world.counts.get("git.freeze", 0), 0)
        self.assertEqual(execution_of(world)["fingerprint_after"], "none")

    def test_nothing_in_the_place_is_touched_by_the_run_itself(self):
        world = a_world()
        before = world._in_place(PLACE)
        scenes.run_in(world)
        self.assertEqual(world._in_place(PLACE), before)


class HookNamesForTheFreeze(unittest.TestCase):
    def world(self):
        world = a_world(scenes.document(limit=12, freeze_limit_seconds=8))
        world.places[PLACE]["git_folders"] = ["/repo/.git/worktrees/place", "/repo/.git"]
        TheClosingFreeze().change_the_place(world, creates=("made",))
        return world

    def test_failure_of_either_listing_leaves_no_freeze_reference(self):
        for nth in (1, 2):
            for error, text in (
                (OSError, "the names of configured hooks could not be read"),
                (LimitPassed, "it ran out of its limit"),
            ):
                with self.subTest(nth=nth, error=error):
                    world = self.world()
                    world.will_raise("git.configured_hooks", error("listing"), nth=nth)
                    scenes.run_in(world)
                    self.assertEqual(
                        ending_of(world), (EF, "closing_freeze_failed", "closing_freeze")
                    )
                    ending = flat(scenes.outcome(world)["receipt"])["ending"]
                    self.assertIn(text, ending["reason_text"])
                    self.assertEqual(world.calls("git.freeze"), [])
                    self.assertEqual(world.refs, {})

    def test_the_second_listing_uses_time_left_and_its_names_reach_the_freeze(self):
        world = self.world()
        world.places[PLACE]["configured_hooks"] = {"/repo/.git": ["common"]}
        world.on_call("git.configured_hooks", lambda: setattr(world, "t", world.t + 3))
        scenes.run_in(world)
        calls = world.calls("git.configured_hooks")
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            [(args[1]["GIT_DIR"], args[2]) for args, _ in calls],
            [("/repo/.git/worktrees/place", 8), ("/repo/.git", 5)],
        )
        (((_, environment), _),) = world.calls("git.freeze")
        index = int(environment["GIT_CONFIG_COUNT"]) - 1
        self.assertEqual(environment[f"GIT_CONFIG_KEY_{index}"], "hook.common.enabled")
        self.assertEqual(environment[f"GIT_CONFIG_VALUE_{index}"], "false")

    def test_with_no_seconds_left_the_freeze_makes_no_second_listing_and_starts_no_command(self):
        world = self.world()
        world.on_call("git.configured_hooks", lambda: setattr(world, "t", world.t + 8))
        scenes.run_in(world)
        self.assertEqual(len(world.calls("git.configured_hooks")), 1)
        self.assertEqual(world.calls("git.freeze"), [])
        self.assertEqual(world.refs, {})
        ending = flat(scenes.outcome(world)["receipt"])["ending"]
        self.assertEqual(ending["reason"], "closing_freeze_failed")
        self.assertIn("it ran out of its limit", ending["reason_text"])


class WhichShuttleRan(unittest.TestCase):
    def test_a_look_that_raises_reads_cannot_tell_and_changes_neither_ending_nor_exit_code(self):
        for operation in ("identity.package_folder", "git.look_at_package"):
            with self.subTest(operation):
                plain, world = a_world(), a_world()
                world.will_raise(operation, OSError("injected"))
                expected, got = scenes.run_in(plain), scenes.run_in(world)
                self.assertEqual((got[0], got[1][-1], got[2]), (expected[0], expected[1][-1], ""))
                self.assertEqual(ending_of(world), ending_of(plain))
                self.assertEqual(execution_of(world).get("execution_commit"), "cannot tell")


if __name__ == "__main__":
    unittest.main()


class TheToolsOwnCommits(unittest.TestCase):
    """`tool_made_own_commits` is what Shuttle saw in the place: the commits it reached after the
    executor's boundary was seen empty that it did not reach before."""

    def answer(self, world):
        return flat(scenes.outcome(world)["receipt"])["executor_driver"]["tool_made_own_commits"]

    def during_the_run(self, world, do):
        world.on_call("processes.wait", do, nth=1)

    def test_a_run_that_makes_no_commit_says_false(self):
        world = a_world()
        scenes.run_in(world)
        self.assertIs(self.answer(world), False)

    def test_a_commit_on_the_checked_out_branch_says_true(self):
        world = a_world()
        self.during_the_run(world, lambda: world.commit_everything(PLACE))
        scenes.run_in(world)
        self.assertIs(self.answer(world), True)

    def test_a_commit_on_a_branch_that_is_not_checked_out_says_true(self):
        world = a_world()
        self.during_the_run(world, lambda: world.commit_on_branch(PLACE, "side"))
        scenes.run_in(world)
        self.assertIs(self.answer(world), True)

    def test_a_commit_on_a_branch_that_was_already_there_says_true(self):
        world = a_world()
        world.commit_on_branch(PLACE, "side")
        self.during_the_run(world, lambda: world.commit_on_branch(PLACE, "side"))
        scenes.run_in(world)
        self.assertIs(self.answer(world), True)

    def test_a_branch_deleted_or_moved_without_a_new_commit_says_false(self):
        for label, change in (
            ("deleted", lambda world: world.delete_branch(PLACE, "side")),
            (
                "moved onto the commit already there",
                lambda world: world.point_branch_at(PLACE, "side", world.places[PLACE]["head"]),
            ),
        ):
            with self.subTest(label):
                world = a_world()
                world.commit_on_branch(PLACE, "side")
                self.during_the_run(world, lambda world=world, change=change: change(world))
                scenes.run_in(world)
                self.assertIs(self.answer(world), False)

    def test_shuttles_own_closing_freeze_does_not_count(self):
        world = a_world()
        world.on_call("processes.wait", lambda: world.put_file(f"{PLACE}/new.txt", "new"), nth=1)
        scenes.run_in(world)
        self.assertEqual(list(world.refs), ["refs/shuttle/freeze/inj-1"])
        self.assertIs(self.answer(world), False)

    def test_references_that_cannot_be_read_before_say_cannot_tell(self):
        world = a_world()
        # unreadable only from the first reading of the tips: the look at the closing reference,
        # which comes first, would otherwise end the run before it opened
        world.on_call(
            "git.ref_tips", lambda: world.places[PLACE].update(refs_unreadable=True), nth=1
        )
        scenes.run_in(world)
        self.assertEqual(self.answer(world), "cannot tell")

    def test_a_count_that_cannot_be_read_after_says_cannot_tell(self):
        world = a_world()
        world.will_raise("git.commits_beyond", OSError("injected"))
        scenes.run_in(world)
        self.assertEqual(self.answer(world), "cannot tell")
        self.assertEqual(ending_of(world)[0], "ended_by_itself")  # the run is as it was

    def test_a_boundary_not_seen_empty_says_cannot_tell_and_nothing_is_counted(self):
        world = scenes.scene(hangs=True, survives_stop=True)
        world.make_place(PLACE, CAUGHT)
        world.on_call("processes.poll", lambda: world.deliver("SIGINT"), nth=2)
        scenes.run_in(world)
        self.assertEqual(self.answer(world), "cannot tell")
        self.assertEqual(world.counts.get("git.commits_beyond", 0), 0)

    def test_the_references_are_read_before_the_executor_starts_and_the_count_after_it_ended(self):
        world = a_world()
        order = []
        for operation in (
            "git.ref_tips",
            "processes.start",
            "processes.wait",
            "git.commits_beyond",
        ):
            world.on_call(operation, lambda operation=operation: order.append(operation), nth=None)
        scenes.run_in(world)
        self.assertEqual(
            [name for name in order if name != "processes.wait"],
            ["git.ref_tips", "processes.start", "git.commits_beyond"],
        )

    def test_a_run_that_never_started_the_executor_looked_at_nothing(self):
        world = a_world()
        world.put_file(f"{PLACE}/new.txt", "new")  # an unclean place is refused
        scenes.run_in(world)
        self.assertEqual(world.counts.get("git.ref_tips", 0), 0)


class OpeningBytes(unittest.TestCase):
    def test_the_record_contains_only_differing_ordinary_regular_file_ids(self):
        build = getattr(place, "opening_file_record", None)
        self.assertIsNotNone(build)
        oid, raw = "a" * 64, "b" * 64
        for row, expected in (
            ((b"same", "H", "100644", oid, oid), b""),
            ((b"different", "H", "100644", oid, raw), raw.encode() + b" different\0"),
            ((b"absent", "H", "100644", oid, None), b""),
            ((b"link", "H", "120000", oid, raw), b""),
            ((b"inner", "H", "160000", oid, raw), b""),
            ((b"assumed", "h", "100644", oid, raw), b""),
            ((b"skipped", "S", "100644", oid, raw), b""),
            ((b"a b\nc", "H", "100755", oid, raw), raw.encode() + b" a b\nc\0"),
            # the name's own bytes, whatever encoding they are or are not in
            ((b"caf\xe9 \xc3\xa9", "H", "100644", oid, raw), raw.encode() + b" caf\xe9 \xc3\xa9\0"),
        ):
            with self.subTest(name=repr(row[0])):
                self.assertEqual(build([row]), expected)

    def test_both_freezes_receive_the_record_built_at_opening(self):
        closing = importlib.import_module("by_value.test_closing_call")
        world = closing.asked_thrice()
        world.opening_raw_ids = {"README": "b" * 40}
        scenes.run_in(world)
        record = b"b" * 40 + b" README\0"
        self.assertEqual(getattr(world, "freeze_inputs", []), [record, record])

    def test_a_read_failure_or_short_answer_ends_the_opening_step(self):
        name = "a\nb"
        for failure in ("read", "short"):
            with self.subTest(failure=failure):
                world = a_world(files={"README": "the place\n", name: "one\n"})
                if failure == "read":
                    world.will_raise(
                        "git.opening_file_ids",
                        OSError(f"tracked file {name!r}: bytes cannot be read"),
                    )
                else:
                    world.opening_ids_short = True
                scenes.run_in(world)
                self.assertEqual(ending_of(world), (CNS, "freeze_failed", "opening_freeze"))
                self.assertEqual(world.started, [])
                text = flat(scenes.outcome(world)["receipt"])["ending"]["reason_text"]
                self.assertIn("bytes cannot be read", text)
                self.assertNotIn("\n", text)
                self.assertIn(
                    f"tracked file {name!r}" if failure == "read" else "tracked file", text
                )

    def test_a_tracked_file_absent_at_the_read_has_no_record_and_the_run_continues(self):
        world = a_world()

        def remove_tracked_file():
            del world.files[f"{PLACE}/old.txt"]

        world.on_call("git.opening_file_ids", remove_tracked_file)
        scenes.run_in(world)
        self.assertEqual(getattr(world, "freeze_inputs", []), [b""])
        self.assertTrue(world.started)
