"""Prepared tests for request state, cleanup and host-rendered bindings."""
from types import SimpleNamespace
import unittest
from ai.intents.models import Intent
from ai.tools.composition import SequenceStep, ResultBinding
from ai.tools.composition_session import CompositionSession
from ai.tools.models import ToolResult


class CompositionSessionTests(unittest.TestCase):
    def session(self):
        session = CompositionSession()
        self.addCleanup(session.close)
        return session

    def test_rendered_response_can_be_bound_without_changing_tool_identity(self):
        session = self.session()
        session.steps = (SequenceStep("read"), SequenceStep("save", bindings={"content": ResultBinding(0, ("$response",))}))
        session.observe(SimpleNamespace(tool_result=ToolResult(True, {"text": "raw"}), response_text="A readable summary."))
        save = Intent("save", "Save", input_schema={"type": "object", "required": ["content"],
                    "properties": {"content": {"type": "string"}}})
        arguments = session.resolve_arguments(lambda name: save)
        self.assertEqual(arguments, {"content": "A readable summary."})
        self.assertEqual(session.steps[1].tool, "save")

    def test_clarification_cannot_replace_fields_not_requested(self):
        session = self.session()
        session.arguments = {"path": "fixed.txt"}
        session.missing = ("content",)
        with self.assertRaises(ValueError):
            session.supply('{"path":"another.txt","content":"text"}')
        self.assertEqual(session.arguments, {"path": "fixed.txt"})
        session.supply("hello")
        self.assertEqual(session.arguments, {"path": "fixed.txt", "content": "hello"})

    def test_expiry_clears_paused_result_and_argument_state(self):
        session = self.session()
        session.waiting = "approval"
        session.results = [{"private": "value"}]
        session.responses = ["private response"]
        session.arguments = {"path": "pending"}
        session._expire()
        self.assertTrue(session.event.is_set())
        self.assertEqual(session.results, [])
        self.assertEqual(session.responses, [])
        self.assertIsNone(session.arguments)

    def test_partial_summary_names_completed_and_remaining_tools(self):
        session = self.session()
        session.steps = (SequenceStep("read"), SequenceStep("save"))
        session.completed = ["read"]
        session.index = 1
        summary = session.summary("Save was denied.")
        self.assertIn("Completed tools: read", summary)
        self.assertIn("Remaining tools: save", summary)
        self.assertTrue(session.closed)

    def test_empty_file_search_stops_before_read_with_useful_feedback(self):
        session = self.session()
        session.steps = (SequenceStep('search'), SequenceStep('read'))
        reply = SimpleNamespace(tool_result=ToolResult(True, {'structuredContent': {
            'kind': 'filesystem_search', 'matches': [], 'partial': False}}), response_text='No matches.')
        summary = session.observe(reply)
        self.assertIn('No matching file', summary)
        self.assertEqual(session.completed, ['search'])
        self.assertTrue(session.closed)

    def test_ambiguous_file_search_never_picks_first_match(self):
        session = self.session()
        session.steps = (SequenceStep('search'), SequenceStep('read'))
        reply = SimpleNamespace(tool_result=ToolResult(True, {'structuredContent': {
            'kind': 'filesystem_search', 'matches': [{'path': 'one'}, {'path': 'two'}]}}), response_text='Two matches.')
        self.assertIn('ambiguous', session.observe(reply))
        self.assertEqual(session.index, 1)
        self.assertTrue(session.closed)

    def test_directory_listing_binds_only_observed_named_file_under_host_root(self):
        from pathlib import Path
        session = self.session()
        session.original_message = 'Find the Coda Validation Report in the reports folder, read it and summarise it'
        session.steps = (SequenceStep('list'), SequenceStep('read', bindings={'path': ResultBinding(0, ('$file',))}))
        root = str(Path.cwd())
        outcome = ToolResult(True, {'structuredContent': {'kind': 'directory_listing', 'entries': [
            {'name': 'coda-validation-report.txt', 'type': 'file'}, {'name': 'other.txt', 'type': 'file'}]}},
            host_context={'tool': 'list_directory', 'arguments': {'path': root}})
        self.assertIsNone(session.observe(SimpleNamespace(tool_result=outcome, response_text='Two files.')))
        intent = Intent('read', 'Read', input_schema={'type': 'object', 'properties': {'path': {'type': 'string'}}})
        self.assertEqual(session.resolve_arguments(lambda name: intent)['path'], str(Path(root) / 'coda-validation-report.txt'))

    def test_listing_cannot_supply_its_own_root_or_traversal_path(self):
        from pathlib import Path
        from ai.tools.composition_session import _listing_binding_data
        for name in ('../outside.txt', 'C:\\outside.txt', '/outside.txt'):
            outcome = ToolResult(True, {'structuredContent': {'kind': 'directory_listing', 'entries': [
                {'name': name, 'type': 'file'}]}}, host_context={'tool': 'list_directory', 'arguments': {'path': str(Path.cwd())}})
            with self.subTest(name=name), self.assertRaises(ValueError):
                _listing_binding_data(outcome, 'read a file')
        outcome = ToolResult(True, {'structuredContent': {'kind': 'directory_listing', 'entries': []}, 'path': str(Path.cwd())})
        with self.assertRaises(ValueError):
            _listing_binding_data(outcome, 'read a file')

    def test_intermediate_summary_does_not_receive_future_save_instruction(self):
        session = self.session()
        session.original_message = 'Research trial results and save a summary to private-destination.txt'
        session.steps = (SequenceStep('research'), SequenceStep('save', bindings={
            'content': ResultBinding(0, ('$response',))}))
        question = session.interpretation_question()
        self.assertIn('Research trial results', question)
        self.assertNotIn('private-destination.txt', question)
        self.assertNotIn('save a summary', question)
        session.index = 1
        self.assertEqual(session.interpretation_question(), session.original_message)
