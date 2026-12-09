"""Natural wording remains a proposal until the operator grants approval."""
from datetime import datetime, UTC
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from ai.intents.local_classifier import LocalClassifierStrategy
from ai.intents.router import IntentRouter
from runtime.schedule_store import ScheduleStore
from runtime.schedule_worker import run_due_schedule
from runtime.process_executor import execute_approved_action
from utils import on_command as commands


class ScheduleLanguageTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.policy = root / 'policy.json'
        self.action = {'executable': str(Path(sys.executable).resolve()), 'cwd': str(root),
                       'argv': ['--version'], 'scheduled': True}
        self.write_policy()
        self.enterContext(patch.dict(os.environ, {'CODA_SYSTEM_POLICY': str(self.policy),
                                                 'CODA_SCHEDULE_TIMEZONE': ''}))
        self.reference = datetime(2030, 1, 1, 12, tzinfo=UTC).timestamp()
        self.enterContext(patch('utils.on_command.time.time', return_value=self.reference))
        self.enterContext(patch('runtime.schedule_approval.time', return_value=self.reference))
        self.enterContext(patch.object(commands, '_mcp_catalog', None))
        self.enterContext(patch.object(commands, '_pending_schedule', None))
        self.enterContext(patch.object(commands, '_pending_confirmation', None))
        registry = commands._command_registry({})
        self.enterContext(patch.object(commands, '_intent_registry', registry))
        self.enterContext(patch.object(commands, '_intent_router', IntentRouter(registry)))
        self.enterContext(patch('ai.intents.local_classifier.logger.record_attempt'))
        self.addCleanup(commands.cancel_pending_confirmation)

    def write_policy(self):
        self.policy.write_text(json.dumps({'enabled': True, 'actions': {
            'python-version': self.action,
        }}), encoding='utf-8')

    def store(self):
        return ScheduleStore(self.policy.with_suffix('.schedules.sqlite'))

    def classify(self, fields):
        generate = Mock(return_value=(json.dumps({
            'intent': 'schedule_action', 'confidence': 0.95, 'arguments': fields,
        }), None))
        commands._intent_router = IntentRouter(commands._intent_registry,
            strategies=(LocalClassifierStrategy(generate),))
        return generate

    def test_deterministic_relative_templates_require_one_use_approval_without_a_model(self):
        for message in ('Coda, check python version in five minutes.',
                        'In five minutes, run python-version.'):
            with self.subTest(message=message), patch.object(commands, '_dispatch_intent') as classify:
                result = commands._on_command(message, {})
                self.assertIn('Say confirm', result.speech_text)
                self.assertTrue(result.open_follow_up)
                classify.assert_not_called()
                before = len(self.store().list_tasks())
                self.assertIn('Schedule saved', commands._on_command('confirm', {}).response_text)
                rows = self.store().list_tasks()
                self.assertEqual(len(rows), before + 1)
                self.assertEqual(rows[-1]['due'], self.reference + 300)
                self.assertIn('no action waiting', commands._on_command('confirm', {}).response_text)

    def test_classifier_can_select_native_scheduler_and_extract_literal_arguments(self):
        generate = self.classify({'action': 'python-version', 'when': 'in five minutes'})
        result = commands._on_command('Could you arrange a Python version check in five minutes?', {})
        self.assertIn('Say confirm', result.response_text)
        self.assertEqual(self.store().list_tasks(), [])
        generate.assert_called_once()
        catalogue = json.loads(generate.call_args.args[0][-1]['content'])['available_intents']
        schema = next(intent['input_schema'] for intent in catalogue if intent['name'] == 'schedule_action')
        self.assertEqual(schema['properties']['action']['enum'], ['python-version', None])

    def test_missing_time_clarification_does_not_save_and_preserves_request_reference(self):
        self.classify({'action': 'python-version', 'when': None, 'timezone': None})
        response = commands._on_command('Please schedule the Python version check.', {})
        self.assertIn('When should', response.response_text)
        self.assertEqual(self.store().list_tasks(), [])
        with patch('utils.on_command.time.time', return_value=self.reference + 60):
            result = commands._on_command('in five minutes', {})
        self.assertIn('Say confirm', result.response_text)
        commands._on_command('confirm', {})
        self.assertEqual(self.store().list_tasks()[0]['due'], self.reference + 300)

    def test_absolute_time_clarifies_timezone_and_resolves_tomorrow_on_host(self):
        result = commands._on_command('check python version tomorrow at 9 AM', {})
        self.assertIn('Which timezone', result.response_text)
        self.assertIsNone(commands._pending_confirmation)
        result = commands._on_command('Europe/London', {})
        self.assertIn('2 January 2030', result.speech_text)
        self.assertEqual(self.store().list_tasks(), [])
        commands._on_command('confirm', {})
        self.assertEqual(self.store().list_tasks()[0]['due'],
                         datetime(2030, 1, 2, 9, tzinfo=UTC).timestamp())

    def test_unknown_action_and_invented_time_are_rejected_before_approval(self):
        for fields in ({'action': 'not-approved', 'when': 'in five minutes'},
                       {'action': 'python-version', 'when': '2030-01-02T09:00'}):
            with self.subTest(fields=fields):
                self.classify(fields)
                result = commands._on_command('Could you arrange a Python version check in five minutes?', {})
                self.assertNotIn('Say confirm', result.response_text)
                self.assertIsNone(commands._pending_confirmation)
                self.assertEqual(self.store().list_tasks(), [])

    def test_recurring_or_multistep_requests_cannot_become_one_off_schedules(self):
        for message in ('run python version in five minutes then delete the output',
                        'schedule python version tomorrow at 9 AM every weekday'):
            with self.subTest(message=message):
                result = commands._on_command(message, {})
                self.assertNotIn('Say confirm', result.response_text)
                self.assertIsNone(commands._pending_confirmation)
                self.assertEqual(self.store().list_tasks(), [])

    def test_recurrence_words_in_approved_action_names_do_not_change_one_off_scope(self):
        for name in ('daily-backup', 'nightly_backup', 'save-then-notify'):
            with self.subTest(name=name):
                self.policy.write_text(json.dumps({'enabled': True, 'actions': {name: self.action}}),
                                       encoding='utf-8')
                result = commands._on_command(f'run {name} in five minutes', {})
                self.assertIn('Say confirm', result.response_text)
                self.assertEqual(self.store().list_tasks(), [])
                commands._on_command('cancel', {})
                result = commands._on_command(f'run {name} in five minutes every weekday', {})
                self.assertNotIn('Say confirm', result.response_text)
                self.assertIsNone(commands._pending_confirmation)

    def test_policy_revocation_and_stop_clear_clarification_without_saving(self):
        commands._on_command('check python version tomorrow at 9 AM', {})
        self.action['scheduled'] = False
        self.write_policy()
        result = commands._on_command('UTC', {})
        self.assertNotIn('Say confirm', result.response_text)
        self.assertEqual(self.store().list_tasks(), [])
        self.action['scheduled'] = True
        self.write_policy()
        commands._on_command('check python version tomorrow at 9 AM', {})
        commands.cancel_pending_confirmation()
        self.assertIsNone(commands._pending_schedule)
        self.assertIsNone(commands._pending_confirmation)

    def test_policy_change_between_natural_proposal_and_confirmation_prevents_save(self):
        commands._on_command('run python version in five minutes', {})
        self.action['argv'] = ['-V']
        self.write_policy()
        result = commands._on_command('confirm', {})
        self.assertIn('could not be saved', result.response_text)
        self.assertEqual(self.store().list_tasks(), [])

    def test_colliding_spoken_action_names_clarify_and_exact_id_disambiguates(self):
        self.policy.write_text(json.dumps({'enabled': True, 'actions': {
            'python-version': self.action, 'python_version': self.action,
        }}), encoding='utf-8')
        with patch.object(commands, '_dispatch_intent') as classify:
            result = commands._on_command('run python version in five minutes', {})
        self.assertIn('Which approved action', result.response_text)
        classify.assert_not_called()
        self.assertIsNone(commands._pending_confirmation)
        self.assertEqual(self.store().list_tasks(), [])
        result = commands._on_command('python-version', {})
        self.assertIn('Say confirm', result.response_text)
        commands._on_command('confirm', {})
        self.assertEqual(self.store().list_tasks()[0]['action'], 'python-version')

    def test_model_selection_cannot_override_a_spoken_name_collision(self):
        self.policy.write_text(json.dumps({'enabled': True, 'actions': {
            'python-version': self.action, 'python_version': self.action,
        }}), encoding='utf-8')
        commands._intent_registry = commands._command_registry({})
        self.classify({'action': 'python-version', 'when': 'in five minutes'})
        for message in ('Could you arrange a python version check in five minutes?',
                        'Could you arrange python_version in five minutes?'):
            with self.subTest(message=message):
                result = commands._on_command(message, {})
                self.assertIn('Which approved action', result.response_text)
                self.assertIsNone(commands._pending_confirmation)
                self.assertEqual(self.store().list_tasks(), [])

    def test_cancelled_request_never_leaves_approval_or_clarification(self):
        stop = Event()
        stop.set()
        commands._on_command('check python version tomorrow at 9 AM', {}, cancel_event=stop)
        self.assertIsNone(commands._pending_confirmation)
        self.assertIsNone(commands._pending_schedule)
        self.assertEqual(self.store().list_tasks(), [])

    def test_descriptive_action_wording_reaches_model_instead_of_deterministic_guess(self):
        generate = self.classify({'action': 'python-version', 'when': 'in five minutes'})
        result = commands._on_command('check the installed Python release in five minutes', {})
        self.assertIn('Say confirm', result.response_text)
        generate.assert_called_once()
        self.assertEqual(self.store().list_tasks(), [])

    def test_classifier_abstention_or_malformed_output_does_not_claim_a_saved_schedule(self):
        for response in ('not json', '{"intent":null,"confidence":0}',
                         '{"intent":"schedule_action","confidence":0.9,"arguments":{"action":"python-version","when":"in five minutes","argv":["--help"]}}'):
            with self.subTest(response=response), patch.object(commands, 'route_request') as conversation:
                generate = Mock(return_value=(response, None))
                commands._intent_router = IntentRouter(commands._intent_registry,
                    strategies=(LocalClassifierStrategy(generate),))
                result = commands._on_command('Could you arrange a Python version check in five minutes?', {})
                self.assertNotIn('Schedule saved', result.response_text)
                self.assertIsNone(commands._pending_confirmation)
                self.assertEqual(self.store().list_tasks(), [])
                conversation.assert_not_called()

    def test_missing_classifier_arguments_use_existing_local_schema_extraction(self):
        self.classify(None)
        provider = Mock()
        provider.generate_with_metadata.return_value = (json.dumps({
            'action': 'python-version', 'when': 'in five minutes',
        }), None)
        with patch('ai.tools.arguments._get_local_classifier_provider', return_value=('llamacpp', provider)):
            result = commands._on_command('Could you arrange a Python version check in five minutes?', {})
        self.assertIn('Say confirm', result.response_text)
        provider.generate_with_metadata.assert_called_once()
        self.assertEqual(self.store().list_tasks(), [])

    def test_ambiguous_dst_time_requires_clarification_without_an_approval(self):
        result = commands._on_command('check python version on 2026-10-25T01:30 Europe/London', {})
        self.assertIn('Specify its UTC offset', result.response_text)
        self.assertIsNone(commands._pending_confirmation)
        self.assertEqual(self.store().list_tasks(), [])

    def test_expired_proposal_and_expired_clarification_cannot_create_a_schedule(self):
        with patch('utils.on_command.time.monotonic', return_value=100):
            commands._on_command('run python version in five minutes', {})
        with patch('utils.on_command.time.monotonic', return_value=161):
            self.assertIn('expired', commands._on_command('confirm', {}).response_text)
        with patch('utils.on_command.time.monotonic', return_value=200):
            commands._on_command('check python version tomorrow at 9 AM', {})
        with patch('utils.on_command.time.monotonic', return_value=261), \
             patch.object(commands, '_dispatch_intent', return_value=commands.CommandResult(True)):
            commands._on_command('UTC', {})
        self.assertIsNone(commands._pending_schedule)
        self.assertIsNone(commands._pending_confirmation)
        self.assertEqual(self.store().list_tasks(), [])

    @unittest.skipUnless(sys.platform in ('win32', 'linux'), 'Native approved-process execution')
    def test_confirmed_natural_schedule_runs_real_approved_process_once(self):
        commands._on_command('run python version in five minutes', {})
        self.assertEqual(self.store().list_tasks(), [])
        commands._on_command('confirm', {})
        store = self.store()
        task = store.list_tasks()[0]
        outcomes = []

        def execute(action, secrets):
            result = execute_approved_action(action, secrets, Event())
            outcomes.append(result)
            return result.state

        result = run_due_schedule(store, self.policy, execute, now=task['due'], grace=0)
        self.assertEqual(result['state'], 'completed')
        self.assertEqual(outcomes[0].exit_code, 0)
        self.assertIn('Python ', outcomes[0].stdout.text)
        self.assertIsNone(run_due_schedule(store, self.policy, execute, now=task['due'], grace=0))
        self.assertEqual(len(outcomes), 1)


if __name__ == '__main__':
    unittest.main()
