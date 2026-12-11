"""By value, through the whole run on the simulated world: where the place's repository is, is
recorded before any executor, and nothing asks the place for it again.

The world's answer for the git folders changes once the first call is started, as it would if the
place's `.git` were rewritten. Every box still binds the folders named first, and every git call
about the place is told where the repository is.
"""

import importlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
scenes = importlib.import_module("rehearsal.scene")
tcc = importlib.import_module("test_closing_call")

PLACE = scenes.PLACE
FIRST = ["/main/.git/worktrees/place", "/main/.git"]
LATER = ["/other/.git/worktrees/place", "/other/.git"]
TOLD = {"GIT_DIR": FIRST[0], "GIT_COMMON_DIR": FIRST[1], "GIT_WORK_TREE": PLACE}


def run_with_a_moving_repository(world):
    world.places[PLACE]["git_folders"] = FIRST
    world.on_call(
        "processes.start",
        lambda: world.places[PLACE].__setitem__("git_folders", LATER),
        nth=1,
    )
    scenes.run_in(world)
    return world


def bound(argv):
    return [argv[i + 2] for i, part in enumerate(argv) if part == "--ro-bind"]


class TheRecordedRepository(unittest.TestCase):
    def check(self, world, boxes, git_calls):
        self.assertEqual(len(world.started), boxes)
        for argv, *_ in world.started:
            self.assertEqual([f for f in FIRST if f in bound(argv)], FIRST)
            self.assertEqual([f for f in LATER if f in bound(argv)], [])
        for operation, count in git_calls.items():
            calls = world.calls(operation)
            self.assertEqual(len(calls), count, operation)
            for arguments, _ in calls:
                environment = arguments[1]
                self.assertEqual({name: environment.get(name) for name in TOLD}, TOLD, operation)

    def test_a_run_of_one_call(self):
        world = run_with_a_moving_repository(scenes.scene())
        self.check(world, 1, {"git.freeze": 1, "git.ref_tips": 1, "git.commits_beyond": 1})

    def test_a_run_of_three_calls(self):
        world = run_with_a_moving_repository(tcc.asked_thrice(None, None, None, tcc.document()))
        self.check(world, 3, {"git.freeze": 2, "git.ref_tips": 1, "git.commits_beyond": 1})


if __name__ == "__main__":
    unittest.main()
