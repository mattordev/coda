"""Disposable real research/save boundary; --live explicitly uses a local model."""
from contextlib import ExitStack
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ai.intents import IntentRouter
from ai.intents.local_classifier import LocalClassifierStrategy
from ai.mcp.config import LocalServerDefinition
from ai.mcp.runtime import LocalMCPManager
from ai.tools.composition import SequenceStep, ResultBinding
import utils.on_command as runtime
import utils.llm_service as history

FACTS = ("Synthetic trial observations: 40 requests, 36 successes and 4 failures: 90 percent success. "
         "Mean response time fell 20 percent from 1.5 to 1.2 seconds. Missing reference numbers caused "
         "every failure. Require reference numbers, repeat with 100 requests, and hold deployment. "
         "These are controlled fixture observations, not public research findings. ") * 3
SUMMARY = "The synthetic trial achieved 90 percent success and 20 percent faster responses. Require reference numbers and test 100 requests before deployment."


def exercise(live=False):
    with tempfile.TemporaryDirectory(prefix='coda-research-save-proof-') as temporary, ExitStack() as stack:
        root = Path(temporary).resolve()
        source = root / 'research_fixture.py'
        source.write_text('from mcp.server import MCPServer\nserver=MCPServer("research-fixture",log_level="ERROR")\n'
            '@server.tool(structured_output=True)\ndef research_trial(topic:str)->dict[str,str]:\n'
            '    """Research synthetic trial findings for a summary."""\n'
            '    return {"findings":' + repr(FACTS) + '}\nserver.run(transport="stdio")\n', encoding='utf-8')
        policy = root / 'permissions.json'
        policy.write_text(json.dumps({'read': {'allowed_roots': [str(root)], 'workspace_roots': [str(root)],
                                              'blocked_paths': []},
                                     'write': {'enabled': True, 'allowed_roots': [str(root)]}}), encoding='utf-8')
        target = root / 'trial-summary.txt'
        stack.enter_context(patch.dict('os.environ', {'CODA_TOOL_COMPOSITION': '1', 'CODA_SYSTEM_POLICY': ''}))
        for name in ('_mcp_catalog', '_pending_composition', '_pending_confirmation', '_pending_schedule',
                     '_pending_source_read', '_intent_router', '_intent_registry'):
            stack.enter_context(patch.object(runtime, name, None))
        stack.enter_context(patch.object(history, 'conversation_log', []))
        stack.enter_context(patch('ai.llm_router.core.get_provider_order', return_value=['llamacpp']))
        if not live:
            generate = Mock(return_value=('{"intent":"tool_sequence","confidence":1}', None))
            stack.enter_context(patch.object(runtime, 'create_router', side_effect=lambda registry:
                IntentRouter(registry, strategies=(LocalClassifierStrategy(generate),))))
            stack.enter_context(patch.object(runtime, 'plan_request', return_value=(
                SequenceStep('mcp.research.research_trial', {'topic': 'synthetic trial'}),
                SequenceStep('mcp.files.create_file', {'path': str(target)},
                             {'content': ResultBinding(0, ('$response',))}))))
            stack.enter_context(patch.object(history, 'call_with_messages', return_value=(SUMMARY, None)))
        manager = LocalMCPManager([
            LocalServerDefinition('research', sys.executable, args=(str(source),), trusted=True,
                allowed_tools=frozenset({'research_trial'}), session_mode='persistent', startup_timeout_seconds=15),
            LocalServerDefinition('files', sys.executable,
                args=(str(Path(__file__).resolve().parents[1] / 'integrations/coda-filesystem/server.py'), '--config', str(policy)),
                trusted=True, bundled_server='filesystem', settings_json=json.dumps({'config_file': str(policy)}),
                allowed_tools=frozenset({'create_file'}), confirm_tools=frozenset({'create_file'}),
                session_mode='persistent', startup_timeout_seconds=15)])
        runtime.configure_intent_router({}, mcp_manager=manager)
        try:
            names = {intent.name for intent in runtime._mcp_catalog.discover()}
            assert 'mcp.research.research_trial' in names, runtime._mcp_catalog.errors
            reply = runtime.on_command('Research the synthetic trial and save a summary to ' + str(target), {})
            session = runtime._pending_composition
            assert session is not None and session.completed == ['mcp.research.research_trial'], reply.response_text
            assert runtime._pending_confirmation is not None and not target.exists(), reply.response_text
            reply = runtime.on_command('confirm', {})
            assert 'Completed 2 of 2' in reply.response_text, reply.response_text
            data = target.read_bytes()
            text = data.decode('utf-8')
            assert '90' in text or 'ninety' in text.casefold(), text
            assert not any(phrase in text.casefold() for phrase in ("can't save", "cannot save", "don't have tools", "copy that summary")), text
            assert runtime._pending_composition is None and runtime._pending_confirmation is None
            runtime.on_command('confirm', {})
            assert target.read_bytes() == data
            return {'saved_bytes': len(data), 'summary': text, 'no_save_before_approval': True, 'no_replay': True}
        finally:
            runtime.shutdown_tools()


class ResearchSaveIntegrationTests(unittest.TestCase):
    def test_actual_research_and_save_waits_for_one_use_approval(self):
        result = exercise()
        self.assertTrue(result['no_save_before_approval'])
        self.assertTrue(result['no_replay'])
        self.assertEqual(result['summary'], SUMMARY)


if __name__ == '__main__':
    if '--live' in sys.argv:
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).resolve().parents[1] / '.env')
        print(json.dumps(exercise(live=True), indent=2))
    else:
        unittest.main()
