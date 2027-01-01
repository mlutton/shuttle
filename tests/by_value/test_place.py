"""By value: the place's decisions, as functions of plain data.

What looking at the place found and what to make of it (the refusals, in their order), the
environment every git call is given, the freeze's command, and what the freeze's answer means.
Nothing here runs git or a process.
"""

import json
import unittest

from shuttle.core import boundary, fixed, place
from shuttle.core import decisions as core
from shuttle.core.shapes import FreezeAnswer
from shuttle.world import boundary as world_boundary

# Names that break careless code (the full table is looped, with the real filesystem, by the
# contract cases in tests/rehearsal/contract.py): what these tests need is that a name never
# reaches a line of text raw and is never changed on its way into the freeze's command.
AWKWARD = (
    "a b",
    "line\nbreak",
    "cr\rx",
    "tab\there",
    "-leading-dash",
    "$HOME",
    "${X}",
    "$$",
    "50%h",
    "back\\slash",
    "```",
    "bad\udcffname",
    "\u202eright-to-left",
)


def one_line(text):
    return len(text.splitlines()) <= 1 and all(c.isprintable() for c in text)


# The scope tool's own option, written out and not read from the code under test.
OPTION = "--expand-environment=no"

COMMIT = "a" * 40
OTHER = "b" * 40
GOOD = f"commit {OTHER}\nadded 3\nchanged 2\ndeleted 1\ndone\n".encode()


def facts(**changes):
    found = {
        "exists": True,
        "is_checkout": True,
        "head": COMMIT,
        "unclean": [],
        "nested": [],
        "filtered": [],
        "attributes_missing": [],
        "submodule_entries": [],
        "tracked_paths": [],
        "at": "/p",
        "git_link": False,
        "git_folders": ["/repo/.git/worktrees/p", "/repo/.git"],
    }
    found.update(changes)
    return found


class TheEnvironmentOfEveryGitCall(unittest.TestCase):
    def test_a_git_call_fetches_nothing_and_may_use_no_transport(self):
        kept = {"git_dir": "/r/.git/worktrees/p", "common_dir": "/r/.git", "work_tree": "/p"}
        for path in ("/bin", None):
            for repository in (None, kept):
                with self.subTest(path=path, repository=repository):
                    env = place.git_environment(path, repository)
                    self.assertEqual(env.get("GIT_NO_LAZY_FETCH"), "1")
                    self.assertEqual(env.get("GIT_ALLOW_PROTOCOL"), "")

    def test_it_holds_path_and_what_makes_the_call_independent_of_the_callers_git(self):
        env = place.git_environment("/bin")
        self.assertEqual(env["PATH"], "/bin")
        for name in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"):
            self.assertEqual(env[name], "/dev/null")
        self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")  # nothing is ever asked
        self.assertEqual(env["GIT_OPTIONAL_LOCKS"], "0")  # looking never rewrites the index

    def test_a_recorded_repository_is_named_to_git_and_nothing_else_is_added(self):
        kept = {"git_dir": "/r/.git/worktrees/p", "common_dir": "/r/.git", "work_tree": "/p"}
        plain, told = place.git_environment("/bin"), place.git_environment("/bin", kept)
        self.assertEqual(
            {name: value for name, value in told.items() if name not in plain},
            {
                "GIT_DIR": "/r/.git/worktrees/p",
                "GIT_COMMON_DIR": "/r/.git",
                "GIT_WORK_TREE": "/p",
            },
        )

    def test_it_overrides_the_places_own_settings_for_hooks_signing_and_the_ignore_file(self):
        env = place.git_environment("/bin")
        count = int(env["GIT_CONFIG_COUNT"])
        settings = {env[f"GIT_CONFIG_KEY_{n}"]: env[f"GIT_CONFIG_VALUE_{n}"] for n in range(count)}
        self.assertEqual(len(settings), count)
        self.assertEqual(settings["core.hooksPath"], "/dev/null")
        self.assertEqual(settings["commit.gpgsign"], "false")
        self.assertEqual(settings["tag.gpgsign"], "false")
        self.assertEqual(settings["core.excludesFile"], "/dev/null")
        self.assertEqual(settings["core.fsmonitor"], "false")
        self.assertEqual(settings["core.autocrlf"], "false")

    def test_the_author_and_the_committer_are_one_neutral_identity_with_a_fixed_date(self):
        env = place.git_environment("/bin")
        for who in ("AUTHOR", "COMMITTER"):
            self.assertEqual(env[f"GIT_{who}_NAME"], "Shuttle")
            self.assertEqual(env[f"GIT_{who}_EMAIL"], "")
            self.assertEqual(env[f"GIT_{who}_DATE"], env["GIT_AUTHOR_DATE"])

    def test_no_path_leaves_none_in_and_nothing_else_of_the_callers_is_ever_added(self):
        env = place.git_environment(None)
        self.assertNotIn("PATH", env)
        allowed = {"GIT_", "LC_ALL"}
        self.assertEqual([k for k in env if not any(k.startswith(p) for p in allowed)], [])


