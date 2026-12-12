"""End-to-end memory reliability: real services, workers, and DB, isolated.

Uses a deterministic embedding stub (not the real model) so paraphrase recall
is reproducible. The real-model paraphrase check is measured separately.
"""

import queue
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app.conversation.service import ConversationService
from app.core.assistant import VesperAssistant
from app.memory.database import initialize_database
from app.memory.manager import MemoryManager
from app.memory.service import MemoryService
from app.memory.message_store import load_session_messages
from app.memory.structured_service import StructuredMemoryService
from app.memory.structured_store import save_structured_memory
from app.memory.structured_vectors import load_structured_embeddings
from app.memory.workers.persistence_worker import PersistenceWorker
from app.memory.workers.worker_manager import BackgroundMemoryWorker


class _DeterministicEmbeddings:
    """Maps workout concepts to one direction, unrelated text elsewhere."""

    def encode(self, text):
        lowered = text.casefold()
        if any(
            term in lowered
            for term in ("gym", "workout", "working out", "morning", "exercise")
        ):
            return [1.0, 0.0, 0.0]
        if "garden" in lowered or "tomato" in lowered:
            return [0.0, 1.0, 0.0]
        return [0.0, 0.0, 1.0]


class _ExtractionLLM:
    """Fenced JSON with one valid candidate and two invalid candidates."""

    def generate(self, messages):
        del messages
        return """```json
        {"memories": [
            {"type": "preference", "key": "preferred_editor",
             "value": "Prefers VS Code for coding.", "confidence": 0.95,
             "importance": 0.8, "valid_from": null, "valid_to": null},
            {"type": "unsupported_type", "key": "bad_type", "value": "x"},
            {"type": "fact", "key": "bad_score", "value": "y", "confidence": 1.5}
        ]}
        ```"""


class _ResponseLLM:
    def generate_stream(self, messages, memory_context=""):
        del messages, memory_context
        yield "Acknowledged."


class MemoryEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.database_path = Path(self.temp_dir.name) / "memory.db"
        self.db_patch = patch(
            "app.memory.database.DATABASE_PATH", self.database_path
        )
        self.embedding_patch = patch(
            "app.memory.service.EmbeddingService", _DeterministicEmbeddings
        )
        self.backup_patch = patch("app.memory.service.schedule_backup")
        self.db_patch.start()
        self.embedding_patch.start()
        self.backup_patch.start()
        initialize_database()

    def tearDown(self):
        self.backup_patch.stop()
        self.embedding_patch.stop()
        self.db_patch.stop()
        self.temp_dir.cleanup()

    def test_user_turn_extracts_valid_memories_and_persists_messages(self):
        memory = MemoryService()
        manager = MemoryManager(
            _ExtractionLLM(), embedding_service=memory.embedding_service
        )
        worker = BackgroundMemoryWorker(memory, manager)
        conversation = ConversationService(memory, worker)

        response = VesperAssistant().respond(
            conversation, _ResponseLLM(), manager, "I prefer VS Code for coding."
        )
        self.assertEqual(response, "Acknowledged.")
        worker.wait_until_idle()
        worker.close()

        # Valid candidate survived; invalid candidates were rejected in isolation.
        self.assertEqual(manager.last_extraction_stats["saved"], 1)
        self.assertEqual(manager.last_extraction_stats["failed"], 0)
        found = memory.structured_memory.find("preference", "preferred_editor")
        self.assertEqual(found["value"], "Prefers VS Code for coding.")
        self.assertIn(found["id"], load_structured_embeddings())

        # Both user and assistant messages persisted.
        messages = load_session_messages(conversation.session_id)
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"])

        # Restart recovery: new service reopens DB, backfill is idempotent,
        # and structured memory + vectors are still intact.
        reopened = MemoryService()
        found_after = reopened.structured_memory.find(
            "preference", "preferred_editor"
        )
        self.assertEqual(found_after["id"], found["id"])
        self.assertEqual(len(load_structured_embeddings()), 1)
        result = reopened.search_structured_memories("preferred editor")
        self.assertEqual(result[0]["value"], "Prefers VS Code for coding.")

    def test_preexisting_memory_is_backfilled_on_startup(self):
        # A memory saved before vectors existed has no embedding.
        seeded_id = StructuredMemoryService().remember(
            "preference",
            "workout_preference",
            "Prefers working out in the morning.",
        )
        self.assertEqual(load_structured_embeddings(), {})

        # Startup backfill indexes it.
        service = MemoryService()
        self.assertIn(seeded_id, load_structured_embeddings())

        # Paraphrase query with no lexical overlap recalls it semantically.
        result = service.search_structured_memories(
            "When do I usually go to the gym?"
        )
        self.assertEqual(result[0]["id"], seeded_id)
        self.assertGreaterEqual(result[0]["semantic_score"], 0.30)

    def test_temporal_update_closes_interval(self):
        service = MemoryService()
        old_id = service.structured_memory.remember(
            "preference", "preferred_editor", "Vim", valid_from="2021-01-01"
        )
        new_id = service.structured_memory.remember(
            "preference", "preferred_editor", "VS Code", valid_from="2024-01-01"
        )
        history = service.structured_memory.get_history(
            "preference", "preferred_editor"
        )
        self.assertEqual(history[0]["id"], old_id)
        self.assertEqual(history[0]["valid_to"], "2023-12-31T23:59:59.999999")
        self.assertEqual(history[1]["id"], new_id)
        current = service.search_structured_memories("preferred editor")
        self.assertEqual(current[0]["value"], "VS Code")

    def test_conflict_marker_and_resolution(self):
        first = save_structured_memory("project", "deployment_region", "North region")
        second = save_structured_memory(
            "project", "deployment_region", "South region"
        )
        service = MemoryService()
        result = service.search_structured_memories("deployment region")
        self.assertTrue(all(m.get("retrieval_conflict") for m in result))
        self.assertEqual(len(result), 2)

        service.structured_memory.resolve_conflict(
            "project", "deployment_region", first
        )
        current = service.search_structured_memories("deployment region")
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]["id"], first)
        self.assertFalse(current[0].get("retrieval_conflict"))


