import json
import logging
import math
import threading
import time
from array import array

from app.memory import database
from app.memory.database import get_connection


logger = logging.getLogger(__name__)

MAX_INDEXED_MEMORY_ROWS = 50_000
INDEXED_MEMORY_CACHE_SECONDS = 5.0
_INDEXED_MEMORY_CACHE_LOCK = threading.RLock()
_indexed_memory_cache_key = None
_indexed_memory_cache_loaded_at = 0.0
_indexed_memory_cache_rows = None


def _invalidate_indexed_memory_cache():
    global _indexed_memory_cache_key
    global _indexed_memory_cache_loaded_at
    global _indexed_memory_cache_rows

    with _INDEXED_MEMORY_CACHE_LOCK:
        _indexed_memory_cache_key = None
        _indexed_memory_cache_loaded_at = 0.0
        _indexed_memory_cache_rows = None


def _refresh_cache_safely(message_id: int, deleted=False):
    try:
        _update_indexed_memory_cache(message_id, deleted)
    except Exception:
        _invalidate_indexed_memory_cache()
        logger.warning(
            "[MEMORY] Search cache refresh failed; it will reload on demand",
            exc_info=True,
        )


def _normalize_embedding(embedding):
    """
    Convert an embedding into a validated flat Python list.
    Supports NumPy arrays and regular Python lists.
    """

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


def save_embedding(message_id: int, embedding):
    """
    Save one embedding per message.

    Existing embeddings for the same message are replaced,
    preventing duplicate vector records.
    """

    if not isinstance(message_id, int):
        raise TypeError("message_id must be an integer.")

    embedding_list = _normalize_embedding(embedding)

    embedding_json = json.dumps(
        embedding_list,
        allow_nan=False,
    )

    connection = get_connection()

    try:
        connection.execute("BEGIN IMMEDIATE")

        connection.execute(
            """
            DELETE FROM memory_vectors
            WHERE message_id = ?
            """,
            (message_id,),
        )

        connection.execute(
            """
            INSERT INTO memory_vectors (message_id, embedding)
            VALUES (?, ?)
            """,
            (message_id, embedding_json),
        )

        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()

    _refresh_cache_safely(message_id)


def load_embeddings():
    """
    Load all stored embeddings in insertion order.
    """

    connection = get_connection()

    try:
        cursor = connection.execute(
            """
            SELECT message_id, embedding
            FROM memory_vectors
            ORDER BY id DESC
            LIMIT 50000
            """
        )

        rows = cursor.fetchall()

        embeddings = []

        for message_id, embedding_json in rows:
            try:
                embedding = json.loads(embedding_json)
                embedding = _normalize_embedding(embedding)

            except (json.JSONDecodeError, TypeError, ValueError) as error:
                raise ValueError(
                    f"Invalid embedding stored for message ID {message_id}: "
                    f"{error}"
                ) from error

            embeddings.append({
                "message_id": message_id,
                "embedding": embedding,
            })

        return list(reversed(embeddings))

    finally:
        connection.close()


def _decode_embedding(message_id, embedding_json):
    try:
        embedding = json.loads(embedding_json)
        return _normalize_embedding(embedding)

    except (json.JSONDecodeError, TypeError, ValueError) as error:
        raise ValueError(
            f"Invalid embedding stored for message ID {message_id}: "
            f"{error}"
        ) from error