class GitShapedFolders(unittest.TestCase):
    def test_head_objects_and_refs_at_the_same_folder(self):
        paths = ["z/HEAD", "z/objects/a", "z/refs/b", "a/HEAD", "a/objects", "a/refs"]
        self.assertEqual(place.git_shaped_folders(paths + paths), ["a", "z"])

    def test_head_and_commondir_at_the_same_folder(self):
        self.assertEqual(place.git_shaped_folders(["f/HEAD", "f/commondir/x"]), ["f"])

    def test_case_is_folded_across_whole_paths(self):
        paths = ["s/HEAD", "S/objects/x", "S/refs/y", "A/b/keep", "a/B/head", "a/b/COMMONDIR"]
        self.assertEqual(place.git_shaped_folders(paths), ["A/b", "s"])

    def test_missing_entries_do_not_make_a_shape(self):
        paths = ["a/HEAD", "a/objects", "b/HEAD", "b/refs", "c/objects", "c/refs"]
        self.assertEqual(place.git_shaped_folders(paths), [])

    def test_the_top_can_be_shaped_too(self):
        self.assertEqual(place.git_shaped_folders(["HEAD", "objects/x", "refs/y"]), [""])

    def test_entries_split_across_folders_do_not_make_a_shape(self):
        self.assertEqual(place.git_shaped_folders(["f/HEAD", "f/g/objects", "f/h/refs"]), [])

    def test_many_paths_and_a_deep_folder(self):
        paths = [f"files/{n}/keep" for n in range(12_000)]
        deep = "/".join(["layer"] * 900)
        paths.extend([f"{deep}/HEAD", f"{deep}/objects", f"{deep}/refs"])
        self.assertEqual(place.git_shaped_folders(paths), [deep])


