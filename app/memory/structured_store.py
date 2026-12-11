import sqlite3
import math
from datetime import datetime, timezone

from app.memory.database import get_connection


def _validate_memory_fields(
    memory_type: str,
    key: str,
    value: str,
    confidence=None,
    importance=0.5,
    source_message_id=None,
    valid_from=None,
    valid_to=None,
):
    if not all(
        isinstance(item, str)
        for item in (memory_type, key, value)
    ):
        raise ValueError("Memory fields must be strings.")

    memory_type = memory_type.strip().lower()
    key = key.strip()
    value = value.strip()

    if not all((memory_type, key, value)):
        raise ValueError(
            "Memory type, key and value are required."
        )

    confidence = _validate_score("confidence", confidence, optional=True)
    importance = _validate_score("importance", importance)

    if source_message_id is not None and (
        isinstance(source_message_id, bool)
        or not isinstance(source_message_id, int)
        or source_message_id <= 0
    ):
        raise ValueError("Source message ID must be a positive integer.")

    valid_from = _validate_temporal_value("valid_from", valid_from)
    valid_to = _validate_temporal_value("valid_to", valid_to)
    if (
        valid_from
        and valid_to
        and _parse_temporal_value(valid_to) < _parse_temporal_value(valid_from)
    ):
        raise ValueError("valid_to cannot be earlier than valid_from.")

    return (
        memory_type,
        key,
        value,
        confidence,
        importance,
        source_message_id,
        valid_from,
        valid_to,
    )


def _validate_score(name, value, optional=False):
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number between 0 and 1.")
    value = float(value)
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} must be a number between 0 and 1.")
    return value


def _validate_temporal_value(name, value):
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be an ISO date/time string or null.")
    value = value.strip()
    try:
        _parse_temporal_value(value)
    except ValueError as error:
        raise ValueError(
            f"{name} must be an ISO date/time string or null."
        ) from error
    return value