def _update_indexed_memory_cache(message_id: int, deleted=False):
    global _indexed_memory_cache_loaded_at
    global _indexed_memory_cache_rows

    with _INDEXED_MEMORY_CACHE_LOCK:
        cache_key = _indexed_memory_cache_key
        if cache_key is None or _indexed_memory_cache_rows is None:
            return

        if cache_key[0] != str(database.DATABASE_PATH.resolve()):
            return

        if deleted:
            _indexed_memory_cache_rows = [
                item
                for item in _indexed_memory_cache_rows
                if item["id"] != message_id
            ]
        else:
            connection = get_connection()

            try:
                row = connection.execute(
                    """
                    SELECT
                        m.id,
                        m.session_id,
                        m.role,
                        m.content,
                        m.created_at,
                        v.embedding
                    FROM memory_vectors AS v
                    JOIN messages AS m ON m.id = v.message_id
                    WHERE m.id = ?
                    """,
                    (message_id,),
                ).fetchone()
            finally:
                connection.close()

            if row is None:
                return

            updated_memory = {
                "id": row["id"],
                "session_id": row["session_id"],
                "role": row["role"],
                "content": row["content"],
                "created_at": row["created_at"],
                "embedding": array(
                    "f",
                    _decode_embedding(
                        row["id"],
                        row["embedding"],
                    ),
                ),
            }
            _indexed_memory_cache_rows = [
                updated_memory,
                *(
                    item
                    for item in _indexed_memory_cache_rows
                    if item["id"] != message_id
                ),
            ][:cache_key[1]]

        _indexed_memory_cache_loaded_at = time.monotonic()


def load_indexed_memories(limit: int = MAX_INDEXED_MEMORY_ROWS):
    if not isinstance(limit, int) or limit <= 0:
        raise ValueError("Limit must be a positive integer.")

    limit = min(limit, MAX_INDEXED_MEMORY_ROWS)
    cache_key = (str(database.DATABASE_PATH.resolve()), limit)
    now = time.monotonic()

    global _indexed_memory_cache_key
    global _indexed_memory_cache_loaded_at
    global _indexed_memory_cache_rows

    with _INDEXED_MEMORY_CACHE_LOCK:
        if (
            cache_key == _indexed_memory_cache_key
            and _indexed_memory_cache_rows is not None
            and now - _indexed_memory_cache_loaded_at
            < INDEXED_MEMORY_CACHE_SECONDS
        ):
            return list(_indexed_memory_cache_rows)

        connection = get_connection()

        try:
            rows = connection.execute(
                """
                SELECT
                    m.id,
                    m.session_id,
                    m.role,
                    m.content,
                    m.created_at,
                    v.embedding
                FROM memory_vectors AS v
                JOIN messages AS m ON m.id = v.message_id
                ORDER BY v.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

            indexed_memories = [
                {
                    "id": row["id"],
                    "session_id": row["session_id"],
                    "role": row["role"],
                    "content": row["content"],
                    "created_at": row["created_at"],
                    "embedding": array(
                        "f",
                        _decode_embedding(
                            row["id"],
                            row["embedding"],
                        ),
                    ),
                }
                for row in rows
            ]
        finally:
            connection.close()

        _indexed_memory_cache_key = cache_key
        _indexed_memory_cache_loaded_at = time.monotonic()
        _indexed_memory_cache_rows = indexed_memories
        return list(indexed_memories)


def load_embeddings_between(
    start_time: str,
    end_time: str,
    limit: int = 5000,
):
    if not isinstance(limit, int) or limit <= 0:
        raise ValueError("Limit must be a positive integer.")

    limit = min(limit, 5000)
    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT v.message_id, v.embedding
            FROM memory_vectors AS v
            JOIN messages AS m ON m.id = v.message_id
            WHERE m.created_at >= ?
              AND m.created_at < ?
            ORDER BY v.id DESC
            LIMIT ?
            """,
            (start_time, end_time, limit),
        ).fetchall()

        return {
            row["message_id"]: _decode_embedding(
                row["message_id"],
                row["embedding"],
            )
            for row in rows
        }

    finally:
        connection.close()


def delete_embedding(message_id: int):
    """
    Delete all embeddings associated with a message.
    """

    if not isinstance(message_id, int):
        raise TypeError("message_id must be an integer.")

    connection = get_connection()

    try:
        connection.execute(
            """
            DELETE FROM memory_vectors
            WHERE message_id = ?
            """,
            (message_id,),
        )

        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()

    _refresh_cache_safely(message_id, deleted=True)