class TheRefusals(unittest.TestCase):
    def reason(self, where, found):
        refusal = place.check_place(where, found)
        return refusal and (refusal["reason"], refusal["step"])

    def test_a_place_that_can_be_run_on_is_not_refused(self):
        self.assertIsNone(place.check_place("/p", facts()))

    def test_the_refusal_names_the_shaped_folder_or_the_top(self):
        for prefix, shown in (("stored/", "'stored'"), ("", "the top of the place")):
            with self.subTest(prefix=prefix):
                paths = [prefix + name for name in ("HEAD", "objects/item", "refs/item")]
                found = place.check_place("/p", facts(tracked_paths=paths, unclean=["other"]))
                self.assertEqual(found and found["reason"], "place_has_nested_repository")
                self.assertIn(shown, found["problem"])
                self.assertIn("rename or remove", found["problem"])
                self.assertIn("commit", found["problem"])

    def test_incomplete_and_split_shapes_pass_unchanged_behaviour(self):
        for paths in (["f/HEAD", "f/objects"], ["f/HEAD", "f/g/objects", "f/g/refs"]):
            with self.subTest(paths=paths):
                self.assertIsNone(place.check_place("/p", facts(tracked_paths=paths)))

    def test_a_place_that_is_not_given_or_cannot_be_a_path_is_missing(self):
        for where in (None, "", 3, ["/p"], "a\0b"):
            with self.subTest(place=where):
                self.assertEqual(self.reason(where, facts()), ("place_missing", "input_check"))
        self.assertEqual(self.reason("/p", None), ("place_missing", "input_check"))

    def test_a_folder_that_is_not_there_is_missing(self):
        self.assertEqual(
            self.reason("/p", facts(exists=False, is_checkout=False, head=None)),
            ("place_missing", "input_check"),
        )

    def test_a_folder_that_is_not_the_top_of_a_checkout_is_not_a_git_checkout(self):
        self.assertEqual(
            self.reason("/p", facts(is_checkout=False, head=None)),
            ("place_not_a_git_checkout", "input_check"),
        )

    def test_a_checkout_with_no_commit_has_nothing_to_fingerprint_and_is_not_a_git_checkout(self):
        self.assertEqual(
            self.reason("/p", facts(head=None)), ("place_not_a_git_checkout", "input_check")
        )

    def test_a_checkout_whose_git_folders_git_cannot_name_is_not_a_git_checkout(self):
        self.assertEqual(
            self.reason("/p", facts(git_folders=[])), ("place_not_a_git_checkout", "input_check")
        )

    # (the place's `.git` is a link, its git folders, whether the repository could be moved)
    REPOSITORIES = (
        ("a .git link, to anything", True, [], True),
        ("a plain checkout", False, ["/p/.git"], False),
        ("a linked working copy", False, ["/repo/.git/worktrees/p", "/repo/.git"], False),
        ("a git folder kept outside the place", False, ["/elsewhere/p.git"], False),
        ("a git folder under .git", False, ["/p/.git/modules/x"], False),
        ("a git folder in the place", False, ["/p/kept.git"], True),
        ("a git folder that is the place itself", False, ["/p"], True),
        ("a git folder whose name only begins like .git", False, ["/p/.gitkept"], True),
        ("a shared folder in the place", False, ["/repo/.git/worktrees/p", "/p/kept"], True),
        ("a folder beside the place", False, ["/p-kept.git"], False),
    )

    def test_a_repository_that_could_be_moved_from_inside_the_place_is_refused_and_no_other(self):
        for label, link, folders, movable in self.REPOSITORIES:
            with self.subTest(label):
                self.assertEqual(place.movable_repository("/p", link, folders), movable)
                found = facts(git_link=link, git_folders=folders or ["/repo/.git"])
                self.assertEqual(
                    self.reason("/p", found),
                    ("place_not_a_git_checkout", "input_check") if movable else None,
                )

    def test_the_line_for_a_movable_repository_says_what_to_make_instead(self):
        refusal = place.check_place("/p", facts(head=None, git_link=True, git_folders=[]))
        self.assertIn("git worktree add", refusal["problem"])
        self.assertIn(".git that is a link", refusal["problem"])

    def test_uncommitted_or_new_files_refuse_the_place(self):
        self.assertEqual(
            self.reason("/p", facts(unclean=["a.txt"])),
            ("place_has_uncommitted_changes", "input_check"),
        )

    def test_a_filter_attribute_refuses_the_place_naming_a_path_before_anything_else(self):
        found = facts(filtered=["data.big", "x.big"], unclean=["a"], nested=["inner"])
        self.assertEqual(self.reason("/p", found), ("place_has_filter_attribute", "input_check"))
        refusal = place.check_place("/p", found)
        self.assertIn("filter drivers are not supported", refusal["problem"])
        self.assertIn("'data.big'", refusal["problem"])

    def test_an_attribute_file_git_cannot_read_refuses_the_place_naming_it(self):
        found = facts(attributes_missing=["sub/.gitattributes"])
        self.assertEqual(self.reason("/p", found), ("place_attributes_not_readable", "input_check"))
        problem = place.check_place("/p", found)["problem"]
        self.assertIn("'sub/.gitattributes'", problem)
        self.assertIn("was not run on", problem)
        self.assertIn("could not be established", problem)

    def test_it_comes_after_a_filter_attribute_and_before_every_other_refusal_of_the_files(self):
        missing = {"attributes_missing": [".gitattributes"]}
        after = facts(**missing, filtered=["data.big"])
        self.assertEqual(self.reason("/p", after), ("place_has_filter_attribute", "input_check"))
        before = facts(**missing, submodule_entries=["dep"], nested=["inner"], unclean=["a"])
        self.assertEqual(
            self.reason("/p", before), ("place_attributes_not_readable", "input_check")
        )

    def test_four_attribute_files_show_three_and_say_one_more(self):
        found = facts(attributes_missing=[f"d{n}/.gitattributes" for n in range(4)])
        problem = place.check_place("/p", found)
        self.assertIsNotNone(problem)
        self.assertIn("'d2/.gitattributes' and 1 more", problem["problem"])
        self.assertNotIn("d3/", problem["problem"])

    def test_a_submodule_entry_refuses_the_place_naming_its_path_before_nested_and_unclean(self):
        found = facts(submodule_entries=["lib/dep"], unclean=["a"], nested=["inner"])
        self.assertEqual(self.reason("/p", found), ("place_has_nested_repository", "input_check"))
        refusal = place.check_place("/p", found)
        self.assertIn("submodule entry at 'lib/dep'", refusal["problem"])
        self.assertIn("remove the entry from the index", refusal["problem"])

    def test_a_filter_attribute_is_named_before_a_submodule_entry_unchanged_behaviour(self):
        found = facts(filtered=["data.big"], submodule_entries=["lib/dep"])
        self.assertEqual(self.reason("/p", found), ("place_has_filter_attribute", "input_check"))

    def test_a_document_with_no_place_says_the_place_is_missing_from_it_not_none(self):
        refusal = place.check_place(None, None)
        self.assertEqual(refusal["reason"], "place_missing")
        self.assertNotIn("None", refusal["problem"])
        self.assertIn("no place", refusal["problem"])

    def test_a_nested_repository_is_named_before_the_new_file_git_says_it_is(self):
        found = facts(unclean=["inner/"], nested=["inner"])
        self.assertEqual(self.reason("/p", found), ("place_has_nested_repository", "input_check"))

    def test_every_reason_it_gives_is_one_the_fixed_list_allows_for_that_step(self):
        for found in (
            facts(exists=False),
            facts(is_checkout=False),
            facts(nested=["x"]),
            facts(filtered=["x"]),
            facts(submodule_entries=["x"]),
            facts(unclean=["x"]),
            facts(attributes_missing=["x"]),
        ):
            given = self.reason("/p", found)
            self.assertIsNotNone(given)
            reason, step = given
            self.assertIn(reason, fixed.REASONS_BY_ENDING["could_not_start"])
            self.assertIn(step, fixed.STEPS_FOR_REASON[reason])

    def test_the_problem_names_every_awkward_name_on_one_line_and_never_pastes_it_raw(self):
        for name in AWKWARD:
            for found in (
                facts(unclean=[name]),
                facts(nested=[name]),
                facts(submodule_entries=[name]),
                facts(attributes_missing=[name]),
            ):
                with self.subTest(name):
                    refusal = place.check_place(name, found)
                    self.assertTrue(refusal)
                    self.assertTrue(one_line(refusal["problem"]), refusal["problem"])

    def test_a_long_list_is_shortened_and_says_how_many_more(self):
        refusal = place.check_place("/p", facts(unclean=[f"f{n}" for n in range(10)]))
        self.assertIn("and 7 more", refusal["problem"])
        self.assertNotIn("f9", refusal["problem"])


