"""Manual checks for request-wide bounds; no tools are executed."""
import unittest
from threading import Event
from ai.tools.execution_budget import BudgetExceeded, ExecutionBudget, ExecutionLimits
from ai.tools.validation import MissingArguments, compile_input_schema, validate_arguments


class ExecutionBudgetTests(unittest.TestCase):
    def test_steps_and_output_are_cumulative(self):
        budget = ExecutionBudget(ExecutionLimits(max_steps=1, max_output_chars=4))
        budget.begin_step()
        with self.assertRaises(BudgetExceeded):
            budget.begin_step()
        self.assertEqual(budget.retain("abc"), "abc")
        with self.assertRaises(BudgetExceeded):
            budget.retain("de")
        self.assertEqual(budget.output_chars, 3)

    def test_deadline_and_cancellation_stop_work(self):
        now = [0]
        event = Event()
        budget = ExecutionBudget(ExecutionLimits(max_seconds=2), clock=lambda: now[0], cancel_event=event)
        now[0] = 2
        with self.assertRaises(BudgetExceeded):
            budget.begin_step()
        now[0] = 0
        event.set()
        with self.assertRaises(BudgetExceeded):
            budget.retain("hello")

    def test_retry_requires_explicit_safe_known_outcome(self):
        budget = ExecutionBudget()
        for fields in ({}, {"safe_read": True},
                       {"safe_read": True, "outcome_known": True, "error_code": "permission_denied"},
                       {"safe_read": True, "outcome_known": True, "error_code": "timeout"}):
            self.assertFalse(budget.reserve_retry(**fields))
        self.assertTrue(budget.reserve_retry(safe_read=True, outcome_known=True, error_code="connection_error"))
        self.assertFalse(budget.reserve_retry(safe_read=True, outcome_known=True, error_code="connection_error"))

    def test_repeated_failures_stop_even_safe_retries(self):
        budget = ExecutionBudget()
        budget.record_failure()
        budget.record_failure()
        with self.assertRaises(BudgetExceeded):
            budget.reserve_retry(safe_read=True, outcome_known=True, error_code="connection_error")

    def test_invalid_limits_fail_closed(self):
        for values in ({"max_steps": True}, {"max_seconds": float("nan")},
                       {"max_retries": -1}, {"max_output_chars": 0}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                ExecutionLimits(**values)

    def test_missing_fields_are_distinct_from_invalid_supplied_values(self):
        validator = compile_input_schema({"type": "object", "required": ["path"],
                                          "properties": {"path": {"type": "string"}},
                                          "additionalProperties": False})
        with self.assertRaises(MissingArguments) as missing:
            validate_arguments(validator, {})
        self.assertEqual(missing.exception.fields, ("path",))
        with self.assertRaises(ValueError) as invalid:
            validate_arguments(validator, {"path": 5})
        self.assertNotIsInstance(invalid.exception, MissingArguments)
