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

    def test_selection_and_planning_request_json_mode_without_replay(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from ai.tools.composition_plan import plan_request
        from ai.tools.execution_budget import ExecutionBudget
        generate = Mock(side_effect=[('{"tools":["echo"]}', None),
                                    ('{"steps":[{"tool":"echo","arguments":{},"bindings":{}}]}', None)])
        provider = SimpleNamespace(generate_with_metadata=generate)
        with patch('ai.tools.composition_plan._get_local_classifier_provider', return_value=('llamacpp', provider)):
            steps = plan_request('echo hello', [Intent('echo', 'Echo')], ExecutionBudget(), None)
        self.assertEqual(steps[0].tool, 'echo')
        self.assertEqual(generate.call_count, 2)
        self.assertIsNotNone(generate.call_args.kwargs['options'].response_schema)
        self.assertTrue(generate.call_args.kwargs['options'].json_output)
        self.assertFalse(generate.call_args.kwargs['options'].thinking)

    def test_selected_schema_is_supplied_before_final_argument_plan(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from ai.tools.composition_plan import plan_request
        from ai.tools.execution_budget import ExecutionBudget
        generate = Mock(side_effect=[('{"tools":["search"]}', None),
                                    ('{"steps":[{"tool":"search","arguments":{"path":"the live validation folder"},"bindings":{}}]}', None)])
        intent = Intent('search', 'Search', input_schema={"type":"object","properties":{"path":{"type":"string"}}})
        with patch('ai.tools.composition_plan._get_local_classifier_provider', return_value=(
                'llamacpp', SimpleNamespace(generate_with_metadata=generate))):
            steps = plan_request('find the report', [intent], ExecutionBudget(), None)
        self.assertEqual(generate.call_count, 2)
        first = json.loads(generate.call_args_list[0].args[0][1]['content'])
        second = json.loads(generate.call_args_list[1].args[0][1]['content'])
        self.assertNotIn('input_schema', first['tools'][0])
        self.assertEqual(second['selected_tools'][0]['input_schema'], intent.input_schema)
        self.assertEqual(steps[0].arguments['path'], 'the live validation folder')

    def test_tool_selection_rejects_unknown_names_before_argument_planning(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from ai.tools.composition_plan import plan_request
        from ai.tools.execution_budget import ExecutionBudget
        generate = Mock(return_value=('{"tools":["invented"]}', None))
        with patch('ai.tools.composition_plan._get_local_classifier_provider', return_value=(
                'llamacpp', SimpleNamespace(generate_with_metadata=generate))):
            with self.assertRaises(ValueError):
                plan_request('find a report', [Intent('search', 'Search')], ExecutionBudget(), None)
        generate.assert_called_once()

    def test_literal_and_bound_path_remain_mutually_exclusive(self):
        value = {"steps": [{"tool": "search"}, {"tool": "read", "arguments": {"path": "invented.txt"},
                 "bindings": {"path": {"step": 0, "path": ["$file"]}}}]}
        with self.assertRaisesRegex(ValueError, 'Invalid result binding'):
            parse_plan(json.dumps(value), {'search', 'read'}, 4)

    def test_research_save_cannot_degrade_to_writing_invented_content(self):
        from ai.tools.composition_plan import validate_requested_workflow
        from ai.tools.composition import SequenceStep, ResultBinding
        with self.assertRaises(ValueError):
            validate_requested_workflow('Research a trial and save a summary', (
                SequenceStep('mcp.files.create_file', {'path': '/summary.txt', 'content': 'Invented result'}),))
        steps = (SequenceStep('mcp.research.lookup'), SequenceStep('mcp.files.create_file',
                 {'path': '/summary.txt'}, {'content': ResultBinding(0, ('$response',))}))
        self.assertEqual(validate_requested_workflow('Research a trial and save a summary', steps), steps)