def _parse_temporal_value(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _normalized_value(value):
    return " ".join(value.casefold().split())


def _row_to_dict(row: sqlite3.Row) -> dict:
    """Convert a guaranteed database row into a dictionary."""

    return {
        "id": row["id"],
        "type": row["type"],
        "key": row["key"],
        "value": row["value"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "importance": row["importance"],
        "confidence": row["confidence"],
        "source_message_id": row["source_message_id"],
        "valid_from": row["valid_from"],
        "valid_to": row["valid_to"],
        "status": row["status"],
    }


def save_structured_memory(
    memory_type: str,
    key: str,
    value: str,
):
    (
        memory_type,
        key,
        value,
        confidence,
        importance,
        source_message_id,
        valid_from,
        valid_to,
    ) = _validate_memory_fields(
        memory_type,
        key,
        value,
    )

    connection = get_connection()

    try:
        cursor = connection.execute(
            """
            INSERT INTO structured_memories (
                type, key, value, confidence, importance,
                source_message_id, valid_from, valid_to
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                memory_type,
                key,
                value,
                confidence,
                importance,
                source_message_id,
                valid_from,
                valid_to,
            ),
        )

        memory_id = cursor.lastrowid

        if memory_id is None:
            raise RuntimeError(
                "Failed to save structured memory."
            )

        connection.commit()
        return memory_id

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def upsert_structured_memory(
    memory_type: str,
    key: str,
    value: str,
    *,
    confidence=None,
    importance=0.5,
    source_message_id=None,
    valid_from=None,
    valid_to=None,
):
    (
        memory_type,
        key,
        value,
        confidence,
        importance,
        source_message_id,
        valid_from,
        valid_to,
    ) = _validate_memory_fields(
        memory_type,
        key,
        value,
        confidence,
        importance,
        source_message_id,
        valid_from,
        valid_to,
    )

    connection = get_connection()

    try:
        connection.execute("BEGIN IMMEDIATE")

        existing_rows = connection.execute(
            """
            SELECT id, value, confidence, importance
            FROM structured_memories
            WHERE LOWER(TRIM(type)) = ?
              AND LOWER(TRIM(key)) = ?
              AND status = 'current'
            ORDER BY id DESC
            """,
            (
                memory_type,
                key.casefold(),
            ),
        ).fetchall()

        existing = existing_rows[0] if existing_rows else None
        same_value = (
            existing is not None
            and _normalized_value(existing["value"]) == _normalized_value(value)
        )

        if same_value:
            memory_id = existing["id"]
            for duplicate in existing_rows[1:]:
                connection.execute(
                    """
                    UPDATE structured_memories
                    SET status = 'historical',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (duplicate["id"],),
                )
            connection.execute(
                """
                UPDATE structured_memories
                SET confidence = CASE
                        WHEN ? IS NULL THEN confidence
                        WHEN confidence IS NULL THEN ?
                        ELSE MAX(confidence, ?)
                    END,
                    importance = MAX(importance, ?),
                    source_message_id = COALESCE(?, source_message_id),
                    valid_from = COALESCE(?, valid_from),
                    valid_to = COALESCE(?, valid_to),
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (
                    confidence,
                    confidence,
                    confidence,
                    importance,
                    source_message_id,
                    valid_from,
                    valid_to,
                    memory_id,
                ),
            )
        else:
            if existing_rows:
                connection.execute(
                    """
                    UPDATE structured_memories
                    SET status = 'historical',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE LOWER(TRIM(type)) = ?
                      AND LOWER(TRIM(key)) = ?
                      AND status = 'current'
                    """,
                    (memory_type, key.casefold()),
                )
            cursor = connection.execute(
                """
                INSERT INTO structured_memories (
                    type, key, value, confidence, importance,
                    source_message_id, valid_from, valid_to, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'current')
                """,
                (
                    memory_type,
                    key,
                    value,
                    confidence,
                    importance,
                    source_message_id,
                    valid_from,
                    valid_to,
                ),
            )

            memory_id = cursor.lastrowid

            if memory_id is None:
                raise RuntimeError(
                    "Failed to save structured memory."
                )

        connection.commit()
        return memory_id

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def load_structured_memories(limit: int = 5000, include_history=False):
    if not isinstance(limit, int) or limit <= 0:
        raise ValueError("Limit must be a positive integer.")

    limit = min(limit, 5000)
    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT *
            FROM structured_memories
            WHERE (? = 1 OR status = 'current')
            ORDER BY id DESC
            LIMIT ?
            """,
            (int(bool(include_history)), limit),
        ).fetchall()

        return [
            _row_to_dict(row)
            for row in reversed(rows)
        ]

    finally:
        connection.close()


def load_structured_memory_history(memory_type: str, key: str):
    if not isinstance(memory_type, str) or not isinstance(key, str):
        raise ValueError("Memory type and key must be strings.")

    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT *
            FROM structured_memories
            WHERE LOWER(TRIM(type)) = ?
              AND LOWER(TRIM(key)) = ?
            ORDER BY id ASC
            """,
            (memory_type.strip().lower(), key.strip().casefold()),
        ).fetchall()
        return [_row_to_dict(row) for row in rows]
    finally:
        connection.close()


def update_structured_memory(
    memory_id: int,
    value: str,
):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Memory value cannot be empty.")

    connection = get_connection()

    try:
        existing = connection.execute(
            """
            SELECT * FROM structured_memories
            WHERE id = ?
              AND status = 'current'
            """,
            (memory_id,),
        ).fetchone()

        if existing is None:
            return False

        if _normalized_value(existing["value"]) == _normalized_value(value.strip()):
            return True

        connection.execute(
            """
            UPDATE structured_memories
            SET status = 'historical',
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (memory_id,),
        )
        connection.execute(
            """
            INSERT INTO structured_memories (
                type, key, value, confidence, importance, source_message_id,
                valid_from, valid_to, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL, 'current')
            """,
            (
                existing["type"],
                existing["key"],
                value.strip(),
                existing["confidence"],
                existing["importance"],
                existing["source_message_id"],
                existing["valid_from"],
            ),
        )

        connection.commit()
        return True

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def delete_structured_memory(memory_id: int):
    connection = get_connection()

    try:
        cursor = connection.execute(
            """
            DELETE FROM structured_memories
            WHERE id = ?
            """,
            (memory_id,),
        )

        connection.commit()
        return cursor.rowcount > 0

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def find_structured_memory(
    memory_type: str,
    key: str,
):
    if not isinstance(memory_type, str) or not isinstance(key, str):
        raise ValueError(
            "Memory type and key must be strings."
        )

    connection = get_connection()

    try:
        row = connection.execute(
            """
            SELECT *
            FROM structured_memories
            WHERE LOWER(TRIM(type)) = ?
              AND LOWER(TRIM(key)) = ?
              AND status = 'current'
            ORDER BY id DESC
            LIMIT 1
            """,
            (
                memory_type.strip().lower(),
                key.strip().casefold(),
            ),
        ).fetchone()

        if row is None:
            return None

        return _row_to_dict(row)

    finally:
        connection.close()
