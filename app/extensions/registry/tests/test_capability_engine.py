import unittest
from unittest.mock import MagicMock
from app.extensions.registry.capability_engine import CapabilityDiscoveryEngine

class TestCapabilityEngine(unittest.TestCase):
    def setUp(self):
        self.mock_registry = MagicMock()
        self.mock_ext_manager = MagicMock()
        self.engine = CapabilityDiscoveryEngine(self.mock_registry, self.mock_ext_manager)

    def test_get_all_capabilities(self):
        # Mock tools
        self.mock_registry.schemas.return_value = {"get_system_status": {}, "open_application": {}}
        # Mock extensions
        self.mock_ext_manager.get_capability_list.return_value = ["extension_tool_1"]

        caps = self.engine.get_all_capabilities()
        self.assertIn("tool:get_system_status", caps)
        self.assertIn("tool:open_application", caps)
        self.assertIn("extension_tool_1", caps)

    def test_check_capability_exists(self):
        self.mock_registry.schemas.return_value = {"tool_a": {}}
        self.mock_ext_manager.get_capability_list.return_value = ["ext_a"]

        self.assertTrue(self.engine.check_capability_exists("tool:tool_a"))
        self.assertTrue(self.engine.check_capability_exists("ext_a"))
        self.assertFalse(self.engine.check_capability_exists("missing_tool"))

if __name__ == "__main__":
    unittest.main()
