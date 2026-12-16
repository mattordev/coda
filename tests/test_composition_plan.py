"""Prepared planner-boundary checks; no models or servers are launched."""
import json
import unittest
from ai.tools.composition_plan import parse_plan
from ai.intents.candidates import shortlist
from ai.intents.models import Intent
from ai.intents.registry import IntentRegistry


class CompositionPlanTests(unittest.TestCase):
    def test_only_earlier_result_bindings_are_accepted(self):
        text = json.dumps({"steps": [{"tool": "echo", "arguments": {}},
            {"tool": "echo", "bindings": {"value": {"step": 0, "path": ["text"]}}}]})
        steps = parse_plan(text, {"echo"}, 3)
        self.assertEqual(steps[1].bindings["value"].step, 0)
        with self.assertRaises(ValueError):
            parse_plan(text, {"different"}, 3)
        with self.assertRaises(ValueError):
            parse_plan(text, {"echo"}, 1)

    def test_unknown_authority_fields_and_future_binding_are_rejected(self):
        for row in ({"tool": "echo", "approved": True},
                    {"tool": "echo", "bindings": {"value": {"step": 0, "path": []}}}):
            with self.subTest(row=row), self.assertRaises(ValueError):
                parse_plan(json.dumps({"steps": [row]}), {"echo"}, 3)

    def test_shortlist_has_hard_bound_and_refuses_cutoff_ties(self):
        registry = IntentRegistry()
        for number in range(40):
            registry.register(Intent(f"tool{number}", "Read a value"))
        with self.assertRaises(ValueError):
            shortlist("read", registry)
        chosen = shortlist("tool7", registry)
        self.assertEqual([intent.name for intent in chosen.all()], ["tool7"])

    def test_planning_requests_json_mode_once_and_retains_host_validation(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from ai.tools.composition_plan import plan_request
        from ai.tools.execution_budget import ExecutionBudget
        generate = Mock(return_value=('{"steps":[{"tool":"echo","arguments":{}}]}', None))
        provider = SimpleNamespace(generate_with_metadata=generate)
        with patch('ai.tools.composition_plan._get_local_classifier_provider', return_value=('llamacpp', provider)):
            steps = plan_request('echo hello', [Intent('echo', 'Echo')], ExecutionBudget(), None)
        self.assertEqual(steps[0].tool, 'echo')
        generate.assert_called_once()
        self.assertTrue(generate.call_args.kwargs['options'].json_output)
        self.assertFalse(generate.call_args.kwargs['options'].thinking)
