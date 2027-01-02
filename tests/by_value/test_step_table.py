"""By value: the bindings and the decisions in the step table."""

import unittest

from shuttle.core import decisions, steps
from shuttle.core.steps import _failed_before_launch, bind


class BindSteps(unittest.TestCase):
    def setUp(self):
        self.bind = bind

    def test_missing_names_are_reported(self):
        with self.assertRaises(
            Exception
        ) as caught:  # a KeyError must fail the next line, not escape
            self.bind(("tear_down",), {})
        self.assertIsInstance(caught.exception, ValueError)
        self.assertIn("tear_down", str(caught.exception))

    def test_extra_names_are_reported(self):
        with self.assertRaisesRegex(ValueError, "unknown"):
            self.bind((), {"unknown": self.test_extra_names_are_reported})

    def test_missing_and_extra_names_are_reported_together(self):
        with self.assertRaises(ValueError) as caught:
            self.bind(
                ("tear_down", "deliver"),
                {"extra": self.setUp, "unknown": self.setUp},
            )
        for name in ("tear_down", "deliver", "extra", "unknown"):
            with self.subTest(name=name):
                self.assertIn(name, str(caught.exception))

    def test_bind_returns_pairs_in_step_order_with_the_given_functions(self):
        tear_down = self.test_missing_names_are_reported
        deliver = self.test_extra_names_are_reported
        bound = self.bind(("deliver", "tear_down"), {"tear_down": tear_down, "deliver": deliver})
        self.assertEqual(bound, (("deliver", deliver), ("tear_down", tear_down)))
        self.assertIs(bound[0][1], deliver)
        self.assertIs(bound[1][1], tear_down)


class StepDecisions(unittest.TestCase):
    def test_unchanged_moving_kept_files_after_a_setup_call_or_unstarted_program(self):
        self.assertFalse(
            decisions.step_runs(
                "move_kept_files", {"header_source": {}, "setup": "failed", "setup_call_made": True}
            )
        )
        self.assertFalse(
            decisions.step_runs(
                "move_kept_files",
                {"header_source": {}, "setup": "failed", "launch": "program_not_started"},
            )
        )
        self.assertTrue(
            decisions.step_runs(
                "move_kept_files", {"header_source": {}, "setup": "ok", "setup_call_made": True}
            )
        )

    def test_unchanged_error_facts_are_returned_as_a_copy(self):
        facts = decisions.facts_after_error("deliver")
        self.assertEqual(facts, {"delivery": "failed"})
        facts["delivery"] = "changed"
        self.assertEqual(decisions.facts_after_error("deliver"), {"delivery": "failed"})

    def test_unchanged_failed_step_keys(self):
        for name, failed_step in (
            ("read_and_validate_document", None),
            ("claim_request_id", "id_claim"),
            ("run_input_checks_and_executor_driver_check", "executor_driver_check"),
            ("take_a_pool_slot", "pool"),
            ("run_gates", "gates"),
            ("set_up_run_area", "setup"),
            ("take_opening_fingerprint", "opening_freeze"),
            ("ask_the_setup_call", "setup_call"),
            ("launch_executor", "launch"),
            ("wait_for_the_end", "stop_not_confirmed"),
            ("stop_everything_and_confirm_empty", "stop_not_confirmed"),
            ("take_closing_freeze", "closing_freeze"),
            ("deliver", "delivery"),
            ("observe", None),
            ("not_a_step", None),
        ):
            with self.subTest(name=name):
                self.assertEqual(decisions.failed_step_after_error(name), failed_step)

    def test_unchanged_order_of_the_core_steps(self):
        self.assertEqual(
            steps.names(),
            (
                "read_and_validate_document",
                "sweep_records",
                "claim_request_id",
                "run_input_checks_and_executor_driver_check",
                "take_a_pool_slot",
                "run_gates",
                "set_up_run_area",
                "take_opening_fingerprint",
                "ask_the_setup_call",
                "launch_executor",
                "wait_for_the_end",
                "stop_everything_and_confirm_empty",
                "observe",
                "take_closing_freeze",
                "deliver",
                "ask_the_closing_call",
                "look_at_tool_folders",
                "move_kept_files",
                "tear_down",
                "write_outcome_record",
            ),
        )

    def test_unchanged_facts_that_block_launch(self):
        self.assertFalse(_failed_before_launch({}))
        for facts in (
            {"input_check": "unknown_field"},
            {"executor_driver_check": "tool_not_installed"},
            {"pool": "pool_full"},
            {"gates": "no"},
            {"gates": "failed"},
            {"setup": "failed"},
            {"opening_freeze": "failed"},
            {"setup_call": "failed"},
            {"setup_call": "setup_limit_passed"},
            {"launch": "failed"},
            {"launch": "program_not_started"},
            {"launch": "program_not_confirmed"},
            {"launch": "stopped_before"},
        ):
            with self.subTest(facts=facts):
                self.assertTrue(_failed_before_launch(facts))

    def test_unchanged_confirmation_needs_a_confirmed_stop_and_no_wait_error(self):
        self.assertTrue(decisions.stop_is_confirmed({"stop": "confirmed"}))
        self.assertTrue(decisions.stop_is_confirmed({"stop": "confirmed", "wait": "exited"}))
        self.assertFalse(decisions.stop_is_confirmed({"stop": "confirmed", "wait": "error"}))
        self.assertFalse(decisions.stop_is_confirmed({"stop": "not_confirmed"}))
        self.assertFalse(decisions.stop_is_confirmed({}))


