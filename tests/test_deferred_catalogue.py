"""Deferred discovery retains host ownership of tools and their schemas."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from ai.intents.local_classifier import LocalClassifierStrategy
from ai.intents.models import Intent
from ai.intents.registry import IntentRegistry
from ai.mcp.catalog import MCPRuntimeCatalog


class DeferredCatalogueTests(unittest.TestCase):
    def test_large_catalogue_exposes_only_selected_schema(self):
        registry = IntentRegistry()
        for number in range(17):
            registry.register(Intent(f"tool{number}", "Read a value", input_schema={
                "type": "object", "properties": {"value": {"type": "string"}}}))
        messages = []
        def generate(prompt):
            messages.append(json.loads(prompt[1]["content"]))
            return json.dumps({"intent": "tool3", "confidence": 1,
                               "arguments": {"value": "hello"}}), None
        result = LocalClassifierStrategy(generate).detect("read hello", registry)
        self.assertEqual(result.arguments, {"value": "hello"})
        self.assertEqual(len(messages), 2)
        self.assertTrue(all(item["input_schema"] is None
                            for item in messages[0]["available_intents"]))
        self.assertEqual(len(messages[1]["available_intents"]), 1)
        self.assertIsNotNone(messages[1]["available_intents"][0]["input_schema"])

    def test_cached_tools_are_revoked_and_revision_is_rediscovered(self):
        definition = SimpleNamespace(trusted=True, enabled=True, startup_mode="eager")
        runtime = SimpleNamespace(definition=definition, configuration_revision=0)
        manager = SimpleNamespace(_servers={"fixture": runtime}, discover=Mock(
            return_value=SimpleNamespace(success=True, data=(Intent("echo", "Echo"),))))
        catalogue = MCPRuntimeCatalog(manager)
        self.assertEqual(len(catalogue.discover()), 1)
        runtime.configuration_revision = 1
        catalogue.discover()
        self.assertEqual(manager.discover.call_count, 2)
        definition.enabled = False
        self.assertEqual(catalogue.discover(), ())
        self.assertNotIn("fixture", catalogue._intents)
        manager._servers.clear()
        self.assertEqual(catalogue.discover(), ())

    def test_null_selection_never_fetches_schema(self):
        registry = IntentRegistry()
        for number in range(17):
            registry.register(Intent(f"tool{number}", "Read a value"))
        generate = Mock(return_value=(' {"intent":null,"confidence":0}', None))
        self.assertIsNone(LocalClassifierStrategy(generate).detect("hello", registry).intent)
        generate.assert_called_once()

    def test_small_catalogue_keeps_one_call(self):
        registry = IntentRegistry()
        registry.register(Intent("echo", "Echo", input_schema={"type": "object"}))
        generate = Mock(return_value=('{"intent":"echo","confidence":1,"arguments":{}}', None))
        self.assertEqual(LocalClassifierStrategy(generate).detect("echo", registry).intent.name, "echo")
        generate.assert_called_once()
        payload = json.loads(generate.call_args.args[0][1]["content"])
        self.assertIsNotNone(payload["available_intents"][0]["input_schema"])

    def test_revision_changed_during_discovery_is_not_cached(self):
        definition = SimpleNamespace(trusted=True, enabled=True, startup_mode="eager")
        runtime = SimpleNamespace(definition=definition, configuration_revision=0)
        def discover(*args, **kwargs):
            runtime.configuration_revision += 1
            return SimpleNamespace(success=True, data=(Intent("stale", "Stale"),))
        manager = SimpleNamespace(_servers={"fixture": runtime}, discover=discover)
        catalogue = MCPRuntimeCatalog(manager)
        self.assertEqual(catalogue.discover(), ())
        self.assertNotIn("fixture", catalogue._attempted)

    def test_oversized_schema_fails_before_provider_call(self):
        registry = IntentRegistry()
        registry.register(Intent("echo", "Echo", input_schema={
            "type": "object", "properties": {
                "value": {"type": "string", "enum": ["x" * 2000]}}}))
        generate = Mock()
        with self.assertRaisesRegex(ValueError, "payload budget"):
            LocalClassifierStrategy(generate, max_payload_chars=1024).detect("echo", registry)
        generate.assert_not_called()

    def test_invalid_budget_is_rejected(self):
        for value in (True, 0, -1, "64000", 1023):
            with self.subTest(value=value), self.assertRaises(ValueError):
                LocalClassifierStrategy(Mock(), max_payload_chars=value)

    def test_selection_confidence_cannot_be_increased_by_extraction(self):
        registry = IntentRegistry()
        for number in range(17):
            registry.register(Intent(f"tool{number}", "Read a value", input_schema={"type": "object"}))
        generate = Mock(side_effect=[
            ('{"intent":"tool3","confidence":0.2,"arguments":null}', None),
            ('{"intent":"tool3","confidence":1,"arguments":{}}', None)])
        self.assertEqual(LocalClassifierStrategy(generate).detect("read", registry).confidence, 0.2)

    def test_snapshot_drops_revoked_tools_without_discovery(self):
        definition = SimpleNamespace(trusted=True, enabled=True, startup_mode="eager")
        runtime = SimpleNamespace(definition=definition, configuration_revision=0)
        manager = SimpleNamespace(_servers={"fixture": runtime}, discover=Mock(
            return_value=SimpleNamespace(success=True, data=(Intent("echo", "Echo"),))))
        catalogue = MCPRuntimeCatalog(manager)
        catalogue.discover()
        self.assertEqual(len(catalogue.snapshot()), 1)
        definition.trusted = False
        self.assertEqual(catalogue.snapshot(), ())
        manager.discover.assert_called_once()

    def test_real_manager_configuration_replacement_invalidates_snapshot(self):
        from dataclasses import replace
        from ai.mcp.config import LocalServerDefinition
        from ai.mcp.runtime import LocalMCPManager
        from ai.tools.models import ToolResult
        definition = LocalServerDefinition("fixture", "unused", trusted=True)
        transport = Mock()
        transport.request.return_value = ToolResult(success=True, data={"tools": [
            {"name": "echo", "description": "Echo", "inputSchema": {"type": "object"}}]})
        manager = LocalMCPManager([definition], transport=transport)
        self.addCleanup(manager.close)
        catalogue = MCPRuntimeCatalog(manager)
        self.assertEqual(len(catalogue.discover()), 1)
        self.assertTrue(manager.replace_definition(replace(definition, trusted=False)).success)
        self.assertEqual(catalogue.snapshot(), ())
        self.assertEqual(catalogue.discover(), ())

    def test_extraction_cannot_switch_to_another_registered_tool(self):
        registry = IntentRegistry()
        for number in range(17):
            registry.register(Intent(f"tool{number}", "Read", input_schema={"type": "object"}))
        generate = Mock(side_effect=[
            ('{"intent":"tool3","confidence":1,"arguments":null}', None),
            ('{"intent":"tool4","confidence":1,"arguments":{}}', None)])
        with self.assertRaisesRegex(ValueError, "unknown intent"):
            LocalClassifierStrategy(generate).detect("read", registry)

    def test_malformed_selection_stops_before_schema_extraction(self):
        registry = IntentRegistry()
        for number in range(17):
            registry.register(Intent(f"tool{number}", "Read"))
        generate = Mock(return_value=("not JSON", None))
        with self.assertRaisesRegex(ValueError, "invalid JSON"):
            LocalClassifierStrategy(generate).detect("read", registry)
        generate.assert_called_once()
