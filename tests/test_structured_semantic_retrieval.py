"""Semantic structured retrieval: recall that lexical term overlap misses."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.memory.message_store import save_message
from app.memory.service import MemoryService
from app.memory.structured_service import StructuredMemoryService
from app.memory.structured_store import upsert_structured_memory
from app.memory.structured_vectors import load_structured_embeddings


class _SemanticStubEmbeddings:
    """A tiny, fixed semantic space for the paraphrase fixture.

    "gym" and "working out"/"morning" share a direction; the unrelated
    gardening record is orthogonal, so it must never be retrieved.
    """

    GYM = (1.0, 0.0, 0.0)
    GARDEN = (0.0, 1.0, 0.0)

    def encode(self, text):
        lowered = text.casefold()
        if "garden" in lowered or "tomato" in lowered:
            return list(self.GARDEN)
        return list(self.GYM)


class StructuredSemanticRetrievalTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "memory.db"
        self.database_path_patch = patch(
            "app.memory.database.DATABASE_PATH",
            self.database_path,
        )
        self.database_path_patch.start()

    def tearDown(self):
        self.database_path_patch.stop()
        self.temp_dir.cleanup()

    def _service(self):
        service = MemoryService.__new__(MemoryService)
        service.embedding_service = _SemanticStubEmbeddings()
        service.structured_memory = StructuredMemoryService(
            embedding_service=service.embedding_service,
        )
        return service

    def test_paraphrased_query_recalls_memory_without_lexical_overlap(self):
        service = self._service()
        service.structured_memory.remember(
            "preference",
            "workout_preference",
            "Prefers working out in the morning.",
            importance=0.8,
        )

        results = service.search_structured_memories(
            "When do I usually go to the gym?"
        )

        self.assertEqual(
            [memory["key"] for memory in results],
            ["workout_preference"],
        )
        self.assertIsNotNone(results[0]["semantic_score"])
        self.assertGreaterEqual(results[0]["semantic_score"], 0.30)

    def test_unrelated_memory_is_not_retrieved(self):
        service = self._service()
        service.structured_memory.remember(
            "preference",
            "workout_preference",
            "Prefers working out in the morning.",
        )
        service.structured_memory.remember(
            "project",
            "garden_project",
            "Growing tomatoes in the garden.",
        )

        results = service.search_structured_memories(
            "When do I usually go to the gym?"
        )
        keys = {memory["key"] for memory in results}
        self.assertIn("workout_preference", keys)
        self.assertNotIn("garden_project", keys)

    def test_lexical_ranking_still_wins_over_semantic_only(self):
        service = self._service()
        service.structured_memory.remember(
            "preference",
            "gym_time",
            "Gym at 6 AM.",
        )
        service.structured_memory.remember(
            "habit",
            "morning_routine",
            "Prefers working out in the morning.",
        )

        results = service.search_structured_memories("What is my gym time?")
        self.assertEqual(results[0]["key"], "gym_time")
        self.assertIn(
            "morning_routine",
            {memory["key"] for memory in results},
        )

    def test_embedding_failure_does_not_block_structured_write(self):
        class BrokenEmbeddings:
            def encode(self, _text):
                raise RuntimeError("model unavailable")

        structured = StructuredMemoryService(
            embedding_service=BrokenEmbeddings()
        )
        with self.assertLogs("app.memory.structured_service", level="WARNING"):
            memory_id = structured.remember(
                "preference", "preferred_editor", "VS Code"
            )

        self.assertIsNotNone(memory_id)
        self.assertEqual(
            structured.find("preference", "preferred_editor")["value"],
            "VS Code",
        )
        self.assertEqual(load_structured_embeddings(), {})

    def test_lexical_fallback_when_no_vectors_exist(self):
        # A memory written directly through the store has no vector at all.
        upsert_structured_memory(
            "preference", "preferred_editor", "Visual Studio Code"
        )

        service = self._service()
        results = service.search_structured_memories("preferred editor")
        self.assertEqual(results[0]["value"], "Visual Studio Code")
        self.assertIsNone(results[0]["semantic_score"])

    def test_embeddings_survive_reopen(self):
        service = self._service()
        memory_id = service.structured_memory.remember(
            "preference", "workout_preference", "Prefers working out in the morning."
        )
        self.assertIn(memory_id, load_structured_embeddings())

        reopened = self._service()
        results = reopened.search_structured_memories(
            "When do I usually go to the gym?"
        )
        self.assertEqual(results[0]["id"], memory_id)

    def test_backfill_is_idempotent(self):
        upsert_structured_memory(
            "preference", "workout_preference", "Prefers working out in the morning."
        )
        service = self._service()

        first = service.structured_memory.backfill_embeddings()
        second = service.structured_memory.backfill_embeddings()

        self.assertEqual(first["embedded"], 1)
        self.assertEqual(first["failed"], 0)
        self.assertEqual(second["embedded"], 0)
        self.assertEqual(second["skipped"], 1)

    def test_forget_removes_embedding(self):
        service = self._service()
        memory_id = service.structured_memory.remember(
            "preference", "workout_preference", "Prefers working out in the morning."
        )
        self.assertIn(memory_id, load_structured_embeddings())

        service.structured_memory.forget(memory_id)
        self.assertNotIn(memory_id, load_structured_embeddings())


class StructuredEvidencePersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "memory.db"
        self.database_path_patch = patch(
            "app.memory.database.DATABASE_PATH",
            self.database_path,
        )
        self.database_path_patch.start()

    def tearDown(self):
        self.database_path_patch.stop()
        self.temp_dir.cleanup()

    def test_source_message_reference_is_preserved(self):
        source_message_id = save_message(
            "semantic-session", "user", "I prefer working out in the morning."
        )
        structured = StructuredMemoryService(
            embedding_service=_SemanticStubEmbeddings()
        )
        memory_id = structured.remember(
            "preference",
            "workout_preference",
            "Prefers working out in the morning.",
            source_message_id=source_message_id,
        )

        stored = structured.find("preference", "workout_preference")
        self.assertEqual(stored["id"], memory_id)
        self.assertEqual(stored["source_message_id"], source_message_id)


if __name__ == "__main__":
    unittest.main()