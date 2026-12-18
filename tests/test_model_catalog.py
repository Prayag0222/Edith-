"""
Dynamic Model Catalog foundation tests.

Covers behaviour added to the existing IA-03/Phase 4 registry foundation:

- discovery-result cache (refreshes reuse results within TTL, force bypasses)
- added / removed model delta reporting between refreshes
- metadata_source and supports_streaming population from live provider APIs
- offline operation (unreachable providers handled gracefully)
- live Ollama discovery (skipped when Ollama is not running)

Network and inference are mocked throughout unless Ollama is live; no request
leaves the process for mocked tests.
"""

import json
import unittest
from unittest import mock

from app.core.runtime_state import ModelDescriptor, RuntimeStateManager
from app.llm.model_manager import ModelManager
from app.llm.model_catalog import ModelCatalog


class Response:
    """Minimal context-manager-like HTTP response for urlopen mocking."""

    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return self.body


class DiscoveryCacheTests(unittest.TestCase):
    """refresh_inventory() result caching and force bypass."""

    def setUp(self):
        self.state = RuntimeStateManager()
        with mock.patch.object(ModelManager, "refresh_inventory", return_value={}), mock.patch.object(
            ModelManager, "_select_default"
        ):
            self.manager = ModelManager(self.state, allow_injected_state=True)

    @mock.patch("app.llm.model_manager.settings")
    def test_cache_reuses_result_without_reprobing(self, settings):
        settings.OLLAMA_BASE_URL = "http://localhost:11434"
        settings.OLLAMA_MODEL = "local-configured"
        settings.ONLINE_API_KEY = ""
        settings.ONLINE_API_BASE_URL = ""
        settings.GEMINI_API_KEY = ""

        ollama_response = Response(
            {"models": [{"name": "edith:latest", "details": {}, "capabilities": ["completion"]}]}
        )
        call_count = {"n": 0}

        def fake_urlopen(*args, **kwargs):
            call_count["n"] += 1
            return ollama_response

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            first = self.manager.refresh_inventory(force=True)
            second = self.manager.refresh_inventory()  # served from cache
        self.assertEqual(call_count["n"], 1)
        self.assertEqual(first["discovered"], second["discovered"])

    @mock.patch("app.llm.model_manager.settings")
    def test_force_bypasses_cache(self, settings):
        settings.OLLAMA_BASE_URL = "http://localhost:11434"
        settings.OLLAMA_MODEL = "local-configured"
        settings.ONLINE_API_KEY = ""
        settings.ONLINE_API_BASE_URL = ""
        settings.GEMINI_API_KEY = ""

        ollama_response = Response({"models": []})
        call_count = {"n": 0}

        def fake_urlopen(*args, **kwargs):
            call_count["n"] += 1
            return ollama_response

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            self.manager.refresh_inventory(force=True)
            self.manager.refresh_inventory(force=True)
        self.assertEqual(call_count["n"], 2)


class AddedRemovedDeltaTests(unittest.TestCase):
    """refresh_inventory() reports models added and removed between refreshes."""

    def setUp(self):
        self.state = RuntimeStateManager()
        with mock.patch.object(ModelManager, "refresh_inventory", return_value={}), mock.patch.object(
            ModelManager, "_select_default"
        ):
            self.manager = ModelManager(self.state, allow_injected_state=True)

    @mock.patch("app.llm.model_manager.settings")
    def test_added_and_removed_reported(self, settings):
        settings.OLLAMA_BASE_URL = "http://localhost:11434"
        settings.OLLAMA_MODEL = "local-configured"
        settings.ONLINE_API_KEY = ""
        settings.ONLINE_API_BASE_URL = ""
        settings.GEMINI_API_KEY = ""

        first = Response(
            {"models": [{"name": "edith:latest", "details": {}, "capabilities": ["completion"]}]}
        )
        second = Response(
            {"models": [{"name": "new-model:latest", "details": {}, "capabilities": ["completion"]}]}
        )
        responses = iter([first, second])

        def fake_urlopen(*args, **kwargs):
            return next(responses)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            result_one = self.manager.refresh_inventory(force=True)
            result_two = self.manager.refresh_inventory(force=True)

        self.assertIn("ollama:edith:latest", result_one["discovered"])
        self.assertIn("ollama:new-model:latest", result_two["discovered"])
        self.assertIn("ollama:edith:latest", result_two["removed"])
        self.assertIn("ollama:new-model:latest", result_two["added"])


