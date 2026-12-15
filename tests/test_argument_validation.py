import unittest
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator

class TestArgumentValidation(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry()
        self.registry.register(ToolSpec(
            name="test_tool",
            description="Test tool",
            parameters={
                "type": "object",
                "properties": {
                    "str_arg": {"type": "string", "minLength": 3, "maxLength": 10},
                    "int_arg": {"type": "integer", "minimum": 0, "maximum": 10},
                    "enum_arg": {"type": "string", "enum": ["a", "b"]},
                    "nested_obj": {
                        "type": "object",
                        "properties": {"val": {"type": "integer"}}
                    },
                    "arr_arg": {
                        "type": "array",
                        "items": {"type": "integer"}
                    }
                },
                "required": ["str_arg"],
                "additionalProperties": False
            },
            handler=lambda **kwargs: {"ok": True},
            risk="normal"
        ))
        self.orchestrator = ToolOrchestrator(self.registry)

    def test_valid_arguments(self):
        # Normal risk tools trigger a confirmation prompt on direct execute
        result = self.orchestrator.execute("test_tool", {"str_arg": "abc", "int_arg": 5})
        self.assertEqual(result["status"], "confirmation_required")

        # Simulate a user confirmation
        confirmed_result = self.orchestrator.confirm(result["confirmation_id"])
        self.assertTrue(confirmed_result.get("ok", False))

    def test_missing_required(self):
        result = self.orchestrator.execute("test_tool", {"int_arg": 5})
        self.assertFalse(result.get("ok", True))
        self.assertIn("Missing required argument", result["error"])

    def test_invalid_type(self):
        result = self.orchestrator.execute("test_tool", {"str_arg": 123})
        self.assertFalse(result.get("ok", True))
        self.assertIn("expected string", result["error"])

    def test_string_constraints(self):
        # minLength
        result = self.orchestrator.execute("test_tool", {"str_arg": "ab"})
        self.assertFalse(result.get("ok", True))
        self.assertIn("length < 3", result["error"])
        # maxLength
        result = self.orchestrator.execute("test_tool", {"str_arg": "abcdefghijk"})
        self.assertFalse(result.get("ok", True))
        self.assertIn("length > 10", result["error"])

    def test_numeric_constraints(self):
        # minimum
        result = self.orchestrator.execute("test_tool", {"str_arg": "abc", "int_arg": -1})
        self.assertFalse(result.get("ok", True))
        self.assertIn("< 0", result["error"])
        # maximum
        result = self.orchestrator.execute("test_tool", {"str_arg": "abc", "int_arg": 15})
        self.assertFalse(result.get("ok", True))
        self.assertIn("> 10", result["error"])

    def test_enum_validation(self):
        result = self.orchestrator.execute("test_tool", {"str_arg": "abc", "enum_arg": "c"})
        self.assertFalse(result.get("ok", True))
        self.assertIn("must be one of", result["error"])

    def test_nested_object_validation(self):
        result = self.orchestrator.execute("test_tool", {"str_arg": "abc", "nested_obj": {"val": "a"}})
        self.assertFalse(result.get("ok", True))
        self.assertIn("expected integer", result["error"])

    def test_array_validation(self):
        result = self.orchestrator.execute("test_tool", {"str_arg": "abc", "arr_arg": [1, "a"]})
        self.assertFalse(result.get("ok", True))
        self.assertIn("expected integer", result["error"])

    def test_additional_properties_validation(self):
        result = self.orchestrator.execute("test_tool", {"str_arg": "abc", "unknown": "prop"})
        self.assertFalse(result.get("ok", True))
        self.assertIn("Unknown argument", result["error"])
