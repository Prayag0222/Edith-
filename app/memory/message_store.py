from datetime import datetime, timezone
import sqlite3

from app.memory.database import get_connection


def _row_to_message(row: sqlite3.Row) -> dict:
    """Convert a guaranteed database row into a message dictionary."""

    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "role": row["role"],
        "content": row["content"],
        "created_at": row["created_at"],
    }


def save_message(
    session_id: str,
    role: str,
    content: str,
):
    if not isinstance(role, str) or not role.strip():
        raise ValueError("Message role is required.")

    if not isinstance(content, str) or not content.strip():
        raise ValueError("Message content cannot be empty.")

    created_at = datetime.now(
        timezone.utc
    ).strftime("%Y-%m-%d %H:%M:%S")

    connection = get_connection()

    try:
        cursor = connection.execute(
            """
            INSERT INTO messages (
                session_id,
                role,
                content,
                created_at
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                session_id,
                role.strip(),
                content.strip(),
                created_at,
            ),
        )

        message_id = cursor.lastrowid

        if message_id is None:
            raise RuntimeError(
                "Failed to retrieve inserted message ID."
            )

        connection.commit()
        return message_id

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def load_messages():
    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT id, session_id, role, content, created_at
            FROM messages
            ORDER BY id DESC
            LIMIT 50000
            """
        ).fetchall()

        return [
            _row_to_message(row)
            for row in reversed(rows)
        ]

    finally:
        connection.close()


def load_recent_messages(limit: int = 10):
    if not isinstance(limit, int) or limit <= 0:
        raise ValueError("Limit must be a positive integer.")

    limit = min(limit, 50_000)
    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT id, session_id, role, content, created_at
            FROM messages
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

        return [
            _row_to_message(row)
            for row in reversed(rows)
        ]

    finally:
        connection.close()


def search_messages_fts(query_terms, limit: int = 500):
    """Return ranked lexical matches, or None when FTS5 is unavailable."""
    terms = sorted({term for term in query_terms if term})
    if not terms or limit <= 0:
        return []

    # Quote each token so user text cannot become FTS query syntax.
    match_query = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT m.id, m.session_id, m.role, m.content, m.created_at,
                   bm25(message_fts) AS rank
            FROM message_fts
            JOIN messages AS m ON m.id = message_fts.rowid
            WHERE message_fts MATCH ?
            ORDER BY rank ASC, m.id DESC
            LIMIT ?
            """,
            (match_query, min(limit, 5000)),
        ).fetchall()
        return [
            {
                **_row_to_message(row),
                "fts_rank": index,
            }
            for index, row in enumerate(rows, start=1)
        ]
    except sqlite3.OperationalError as error:
        if "no such table" in str(error).casefold() or "fts5" in str(error).casefold():
            return None
        raise
    finally:
        connection.close()


def load_unindexed_messages(limit: int = 1000):
    if not isinstance(limit, int) or limit <= 0:
        raise ValueError("Limit must be a positive integer.")

    limit = min(limit, 1000)
    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT m.id, m.session_id, m.role, m.content, m.created_at
            FROM messages AS m
            WHERE NOT EXISTS (
                SELECT 1
                FROM memory_vectors AS v
                WHERE v.message_id = m.id
            )
            ORDER BY m.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

        return [_row_to_message(row) for row in rows]

    finally:
        connection.close()


def load_session_messages(session_id: str):
    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT id, session_id, role, content, created_at
            FROM messages
            WHERE session_id = ?
            ORDER BY id DESC
            LIMIT 50000
            """,
            (session_id,),
        ).fetchall()

        return [
            _row_to_message(row)
            for row in reversed(rows)
        ]

    finally:
        connection.close()


def load_messages_between(
    start_time: str,
    end_time: str,
    limit: int | None = None,
):
    if limit is not None and (
        not isinstance(limit, int) or limit <= 0
    ):
        raise ValueError("Limit must be a positive integer.")
    if limit is not None:
        limit = min(limit, 5000)

    connection = get_connection()

    try:
        if limit is None:
            rows = connection.execute(
                """
                SELECT id, session_id, role, content, created_at
                FROM messages
                WHERE created_at >= ?
                  AND created_at < ?
                ORDER BY id ASC
                """,
                (start_time, end_time),
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT id, session_id, role, content, created_at
                FROM messages
                WHERE created_at >= ?
                  AND created_at < ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (start_time, end_time, limit),
            ).fetchall()
            rows = list(reversed(rows))

        return [_row_to_message(row) for row in rows]

    finally:
        connection.close()


def load_message(message_id: int):
    connection = get_connection()

    try:
        row = connection.execute(
            """
            SELECT id, session_id, role, content, created_at
            FROM messages
            WHERE id = ?
            """,
            (message_id,),
        ).fetchone()

        if row is None:
            return None

        return _row_to_message(row)

    finally:
        connection.close()


def load_messages_around(
    message_id: int,
    session_id: str,
    window: int = 2,
):
    if not isinstance(window, int) or window < 0:
        raise ValueError(
            "Window must be a non-negative integer."
        )

    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT id, session_id, role, content, created_at
            FROM messages
            WHERE session_id = ?
              AND (
                    id = ?
                    OR id IN (
                        SELECT id
                        FROM messages
                        WHERE session_id = ?
                          AND id < ?
                        ORDER BY id DESC
                        LIMIT ?
                    )
                    OR id IN (
                        SELECT id
                        FROM messages
                        WHERE session_id = ?
                          AND id > ?
                        ORDER BY id ASC
                        LIMIT ?
                    )
              )
            ORDER BY id ASC
            """,
            (
                session_id,
                message_id,
                session_id,
                message_id,
                window,
                session_id,
                message_id,
                window,
            ),
        ).fetchall()

        return [_row_to_message(row) for row in rows]

    finally:
        connection.close()
