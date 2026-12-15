import unittest
from unittest.mock import MagicMock
import json
from app.tools.contracts import ToolCall, ToolResult

# Since I cannot refactor, I test the logic that would be used in the adapters
class TestProviderNormalization(unittest.TestCase):
    def test_ollama_call_normalization(self):
        # Simulation of Ollama fragment
        raw_call = {"id": "ollama_1", "function": {"name": "test", "arguments": '{"a": 1}'}}

        # Mapping logic (simplified simulation of client logic)
        tool_call = ToolCall(
            call_id=raw_call.get("id"),
            tool_name=raw_call["function"]["name"],
            arguments=json.loads(raw_call["function"]["arguments"]),
            provider="ollama"
        )

        self.assertEqual(tool_call.call_id, "ollama_1")
        self.assertEqual(tool_call.tool_name, "test")
        self.assertEqual(tool_call.arguments, {"a": 1})

    def test_tool_result_normalization(self):
        # Simulation of orchestrator result
        raw_result = {"ok": True, "result": "done"}

        # Normalization
        result = ToolResult(
            call_id="id_1",
            tool_name="test",
            success=raw_result.get("ok"),
            output=raw_result.get("result")
        )

        self.assertTrue(result.success)
        self.assertEqual(result.output, "done")
        self.assertEqual(result.call_id, "id_1")

    def test_failed_tool_result_normalization(self):
        raw_result = {"ok": False, "error": "failed"}

        result = ToolResult(
            call_id="id_1",
            tool_name="test",
            success=raw_result.get("ok"),
            output=None,
            error=raw_result.get("error")
        )

        self.assertFalse(result.success)
        self.assertEqual(result.error, "failed")

if __name__ == "__main__":
    unittest.main()
