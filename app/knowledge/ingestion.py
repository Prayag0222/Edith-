"""Source-preserving ingestion of externally extracted document text."""

import hashlib
import json
import re

from app.memory.database import get_connection


MAX_DOCUMENT_CHARACTERS = 20_000_000
DEFAULT_CHUNK_SIZE = 4000
_SPACE = re.compile(r"\s+")


def _clean_required(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _normalized(value):
    return _SPACE.sub(" ", value.casefold()).strip()


def _entity(connection, name, entity_type="concept"):
    name = _clean_required(name, "entity name")
    normalized_name = _normalized(name)
    valid_types = {
        "concept", "person", "organization", "project", "product",
        "topic", "place", "other",
    }
    if entity_type not in valid_types:
        raise ValueError(f"Unsupported entity type: {entity_type}")
    connection.execute("""
        INSERT OR IGNORE INTO knowledge_entities (
            name, normalized_name, entity_type
        ) VALUES (?, ?, ?)
    """, (name, normalized_name, entity_type))
    row = connection.execute(
        "SELECT id FROM knowledge_entities WHERE normalized_name = ?",
        (normalized_name,),
    ).fetchone()
    return row["id"]


def _chunk_for_source(connection, source_id, chunk_index):
    if chunk_index is None:
        return None
    if isinstance(chunk_index, bool) or not isinstance(chunk_index, int) or chunk_index < 0:
        raise ValueError("chunk_index must be a non-negative integer")
    row = connection.execute("""
        SELECT id FROM knowledge_chunks
        WHERE source_id = ? AND ordinal = ?
    """, (source_id, chunk_index)).fetchone()
    if row is None:
        raise ValueError(f"Unknown chunk_index: {chunk_index}")
    return row["id"]


def ingest_document(
    *,
    source_uri,
    title,
    text,
    source_type="document",
    publisher=None,
    published_at=None,
    metadata=None,
    concepts=None,
    claims=None,
    chunk_size=DEFAULT_CHUNK_SIZE,
):
    """Persist extracted document text and caller-supplied source-backed claims."""
    source_uri = _clean_required(source_uri, "source_uri")
    title = _clean_required(title, "title")
    source_type = _clean_required(source_type, "source_type")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("text must be a non-empty string")
    if len(text) > MAX_DOCUMENT_CHARACTERS:
        raise ValueError("document exceeds the maximum supported size")
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int):
        raise ValueError("chunk_size must be an integer")
    if not 500 <= chunk_size <= 10000:
        raise ValueError("chunk_size must be between 500 and 10000")
    if publisher is not None and not isinstance(publisher, str):
        raise ValueError("publisher must be a string or None")
    if published_at is not None and not isinstance(published_at, str):
        raise ValueError("published_at must be a string or None")
    metadata = {} if metadata is None else metadata
    concepts = [] if concepts is None else concepts
    claims = [] if claims is None else claims
    if not isinstance(metadata, dict) or not isinstance(concepts, list) or not isinstance(claims, list):
        raise ValueError("metadata must be an object; concepts and claims must be lists")
    metadata_json = json.dumps(metadata, ensure_ascii=False, allow_nan=False)

    normalized_text = text.strip()
    document_hash = hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()
    chunks = [
        normalized_text[start:start + chunk_size]
        for start in range(0, len(normalized_text), chunk_size)
    ]

    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute("""
            SELECT id FROM knowledge_sources
            WHERE source_uri = ? AND content_hash = ?
        """, (source_uri, document_hash)).fetchone()
        is_duplicate = existing is not None
        if is_duplicate:
            source_id = existing["id"]
        else:
            previous = connection.execute("""
                SELECT id FROM knowledge_sources
                WHERE source_uri = ? AND status = 'current'
                ORDER BY id DESC LIMIT 1
            """, (source_uri,)).fetchone()
            supersedes_id = previous["id"] if previous else None
            if supersedes_id is not None:
                connection.execute("""
                    UPDATE knowledge_sources SET status = 'superseded'
                    WHERE id = ?
                """, (supersedes_id,))
            cursor = connection.execute("""
                INSERT INTO knowledge_sources (
                    source_uri, title, source_type, publisher, published_at,
                    content_hash, metadata_json, supersedes_source_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                source_uri, title, source_type, publisher, published_at,
                document_hash, metadata_json, supersedes_id,
            ))
            source_id = cursor.lastrowid
            for ordinal, content in enumerate(chunks):
                chunk_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
                connection.execute("""
                    INSERT INTO knowledge_chunks (
                        source_id, ordinal, locator, content, content_hash
                    ) VALUES (?, ?, ?, ?, ?)
                """, (source_id, ordinal, f"chunk:{ordinal}", content, chunk_hash))

        chunk_count = connection.execute(
            "SELECT COUNT(*) FROM knowledge_chunks WHERE source_id = ?",
            (source_id,),
        ).fetchone()[0]
        for concept in concepts:
            if isinstance(concept, str):
                name, entity_type, locator, chunk_index = concept, "concept", None, None
            elif isinstance(concept, dict):
                name = concept.get("name")
                entity_type = concept.get("entity_type", "concept")
                locator = concept.get("locator")
                chunk_index = concept.get("chunk_index")
            else:
                raise ValueError("each concept must be a string or object")
            entity_id = _entity(connection, name, entity_type)
            chunk_id = _chunk_for_source(connection, source_id, chunk_index)
            connection.execute("""
                INSERT OR IGNORE INTO knowledge_entity_evidence (
                    entity_id, source_id, chunk_id, locator
                ) VALUES (?, ?, ?, ?)
            """, (entity_id, source_id, chunk_id, locator))

        claims_added = 0
        for claim in claims:
            if not isinstance(claim, dict):
                raise ValueError("each claim must be an object")
            subject_name = _clean_required(claim.get("subject"), "claim subject")
            predicate = _clean_required(claim.get("predicate"), "claim predicate")
            object_value = _clean_required(claim.get("object"), "claim object")
            normalized_predicate = _normalized(predicate)
            normalized_object = _normalized(object_value)
            object_entity_name = claim.get("object_entity")
            locator = claim.get("locator")
            if locator is not None and not isinstance(locator, str):
                raise ValueError("claim locator must be a string or None")
            chunk_id = _chunk_for_source(
                connection, source_id, claim.get("chunk_index")
            )
            subject_id = _entity(
                connection, subject_name, claim.get("subject_type", "concept")
            )
            object_entity_id = None
            if object_entity_name is not None:
                object_entity_name = _clean_required(
                    object_entity_name, "object_entity"
                )
                if _normalized(object_entity_name) != normalized_object:
                    raise ValueError(
                        "object must match object_entity when both are provided"
                    )
                object_entity_id = _entity(
                    connection,
                    object_entity_name,
                    claim.get("object_type", "concept"),
                )
            cursor = connection.execute("""
                INSERT OR IGNORE INTO knowledge_claims (
                    subject_entity_id, predicate, normalized_predicate,
                    object_value, normalized_object_value, object_entity_id
                ) VALUES (?, ?, ?, ?, ?, ?)
            """, (
                subject_id, predicate, normalized_predicate,
                object_value, normalized_object, object_entity_id,
            ))
            claim_row = connection.execute("""
                SELECT id FROM knowledge_claims
                WHERE subject_entity_id = ? AND normalized_predicate = ?
                  AND normalized_object_value = ?
            """, (subject_id, normalized_predicate, normalized_object)).fetchone()
            claim_id = claim_row["id"]
            connection.execute("""
                INSERT OR IGNORE INTO knowledge_claim_evidence (
                    claim_id, source_id, chunk_id, locator
                ) VALUES (?, ?, ?, ?)
            """, (claim_id, source_id, chunk_id, locator))
            if cursor.rowcount == 1:
                claims_added += 1

            for entity_id in (subject_id, object_entity_id):
                if entity_id is not None:
                    connection.execute("""
                        INSERT OR IGNORE INTO knowledge_entity_evidence (
                            entity_id, source_id, chunk_id, locator
                        ) VALUES (?, ?, ?, ?)
                    """, (entity_id, source_id, chunk_id, locator))

        return {
            "source_id": source_id,
            "duplicate_source": is_duplicate,
            "chunk_count": chunk_count,
            "new_claim_count": claims_added,
        }
