import json
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from app.core.runtime_state import ModelDescriptor, RuntimeStateManager
from app.core.config import settings
from app.llm.model_manager import ModelManager
from app.llm.model_catalog import ModelCatalog


class Response:
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return self.body


class ModelRegistryTests(unittest.TestCase):
    def setUp(self):
        self.state = RuntimeStateManager()
        with patch.object(ModelManager, "refresh_inventory", return_value={}), patch.object(ModelManager, "_select_default"):
            self.manager = ModelManager(self.state, allow_injected_state=True)
        self.catalog = ModelCatalog()

    @patch("app.llm.model_manager.settings")
    def test_refresh_discovers_ollama_models_and_preserves_configuration(self, settings):
        from app.llm import model_catalog as catalog_module
        with patch.object(catalog_module, "model_catalog", self.catalog):
            self._assert_refresh_discovers(settings)

    def _assert_refresh_discovers(self, settings):
        settings.OLLAMA_BASE_URL = "http://localhost:11434"
        settings.OLLAMA_MODEL = "local-configured"
        settings.ONLINE_API_KEY = ""
        settings.ONLINE_API_BASE_URL = ""
        settings.GEMINI_API_KEY = ""
        response = Response({"models": [{"name": "local-configured:latest", "details": {"family": "llama", "parameter_size": "8B", "quantization_level": "Q4_K_M"}}, {"name": "other:latest", "details": {"family": "qwen"}}]})
        with patch("urllib.request.urlopen", return_value=response):
            result = self.manager.refresh_inventory()
        self.assertIn("ollama:other:latest", result["discovered"])
        discovered = self.state.get("ollama:other:latest")
        self.assertFalse(discovered.configured)
        self.assertTrue(discovered.installed)
        self.assertEqual(discovered.hardware_requirements["family"], "qwen")

    def test_capability_claims_are_not_verifications(self):
        descriptor = ModelDescriptor("ollama", "m", "M", True)
        self.catalog.register(descriptor, {"tool_calling": True})
        snapshot = self.catalog.snapshot(descriptor.key)
        self.assertTrue(snapshot["advertised"]["tool_calling"])
        self.assertNotIn("tool_calling", snapshot["verified"])

    def test_refresh_removes_stale_unconfigured_rows_but_keeps_configured(self):
        self.state.register(ModelDescriptor("ollama", "stale", "stale", True, configured=False))
        self.state.register(ModelDescriptor("ollama", "configured", "configured", True, configured=True))
        self.state.remove_discovered("ollama", {"ollama:fresh"})
        self.assertIsNone(self.state.get("ollama:stale"))
        self.assertIsNotNone(self.state.get("ollama:configured"))

    def test_verification_records_false_on_unavailable_probe(self):
        descriptor = ModelDescriptor("ollama", "m", "M", True)
        self.catalog.register(descriptor, {"advertised": {"tool_calling": True}})
        with patch("app.llm.model_catalog.model_catalog", self.catalog), patch("urllib.request.urlopen", side_effect=OSError("offline")):
            self.assertFalse(self.manager.verify_capability(descriptor, "tool_calling"))
        self.assertIs(self.catalog.snapshot(descriptor.key)["verified"]["tool_calling"], False)

    def test_structured_output_is_not_reported_verified_without_adapter_support(self):
        descriptor = ModelDescriptor("gemini", "m", "M", False)
        with patch("app.llm.model_catalog.model_catalog", self.catalog):
            self.assertFalse(self.manager.verify_capability(descriptor, "structured_output"))
        self.assertFalse(self.catalog.snapshot(descriptor.key)["verified"]["structured_output"])

    def test_health_and_metadata_serialize_in_runtime_snapshot(self):
        descriptor = ModelDescriptor("ollama", "m", "M", True, runtime="ollama", context_capacity=8192, modalities=("text",))
        self.state.register(descriptor)
        model = next(item for item in self.state.describe()["models"] if item["key"] == descriptor.key)
        self.assertEqual(model["context_capacity"], 8192)
        self.assertEqual(model["modalities"], ["text"])

    def test_live_ollama_discovery_and_tool_probe_when_available(self):
        try:
            with urllib.request.urlopen(
                f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/tags", timeout=3
            ) as response:
                payload = json.loads(response.read().decode())
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            self.skipTest(f"Ollama is not reachable: {type(exc).__name__}")

        if not payload.get("models"):
            self.skipTest("Ollama is reachable but has no installed model tags")

        result = self.manager.refresh_inventory()
        local = next(
            (self.state.get(f"ollama:{item['name']}") for item in payload["models"] if self.state.get(f"ollama:{item['name']}")),
            None,
        )
        self.assertIsNotNone(local)
        self.assertIn(local.key, result["discovered"])
        metadata = next(
            row for row in self.state.describe()["models"] if row["key"] == local.key
        )
        from app.llm.model_catalog import model_catalog
        global_advertised = model_catalog.snapshot(local.key)["advertised"]
        print(f"LIVE OLLAMA DISCOVERY: {local.key}; context={metadata['context_capacity']}; modalities={metadata['modalities']}; advertised={global_advertised}")
        if global_advertised.get("tool_calling"):
            verified = self.manager.verify_capability(local, "tool_calling")
            evidence = model_catalog.snapshot(local.key)["verified"]["tool_calling"]
            print(f"LIVE OLLAMA TOOL CALL: supported={verified}; recorded={evidence}")
            self.assertEqual(verified, evidence)


if __name__ == "__main__":
    unittest.main()