class FailureDecisions(unittest.TestCase):
    def test_default_failure_sentences_and_keys(self):
        self.assertTrue(hasattr(steps, "problem_after_error"))
        for name, expected in (
            (
                "claim_request_id",
                (
                    "id_claim",
                    "the step claim request id failed (OSError); nothing more can be said",
                ),
            ),
            (
                "run_input_checks_and_executor_driver_check",
                (
                    "executor_driver_check",
                    "the step run input checks and executor driver check failed (OSError); "
                    "nothing more can be said",
                ),
            ),
            (
                "take_a_pool_slot",
                (
                    "pool",
                    "the step take a pool slot failed (OSError); nothing more can be said",
                ),
            ),
            (
                "run_gates",
                (
                    "gates",
                    "the step run gates failed (OSError); nothing more can be said",
                ),
            ),
            (
                "set_up_run_area",
                (
                    "setup",
                    "the step set up run area failed (OSError); nothing more can be said",
                ),
            ),
            (
                "take_opening_fingerprint",
                (
                    "opening_freeze",
                    "the step take opening fingerprint failed (OSError); nothing more can be said",
                ),
            ),
            (
                "ask_the_setup_call",
                (
                    "setup_call",
                    "the step ask the setup call failed (OSError); nothing more can be said",
                ),
            ),
            (
                "launch_executor",
                (
                    "launch",
                    "the step launch executor failed (OSError); nothing more can be said",
                ),
            ),
            (
                "wait_for_the_end",
                (
                    "stop_not_confirmed",
                    "the step wait for the end failed (OSError); nothing more can be said",
                ),
            ),
            (
                "stop_everything_and_confirm_empty",
                (
                    "stop_not_confirmed",
                    "the step stop everything and confirm empty failed (OSError); "
                    "nothing more can be said",
                ),
            ),
            (
                "take_closing_freeze",
                (
                    "closing_freeze",
                    "the step take closing freeze failed (OSError); nothing more can be said",
                ),
            ),
            (
                "deliver",
                (
                    "delivery",
                    "the step deliver failed (OSError); nothing more can be said",
                ),
            ),
        ):
            with self.subTest(name=name):
                self.assertEqual(steps.problem_after_error(name, "OSError"), expected)

    def test_document_failure_sentence_goes_to_the_whole_run(self):
        self.assertTrue(hasattr(steps, "problem_after_error"))
        self.assertEqual(
            steps.problem_after_error("read_and_validate_document", "ValueError"),
            (None, "the input document could not be checked (ValueError); nothing was done"),
        )

    def test_steps_without_a_failure_sentence(self):
        self.assertTrue(hasattr(steps, "problem_after_error"))
        for name in ("observe", "sweep_records", "move_kept_files", "tear_down", "not_a_step"):
            with self.subTest(name=name):
                self.assertIsNone(steps.problem_after_error(name, "OSError"))

    def test_handler_names_are_in_run_order(self):
        self.assertTrue(hasattr(steps, "names_with_a_handler"))
        self.assertEqual(
            steps.names_with_a_handler(),
            (
                "read_and_validate_document",
                "run_gates",
                "ask_the_setup_call",
                "stop_everything_and_confirm_empty",
                "move_kept_files",
            ),
        )


class BindHandlers(unittest.TestCase):
    def setUp(self):
        self.assertTrue(hasattr(steps, "bind_handlers"))
        self.handlers = {
            "read_and_validate_document": self.test_missing_handler_is_reported,
            "run_gates": self.test_extra_handler_is_reported,
            "ask_the_setup_call": self.test_missing_and_extra_handlers_are_reported_together,
            "stop_everything_and_confirm_empty": self.test_bind_returns_the_given_handlers,
            "move_kept_files": self.setUp,
        }

    def test_missing_handler_is_reported(self):
        del self.handlers["move_kept_files"]
        with self.assertRaises(Exception) as caught:
            steps.bind_handlers(self.handlers)
        self.assertIsInstance(caught.exception, ValueError)
        self.assertIn("move_kept_files", str(caught.exception))

    def test_extra_handler_is_reported(self):
        self.handlers["observe"] = self.test_extra_handler_is_reported
        with self.assertRaises(Exception) as caught:
            steps.bind_handlers(self.handlers)
        self.assertIsInstance(caught.exception, ValueError)
        self.assertIn("observe", str(caught.exception))

    def test_missing_and_extra_handlers_are_reported_together(self):
        del self.handlers["move_kept_files"]
        self.handlers["observe"] = self.test_missing_and_extra_handlers_are_reported_together
        with self.assertRaises(Exception) as caught:
            steps.bind_handlers(self.handlers)
        self.assertIsInstance(caught.exception, ValueError)
        self.assertIn("move_kept_files", str(caught.exception))
        self.assertIn("observe", str(caught.exception))

    def test_bind_returns_the_given_handlers(self):
        bound = steps.bind_handlers(self.handlers)
        self.assertEqual(bound.keys(), self.handlers.keys())
        for name, handler in self.handlers.items():
            with self.subTest(name=name):
                self.assertIs(bound[name], handler)