class TheOpeningResult(unittest.TestCase):
    def test_a_clean_place_gives_its_own_commit_as_the_fingerprint(self):
        self.assertEqual(
            place.opening_result(None, facts(), 0.5),
            {"ok": True, "fingerprint": COMMIT, "duration_seconds": 0.5},
        )

    def test_a_refused_place_gives_no_fingerprint_and_fails(self):
        refusal = place.check_place("/p", facts(unclean=["x"]))
        self.assertEqual(
            place.opening_result(refusal, facts(unclean=["x"]), 0.5),
            {"ok": False, "duration_seconds": 0.5},
        )


class TheFreezeCommand(unittest.TestCase):
    def argv(self, where="/p", opening=COMMIT):
        return place.freeze_argv("scope-1", 2.5, where, opening, "req-1", "t-1", 1)

    @staticmethod
    def inside(argv):
        return argv[argv.index("--") + 1 :]

    def test_it_runs_in_a_scope_of_its_own_with_the_limit_on_the_scope(self):
        argv = self.argv()
        self.assertEqual(
            argv[:5], ["systemd-run", "--user", "--scope", "--quiet", "--unit=scope-1"]
        )
        self.assertEqual(argv[5], OPTION)
        self.assertIn("RuntimeMaxSec=2500000us", argv)
        self.assertEqual(argv, boundary.scoped_argv("scope-1", 2.5, self.inside(argv)))

    def test_the_place_the_commit_the_reference_and_the_message_are_arguments_not_script_text(self):
        inside = self.inside(self.argv())
        self.assertEqual(inside[:4], ["sh", "-c", place.FREEZE_SCRIPT, "sh"])
        self.assertEqual(inside[4:6], ["/p", COMMIT])
        self.assertEqual(inside[6], "refs/shuttle/freeze/req-1")
        self.assertIn("req-1", inside[7])
        self.assertEqual(inside[8], "python3")
        self.assertEqual(len(inside), 9)

    def test_the_message_holds_the_request_id_the_thread_and_the_round_in_a_fixed_form(self):
        self.assertEqual(
            place.freeze_message("req-1", "thread-9", 3),
            "shuttle: the files of the place at the end of a request\n"
            'request: "req-1"\nthread: "thread-9"\nround: 3',
        )
        self.assertEqual(self.inside(self.argv())[7], place.freeze_message("req-1", "t-1", 1))

    def test_a_value_cannot_add_a_line_or_a_field_to_the_message(self):
        for thread in ("a\nround: 99", 'a"\nrequest: "x', "a\r\nb", "line\u2028break", "\x00", "é"):
            with self.subTest(thread):
                lines = place.freeze_message("req-1", thread, 1).split("\n")
                self.assertEqual(len(lines), 4)
                self.assertEqual(
                    [line.partition(":")[0] for line in lines[1:]], ["request", "thread", "round"]
                )
                self.assertEqual(json.loads(lines[2].partition(": ")[2]), thread)

    def test_a_place_with_awkward_characters_arrives_whole(self):
        for where in (*AWKWARD, "/a b/$HOME", "/$$x", "/${X}%h%n\\", "/-rf", "/new\nline"):
            with self.subTest(where):
                self.assertEqual(self.inside(self.argv(where=where))[4], where)

    def test_a_dollar_in_the_place_is_left_as_it_is_for_the_scope_tool_which_is_told_not_to_expand(
        self,
    ):
        argv = self.argv(where="/p$HOME")
        self.assertIn("/p$HOME", argv)
        self.assertNotIn("/p$$HOME", argv)

    def test_an_opening_that_is_not_a_commit_id_is_refused_so_it_can_never_read_as_an_option(self):
        for opening in (
            "",
            "--upload-pack=x",
            "-n",
            COMMIT.upper(),
            "a" * 39,
            "a" * 41,
            "HEAD",
            COMMIT + "\n",
        ):
            with self.subTest(opening=opening), self.assertRaises(ValueError):
                self.argv(opening=opening)
        self.assertTrue(self.argv(opening="c" * 64))  # a SHA-256 repository

    def test_the_script_makes_no_commit_the_places_own_history_could_move(self):
        script = place.FREEZE_SCRIPT
        for word in ("commit-tree", "update-ref", "GIT_INDEX_FILE", "read-tree", "add -A"):
            self.assertIn(word, script)
        for word in ("git commit ", "checkout", "reset", "stash", "git push", "git config"):
            self.assertNotIn(word, script)

    def test_the_script_takes_the_variables_that_reach_the_users_systemd_out_of_git_s_environment(
        self,
    ):
        self.assertTrue(place.FREEZE_SCRIPT.startswith("unset " + " ".join(boundary.BUS_VARIABLES)))