class MetadataSourceAndStreamingTests(unittest.TestCase):
    """metadata_source and supports_streaming are populated from provider APIs."""

    def setUp(self):
        self.state = RuntimeStateManager()
        with mock.patch.object(ModelManager, "refresh_inventory", return_value={}), mock.patch.object(
            ModelManager, "_select_default"
        ):
            self.manager = ModelManager(self.state, allow_injected_state=True)

    @mock.patch("app.llm.model_manager.settings")
    def test_ollama_metadata_source_and_streaming(self, settings):
        settings.OLLAMA_BASE_URL = "http://localhost:11434"
        settings.OLLAMA_MODEL = "local-configured"
        settings.ONLINE_API_KEY = ""
        settings.ONLINE_API_BASE_URL = ""
        settings.GEMINI_API_KEY = ""

        ollama_response = Response(
            {
                "models": [
                    {
                        "name": "edith:latest",
                        "details": {"family": "qwen3"},
                        "capabilities": ["completion", "tools"],
                    }
                ]
            }
        )
        with mock.patch("urllib.request.urlopen", return_value=ollama_response):
            self.manager.refresh_inventory(force=True)

        descriptor = self.state.get("ollama:edith:latest")
        self.assertIsNotNone(descriptor)
        self.assertEqual(descriptor.metadata_source, "ollama:api_tags")
        self.assertTrue(descriptor.supports_streaming)


class OfflineOperationTests(unittest.TestCase):
    """Unreachable providers are handled gracefully; local discovery still works offline."""

    def setUp(self):
        self.state = RuntimeStateManager()
        with mock.patch.object(ModelManager, "refresh_inventory", return_value={}), mock.patch.object(
            ModelManager, "_select_default"
        ):
            self.manager = ModelManager(self.state, allow_injected_state=True)

    @mock.patch("app.llm.model_manager.settings")
    def test_ollama_unavailable_graceful(self, settings):
        settings.OLLAMA_BASE_URL = "http://localhost:11434"
        settings.OLLAMA_MODEL = "local-configured"
        settings.ONLINE_API_KEY = ""
        settings.ONLINE_API_BASE_URL = ""
        settings.GEMINI_API_KEY = ""

        with mock.patch("urllib.request.urlopen", side_effect=OSError("offline")):
            result = self.manager.refresh_inventory(force=True)
        self.assertIn("ollama", result["unavailable"])
        self.assertEqual(result["discovered"], [])
        # Configured local model remains registered even though unreachable.
        self.assertIsNotNone(self.state.get("ollama:local-configured"))


class LiveOllamaDiscoveryTests(unittest.TestCase):
    """Live verification against a running Ollama instance."""

    @classmethod
    def setUpClass(cls):
        try:
            import urllib.request

            with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=3) as response:
                cls.payload = json.loads(response.read().decode())
        except (OSError, ImportError):
            cls.payload = None

    def setUp(self):
        self.state = RuntimeStateManager()
        with mock.patch.object(ModelManager, "refresh_inventory", return_value={}), mock.patch.object(
            ModelManager, "_select_default"
        ):
            self.manager = ModelManager(self.state, allow_injected_state=True)

    def test_live_ollama_discovery_metadata(self):
        if self.payload is None:
            self.skipTest("Ollama is not reachable")

        with mock.patch("app.llm.model_manager.settings") as settings:
            settings.OLLAMA_BASE_URL = "http://localhost:11434"
            settings.OLLAMA_MODEL = "edith:latest"
            settings.ONLINE_API_KEY = ""
            settings.ONLINE_API_BASE_URL = ""
            settings.GEMINI_API_KEY = ""
            result = self.manager.refresh_inventory(force=True)

        self.assertGreaterEqual(len(result["discovered"]), 1)
        discovered = self.state.get("ollama:edith:latest")
        self.assertIsNotNone(discovered)
        self.assertTrue(discovered.installed)
        self.assertTrue(_descriptor_reachable(discovered))
        self.assertEqual(discovered.metadata_source, "ollama:api_tags")
        self.assertTrue(discovered.supports_streaming)
        print(f"LIVE OLLAMA CATALOG: {discovered.key}; context={discovered.context_capacity}; "
              f"modalities={discovered.modalities}; source={discovered.metadata_source}; "
              f"streaming={discovered.supports_streaming}")


def _descriptor_reachable(descriptor):
    return bool(descriptor and descriptor.reachable)


if __name__ == "__main__":
    unittest.main()