class _FlakyMemoryService:
    def __init__(self):
        self.calls = 0
        self.first_attempt = threading.Event()
        self.second_started = threading.Event()
        self.release = threading.Event()

    def store_message(self, session_id, role, content):
        self.calls += 1
        if self.calls == 1:
            self.first_attempt.set()
            raise RuntimeError("transient failure")
        self.second_started.set()
        self.release.wait(timeout=5)
        return 42


class _AlwaysFailMemoryService:
    def store_message(self, session_id, role, content):
        raise RuntimeError("permanent failure")


class PersistenceReceiptTests(unittest.TestCase):
    def test_receipt_not_signaled_until_retry_succeeds(self):
        service = _FlakyMemoryService()
        worker = PersistenceWorker(service)
        task_queue = queue.Queue()
        errors = []
        receipt = {
            "event": threading.Event(), "message_id": None, "error": None
        }
        thread = threading.Thread(
            target=worker.run, args=(task_queue, lambda t, e: errors.append((t, e)))
        )
        thread.start()
        task_queue.put(
            {
                "session_id": "s", "role": "user", "content": "hi",
                "receipt": receipt,
            }
        )
        self.assertTrue(service.second_started.wait(timeout=5))
        # After the first transient failure, the receipt is NOT signaled.
        self.assertFalse(receipt["event"].is_set())
        service.release.set()
        task_queue.join()
        self.assertTrue(receipt["event"].is_set())
        self.assertIsNone(receipt["error"])
        self.assertEqual(receipt["message_id"], 42)
        self.assertEqual(errors, [])
        task_queue.put(None)
        thread.join(timeout=5)

    def test_receipt_signaled_on_terminal_failure(self):
        worker = PersistenceWorker(_AlwaysFailMemoryService())
        task_queue = queue.Queue()
        errors = []
        receipt = {
            "event": threading.Event(), "message_id": None, "error": None
        }
        thread = threading.Thread(
            target=worker.run, args=(task_queue, lambda t, e: errors.append((t, e)))
        )
        thread.start()
        task_queue.put(
            {
                "session_id": "s", "role": "user", "content": "hi",
                "receipt": receipt,
            }
        )
        task_queue.join()
        self.assertTrue(receipt["event"].is_set())
        self.assertIsNotNone(receipt["error"])
        self.assertEqual(len(errors), 1)
        task_queue.put(None)
        thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()