# Arguments the scope tool would change if it were left to expand them, and two it never touches.
SCOPE_TOOL_ARGUMENTS = ("$", "${X}", "$$", "$HOME", "%h", "back\\slash")


class TheScopeToolIsToldNotToExpand(unittest.TestCase):
    REACH: boundary.Reach = {
        "place": "/p$HOME",
        "area": "/area",
        "home": "/area/home",
        "tmp": "/area/tmp",
        "references": [],
        "visible": [],
        "git_folders": [],
        "place_writable": True,
        "resolver": None,
        "records": "/rec",
        "strict_box": False,
    }

    def assert_told_not_to_expand(self, argv):
        option = OPTION
        self.assertEqual(argv.count(option), 1)
        at, first_dashes = argv.index(option), argv.index("--")
        self.assertLess(at, first_dashes)
        self.assertTrue(argv[at - 1].startswith("--unit="), argv[: at + 1])
        self.assertNotEqual(argv[first_dashes - 1], option)
        return argv[first_dashes + 1 :]

    def test_a_scoped_command_reaches_the_scope_as_given(self):
        given = ["sh", "-c", "script", "sh", *SCOPE_TOOL_ARGUMENTS]
        argv = boundary.scoped_argv("n", 1, given)
        self.assertEqual(self.assert_told_not_to_expand(argv), given)

    def test_a_gate_s_arguments_reach_the_scope_as_given(self):
        argv = boundary.gate_argv("n", 1, ["check", *SCOPE_TOOL_ARGUMENTS], 7)
        inside = self.assert_told_not_to_expand(argv)
        self.assertEqual(inside[:3], ["sh", "-c", boundary.GATE_SCRIPT])
        self.assertEqual(inside[-len(SCOPE_TOOL_ARGUMENTS) - 1 :], ["check", *SCOPE_TOOL_ARGUMENTS])

    def test_the_executor_s_arguments_and_the_place_reach_the_box_as_given(self):
        argv = boundary.launch_argv("n", 1, ["t", *SCOPE_TOOL_ARGUMENTS], [], self.REACH, 3)
        inside = self.assert_told_not_to_expand(argv)
        self.assertEqual(inside[:2], ["setsid", "bwrap"])
        self.assertEqual(inside[inside.index("--chdir") + 1], "/p$HOME")
        self.assertEqual(
            inside[inside.index("--", inside.index("--chdir")) + 1 :], ["t", *SCOPE_TOOL_ARGUMENTS]
        )

    def test_a_box_call_has_sessions_of_its_own_and_the_other_scopes_do_not_ask(self):
        for cap in (None, 1 << 28):
            with self.subTest(cap=cap):
                argv = boundary.launch_argv("n", 1, ["t"], [], self.REACH, 3, cap)
                inside = argv[argv.index("--") + 1 :]
                self.assertEqual(inside[0], "setsid")
                self.assertIn("--new-session", inside[: inside.index("--")])
        for argv in (
            boundary.gate_argv("n", 1, ["check"], 7),
            boundary.scoped_argv("n", 1, ["check"]),
        ):
            self.assertNotIn("setsid", argv)
            self.assertNotIn("--new-session", argv)

    def test_a_capped_launch_carries_the_option_once_and_before_its_properties(self):
        argv = boundary.launch_argv("n", 1, ["t"], [], self.REACH, 3, 1 << 28)
        self.assert_told_not_to_expand(argv)
        self.assertLess(argv.index(OPTION), argv.index("-p"))

    def test_the_freeze_s_place_reaches_the_scope_as_given(self):
        for where in ("/p$HOME", "/p", "/$$", "/${X}%h\\"):
            with self.subTest(where):
                argv = place.freeze_argv("n", 1, where, COMMIT, "req-1", "t-1", 1)
                inside = self.assert_told_not_to_expand(argv)
                self.assertEqual(inside[:4], ["sh", "-c", place.FREEZE_SCRIPT, "sh"])
                self.assertEqual(inside[4], where)

    def test_the_trial_of_the_memory_cap_carries_the_same_text(self):
        self.assertEqual(world_boundary.SCOPE_TOOL_NO_EXPAND, OPTION)
        self.assertEqual(boundary.SCOPE_TOOL_NO_EXPAND, OPTION)

    def test_nothing_in_the_core_doubles_a_dollar(self):
        for given in SCOPE_TOOL_ARGUMENTS:
            argv = boundary.scoped_argv("n", 1, [given])
            self.assertEqual(argv[-1], given)


