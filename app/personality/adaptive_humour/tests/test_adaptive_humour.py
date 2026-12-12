"""
Tests for adaptive humour engine and preference management.
"""

import json
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

# Set up test environment
import sys
# Project root is D:\Edith
PROJECT_ROOT = Path("D:/Edith")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.memory.database import initialize_database
from app.memory.structured_service import StructuredMemoryService
from app.personality.adaptive_humour.humour_preferences import HumourPreferenceManager
from app.personality.adaptive_humour.humour_engine import HumourEngine

class AdaptiveHumourTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.database_patch = patch(
            "app.memory.database.DATABASE_PATH",
            Path(self.temp_dir.name) / "memory.db",
        )
        self.database_patch.start()
        initialize_database()
        self.memory_service = StructuredMemoryService()
        self.pref_manager = HumourPreferenceManager(self.memory_service)
        self.humour_engine = HumourEngine(self.pref_manager)

    def tearDown(self):
        self.database_patch.stop()
        self.temp_dir.cleanup()

    def test_preference_persistence(self):
        # Update preference
        self.pref_manager.preferences.intensity = 0.8
        self.pref_manager.save_preferences()

        # Reload manager to verify persistence
        new_manager = HumourPreferenceManager(self.memory_service)
        self.assertEqual(new_manager.get_preferences().intensity, 0.8)

    def test_humour_engine_adaptation(self):
        # Set low intensity - should return no humour
        self.pref_manager.preferences.intensity = 0.1
        self.assertEqual(self.humour_engine.generate_humour("context"), "")

        # Set high intensity - should return humour
        self.pref_manager.preferences.intensity = 0.9
        humour = self.humour_engine.generate_humour("context")
        self.assertIn("Learned humour intensity: 0.90", humour)

if __name__ == "__main__":
    unittest.main()
