"""Manual replies preserve literal paths, including embedded wakewords."""
import unittest
from unittest.mock import patch
import coda_runtime as runtime


class ManualClarificationTests(unittest.TestCase):
    def test_json_reply_preserves_coda_path_exactly(self):
        message = '{"path":"G:/GitRepos/coda/live-validation"}'
        with patch.object(runtime.command, 'has_pending_argument_clarification', return_value=True):
            self.assertEqual(runtime._manual_message_for_dispatch(message, ['coda']), message)
            self.assertEqual(runtime._manual_message_for_dispatch('in the live validation folder', ['coda']),
                             'in the live validation folder')
            self.assertEqual(runtime._manual_message_for_dispatch('coda ' + message, ['coda']), message)

    def test_no_pending_clarification_retains_manual_activation_requirement(self):
        with patch.object(runtime.command, 'has_pending_argument_clarification', return_value=False):
            self.assertIsNone(runtime._manual_message_for_dispatch('hello', ['coda']))
