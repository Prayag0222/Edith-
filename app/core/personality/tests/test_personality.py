"""
Tests for personality identity and behavior consistency.
"""

import unittest
from pathlib import Path
import sys

PROJECT_ROOT = Path("D:/Edith")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.personality.identity import VESPER_IDENTITY
from app.core.personality.behavior import VESPER_BEHAVIOR
from app.core.personality.manager import PersonalityManager
from unittest.mock import patch
import tempfile
from app.memory.database import initialize_database
from app.memory.structured_service import StructuredMemoryService

class PersonalityTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.database_patch = patch(
            "app.memory.database.DATABASE_PATH",
            Path(self.temp_dir.name) / "memory.db",
        )
        self.database_patch.start()
        initialize_database()
        self.memory_service = StructuredMemoryService()
        self.personality = PersonalityManager(self.memory_service)

    def tearDown(self):
        self.database_patch.stop()
        self.temp_dir.cleanup()

    def test_identity_contains_name(self):
        self.assertIn("VESPER", VESPER_IDENTITY)

    def test_behavior_present(self):
        self.assertIsNotNone(VESPER_BEHAVIOR)
        self.assertGreater(len(VESPER_BEHAVIOR), 0)

    def test_system_prompt_generation(self):
        prompt = self.personality.build_system_prompt(
            "test identity",
            "test memory",
            "test runtime"
        )
        self.assertIn("test identity", prompt)
        self.assertIn("test memory", prompt)
        self.assertIn("test runtime", prompt)

if __name__ == "__main__":
    unittest.main()
