"""Regression cases taken from the user's v1.5.7 spoken smoke transcript."""
import base64
from copy import deepcopy
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch

from ai.intents import Intent, IntentRegistry
from ai.intents.local_classifier import LocalClassifierStrategy, _build_classifier_messages
from ai.mcp.web_sources import plan_sources
from ai.tools.captures import retain_capture
from ai.tools.context import prepare_tool_context
from ai.tools.interpretation import interpret_result, is_result_follow_up
from ai.tools.models import ToolResult
from ai.tools.presentation import prepare_tool_display
from utils.retrieval_evidence import evidence_cards, compare_evidence
from utils.web_requests import browser_request, normalize_spoken, public_url


class VoiceWebRegressionTests(unittest.TestCase):
    def test_compare_first_two_resolves_current_sources_or_requests_new_search(self):
        manager = Mock()
        seed = {'sources': [
            {'url': 'https://example.org/one'},
            {'url': 'https://example.org/two'},
            {'url': 'https://example.org/three'},
        ]}
        with patch('ai.mcp.web_sources.source_seed', return_value=seed):
            plan = plan_sources('Compare the first two sources.', None, manager)
        self.assertEqual(plan.kind, 'read')
        self.assertEqual(plan.urls, ('https://example.org/one', 'https://example.org/two'))
        self.assertEqual(plan_sources('Compare the first two sources.', None, manager).kind, 'clarify')
        self.assertIsNone(plan_sources('Compare the first two chapters.', None, manager))

    def test_browser_voice_dispatch_bypasses_classifier_and_honours_instance(self):
        import utils.on_command as commands
        catalog=Mock()
        catalog.manager.inspect.return_value={'renderer':{'bundle':'browser','enabled':True,'trusted':True}}
        executor=catalog.manager.executor.return_value
        executor._intent=Intent('mcp.renderer.inspect_page','Inspect page.',source='mcp')
        with patch.object(commands,'_mcp_catalog',catalog),patch.object(commands,'_pending_confirmation',None),patch.object(commands,'_pending_source_read',None),patch.object(commands,'_tool_outcome',return_value=commands.CommandResult(True)),patch.object(commands,'_dispatch_intent') as classify:
            commands._on_command('Coder, take a browser screenshot of docs.python.org',{})
        classify.assert_not_called()
        catalog.manager.executor.assert_called_once_with('mcp.renderer.inspect_page')
        self.assertEqual(executor.execute.call_args.args[0].arguments,{'url':'https://docs.python.org','capture':True})

    def test_spoken_variants_reach_the_existing_source_grammar(self):
        self.assertEqual(normalize_spoken('Um, go to summarise it.'),'summarise it.')
        self.assertEqual(normalize_spoken('Coda summarized the first source.'),'summarise the first source.')
        request=normalize_spoken("Uh, code of research whether HTMLParser checks closing tags")
        plan=plan_sources(request,None,Mock())
        self.assertEqual(plan.kind,'research')
        self.assertIn('closing tags',plan.query)

    def test_browser_voice_requests_are_explicit_and_do_not_invent_context(self):
        for message,capture in [('Coder, use the browser to inspect docs.python.org.',False),
                                ('Coda, take a browser screenshot of docs dot python dot org.',True)]:
            result=browser_request(message)
            self.assertEqual(result['url'],'https://docs.python.org')
            self.assertEqual(result['capture'],capture)
        self.assertIsNone(browser_request('What does a browser screenshot mean?'))
        self.assertIsNone(browser_request('take a screenshot of that page'))
        self.assertEqual(public_url('http://127.0.0.1/'),'http://127.0.0.1/')
        self.assertEqual(public_url('https semicolon forward slash forward slash docs.python.org'),'https://docs.python.org')
        self.assertEqual(public_url('user:password@example.com'),'user:password@example.com')
        self.assertEqual(public_url('https://example.com/file.'),'https://example.com/file.')
        self.assertEqual(public_url('https://example.com/search?q=what?'),'https://example.com/search?q=what?')

    def test_headings_are_not_evidence_but_short_literal_facts_are(self):
        page={'kind':'web_page','text':'html.parser — Simple HTML and XHTML parser\nPython »\nThis parser does not check that end tags match start tags.'}
        cards=evidence_cards(page,'summarise it')
        self.assertEqual(len(cards),1)
        self.assertIn('does not check',cards[0]['text'])
        self.assertEqual(evidence_cards({'kind':'web_page','text':'PEP 833 — Freezing the HTML simple repository API'},'summarise it'),[])

    def test_grouped_comparison_uses_retained_topic_and_preserves_source_scope(self):
        text = [
            'Python HTMLParser does not validate matching start and end tags.',
            'HTMLParser can struggle to handle complex or malformed HTML documents.',
        ]
        for scopes in ((False, False), (True, False), (True, True)):
            with self.subTest(scopes=scopes):
                sources = [
                    {'text': passage, 'status': 'fetched', 'partial': partial,
                     'extraction_status': 'partial' if partial else 'complete',
                     'partial_reasons': ['character_limit', 'query_excerpt'] if partial else []}
                    for passage, partial in zip(text, scopes)
                ]
                data = {'kind': 'web_sources', 'query': 'Python HTML parser limitations',
                        'partial': True, 'sources': sources}
                reply = interpret_result(ToolResult(True, {'structuredContent': data}),
                                         'Compare the first two sources.').text
                for passage in text:
                    self.assertIn(passage, reply)
                self.assertEqual(reply.count('(partial text)'), sum(scopes))

    def test_live_comparison_rejects_related_subject_and_prefers_limitations(self):
        introduction = ("In this article, I'll show you how to create a simple Python class "
                        'to extract plain text from HTML using HTMLParser, a built-in Python module.')
        unrelated = ('Put together, these limitations mean that the HTML representation is '
                     '(1) often difficult to extend in a robust way, (2) de facto frozen with '
                     'respect to how many consumers interact with Python packaging, even when '
                     'standards processes work to modernize it.')
        limitation = 'HTMLParser may struggle with very complex or poorly formatted HTML documents.'
        data = {'kind': 'web_sources', 'query': 'Python HTML parser limitations', 'sources': [
            {'status': 'fetched', 'source_number': 1, 'partial': True,
             'text': unrelated + '\nThe Python standard library includes html.parser for incremental HTML parsing.'},
            {'status': 'fetched', 'source_number': 2,
             'text': introduction + "\nLightweight: No need for external libraries; it's built on Python's native HTMLParser.\n" + limitation},
        ]}
        reply = interpret_result(ToolResult(True, {'structuredContent': data}),
                                 'Compare the first two sources.').text
        self.assertIn("couldn't obtain enough readable sources for a full comparison", reply)
        self.assertIn('Source 1 returned text, but it did not address the comparison topic', reply)
        self.assertIn('Source 2: ' + limitation, reply)
        self.assertNotIn(unrelated, reply)
        self.assertNotIn(introduction, reply)

    def test_limitations_comparison_abstains_when_only_introductions_are_available(self):
        result = {'kind': 'web_sources', 'query': 'HTMLParser limitations', 'sources': [
            {'status': 'fetched', 'text': 'HTMLParser is a built-in Python module for parsing HTML.'},
            {'status': 'fetched', 'text': 'HTMLParser provides callbacks to process HTML tags.'},
        ]}
        reply = compare_evidence(result, 'Compare the first two sources.')
        self.assertIn("couldn't obtain enough", reply)
        self.assertNotIn('built-in Python module', reply)
        self.assertNotIn('provides callbacks', reply)

    def test_comparison_accepts_split_identifiers_and_other_limitation_subjects(self):
        for query, facts in [
            ('Python HTML parser limitations', ('HTMLParser cannot validate matching end tags.',
                                               'The HTML parser lacks CSS selectors.')),
            ('SQLite limitations', ('SQLite does not support concurrent writers.',
                                    'SQLite cannot accept multiple simultaneous write transactions.')),
        ]:
            with self.subTest(query=query):
                data = {'kind': 'web_sources', 'query': query, 'sources': [
                    {'status': 'fetched', 'text': fact, 'source_number': number, 'partial': number == 4}
                    for number, fact in zip((4, 7), facts)
                ]}
                reply = compare_evidence(data, 'Compare the first two sources.')
                self.assertIn('Source 4 (partial text): ' + facts[0], reply)
                self.assertIn('Source 7: ' + facts[1], reply)
                self.assertNotIn("couldn't obtain enough", reply)

    def test_general_topic_comparison_does_not_require_limitation_language(self):
        fact = 'HTMLParser provides callbacks to process HTML tags.'
        data = {'kind': 'web_sources', 'query': 'HTMLParser', 'sources': [
            {'status': 'fetched', 'text': fact},
        ]}
        self.assertIn('Source 1: ' + fact, compare_evidence(data, 'Compare the first two sources.'))

    def test_many_introductions_cannot_hide_late_limitation_evidence(self):
        introduction = 'Python HTMLParser is a Python module for parsing HTML.'
        limitation = 'HTMLParser cannot validate matching end tags.'
        data = {'kind': 'web_sources', 'query': 'Python HTML parser limitations', 'sources': [
            {'status': 'fetched', 'text': (introduction + '\n') * 100 + limitation},
        ]}
        reply = compare_evidence(data, 'Compare the first two sources.')
        self.assertIn('Source 1: ' + limitation, reply)
        self.assertNotIn(introduction, reply)

    def test_comparison_distinguishes_off_topic_prose_from_navigation(self):
        result = {'kind': 'web_sources', 'query': 'Python HTML parser limitations', 'sources': [
            {'status': 'fetched', 'text': 'Home > Python > Documentation > Page Index'},
            {'status': 'fetched', 'text': 'Saturn is not a rocky planet and has a distinctive ring system.'},
        ]}
        reply = compare_evidence(result, 'Compare the first two sources.')
        self.assertIn('Source 1 returned no substantive evidence', reply)
        self.assertIn('Source 2 returned text, but it did not address', reply)
        self.assertNotIn('Saturn', reply)

    def test_comparison_labels_failed_empty_and_available_sources(self):
        result={'kind':'web_sources','sources':[{'status':'failed', 'error':{'code':'unsupported_content'}},
            {'status':'fetched','text':''},{'status':'fetched','text':'Threads are particularly useful when tasks are I/O bound.'}]}
        answer=compare_evidence(result,'compare the first and second sources')
        self.assertIn('Source 1 could not be read',answer)
        self.assertIn('response format is not supported', answer)
        self.assertIn('Source 2 returned no substantive evidence',answer)
        self.assertIn('Source 3: Threads',answer)
        self.assertIn("couldn't obtain enough",answer)
        self.assertIn('no source observations',compare_evidence({'kind':'web_sources','sources':None},'compare sources'))
        self.assertIn('invalid observation',compare_evidence({'kind':'web_sources','sources':['invalid']},'compare sources'))
        empty = {'kind': 'web_sources', 'sources': [{'status': 'fetched', 'extraction_status': 'empty'}]}
        self.assertIn('no readable page text was extracted', compare_evidence(empty, 'compare sources'))
        self.assertIn('Source 7',compare_evidence({'kind':'web_sources','sources':[{'source_number':7,'status':'failed'}]},'compare sources'))

    def test_connected_false_positive_is_rejected_even_at_high_confidence(self):
        registry=IntentRegistry();registry.register(Intent('connected','Check internet connection.'))
        strategy=LocalClassifierStrategy(lambda _:('{"intent":"connected","confidence":0.9}',None))
        self.assertFalse(strategy.detect('Was that it?',registry).matched)
        self.assertTrue(strategy.detect('Are we online?',registry).matched)
        self.assertTrue(is_result_follow_up('Was that it?'))

    def test_compaction_preserves_schema_constraints_and_property_names(self):
        registry=IntentRegistry()
        schema={'type':'object','description':'large '*1000,'properties':{'title':{'type':'string','maxLength':20,'description':'text '*100}},'required':['title'],'additionalProperties':False}
        original=deepcopy(schema)
        registry.register(Intent('mcp.browser.inspect_page','Inspect a browser page.',source='mcp',input_schema=schema))
        payload=json.loads(_build_classifier_messages('inspect it',registry)[1]['content'])
        compact=payload['available_intents'][0]['input_schema']
        self.assertEqual(compact['properties']['title'],{'type':'string','maxLength':20})
        self.assertEqual(compact['required'],['title'])
        self.assertFalse(compact['additionalProperties'])
        self.assertEqual(schema,original)
        self.assertLess(len(json.dumps(payload)),len(json.dumps(original)))

    def test_capture_is_accessible_bounded_and_never_enters_model_context(self):
        png=b'\x89PNG\r\n\x1a\n'+b'\0'*8+struct.pack('>II',1000,700)
        raw=ToolResult(True,{'structuredContent':{'kind':'browser_page','text':'A captured page.','capture':{'bytes':len(png)}},
                            'content':[{'type':'image','mimeType':'image/png','data':base64.b64encode(png).decode()}]})
        with tempfile.TemporaryDirectory() as directory,patch('ai.tools.captures.capture_directory',return_value=Path(directory)):
            for _ in range(12):saved=retain_capture(raw)
            path=Path(saved.data['structuredContent']['capture']['path'])
            self.assertEqual(path.read_bytes(),png)
            self.assertEqual(len(list(Path(directory).glob('coda-*.png'))),10)
            self.assertIn(str(path),prepare_tool_display(saved))
            self.assertIn(str(path),interpret_result(saved,'Is the tool result saved anywhere?').text)
            self.assertIsNone(prepare_tool_context(saved,for_cloud=True))
            self.assertIsNone(prepare_tool_context(saved,for_cloud=False))
            self.assertNotIn('path',raw.data['structuredContent']['capture'])

    def test_title_extraction_uses_returned_field_without_a_model(self):
        result=ToolResult(True,{'structuredContent':{'kind':'browser_page','title':'Observed title','fields':{'title':'Observed title'},'text':'Other source content.'}})
        with patch('ai.llm_router.core.get_provider_order') as provider:
            answer=interpret_result(result,'extract the page title')
        provider.assert_not_called();self.assertEqual(answer.text,'The page title is Observed title')


if __name__=='__main__':unittest.main()
