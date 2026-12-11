import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.memory.database import get_connection
from app.memory.message_store import save_message
from app.memory.structured_service import StructuredMemoryService
from app.memory.structured_store import save_structured_memory
from app.memory.workers.worker_manager import BackgroundMemoryWorker


class StructuredMemoryConsolidationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_patch = patch(
            "app.memory.database.DATABASE_PATH",
            Path(self.temp_dir.name) / "memory.db",
        )
        self.db_patch.start()
        self.memory = StructuredMemoryService()

    def tearDown(self):
        self.db_patch.stop()
        self.temp_dir.cleanup()

    def test_consolidation_links_duplicates_and_preserves_conflicts_and_sources(self):
        source_a = save_message("s", "user", "Project alpha is active.")
        source_b = save_message("s", "user", "Project alpha remains active.")
        duplicate_a = save_structured_memory("project", "workstream", "Project Alpha")
        duplicate_b = save_structured_memory("project", "workstream", " project   alpha ")
        conflict_id = save_structured_memory("project", "workstream", "Project Beta")

        connection = get_connection()
        try:
            connection.execute(
                "UPDATE structured_memories SET confidence = ?, importance = ?, source_message_id = ? WHERE id = ?",
                (0.7, 0.6, source_a, duplicate_a),
            )
            connection.execute(
                "UPDATE structured_memories SET confidence = ?, importance = ?, source_message_id = ? WHERE id = ?",
                (0.95, 0.9, source_b, duplicate_b),
            )
            connection.commit()
        finally:
            connection.close()

        result = self.memory.consolidate()
        self.assertEqual(result["consolidated"], 1)
        self.assertEqual(len(result["conflicts"]), 1)

        current = self.memory.get_all()
        alpha = next(row for row in current if row["value"] == "project   alpha")
        self.assertEqual(alpha["id"], duplicate_b)
        self.assertEqual(alpha["confidence"], 0.95)
        self.assertEqual(alpha["importance"], 0.9)

        history = self.memory.get_history("project", "workstream")
        self.assertEqual(len(history), 3)
        self.assertEqual(
            {row["source_message_id"] for row in history if row["source_message_id"]},
            {source_a, source_b},
        )
        duplicate_link = next(
            relation for relation in self.memory.get_relations(duplicate_a)
            if relation["relation_type"] == "duplicate_of"
        )
        self.assertEqual(duplicate_link["target_memory_id"], duplicate_b)

        self.assertTrue(
            self.memory.resolve_conflict("project", "workstream", conflict_id)
        )
        self.assertEqual(
            [row["id"] for row in self.memory.get_all()
             if row["key"] == "workstream"],
            [conflict_id],
        )
        self.assertTrue(
            any(
                relation["relation_type"] == "resolved_to"
                for relation in self.memory.get_relations(duplicate_b)
            )
        )

    def test_new_explicit_start_closes_previous_interval_and_links_versions(self):
        old_id = self.memory.remember(
            "preference", "preferred_editor", "Editor A",
            valid_from="2024-01-01",
        )
        new_id = self.memory.remember(
            "preference", "preferred_editor", "Editor B",
            valid_from="2025-03-10",
        )
        history = self.memory.get_history("preference", "preferred_editor")
        self.assertEqual(history[0]["id"], old_id)
        self.assertEqual(history[0]["valid_to"], "2025-03-09T23:59:59.999999")
        self.assertEqual(history[1]["id"], new_id)
        self.assertEqual(
            self.memory.get_relations(old_id)[0]["relation_type"],
            "superseded_by",
        )

    def test_related_memory_detection_returns_suggestions_without_graph_edges(self):
        first_id = self.memory.remember(
            "project", "orion_release", "Orion release planning status",
        )
        related_id = self.memory.remember(
            "fact", "release_calendar", "Orion release planning dates",
        )
        suggestions = self.memory.find_related(first_id)
        self.assertIn(related_id, {item["id"] for item in suggestions})
        self.assertEqual(
            {relation["relation_type"] for relation in self.memory.get_relations(first_id)},
            set(),
        )

    def test_extraction_schedules_consolidation_on_separate_worker(self):
        save_structured_memory("project", "archive", "Blue Archive")
        save_structured_memory("project", "archive", "blue archive")

        class MemoryService:
            def store_message(self, *_args):
                return 1

        class Manager:
            structured_memory = StructuredMemoryService()

            def process_message(self, _message, source_message_id=None):
                return [{"type": "project", "key": "archive", "value": "Blue Archive"}]

        worker = BackgroundMemoryWorker(MemoryService(), Manager())
        try:
            worker.submit_extraction("The archive is Blue Archive.")
            worker.wait_until_idle()
        finally:
            worker.close()

        self.assertEqual(len(Manager.structured_memory.get_all()), 1)


if __name__ == "__main__":
    unittest.main()
