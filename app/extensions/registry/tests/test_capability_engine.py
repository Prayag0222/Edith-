import unittest
from unittest.mock import MagicMock
from types import SimpleNamespace
from app.extensions.registry.capability_engine import CapabilityDiscoveryEngine

class TestCapabilityEngine(unittest.TestCase):
    def setUp(self):
        self.mock_registry = MagicMock()
        self.mock_ext_manager = MagicMock()
        self.engine = CapabilityDiscoveryEngine(self.mock_registry, self.mock_ext_manager)

    def test_get_all_capabilities(self):
        self.mock_registry.all.return_value = [
            SimpleNamespace(name="get_system_status", available=True, risk="normal"),
            SimpleNamespace(name="open_application", available=True, risk="normal"),
            SimpleNamespace(name="blocked_tool", available=True, risk="blocked"),
            SimpleNamespace(name="offline_tool", available=False, risk="normal"),
        ]
        self.mock_ext_manager.get_capability_list.return_value = ["extension_tool_1"]

        caps = self.engine.get_all_capabilities()
        self.assertIn("tool:get_system_status", caps)
        self.assertIn("tool:open_application", caps)
        self.assertNotIn("extension_tool_1", caps)
        self.assertNotIn("tool:blocked_tool", caps)
        self.assertNotIn("tool:offline_tool", caps)

    def test_check_capability_exists(self):
        self.mock_registry.all.return_value = [
            SimpleNamespace(name="tool_a", available=True, risk="normal"),
        ]
        self.mock_ext_manager.get_capability_list.return_value = ["ext_a"]

        self.assertTrue(self.engine.check_capability_exists("tool:tool_a"))
        self.assertFalse(self.engine.check_capability_exists("ext_a"))
        self.assertFalse(self.engine.check_capability_exists("missing_tool"))

if __name__ == "__main__":
    unittest.main()