class TheExecutorsWorkingDirectory(unittest.TestCase):
    @staticmethod
    def argv_for(where):
        reach: boundary.Reach = {
            "place": where,
            "area": "/area",
            "home": "/area/home",
            "tmp": "/area/tmp",
            "references": [],
            "visible": [],
            "git_folders": [],
            "place_writable": True,
            "resolver": None,
            "records": "/rec",
            "strict_box": False,
        }
        return boundary.launch_argv("n", 1, ["t"], [], reach, 3)

    def test_the_executor_starts_in_the_place_before_its_own_command(self):
        inside = self.argv_for("/p")
        at = inside.index("--chdir")
        self.assertEqual(inside[at : at + 2], ["--chdir", "/p"])
        self.assertLess(at, inside.index("--", at))

    def test_a_place_with_awkward_characters_is_one_argument_unchanged(self):
        for where in ("/a b", "/$HOME", "/-x", "/a\nb", "/50%h"):
            with self.subTest(where):
                argv = self.argv_for(where)
                self.assertEqual(argv[argv.index("--chdir") + 1], where)


class WhatTheFreezePrints(unittest.TestCase):
    def test_a_whole_answer_gives_the_commit_and_the_three_counts(self):
        self.assertEqual(place.parse_freeze_output(GOOD), (OTHER, 3, 2, 1))

    def test_anything_that_is_not_exactly_what_the_script_prints_when_done_gives_nothing(self):
        bad = {
            "empty": b"",
            "no done": GOOD.replace(b"done\n", b""),
            "cut short": GOOD[: len(GOOD) // 2],
            "text after done": GOOD + b"more\n",
            "no final newline": GOOD[:-1],
            "a count that is not a number": GOOD.replace(b"added 3", b"added x"),
            "a negative count": GOOD.replace(b"added 3", b"added -3"),
            "a count with a sign": GOOD.replace(b"added 3", b"added +3"),
            "a count that is a digit in another script": GOOD.replace(
                b"added 3", "added ٣".encode()
            ),
            "a count with nothing": GOOD.replace(b"added 3", b"added "),
            "words in another order": GOOD.replace(b"added", b"changed", 1),
            "a commit that is not hex": GOOD.replace(OTHER.encode(), b"z" * 40),
            "a short commit": GOOD.replace(OTHER.encode(), b"b" * 8),
            "a second answer": GOOD + GOOD,
            "bytes that are not text": b"\xff\xfe" + GOOD,
        }
        for label, output in bad.items():
            with self.subTest(label):
                self.assertIsNone(place.parse_freeze_output(output))

    def test_a_count_may_be_padded_the_way_wc_pads_it_on_some_systems(self):
        padded = GOOD.replace(b"added 3", b"added      3")
        self.assertEqual(place.parse_freeze_output(padded), (OTHER, 3, 2, 1))


class TheClosingResult(unittest.TestCase):
    def result(self, answer, why=boundary.ENDED):
        return place.closing_result(answer, why, 0.25)

    def test_a_whole_answer_from_a_scope_seen_to_end_is_the_fingerprint_and_the_counts(self):
        self.assertEqual(
            self.result(FreezeAnswer(0, GOOD)),
            {
                "ok": True,
                "fingerprint": OTHER,
                "files_added": 3,
                "files_changed": 2,
                "files_deleted": 1,
                "duration_seconds": 0.25,
            },
        )

    def test_everything_else_fails_with_no_fingerprint_and_no_counts_and_says_why(self):
        cases = {
            "the command could not be started": (None, boundary.ENDED, "could not be started"),
            "the scope's limit ran out": (FreezeAnswer(-15, b""), boundary.TIMED_OUT, "limit"),
            "the scope was not seen to end": (FreezeAnswer(0, GOOD), boundary.CANNOT_TELL, "scope"),
            "git ended with an error": (FreezeAnswer(128, b""), boundary.ENDED, "status 128"),
            "git ended with an error after it printed a whole answer": (
                FreezeAnswer(1, GOOD),
                boundary.ENDED,
                "status 1",
            ),
            "the answer is not whole": (FreezeAnswer(0, b"commit x\n"), boundary.ENDED, "answer"),
        }
        for label, (answer, why, word) in cases.items():
            with self.subTest(label):
                found = self.result(answer, why)
                self.assertEqual(sorted(found), ["duration_seconds", "ok", "problem"])
                self.assertIs(found["ok"], False)
                self.assertIn(word, found["problem"])
                self.assertIn("opening fingerprint stands", found["problem"])

    def test_a_scope_that_ran_out_of_its_limit_fails_even_when_the_answer_looks_whole(self):
        self.assertIs(self.result(FreezeAnswer(0, GOOD), boundary.TIMED_OUT)["ok"], False)


class WhatTheReceiptSaysOfTheTwoFingerprints(unittest.TestCase):
    ENDED = {"ending": "ended_by_itself", "reason": fixed.NONE, "failed_step": fixed.NONE}

    def execution(self, opening, closing):
        steps = {"opening_fingerprint": opening}
        if closing is not None:
            steps["closing_freeze"] = closing
        receipt = core.build_receipt(
            self.ENDED,
            {
                "receipt_id": "r",
                "request_id": "r-1",
                "execution_version": "1",
                "execution_commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                "program_look": {
                    "returned": True,
                    "found_at": "/usr/bin/tool",
                    "resolves_to": "/usr/bin/tool",
                    "identity": "identity-of-the-tool",
                },
                "host": "h",
                "input_hash": "x",
                "launched": True,
                "started_at": "t",
                "ended_at": "t",
                "executor_duration": 1.0,
                "exit_code": 0,
                "signal": None,
                "executor_driver_observations": None,
                "stand_ins": steps,
                "reason_text": None,
            },
        )
        return receipt["execution"]

    def test_equal_fingerprints_say_the_run_changed_nothing_and_the_counts_are_zero(self):
        saw = self.execution(
            {"ok": True, "fingerprint": COMMIT},
            {
                "ok": True,
                "fingerprint": COMMIT,
                "files_added": 0,
                "files_changed": 0,
                "files_deleted": 0,
            },
        )
        self.assertEqual(saw["changed_nothing"], {"state": "value", "value": True})
        for field in ("files_added", "files_changed", "files_deleted"):
            self.assertEqual(saw[field], {"state": "value", "value": 0})

    def test_different_fingerprints_say_it_changed_something(self):
        saw = self.execution(
            {"ok": True, "fingerprint": COMMIT},
            {
                "ok": True,
                "fingerprint": OTHER,
                "files_added": 1,
                "files_changed": 0,
                "files_deleted": 0,
            },
        )
        self.assertEqual(saw["changed_nothing"], {"state": "value", "value": False})

    def test_a_failed_closing_freeze_cannot_tell_and_never_says_it_changed_something(self):
        saw = self.execution({"ok": True, "fingerprint": COMMIT}, {"ok": False, "problem": "p"})
        for field in (
            "changed_nothing",
            "fingerprint_after",
            "files_added",
            "files_changed",
            "files_deleted",
        ):
            self.assertEqual(saw[field], {"state": "cannot tell", "value": None}, field)
        self.assertEqual(saw["fingerprint_before"], {"state": "value", "value": COMMIT})

    def test_a_run_that_took_no_closing_freeze_has_nothing_to_compare(self):
        saw = self.execution({"ok": True, "fingerprint": COMMIT}, None)
        self.assertEqual(saw["changed_nothing"], {"state": "none", "value": None})
        self.assertEqual(saw["fingerprint_after"], {"state": "none", "value": None})


