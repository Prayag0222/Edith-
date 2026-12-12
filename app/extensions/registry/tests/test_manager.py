import unittest
import json
import os
import shutil
import tempfile
from pathlib import Path
from app.extensions.registry.manager import ExtensionManager
from app.extensions.core.base import BaseExtension

class MockExtension(BaseExtension):
    def initialize(self):
        pass
    def execute(self, action, args):
        return {"ok": True}

class TestExtensionManager(unittest.TestCase):
    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp())
        self.registry_file = self.test_dir / "registry.json"
        self.manager = ExtensionManager(str(self.test_dir), str(self.registry_file))

    def tearDown(self):
        shutil.rmtree(self.test_dir)

    def test_discover_and_register(self):
        ext_dir = self.test_dir / "ext1"
        ext_dir.mkdir()
        manifest = {
            "id": "ext1",
            "name": "Test Extension",
            "version": "1.0.0",
            "type": "skill"
        }
        with open(ext_dir / "manifest.json", "w") as f:
            json.dump(manifest, f)

        discovered = self.manager.discover_extensions()
        self.assertIn("ext1", discovered)

        registered = self.manager.register_extension("ext1", discovered["ext1"]["manifest"], discovered["ext1"]["path"])
        self.assertTrue(registered)
        self.assertIn("ext1", self.manager.registry)

    def test_load_disabled_fails(self):
        # Register and don't enable
        self.manager.registry["ext1"] = {
            "manifest": {"id": "ext1"},
            "path": str(self.test_dir / "ext1"),
            "enabled": False
        }
        # Attempt to load
        loaded = self.manager.load_extension("ext1")
        self.assertIsNone(loaded)

if __name__ == '__main__':
    unittest.main()
