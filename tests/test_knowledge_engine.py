import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from app.experience.store import ExperienceStore
from app.knowledge.service import KnowledgeService
from app.memory.database import SCHEMA_VERSION, get_connection, initialize_database
from app.memory.structured_service import StructuredMemoryService


class KnowledgeEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path_patch = patch(
            "app.memory.database.DATABASE_PATH",
            Path(self.temp_dir.name) / "knowledge.db",
        )
        self.path_patch.start()
        initialize_database()

    def tearDown(self):
        self.path_patch.stop()
        self.temp_dir.cleanup()

    def _message(self, session_id, content):
        with get_connection() as connection:
            cursor = connection.execute(
                "INSERT INTO messages(session_id, role, content) "
                "VALUES (?, 'user', ?)",
                (session_id, content),
            )
            return cursor.lastrowid

    def _experience(self, session_id, message_id, tool_names):
        now = datetime.now(timezone.utc).isoformat()
        return ExperienceStore().record(
            session_id=session_id,
            user_message_id=message_id,
            assistant_message_id=None,
            started_at=now,
            ended_at=now,
            duration_ms=1,
            response_status="generated",
            task_outcome="unknown",
            tool_names=tool_names,
        )

    def test_projection_connects_source_and_experience_without_raw_text(self):
        source_id = self._message("project", "Built a local search workflow")
        unrelated_id = self._message("other", "Unrelated request")
        structured = StructuredMemoryService()
        memory_id = structured.remember(
            "project", "search_workflow", "Local search workflow",
            source_message_id=source_id,
        )
        trace_id = self._experience("project", source_id, ["search"])
        self._experience("other", unrelated_id, ["browser"])

        result = KnowledgeService().get_for_memory(memory_id)

        self.assertEqual(result["memory"]["id"], memory_id)
        self.assertEqual(
            [item["source_message_id"] for item in result["evidence"]],
            [source_id],
        )
        self.assertEqual([item["id"] for item in result["experiences"]], [trace_id])
        self.assertEqual(result["experiences"][0]["tool_names"], ["search"])
        self.assertEqual(result["experiences"][0]["task_outcome"], "unknown")
        self.assertNotIn("content", result["experiences"][0])

    def test_projection_includes_existing_history_relations(self):
        structured = StructuredMemoryService()
        old_source = self._message("history", "Using an old tool")
        old_id = structured.remember(
            "project", "tooling", "Old tool", source_message_id=old_source
        )
        new_source = self._message("history", "Switched to a new tool")
        structured.remember(
            "project", "tooling", "New tool", source_message_id=new_source
        )
        self._experience("history", old_source, ["old_tool"])

        result = KnowledgeService().get_for_memory(old_id)
        self.assertEqual(result["memory"]["status"], "historical")
        self.assertEqual(
            {item["relation_type"] for item in result["relations"]},
            {"superseded_by"},
        )
        self.assertEqual(len(result["experiences"]), 1)

    def test_missing_memory_and_invalid_identifiers_are_handled(self):
        service = KnowledgeService()
        self.assertIsNone(service.get_for_memory(9999))
        for invalid in (0, -1, True, "1"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    service.get_for_memory(invalid)

    def test_document_ingestion_preserves_source_concepts_and_claim_citations(self):
        service = KnowledgeService()
        ingested = service.ingest_document(
            source_uri="https://docs.example.test/orion",
            title="Orion technical note",
            publisher="Example Institute",
            published_at="2025-03-04",
            source_type="technical_document",
            text="Orion uses Python for its local data processing system.",
            metadata={"language": "en"},
            concepts=[{
                "name": "Orion",
                "entity_type": "project",
                "locator": "page 1",
                "chunk_index": 0,
            }],
            claims=[{
                "subject": "Orion",
                "subject_type": "project",
                "predicate": "uses runtime",
                "object": "Python",
                "object_entity": "Python",
                "object_type": "product",
                "locator": "page 1",
                "chunk_index": 0,
            }],
        )
        result = service.search("Orion uses runtime Python")

        self.assertEqual(ingested["chunk_count"], 1)
        self.assertFalse(ingested["duplicate_source"])
        self.assertEqual(len(result["chunks"]), 1)
        self.assertEqual(result["chunks"][0]["source"]["source_id"], ingested["source_id"])
        self.assertEqual(result["chunks"][0]["source"]["published_at"], "2025-03-04")
        self.assertEqual(result["chunks"][0]["source"]["metadata"], {"language": "en"})
        self.assertEqual(result["claims"][0]["object"], "Python")
        self.assertEqual(result["claims"][0]["evidence"][0]["locator"], "page 1")
        self.assertTrue(result["entities"])
        self.assertTrue(all("source" in item for item in result["entities"][0]["evidence"]))

    def test_duplicate_documents_and_claims_are_idempotent_and_multisourced(self):
        service = KnowledgeService()
        document = {
            "title": "A note",
            "text": "Ceres has a radius of 470 kilometers.",
            "claims": [{
                "subject": "Ceres",
                "predicate": "radius",
                "object": "470 kilometers",
                "locator": "page 2",
            }],
        }
        first = service.ingest_document(
            source_uri="https://one.example.test/ceres", **document
        )
        replay = service.ingest_document(
            source_uri="https://one.example.test/ceres", **document
        )
        second_source = service.ingest_document(
            source_uri="https://two.example.test/ceres", **document
        )

        self.assertTrue(replay["duplicate_source"])
        self.assertEqual(replay["source_id"], first["source_id"])
        self.assertEqual(second_source["new_claim_count"], 0)
        result = service.search("Ceres radius")
        self.assertEqual(len(result["claims"]), 1)
        self.assertEqual(len(result["claims"][0]["evidence"]), 2)

    def test_conflicting_claims_are_preserved_and_linked(self):
        service = KnowledgeService()
        for uri, value in (
            ("https://one.example.test/planet", "a planet"),
            ("https://two.example.test/planet", "a dwarf planet"),
        ):
            service.ingest_document(
                source_uri=uri,
                title="Classification reference",
                text=f"Pluto is {value}.",
                claims=[{
                    "subject": "Pluto",
                    "predicate": "classification",
                    "object": value,
                    "locator": "section 1",
                }],
            )
        result = service.search("Pluto classification")
        claims = result["claims"]
        self.assertEqual(len(claims), 2)
        self.assertTrue(all(claim["conflicting_claims"] for claim in claims))
        self.assertEqual(
            {claim["object"] for claim in claims},
            {"a planet", "a dwarf planet"},
        )

    def test_new_source_version_is_preserved_and_old_claim_is_marked_outdated(self):
        service = KnowledgeService()
        old = service.ingest_document(
            source_uri="https://docs.example.test/widget",
            title="Widget specification",
            published_at="2023-01-01",
            text="Widget supports protocol alpha.",
            claims=[{
                "subject": "Widget", "predicate": "protocol",
                "object": "alpha", "locator": "page 1",
            }],
        )
        new = service.ingest_document(
            source_uri="https://docs.example.test/widget",
            title="Widget specification",
            published_at="2025-01-01",
            text="Widget supports protocol beta.",
            claims=[{
                "subject": "Widget", "predicate": "protocol",
                "object": "beta", "locator": "page 1",
            }],
        )
        current = service.search("Widget protocol", include_outdated=False)
        history = service.search("Widget protocol", include_outdated=True)

        self.assertNotEqual(old["source_id"], new["source_id"])
        self.assertEqual({item["object"] for item in current["claims"]}, {"beta"})
        self.assertEqual({item["object"] for item in history["claims"]}, {"alpha", "beta"})
        outdated = next(item for item in history["claims"] if item["object"] == "alpha")
        self.assertTrue(outdated["is_outdated"])

    def test_external_source_can_be_explicitly_linked_to_memory_with_citation(self):
        service = KnowledgeService()
        source = service.ingest_document(
            source_uri="https://docs.example.test/vesper",
            title="VESPER notes",
            text="VESPER uses local SQLite storage.",
        )
        with get_connection() as connection:
            chunk_id = connection.execute(
                "SELECT id FROM knowledge_chunks WHERE source_id = ?",
                (source["source_id"],),
            ).fetchone()["id"]
        message_id = self._message("personal", "I use VESPER for my assistant")
        memory_id = StructuredMemoryService().remember(
            "project", "assistant", "VESPER", source_message_id=message_id
        )
        linked = service.link_to_memory(
            source_id=source["source_id"],
            memory_id=memory_id,
            chunk_id=chunk_id,
            relation_type="context",
        )
        repeated = service.link_to_memory(
            source_id=source["source_id"],
            memory_id=memory_id,
            chunk_id=chunk_id,
            relation_type="context",
        )
        profile = service.get_for_memory(memory_id)

        self.assertTrue(linked["created"])
        self.assertFalse(repeated["created"])
        self.assertEqual(profile["external_knowledge"][0]["relation_type"], "context")
        self.assertEqual(profile["memory"]["value"], "VESPER")

    def test_schema_v8_migration_adds_knowledge_tables_preserving_memory(self):
        message_id = self._message("migration", "Existing personal note")
        memory_id = StructuredMemoryService().remember(
            "fact", "existing_note", "Preserved", source_message_id=message_id
        )
        with get_connection() as connection:
            connection.execute("DROP TRIGGER IF EXISTS knowledge_chunks_fts_insert")
            connection.execute("DROP TRIGGER IF EXISTS knowledge_chunks_fts_delete")
            connection.execute("DROP TRIGGER IF EXISTS knowledge_chunks_fts_update")
            connection.execute("DROP TABLE IF EXISTS knowledge_chunk_fts")
            for table in (
                "knowledge_memory_links", "knowledge_claim_evidence",
                "knowledge_entity_evidence", "knowledge_claims",
                "knowledge_entities", "knowledge_chunks", "knowledge_sources",
            ):
                connection.execute(f"DROP TABLE IF EXISTS {table}")
            connection.execute("PRAGMA user_version = 8")

        initialize_database()
        with get_connection() as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            tables = {
                row["name"] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            self.assertIn("reasoning_strategy_versions", tables)
            self.assertIn("strategy_evaluations", tables)
            self.assertEqual(
                connection.execute(
                    "SELECT value FROM structured_memories WHERE id = ?",
                    (memory_id,),
                ).fetchone()["value"],
                "Preserved",
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM messages WHERE id = ?", (message_id,)
                ).fetchone()[0],
                1,
            )


if __name__ == "__main__":
    unittest.main()
