import unittest
from app.llm.provider_manager import provider_manager
from app.llm.model_catalog import model_catalog
from app.core.runtime_state import ModelDescriptor, runtime_state

class TestPhase4Management(unittest.TestCase):
    def test_provider_registration(self):
        provider = provider_manager.register_provider("test_provider")
        self.assertIsNotNone(provider_manager.get_provider("test_provider"))
        self.assertTrue(provider_manager.is_provider_enabled("test_provider"))

    def test_model_capabilities(self):
        key = "test_provider:test_model"
        capabilities = {"reasoning": True, "coding": False}
        model_catalog.register_model_capabilities(key, capabilities)
        caps = model_catalog.get_capabilities(key)
        self.assertEqual(caps.reasoning, capabilities["reasoning"])
        self.assertEqual(caps.coding, capabilities["coding"])

if __name__ == "__main__":
    unittest.main()
