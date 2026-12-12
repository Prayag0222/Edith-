import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.memory.database import initialize_database
from app.memory.structured_service import StructuredMemoryService


class StructuredMemoryRoundTripTests(unittest.TestCase):
    """Duplicate-free update, retrieval, and deletion round trip.

    These assertions previously ran against the live database and required it
    to hold exactly 15 memories. They run now against an isolated temporary
    database so they are deterministic and never read or write production
    memory records.
    """

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.database_patch = patch(
            "app.memory.database.DATABASE_PATH",
            Path(self.temp_dir.name) / "memory.db",
        )
        self.database_patch.start()
        initialize_database()
        self.service = StructuredMemoryService()

    def tearDown(self):
        self.database_patch.stop()
        self.temp_dir.cleanup()

    def test_round_trip_update_without_duplication(self):
        # Seed two pre-existing memories so the "originals preserved" step has
        # something concrete to check.
        self.service.remember(
            "preference", "favorite_language", "Python"
        )
        self.service.remember("project", "learning_focus", "AI engineering")
        baseline_count = len(self.service.get_all())

        # 1. Create a memory.
        memory_id = self.service.remember(
            "project",
            "__edith_test_memory__",
            "Testing structured memory",
        )
        self.assertIsNotNone(memory_id)

        # 2. Update it. Remembering an existing type/key must update in place
        #    rather than create a second current row.
        updated_id = self.service.remember(
            "project",
            "__edith_test_memory__",
            "Updated structured memory",
        )
        self.assertNotEqual(updated_id, memory_id)

        matches = [
            item for item in self.service.get_all()
            if item["key"] == "__edith_test_memory__"
        ]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["value"], "Updated structured memory")

        history = self.service.get_history("project", "__edith_test_memory__")
        self.assertEqual(
            [item["value"] for item in history],
            ["Testing structured memory", "Updated structured memory"],
        )
        self.assertEqual(history[0]["status"], "historical")
        self.assertEqual(history[1]["status"], "current")

        # 3. Retrieval finds the updated current version.
        found = self.service.find("project", "__edith_test_memory__")
        self.assertIsNotNone(found)
        self.assertEqual(found["id"], updated_id)

        # 4. Deletion removes it.
        deleted = self.service.forget(updated_id)
        self.assertTrue(deleted)
        self.assertIsNone(
            self.service.find("project", "__edith_test_memory__")
        )

        # 5. The seeded pre-existing memories are preserved.
        final_memories = self.service.get_all()
        self.assertEqual(len(final_memories), baseline_count)
        self.assertIn(
            "Python",
            {item["value"] for item in final_memories},
        )


if __name__ == "__main__":
    unittest.main()