"""Prepared manual checks for sequential execution foundations."""
import unittest
from ai.intents.models import Intent
from ai.tools.composition import ResultBinding, SequenceRunner, SequenceStep
from ai.tools.execution_budget import ExecutionBudget, ExecutionLimits
from ai.tools.models import ToolError, ToolResult


class CompositionTests(unittest.TestCase):
    def runner(self, dispatch, **options):
        intent = Intent("echo", "Echo", input_schema={"type": "object"})
        return SequenceRunner(lambda name: intent if name == "echo" else None,
                              dispatch, ExecutionBudget(options.pop("limits", None)), **options)

    def test_prior_result_is_bound_only_as_validated_argument(self):
        calls = []
        def dispatch(request):
            calls.append(request.arguments)
            return ToolResult(True, {"value": "hello"})
        result = self.runner(dispatch).run([
            SequenceStep("echo"), SequenceStep("echo", bindings={"message": ResultBinding(0, ("value",))})])
        self.assertIsNone(result.stopped_at)
        self.assertEqual(calls, [{}, {"message": "hello"}])

    def test_failure_preserves_completed_work_without_retry(self):
        calls = []
        def dispatch(request):
            calls.append(request)
            return ToolResult(True, {}) if len(calls) == 1 else ToolResult(False, error=ToolError("denied", "Denied"))
        result = self.runner(dispatch).run([SequenceStep("echo")] * 3)
        self.assertEqual(result.completed, ("echo",))
        self.assertEqual(result.stopped_at, 1)
        self.assertEqual(len(calls), 2)

    def test_completed_effect_is_retained_when_output_exceeds_budget(self):
        result = self.runner(lambda request: ToolResult(True, "too long"),
                             limits=ExecutionLimits(max_output_chars=1)).run([SequenceStep("echo")])
        self.assertEqual(result.completed, ("echo",))
        self.assertEqual(result.results, ())
        self.assertIn("output limit", result.reason)

    def test_future_binding_never_dispatches(self):
        calls = []
        result = self.runner(lambda request: calls.append(request)).run([
            SequenceStep("echo", bindings={"value": ResultBinding(1)})])
        self.assertEqual(calls, [])
        self.assertEqual(result.stopped_at, 0)

    def test_file_binding_requires_one_complete_observed_file(self):
        from ai.tools.composition import _bound_value
        payload = {'structuredContent': {'kind': 'filesystem_search', 'matches': [
            {'path': '/observed/report.txt', 'type': 'file'}], 'partial': False}}
        self.assertEqual(_bound_value(ResultBinding(0, ('$file',)), [payload], 1), '/observed/report.txt')
        for changes in ({'matches': []}, {'partial': True}, {'matches': [
                {'path': '/one', 'type': 'file'}, {'path': '/two', 'type': 'file'}]}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                _bound_value(ResultBinding(0, ('$file',)), [
                    {'structuredContent': payload['structuredContent'] | changes}], 1)
