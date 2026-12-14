import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import unittest
import json
import shutil
import tempfile
from pathlib import Path
from app.extensions.registry.manager import ExtensionManager
from app.extensions.registry.capability_engine import CapabilityDiscoveryEngine
from app.extensions.registry.evolution import EvolutionManager
from app.extensions.registry.skill_builder import SkillBuilder
from app.tools.permissions import PermissionManager
from unittest.mock import MagicMock

class TestPhase2CIntegration(unittest.TestCase):
    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp())
        self.registry_file = self.test_dir / "registry.json"
        (self.test_dir / "registry").mkdir()
        (self.test_dir / "registry" / "ext1").mkdir()
        self.perm_manager = PermissionManager()
        self.manager = ExtensionManager(str(self.test_dir), str(self.registry_file), self.perm_manager)
        self.mock_registry = MagicMock()
        self.mock_registry.schemas.return_value = {}
        self.cap_engine = CapabilityDiscoveryEngine(self.mock_registry, self.manager)
        self.evolution = EvolutionManager(str(self.test_dir))
        self.skill_builder = SkillBuilder(str(self.test_dir))

    def tearDown(self):
        shutil.rmtree(self.test_dir)

    def test_end_to_end_workflow(self):
        # 1. Detect capability gap
        self.assertTrue(self.cap_engine.identify_missing_capability("web-search"))

        # 2. Generate and persist skill
        skill_def = self.skill_builder.generate_skill("web-search", "Use search tool")
        self.skill_builder.save_skill(skill_def)

        # 3. Discover new capability
        # Simulating registration
        self.manager.registry[skill_def["id"]] = {
            "manifest": skill_def,
            "path": str(self.test_dir / "skills" / skill_def["id"]),
            "enabled": True
        }
        self.assertFalse(self.cap_engine.identify_missing_capability("web-search"))

        # 4. Test Evolution Manager versioning
        ext1_dir = self.test_dir / "registry" / "ext1"
        with open(ext1_dir / "version.json", "w") as f:
            json.dump({"version": "0.9.0"}, f)

        self.evolution.create_version("ext1", {"id": "ext1", "version": "1.0.0"})
        # Should have created version 1.0.0 backup
        self.assertTrue((self.test_dir / "registry" / "ext1_v1.0.0").exists())

if __name__ == '__main__':
    unittest.main()
