"""By value: the simulated world counts every operation of the record and can fail every one.

The sweep in test_injection.py fails each call the run makes; it can only reach an operation the
simulated world counts. This test reads the fields of `Operations` itself, so an operation cannot
be added to the record without the simulated world counting it, being able to fail it, and a row
here saying how to call it.
"""

import contextlib
import dataclasses
import importlib
import os
import sys
import unittest

from shuttle.core import place, shapes

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
simulated = importlib.import_module("rehearsal.simulated_world")

OPTION = "--expand-environment=no"  # the scope tool's own text, not read from the code under test

# How to call each operation: its arguments (None: the handle `start` returned, the first).
CALLS = {
    "files.read": ("/f",),
    "files.read_bounded": ("/f", 5, True),
    "files.read_lines": ("/f", 5),
    "files.exists": ("/f",),
    "files.write_new": ("/f", "text"),
    "files.link": ("/f", "/g"),
    "files.copy": ("/f", "/h"),
    "files.copy_private": ("/f", "/h"),
    "files.hash": ("/f",),
    "files.remove": ("/f",),
    "files.usable_folder": ("/f",),
    "files.is_folder": ("/f",),
    "files.temporary_folder": (),
    "files.make_private_folder": ("/g/area",),
    "files.create_lock": ("/g/area.lock",),
    "files.try_lock": ("/f",),
    "files.release_lock": ("/f", False),
    "files.list_names": ("/g", "area-"),
    "files.look_at": ("/f",),
    "files.identity": ("/f",),
    "files.follow": ("/f",),
    "files.look_tool_folders": ("/g", (".codex",), 5, 5, lambda *_: ("pass", "")),
    "files.hold_folder": ("/g",),
    "files.look_in_held": ("/g", "x"),
    "files.hold_walked_folder": ("/g",),
    "files.names_in_held": ("/g",),
    "files.read_in_held": ("/g", "x", 5),
    "files.remove_in_held": ("/g", "x"),
    "files.release_held": ("/g",),
    "files.make_folders": ("/g/h",),
    "files.copy_path": ("/f", "/h", ["x"]),
    "files.make_writable": ("/f",),
    "files.remove_tree": ("/f",),
    "processes.find_program": ("tool",),
    "processes.start": (["tool"], {}, None, "/f"),
    "processes.poll": (None,),
    "processes.wait": (None, 0.01),
    "processes.open_report": (),
    "processes.open_relay_report": (),
    "processes.read_relay_mark": (None,),
    "processes.read_report": (None,),
    "processes.unscoped_children": (),
    "boundary.show": ("u.scope", ("ActiveState",)),
    "boundary.stop": ("u.scope",),
    "boundary.forget": ("u.scope",),
    "boundary.list_units": ("shuttle-*",),
    "boundary.resolve": ("/f",),
    "boundary.try_memory_cap": (67108864, 0),
    "boundary.try_strict_box": (("--unshare-user",),),
    "clock.now": (),
    "clock.timestamp": (),
    "clock.epoch_seconds": (),
    "clock.sleep": (0.0,),
    "limits.gated": (simulated.SimulatedWorld().operations, lambda: False),
    "limits.within": (5.0, lambda: None),
    "pools.limits_path": (),
    "pools.slots_folder": (),
    "pools.read_limits": ("/f", 5),
    "pools.take_mutex": ("/g", "m", 0),
    "pools.try_slot": ("/g", "s", True),
    "pools.write_slot": ("/g", "s", b"1\n"),
    "pools.let_go": ("/g", "s"),
    "signals.install": (print,),
    "signals.name_of": (15,),
    "environment.read_variable": ("PATH",),
    "environment.use_path": ("/usr/bin",),
    "identity.host_name": (),
    "identity.new_id": (),
    "identity.random_part": (),
    "identity.home_folder": (),
    "identity.runtime_folder": (),
    "identity.package_folder": (),
    "identity.interpreter": (),
    "git.look_at_package": ("/place/shuttle", {}),
    "git.look_at_place": ("/place", {}, ()),
    "git.opening_file_ids": ("/place", {}, ()),
    "git.git_folders": ("/place", {}),
    "git.ref_tips": ("/place", {}),
    "git.commits_beyond": ("/place", {}, ["a" * 40]),
    "git.commit_paths": ("/place", {}, "a" * 40),
    "git.freeze_reference_there": ("/place", {}, "refs/shuttle/freeze/r-1"),
    "git.branch_tips": ("/place", {}, None),
    "git.configured_hooks": ("/place", {}, 5.0),
    "git.checked_out_branches": ("/place", {}),
    "git.symbolic_branches": ("/place", {}, ["work"]),
    "git.update_ref": ("/place", {}, "refs/heads/work", "a" * 40, "", None),
    "git.freeze": (
        [
            "systemd-run",
            "--unit=u",
            OPTION,
            "--",
            "sh",
            "-c",
            place.FREEZE_SCRIPT,
            "sh",
            "/place",
            "a" * 40,
            "ref",
            "m",
        ],
        {},
    ),
}


