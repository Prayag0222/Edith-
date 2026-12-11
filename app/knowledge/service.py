"""Provenance-based projection over structured memories and experiences."""

import json

from app.memory.database import get_connection
from app.knowledge.ingestion import ingest_document
from app.knowledge.retrieval import search_knowledge


class KnowledgeService:
    """Connect existing records without copying them into a new graph."""

    def ingest_document(self, **document):
        return ingest_document(**document)

    def search(self, query, *, limit=10, include_outdated=False):
        return search_knowledge(
            query,
            limit=limit,
            include_outdated=include_outdated,
        )

    def link_to_memory(
        self, *, source_id, memory_id, chunk_id, relation_type="context"
    ):
        if relation_type not in {"context", "supports", "contradicts"}:
            raise ValueError("Unsupported knowledge-to-memory relation")
        for value, name in (
            (source_id, "source_id"), (memory_id, "memory_id"),
            (chunk_id, "chunk_id"),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        with get_connection() as connection:
            chunk = connection.execute(
                "SELECT source_id FROM knowledge_chunks WHERE id = ?",
                (chunk_id,),
            ).fetchone()
            if chunk is None or chunk["source_id"] != source_id:
                raise ValueError("chunk_id must belong to source_id")
            memory_exists = connection.execute(
                "SELECT 1 FROM structured_memories WHERE id = ?",
                (memory_id,),
            ).fetchone()
            if memory_exists is None:
                raise ValueError("memory_id does not exist")
            cursor = connection.execute("""
                INSERT OR IGNORE INTO knowledge_memory_links (
                    source_id, memory_id, chunk_id, relation_type
                ) VALUES (?, ?, ?, ?)
            """, (source_id, memory_id, chunk_id, relation_type))
            row = connection.execute("""
                SELECT id, source_id, memory_id, chunk_id,
                       relation_type, created_at
                FROM knowledge_memory_links
                WHERE source_id = ? AND memory_id = ? AND chunk_id = ?
                  AND relation_type = ?
            """, (source_id, memory_id, chunk_id, relation_type)).fetchone()
            return {**dict(row), "created": cursor.rowcount == 1}

    def get_for_memory(self, memory_id):
        if (
            isinstance(memory_id, bool)
            or not isinstance(memory_id, int)
            or memory_id <= 0
        ):
            raise ValueError("memory_id must be a positive integer")

        with get_connection() as connection:
            memory_row = connection.execute(
                "SELECT * FROM structured_memories WHERE id = ?",
                (memory_id,),
            ).fetchone()
            if memory_row is None:
                return None
            memory = dict(memory_row)

            evidence_rows = connection.execute("""
                SELECT id, source_message_id, evidence_kind, confidence,
                       observed_at
                FROM structured_memory_evidence
                WHERE memory_id = ?
                ORDER BY observed_at, id
            """, (memory_id,)).fetchall()
            evidence = [dict(row) for row in evidence_rows]
            source_ids = sorted({
                item["source_message_id"] for item in evidence
                if item["source_message_id"] is not None
            })

            relations = connection.execute("""
                SELECT r.id, r.source_memory_id, r.target_memory_id,
                       r.relation_type, r.created_at,
                       source.type AS source_type, source.key AS source_key,
                       source.value AS source_value,
                       source.status AS source_status,
                       target.type AS target_type, target.key AS target_key,
                       target.value AS target_value,
                       target.status AS target_status
                FROM structured_memory_relations AS r
                JOIN structured_memories AS source
                  ON source.id = r.source_memory_id
                JOIN structured_memories AS target
                  ON target.id = r.target_memory_id
                WHERE r.source_memory_id = ? OR r.target_memory_id = ?
                ORDER BY r.id
            """, (memory_id, memory_id)).fetchall()

            experiences = []
            for offset in range(0, len(source_ids), 900):
                batch = source_ids[offset:offset + 900]
                placeholders = ",".join("?" for _ in batch)
                rows = connection.execute(f"""
                    SELECT id, session_id, user_message_id,
                           assistant_message_id, started_at, ended_at,
                           duration_ms, response_status, task_outcome,
                           outcome_evidence, error_type, tool_names
                    FROM experience_traces
                    WHERE user_message_id IN ({placeholders})
                    ORDER BY started_at, id
                """, batch).fetchall()
                for row in rows:
                    trace = dict(row)
                    trace["tool_names"] = json.loads(trace["tool_names"] or "[]")
                    if trace["outcome_evidence"] is not None:
                        trace["outcome_evidence"] = json.loads(
                            trace["outcome_evidence"]
                        )
                    experiences.append(trace)

            knowledge_links = connection.execute("""
                SELECT link.id, link.source_id, link.memory_id, link.chunk_id,
                       link.relation_type, link.created_at,
                       source.source_uri, source.title, source.published_at,
                       source.status AS source_status, chunk.locator
                FROM knowledge_memory_links AS link
                JOIN knowledge_sources AS source ON source.id = link.source_id
                JOIN knowledge_chunks AS chunk ON chunk.id = link.chunk_id
                WHERE link.memory_id = ?
                ORDER BY link.id
            """, (memory_id,)).fetchall()

            return {
                "memory": memory,
                "evidence": evidence,
                "relations": [dict(row) for row in relations],
                "experiences": experiences,
                "external_knowledge": [dict(row) for row in knowledge_links],
            }