class WhatTheToolMadeOfCommits(unittest.TestCase):
    """The answer is a function of three facts about the place; nothing the tool printed."""

    # (stop confirmed, tips before, commits beyond them now, state, value)
    TABLE = [
        (True, [COMMIT], 0, "value", False),
        (True, [COMMIT], 1, "value", True),
        (True, [COMMIT, OTHER], 3, "value", True),
        (True, [], 0, "value", False),
        (False, [COMMIT], 0, "cannot tell", None),
        (False, [COMMIT], 2, "cannot tell", None),
        (True, None, 0, "cannot tell", None),
        (True, None, None, "cannot tell", None),
        (True, [COMMIT], None, "cannot tell", None),
        (False, None, None, "cannot tell", None),
    ]

    def test_each_row(self):
        for confirmed, tips, beyond, state, value in self.TABLE:
            with self.subTest(confirmed=confirmed, tips=tips, beyond=beyond):
                self.assertEqual(
                    place.own_commits(confirmed, tips, beyond), {"state": state, "value": value}
                )


class TheCommitShuttleItselfIsAt(unittest.TestCase):
    CLEAN = {
        "top_is_parent": True,
        "tracked": True,
        "head": "a" * 40,
        "marked": False,
        "submodules": False,
        "filtered": False,
        "attributes_missing": False,
        "changed": False,
    }

    def test_is_told_only_for_a_clean_checkout_that_tracks_the_package_below_its_top(self):
        self.assertEqual(place.package_commit(self.CLEAN), "a" * 40)

    def test_is_not_told_when_any_one_fact_is_otherwise(self):
        for name, value in (
            ("top_is_parent", False),
            ("tracked", False),
            ("head", None),
            ("marked", True),
            ("submodules", True),
            ("filtered", True),
            ("attributes_missing", True),
            ("changed", True),
            ("changed", None),
        ):
            with self.subTest(name, value=value):
                self.assertIsNone(place.package_commit({**self.CLEAN, name: value}))