# The two operations held apart from the Operations record, named as the log names them.
MEANS = {"processes.start": "start_process", "git.freeze": "freeze_folder"}


def every_operation():
    """group.field for every function of the Operations record, read from the record itself, and
    the two the world holds as `ScopeMeans`."""
    return [
        f"{group.name}.{field.name}"
        for group in dataclasses.fields(shapes.Operations)
        for field in dataclasses.fields(group.type)
    ] + list(MEANS)


def a_world():
    world = simulated.SimulatedWorld()
    world.program("tool")
    child = world.means.start_process(["tool"], {})
    world.counts.clear()
    return world, child


def call(world, child, operation):
    group, name = operation.split(".")
    if operation in MEANS:
        function = getattr(world.means, MEANS[operation])
    else:
        function = getattr(getattr(world.operations, group), name)
    arguments = tuple(child if a is None else a for a in CALLS[operation])
    return function(*arguments)


class EveryOperationIsCountedAndCanBeFailed(unittest.TestCase):
    def test_the_table_has_a_row_for_each_operation_of_the_record_and_no_other(self):
        self.assertEqual(sorted(CALLS), sorted(every_operation()))
        self.assertGreaterEqual(len(CALLS), 21)

    def test_each_operation_is_counted_when_called(self):
        for operation in every_operation():
            with self.subTest(operation):
                world, child = a_world()
                with contextlib.suppress(OSError):  # a file operation on a name not there
                    call(world, child, operation)
                self.assertEqual(world.counts.get(operation), 1)

    def test_each_operation_can_be_told_to_raise_and_then_does_nothing_else(self):
        for operation in every_operation():
            with self.subTest(operation):
                world, child = a_world()
                world.will_raise(operation, RuntimeError("injected"))
                with self.assertRaises(RuntimeError):
                    call(world, child, operation)
                self.assertEqual(world.counts.get(operation), 1)

    def test_each_operation_can_have_a_function_run_just_before_it(self):
        for operation in every_operation():
            with self.subTest(operation):
                world, child = a_world()
                seen = []
                world.on_call(operation, lambda seen=seen: seen.append(1))
                with contextlib.suppress(OSError):
                    call(world, child, operation)
                self.assertEqual(seen, [1])


class TheSimulatedScopeToolIsToldNotToExpand(unittest.TestCase):
    """The stand-in for the scope tool refuses a command the real tool would change: a command
    without the option before its first `--` cannot be run here, so a build that drops the option
    fails in the suite that has no real tool, not only on a machine that has one."""

    def scope_command(self, *options):
        return ["systemd-run", "--user", "--scope", "--unit=u", *options, "--", "tool", "$$"]

    def freeze_command(self, *options):
        command = list(CALLS["git.freeze"][0])
        command[2:3] = list(options)
        return command

    def test_a_start_without_the_option_is_refused_and_one_with_it_runs(self):
        world, _ = a_world()
        with self.assertRaises(AssertionError) as refused:
            world.means.start_process(self.scope_command(), {})
        self.assertIn(OPTION, str(refused.exception))
        child = world.means.start_process(self.scope_command(OPTION), {})
        self.assertEqual(child.argv, ["tool", "$$"])

    def test_the_option_after_the_first_double_dash_does_not_count(self):
        world, _ = a_world()
        command = ["systemd-run", "--unit=u", "--", "tool", OPTION]
        with self.assertRaises(AssertionError):
            world.means.start_process(command, {})

    def test_a_freeze_without_the_option_is_refused_and_one_with_it_runs(self):
        world, _ = a_world()
        with self.assertRaises(AssertionError):
            world.means.freeze_folder(self.freeze_command(), {})
        answer = world.means.freeze_folder(self.freeze_command(OPTION), {})
        self.assertIsInstance(answer, shapes.FreezeAnswer)

    def test_a_dollar_in_a_command_reaches_the_stand_in_as_given(self):
        world, _ = a_world()
        child = world.means.start_process(self.scope_command(OPTION), {})
        self.assertEqual(child.argv[-1], "$$")


if __name__ == "__main__":
    unittest.main()
