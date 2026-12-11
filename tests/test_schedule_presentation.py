"""Scheduler speech stays useful while exact inspection data remains visible."""
import json
import os
from pathlib import Path
import sys
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from runtime.schedule_store import ScheduleStore
from utils.on_command import _on_command, cancel_pending_confirmation


class SchedulePresentationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.policy = root / 'policy.json'
        self.policy.write_text(json.dumps({'enabled': True, 'actions': {
            'python-version': {'executable': str(Path(sys.executable).resolve()), 'cwd': str(root),
                               'argv': ['--version'], 'scheduled': True},
        }}), encoding='utf-8')
        self.enterContext(patch.dict(os.environ, {'CODA_SYSTEM_POLICY': str(self.policy),
                                                 'CODA_SCHEDULE_TIMEZONE': 'UTC'}))
        self.enterContext(patch('runtime.schedule_approval.time', return_value=0))
        self.addCleanup(cancel_pending_confirmation)

    def save(self):
        preview = _on_command('schedule create ' + json.dumps({
            'action': 'python-version', 'local_time': '2027-01-15T09:00', 'timezone': 'UTC',
        }), {})
        self.assertIn('Say confirm or cancel', preview.response_text)
        self.assertIn('15 January 2027', preview.speech_text)
        self.assertIn('9 AM', preview.speech_text)
        result = _on_command('confirm', {})
        task = result.response_text.split('Task ID: ')[1].rstrip('.')
        self.assertRegex(task, r'^[a-f0-9]{32}$')
        self.assertNotIn(task, result.speech_text)
        self.assertIn('python version', result.speech_text)
        return task

    def test_preview_and_save_speak_action_and_time_without_losing_exact_id(self):
        self.save()

    def test_list_history_and_pending_are_readable_and_preserve_explicit_json(self):
        task = self.save()
        store = ScheduleStore(self.policy.with_suffix('.schedules.sqlite'))
        occurrence = store.claim(store.list_tasks()[0]['due'], grace=0)
        self.assertIsNotNone(occurrence)
        store.finish(task, occurrence['due'], 'completed')
        for verb in ('list', 'history', 'pending'):
            with self.subTest(verb=verb):
                result = _on_command('schedule ' + verb, {})
                details = _on_command('schedule ' + verb + ' --json', {})
                rows = json.loads(details.response_text)
                self.assertEqual(rows[0].get('task_id', rows[0].get('id')), task)
                self.assertIn('python version', result.response_text)
                self.assertIn(task, result.response_text)
                self.assertNotIn('"task_id"', result.response_text)
                self.assertIn('python version', result.speech_text)
                self.assertNotIn(task, result.speech_text)
                self.assertNotIn('{', result.speech_text)
                if verb != 'list':
                    self.assertIn('completed', result.speech_text)

    def test_edit_preview_does_not_speak_the_full_task_id(self):
        task = self.save()
        result = _on_command('schedule edit ' + json.dumps({
            'task_id': task, 'action': 'python-version',
            'local_time': '2027-01-15T10:00', 'timezone': 'UTC',
        }), {})
        self.assertIn(task, result.response_text)
        self.assertNotIn(task, result.speech_text)
        self.assertIn('10 AM', result.speech_text)

    def test_idle_completion_uses_action_name_and_falls_back_if_metadata_is_missing(self):
        from runtime.schedule_presentation import completion_speech
        task = self.save()
        notice = {'id': task, 'due': 1800000000, 'state': 'completed'}
        text = completion_speech(notice, self.policy)
        self.assertIn('python version completed', text)
        self.assertNotIn(task, text)
        self.assertIn('A scheduled task completed', completion_speech(notice, None))

    def test_large_history_keeps_all_rows_visible_but_bounds_spoken_detail(self):
        task = self.save()
        store = ScheduleStore(self.policy.with_suffix('.schedules.sqlite'))
        for index in range(5):
            extra = store.create('python-version', 'fixture-binding', 'UTC', 1800000000 + index)
            occurrence = store.claim(1800000000 + index, grace=0)
            self.assertEqual(occurrence['id'], extra)
            store.finish(extra, occurrence['due'], 'completed')
        result = _on_command('schedule history', {})
        details = _on_command('schedule history --json', {})
        self.assertEqual(len(json.loads(details.response_text)), 5)
        self.assertEqual(result.speech_text.count('python version completed'), 3)
        self.assertIn('remaining records are shown on screen', result.speech_text)
        self.assertNotIn(task, result.speech_text)

    def test_speech_omits_zone_while_display_keeps_exact_zone_and_date(self):
        from runtime.schedule_presentation import spoken_due, rows_display
        from runtime.schedule_time import schedule_timestamp
        due = schedule_timestamp('2026-12-09T17:08:47', 'Europe/London')
        speech = spoken_due(due)
        self.assertTrue(speech.endswith('5:08 PM'))
        self.assertNotIn('London', speech)
        self.assertNotIn('UTC', speech)
        display = rows_display([{'task_id': 'fixture', 'due': due, 'state': 'completed'}],
                               [{'id': 'fixture', 'action': 'python-version', 'timezone': 'Europe/London'}],
                               'history')
        self.assertIn('9 December 2026 at 17:08:47 Europe/London', display)
        self.assertIn('python version', display)
        self.assertNotIn(str(due), display)

    def test_speech_converts_to_default_timezone_including_summer_offset(self):
        from runtime.schedule_presentation import spoken_due
        from runtime.schedule_time import schedule_timestamp
        due = schedule_timestamp('2030-07-01T17:08:47', 'UTC')
        with patch.dict(os.environ, {'CODA_SCHEDULE_TIMEZONE': 'Europe/London'}):
            self.assertEqual(spoken_due(due), '1 July 2030 at 6:08 PM')

    def test_json_option_keeps_empty_inspection_machine_readable(self):
        self.assertEqual(_on_command('schedule history', {}).response_text, 'No schedule records.')
        self.assertEqual(json.loads(_on_command('schedule history --json', {}).response_text), [])

    def test_idle_event_logs_action_and_id_but_enqueues_readable_speech_only_once(self):
        import coda_runtime
        task = self.save()
        notices = Queue()
        notices.put({'id': task, 'due': 1800000000, 'state': 'completed'})
        stop = Event()
        events = Mock()
        events.get.side_effect = lambda **_kwargs: stop.set()
        speech = Mock()
        with (
            patch.object(coda_runtime, 'schedule_notices', notices),
            patch.object(coda_runtime, 'runtime_queues', SimpleNamespace(events=events, speech=speech)),
            patch.object(coda_runtime.runtime_state, 'get_input_mode', return_value='wake word'),
            patch.object(coda_runtime.active_request_state, 'active_request', return_value=None),
            patch.object(coda_runtime.follow_up_state, 'is_active', return_value=False),
            patch.object(coda_runtime.speech_playback_controller, 'is_playing', return_value=False),
            patch.object(coda_runtime, 'print') as output,
        ):
            coda_runtime._event_loop(stop)
        logged = output.call_args.args[0]
        self.assertIn('python version completed', logged)
        self.assertIn(task, logged)
        speech.put.assert_called_once()
        self.assertIn('python version completed', speech.put.call_args.args[0].text)
        self.assertNotIn(task, speech.put.call_args.args[0].text)


if __name__ == '__main__':
    unittest.main()
