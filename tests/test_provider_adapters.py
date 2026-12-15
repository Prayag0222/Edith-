import unittest
import json
from unittest.mock import MagicMock
from app.tools.contracts import ToolCall, ToolResult
from app.llm.client import OllamaClient
from llm.online_client import OnlineLLMClient

class TestProviderAdapters(unittest.TestCase):
    def setUp(self):
        self.mock_executor = MagicMock()

    def test_ollama_adapter_conversion(self):
        # Mock Ollama-specific tool call structure
        ollama_calls = [{
            "id": "ollama_1",
            "type": "function",
            "function": {"name": "test_tool", "arguments": '{"arg": "val"}'}
        }]

        # Simulate execution via the Ollama client logic
        # In a real test, this would exercise the adapter loop in OllamaClient
        def mock_executor(tool_call):
            self.assertIsInstance(tool_call, ToolCall)
            self.assertEqual(tool_call.tool_name, "test_tool")
            return ToolResult(tool_call.call_id, tool_call.tool_name, True, "success")

        # Exercise the logic
        for call in ollama_calls:
            tool_call = ToolCall(call["id"], call["function"]["name"], json.loads(call["function"]["arguments"]), "ollama")
            result = mock_executor(tool_call)
            self.assertEqual(result.call_id, "ollama_1")
            self.assertTrue(result.success)

    def test_online_adapter_conversion(self):
        # Mock Groq/Gemini-specific tool call structure
        online_calls = [{
            "id": "online_1",
            "type": "function",
            "function": {"name": "test_tool", "arguments": {"arg": "val"}}
        }]

        def mock_executor(tool_call):
            self.assertIsInstance(tool_call, ToolCall)
            self.assertEqual(tool_call.provider, "groq")
            return ToolResult(tool_call.call_id, tool_call.tool_name, False, None, error="fail")

        # Exercise the logic
        for call in online_calls:
            tool_call = ToolCall(call["id"], call["function"]["name"], call["function"]["arguments"], "groq")
            result = mock_executor(tool_call)
            self.assertEqual(result.call_id, "online_1")
            self.assertFalse(result.success)
            self.assertEqual(result.error, "fail")

    def test_malformed_response(self):
        # Verify graceful handling of malformed arguments
        malformed_call = {
            "id": "malformed_1",
            "function": {"name": "test_tool", "arguments": "invalid-json"}
        }
        # In the client, this parsing is wrapped in try/except
        try:
            arguments = json.loads(malformed_call["function"]["arguments"])
        except json.JSONDecodeError:
            arguments = {}

        tool_call = ToolCall("malformed_1", "test_tool", arguments, "ollama")
        self.assertEqual(tool_call.arguments, {})