class TheFreezeReference(unittest.TestCase):
    """`check_freeze_reference`: the refusal when the repository already holds the reference."""

    def test_a_reference_that_is_there_is_refused_and_one_that_is_not_passes(self):
        self.assertIsNone(place.check_freeze_reference("r-1", False))
        found = place.check_freeze_reference("r-1", True)
        self.assertIsNotNone(found)
        assert found is not None
        self.assertEqual(
            (found["reason"], found["step"]), ("request_id_branch_exists", "input_check")
        )

    def test_the_problem_names_the_reference_and_the_fix_and_not_a_branch_as_the_thing_refused(
        self,
    ):
        found = place.check_freeze_reference("r-1", True)
        assert found is not None
        self.assertIn("refs/shuttle/freeze/r-1", found["problem"])
        self.assertIn("new request id", found["problem"])
        self.assertNotIn("branch", found["problem"])
        self.assertTrue(one_line(found["problem"]))

    def test_the_script_creates_the_reference_only_if_it_is_absent_and_never_through_a_link(self):
        self.assertIn('update-ref --no-deref "$3" "$commit" ""', place.FREEZE_SCRIPT)


class SettingsForReferenceWrites(unittest.TestCase):
    def test_each_distinct_hook_name_gets_one_pair_after_the_fixed_settings(self):
        without_hooks = getattr(place, "without_hooks", None)
        self.assertTrue(callable(without_hooks))
        given = place.git_environment("/bin")
        before = given.copy()
        names = ["a b", "a.b", "a=b", 'a"b', "a\\b", "a\tb", "a\rb", "", "a\udcffb"]
        count = int(given["GIT_CONFIG_COUNT"])
        expected = {**given, "GIT_CONFIG_COUNT": str(count + len(names))}
        for index, name in enumerate(names, count):
            expected[f"GIT_CONFIG_KEY_{index}"] = f"hook.{name}.enabled"
            expected[f"GIT_CONFIG_VALUE_{index}"] = "false"
        self.assertEqual(without_hooks(given, [*names, names[0], ""]), expected)
        empty = without_hooks(given, [])
        self.assertEqual(empty, before)
        self.assertIsNot(empty, given)
        self.assertEqual(given, before)

    def test_the_time_left_for_hook_listings_is_never_below_zero_seconds(self):
        time_left = getattr(place, "freeze_time_left", None)
        self.assertTrue(callable(time_left))
        for taken, left in ((0, 8), (3, 5), (8, 0), (9, 0)):
            with self.subTest(taken_seconds=taken):
                self.assertEqual(time_left(8, taken), left)


if __name__ == "__main__":
    unittest.main()
