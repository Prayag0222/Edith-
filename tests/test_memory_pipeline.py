import re
import sqlite3
import unittest
from unittest.mock import Mock, patch

from app.core.assistant import VesperAssistant
from app.conversation.service import ConversationService
from app.llm.client import OllamaClient
from app.memory.service import MemoryService
from app.memory.structured_service import StructuredMemoryService


class MemoryPipelineTests(unittest.TestCase):
    def test_structured_and_episodic_context_reach_final_system_payload(self):
        service = MemoryService.__new__(MemoryService)
        episodic = [
            {
                "message_id": index,
                "score": 0.9,
                "role": "user",
                "content": f"Earlier detail {index}: " + ("x" * 780),
                "created_at": "2026-12-08 10:00:00",
                "is_match": True,
            }
            for index in range(15)
        ]
        structured = [
            {
                "id": 5,
                "type": "preference",
                "key": "preferred_language",
                "value": "Hindi",
                "updated_at": "2026-12-08 10:00:00",
                "confidence": 0.82,
                "source_message_id": 41,
                "valid_from": "2026-01-01",
                "valid_to": "2026-12-31",
            }
        ]
        service._retrieve_memories = Mock(return_value=episodic)
        service.search_structured_memories = Mock(return_value=structured)

        with self.assertLogs("app.memory.service", level="INFO") as captured:
            context = service.build_memory_context("What language do I prefer?")

        self.assertLessEqual(len(context), 6000)
        self.assertIn("preferred_language = Hindi", context)
        self.assertIn("confidence=0.82", context)
        self.assertIn("valid from 2026-01-01", context)
        self.assertIn("source message #41", context)
        self.assertIn("Earlier detail 0:", context)
        self.assertIn("RELEVANT MEMORIES FROM PREVIOUS CONVERSATIONS", context)
        log_line = " ".join(captured.output)
        match = re.search(
            r"retrieval=([\d.]+)ms episodic=15 structured=1 injected=(\d+)",
            log_line,
        )
        self.assertIsNotNone(match)
        self.assertGreater(float(match.group(1)), 0)
        self.assertGreaterEqual(int(match.group(2)), 2)
        self.assertLess(int(match.group(2)), 16)

        class Memory:
            context_calls = 0

            def get_context(self, _query):
                self.context_calls += 1
                return context

            def store_message(self, *_args):
                return 1

        class Worker:
            def wait_for_persistence(self):
                pass

            def submit_message(self, *_args):
                pass

            def submit_extraction(self, *_args, **_kwargs):
                pass

        client = OllamaClient.__new__(OllamaClient)
        client.edith = VesperAssistant()
        captured_payload = {}

        class LLM:
            def generate_stream(self, messages, memory_context=""):
                captured_payload["messages"] = client._build_messages(
                    messages,
                    memory_context,
                )
                yield "Your preferred language is Hindi."

        conversation = ConversationService(Memory(), Worker())
        VesperAssistant().respond(
            conversation,
            LLM(),
            object(),
            "What language do I prefer?",
        )

        system_content = captured_payload["messages"][0]["content"]
        self.assertIn("preferred_language = Hindi", system_content)
        self.assertIn("Earlier detail 0:", system_content)
        self.assertIn("Use relevant memories to answer the question directly", system_content)
        self.assertIn("saved current state", system_content)
        self.assertEqual(conversation.memory_service.context_calls, 1)
        service._retrieve_memories.assert_called_once()
        service.search_structured_memories.assert_called_once()

    def test_structured_preference_update_preserves_history(self):
        uri = "file:vesper_structured_memory_test?mode=memory&cache=shared"
        anchor = sqlite3.connect(uri, uri=True)
        anchor.row_factory = sqlite3.Row
        anchor.execute(
            """CREATE TABLE structured_memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                type TEXT NOT NULL,
                key TEXT NOT NULL,
                value TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                importance REAL NOT NULL DEFAULT 0.5,
                confidence REAL,
                source_message_id INTEGER,
                valid_from TEXT,
                valid_to TEXT,
                status TEXT NOT NULL DEFAULT 'current'
            )"""
        )
        anchor.execute(
            """CREATE TABLE structured_memory_relations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_memory_id INTEGER NOT NULL,
                target_memory_id INTEGER NOT NULL,
                relation_type TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (source_memory_id, target_memory_id, relation_type)
            )"""
        )
        anchor.commit()

        def connection():
            result = sqlite3.connect(uri, uri=True)
            result.row_factory = sqlite3.Row
            return result

        try:
            with patch(
                "app.memory.structured_store.get_connection",
                side_effect=connection,
            ):
                service = StructuredMemoryService()
                first_id = service.remember(
                    "preference",
                    "preferred_language",
                    "English",
                )
                second_id = service.remember(
                    "preference",
                    "preferred_language",
                    "Hindi",
                )
                current = service.find(
                    "preference",
                    "preferred_language",
                )
                history = service.get_history(
                    "preference",
                    "preferred_language",
                )

            self.assertNotEqual(first_id, second_id)
            self.assertEqual(current["value"], "Hindi")
            self.assertEqual(
                [(item["value"], item["status"]) for item in history],
                [("English", "historical"), ("Hindi", "current")],
            )
        finally:
            anchor.close()


if __name__ == "__main__":
    unittest.main()
