"""Semantic embeddings for structured memories.

Structured memories carry a key and a value, not a whole conversation turn,
and users ask about them indirectly ("when do I go to the gym?" against
"prefers working out in the morning"). Lexical term overlap cannot bridge
that gap, so structured records get their own vector column, mirroring the
message-level index in `vector_store`.

Nothing here is allowed to break a memory write: every entry point is
best-effort and the caller decides whether a missing embedding matters.
"""

import hashlib
import json
import logging
import math

from app.memory.database import get_connection


logger = logging.getLogger(__name__)

MAX_STRUCTURED_MEMORY_VECTORS = 50_000


def _normalize_embedding(embedding):
    """Validate and flatten an embedding into a plain list of finite floats."""
    if hasattr(embedding, "tolist"):
        embedding = embedding.tolist()

    if not isinstance(embedding, (list, tuple)):
        raise TypeError("Embedding must be a list or NumPy array.")

    if not embedding:
        raise ValueError("Embedding cannot be empty.")

    if any(isinstance(value, (list, tuple)) for value in embedding):
        raise ValueError("Embedding must be a one-dimensional vector.")

    normalized = []
    for value in embedding:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError("Embedding contains a non-numeric value.")
        value = float(value)
        if not math.isfinite(value):
            raise ValueError("Embedding contains a non-finite value.")
        normalized.append(value)

    return normalized


def embedding_text(memory_type: str, key: str, value: str) -> str:
    """Compose the text a structured memory is embedded from."""
    return " ".join(
        part.strip()
        for part in (str(memory_type or ""), str(key or ""), str(value or ""))
        if part and part.strip()
    ).replace("_", " ")


def content_hash(memory_type: str, key: str, value: str) -> str:
    """Stable hash so re-embedding only happens when the text actually changes."""
    payload = embedding_text(memory_type, key, value)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def load_structured_hashes(limit: int = MAX_STRUCTURED_MEMORY_VECTORS):
    """Return `{memory_id: content_hash}` for already-indexed memories.

    Lets callers skip re-encoding text that has not changed, which keeps a
    repeated backfill pass effectively free.
    """
    if not isinstance(limit, int) or limit <= 0:
        raise ValueError("Limit must be a positive integer.")
    limit = min(limit, MAX_STRUCTURED_MEMORY_VECTORS)

    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT memory_id, content_hash
            FROM structured_memory_vectors
            ORDER BY memory_id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return {row["memory_id"]: row["content_hash"] for row in rows}
    finally:
        connection.close()


def save_structured_embedding(
    memory_id: int,
    embedding,
    digest: str,
):
    """Store or replace one structured-memory embedding.

    Returns True when a new vector was written and False when the existing
    vector already matches `digest`.
    """
    if not isinstance(memory_id, int) or memory_id <= 0:
        raise ValueError("memory_id must be a positive integer.")

    embedding_list = _normalize_embedding(embedding)
    embedding_json = json.dumps(embedding_list, allow_nan=False)

    connection = get_connection()

    try:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            """
            SELECT content_hash FROM structured_memory_vectors
            WHERE memory_id = ?
            """,
            (memory_id,),
        ).fetchone()
        if existing is not None and existing["content_hash"] == digest:
            connection.rollback()
            return False

        connection.execute(
            """
            INSERT INTO structured_memory_vectors (memory_id, embedding, content_hash)
            VALUES (?, ?, ?)
            ON CONFLICT(memory_id) DO UPDATE SET
                embedding = excluded.embedding,
                content_hash = excluded.content_hash
            """,
            (memory_id, embedding_json, digest),
        )
        connection.commit()
        return True
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def delete_structured_embedding(memory_id: int):
    if not isinstance(memory_id, int) or memory_id <= 0:
        raise ValueError("memory_id must be a positive integer.")

    connection = get_connection()

    try:
        connection.execute(
            "DELETE FROM structured_memory_vectors WHERE memory_id = ?",
            (memory_id,),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def load_structured_embeddings(limit: int = MAX_STRUCTURED_MEMORY_VECTORS):
    """Return `{memory_id: embedding}` for every embedded structured memory."""
    if not isinstance(limit, int) or limit <= 0:
        raise ValueError("Limit must be a positive integer.")
    limit = min(limit, MAX_STRUCTURED_MEMORY_VECTORS)

    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT memory_id, embedding
            FROM structured_memory_vectors
            ORDER BY memory_id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

        embeddings = {}
        for row in rows:
            try:
                embeddings[row["memory_id"]] = _normalize_embedding(
                    json.loads(row["embedding"])
                )
            except (json.JSONDecodeError, TypeError, ValueError) as error:
                logger.warning(
                    "[MEMORY] Skipping invalid structured embedding | "
                    "memory_id=%s error=%s",
                    row["memory_id"],
                    error,
                )
        return embeddings
    finally:
        connection.close()