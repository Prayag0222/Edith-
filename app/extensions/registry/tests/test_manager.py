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

    def test_activation_requires_explicit_host_authorization(self):
        ext_dir = self.test_dir / "ext2"
        ext_dir.mkdir()
        (ext_dir / "main.py").write_text("from app.extensions.core.base import BaseExtension\n"
                                          "class Extension(BaseExtension):\n"
                                          " def initialize(self): pass\n"
                                          " def shutdown(self): pass\n", encoding="utf-8")
        manifest = {"id": "ext2", "name": "Test", "version": "1.0.0", "type": "tool",
                    "permissions": ["files.read"]}
        self.assertTrue(self.manager.register_extension("ext2", manifest, str(ext_dir)))
        self.assertFalse(self.manager.enable_extension("ext2"))

        approved = ExtensionManager(str(self.test_dir), str(self.registry_file),
                                    activation_authorizer=lambda _extension_id, _manifest: True)
        self.assertTrue(approved.enable_extension("ext2"))
        self.assertIsNotNone(approved.load_extension("ext2"))

    def test_manifest_and_registered_code_integrity_are_checked(self):
        ext_dir = self.test_dir / "ext3"
        ext_dir.mkdir()
        source = "from app.extensions.core.base import BaseExtension\nclass Extension(BaseExtension):\n def initialize(self): pass\n def shutdown(self): pass\n"
        (ext_dir / "main.py").write_text(source, encoding="utf-8")
        invalid = {"id": "ext3", "name": "Test", "version": "1.0.0", "type": "tool",
                   "enabled": True}
        self.assertFalse(self.manager._validate_manifest(invalid))
        manifest = {"id": "ext3", "name": "Test", "version": "1.0.0", "type": "tool"}
        self.assertTrue(self.manager.register_extension("ext3", manifest, str(ext_dir)))
        approved = ExtensionManager(str(self.test_dir), str(self.registry_file),
                                    activation_authorizer=lambda _extension_id, _manifest: True)
        self.assertTrue(approved.enable_extension("ext3"))
        (ext_dir / "main.py").write_text(source + "# modified after registration\n", encoding="utf-8")
        self.assertIsNone(approved.load_extension("ext3"))

if __name__ == '__main__':
    unittest.main()
