"""Scheduler speech stays useful while exact inspection data remains visible."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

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
        self.enterContext(patch.dict(os.environ, {'CODA_SYSTEM_POLICY': str(self.policy)}))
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

    def test_list_history_and_pending_keep_json_visible_and_speak_readable_outcomes(self):
        task = self.save()
        store = ScheduleStore(self.policy.with_suffix('.schedules.sqlite'))
        occurrence = store.claim(store.list_tasks()[0]['due'], grace=0)
        self.assertIsNotNone(occurrence)
        store.finish(task, occurrence['due'], 'completed')
        for verb in ('list', 'history', 'pending'):
            with self.subTest(verb=verb):
                result = _on_command('schedule ' + verb, {})
                rows = json.loads(result.response_text)
                self.assertEqual(rows[0].get('task_id', rows[0].get('id')), task)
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
        self.assertEqual(len(json.loads(result.response_text)), 5)
        self.assertEqual(result.speech_text.count('python version completed'), 3)
        self.assertIn('remaining records are shown on screen', result.speech_text)
        self.assertNotIn(task, result.speech_text)


if __name__ == '__main__':
    unittest.main()
