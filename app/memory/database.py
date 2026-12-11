import sqlite3
import threading
from pathlib import Path

from app.core.config import settings


DATABASE_PATH = Path(settings.EDITH_DB_PATH).expanduser()
SCHEMA_VERSION = 5

_INITIALIZATION_LOCK = threading.RLock()
_REQUIRED_TABLES = {
    "messages",
    "memory_vectors",
    "structured_memories",
    "structured_memory_relations",
    "experience_traces",
}
_REQUIRED_INDEXES = {
    "idx_memory_vectors_message_id",
    "idx_messages_session_id",
    "idx_messages_created_at",
    "idx_messages_session_id_id",
    "idx_structured_memories_type_key",
    "idx_structured_memories_normalized_type_key",
    "idx_structured_relations_target",
}


def _open_connection():
    database_path = Path(DATABASE_PATH).expanduser()
    database_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    connection = sqlite3.connect(
        database_path,
        timeout=5,
    )

    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA foreign_keys = ON")

        journal_mode = connection.execute(
            "PRAGMA journal_mode = WAL"
        ).fetchone()
        if journal_mode is None or journal_mode[0].lower() != "wal":
            raise sqlite3.OperationalError(
                "SQLite could not enable WAL journal mode."
            )

        connection.execute("PRAGMA synchronous = NORMAL")
        return connection
    except Exception:
        connection.close()
        raise


def _schema_is_current(connection):
    version = connection.execute(
        "PRAGMA user_version"
    ).fetchone()[0]
    if version < SCHEMA_VERSION:
        return False

    objects = {
        row["name"]
        for row in connection.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type IN ('table', 'index')
            """
        )
    }
    return (
        _REQUIRED_TABLES | _REQUIRED_INDEXES
    ).issubset(objects)


def _initialize_schema(connection):
    with _INITIALIZATION_LOCK:
        if _schema_is_current(connection):
            return

        connection.execute("BEGIN IMMEDIATE")

        try:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            connection.execute("""
                CREATE TABLE IF NOT EXISTS memory_vectors (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_id INTEGER NOT NULL,
                    embedding TEXT NOT NULL,
                    FOREIGN KEY (message_id)
                        REFERENCES messages(id)
                        ON DELETE CASCADE
                )
            """)

            connection.execute("""
                CREATE TABLE IF NOT EXISTS structured_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    type TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    importance REAL NOT NULL DEFAULT 0.5,
                    confidence REAL,
                    source_message_id INTEGER REFERENCES messages(id)
                        ON DELETE SET NULL,
                    valid_from TEXT,
                    valid_to TEXT,
                    status TEXT NOT NULL DEFAULT 'current'
                )
            """)

            connection.execute("""
                CREATE TABLE IF NOT EXISTS structured_memory_relations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_memory_id INTEGER NOT NULL,
                    target_memory_id INTEGER NOT NULL,
                    relation_type TEXT NOT NULL CHECK (
                        relation_type IN (
                            'duplicate_of', 'superseded_by', 'resolved_to'
                        )
                    ),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (source_memory_id)
                        REFERENCES structured_memories(id) ON DELETE CASCADE,
                    FOREIGN KEY (target_memory_id)
                        REFERENCES structured_memories(id) ON DELETE CASCADE,
                    CHECK (source_memory_id != target_memory_id),
                    UNIQUE (source_memory_id, target_memory_id, relation_type)
                )
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS idx_structured_relations_target
                ON structured_memory_relations(target_memory_id, relation_type)
            """)

            # Agent execution traces are separate from user memory. By default
            # they retain operational metadata only; raw text capture is opt-in
            # at the ExperienceStore API boundary.
            connection.execute("""
                CREATE TABLE IF NOT EXISTS experience_traces (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    user_message_id INTEGER REFERENCES messages(id)
                        ON DELETE SET NULL,
                    assistant_message_id INTEGER REFERENCES messages(id)
                        ON DELETE SET NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL,
                    duration_ms REAL NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN ('success', 'empty', 'error')
                    ),
                    response_status TEXT CHECK (
                        response_status IN ('generated', 'failed')
                    ),
                    task_outcome TEXT NOT NULL DEFAULT 'unknown' CHECK (
                        task_outcome IN (
                            'unknown', 'succeeded', 'failed',
                            'partially_succeeded'
                        )
                    ),
                    outcome_evidence TEXT,
                    error_type TEXT,
                    tool_names TEXT NOT NULL DEFAULT '[]',
                    user_feedback TEXT,
                    task_summary TEXT,
                    result_summary TEXT
                )
            """)
            experience_columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(experience_traces)"
                )
            }
            experience_migrations = {
                "response_status": (
                    "TEXT CHECK (response_status IN ('generated', 'failed'))"
                ),
                "task_outcome": (
                    "TEXT NOT NULL DEFAULT 'unknown' CHECK (task_outcome IN "
                    "('unknown', 'succeeded', 'failed', 'partially_succeeded'))"
                ),
                "outcome_evidence": "TEXT",
            }
            for column, definition in experience_migrations.items():
                if column not in experience_columns:
                    connection.execute(
                        "ALTER TABLE experience_traces "
                        f"ADD COLUMN {column} {definition}"
                    )
            # Backfill only the observable response state from legacy status.
            # An old empty stream has no reliable generated/failed result.
            connection.execute("""
                UPDATE experience_traces
                SET response_status = CASE status
                    WHEN 'success' THEN 'generated'
                    WHEN 'error' THEN 'failed'
                    ELSE NULL
                END
                WHERE response_status IS NULL AND status IN ('success', 'error')
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS idx_experience_traces_session
                ON experience_traces(session_id, id)
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS idx_experience_traces_started_at
                ON experience_traces(started_at)
            """)

            structured_columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(structured_memories)"
                )
            }
            structured_migrations = {
                "importance": "REAL NOT NULL DEFAULT 0.5",
                "confidence": "REAL",
                "source_message_id": (
                    "INTEGER REFERENCES messages(id) ON DELETE SET NULL"
                ),
                "valid_from": "TEXT",
                "valid_to": "TEXT",
                "status": "TEXT NOT NULL DEFAULT 'current'",
            }
            for column, definition in structured_migrations.items():
                if column not in structured_columns:
                    connection.execute(
                        "ALTER TABLE structured_memories "
                        f"ADD COLUMN {column} {definition}"
                    )

            message_columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(messages)"
                )
            }
            if "session_id" not in message_columns:
                connection.execute(
                    "ALTER TABLE messages ADD COLUMN session_id TEXT"
                )

            connection.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS
                idx_memory_vectors_message_id
                ON memory_vectors(message_id)
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_messages_session_id
                ON messages(session_id)
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_messages_created_at
                ON messages(created_at)
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_messages_session_id_id
                ON messages(session_id, id)
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_structured_memories_type_key
                ON structured_memories(type, key)
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_structured_memories_normalized_type_key
                ON structured_memories(
                    LOWER(TRIM(type)),
                    LOWER(TRIM(key))
                )
            """)

            # FTS5 is an optional SQLite capability. Keep the existing
            # lexical scan available on builds that do not provide it.
            fts_exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'message_fts'"
            ).fetchone() is not None
            try:
                connection.execute("""
                    CREATE VIRTUAL TABLE IF NOT EXISTS message_fts
                    USING fts5(content, content='messages', content_rowid='id',
                              tokenize='unicode61')
                """)
                connection.execute("""
                    CREATE TRIGGER IF NOT EXISTS messages_fts_insert
                    AFTER INSERT ON messages BEGIN
                        INSERT INTO message_fts(rowid, content)
                        VALUES (new.id, new.content);
                    END
                """)
                connection.execute("""
                    CREATE TRIGGER IF NOT EXISTS messages_fts_delete
                    AFTER DELETE ON messages BEGIN
                        INSERT INTO message_fts(message_fts, rowid, content)
                        VALUES ('delete', old.id, old.content);
                    END
                """)
                connection.execute("""
                    CREATE TRIGGER IF NOT EXISTS messages_fts_update
                    AFTER UPDATE OF content ON messages BEGIN
                        INSERT INTO message_fts(message_fts, rowid, content)
                        VALUES ('delete', old.id, old.content);
                        INSERT INTO message_fts(rowid, content)
                        VALUES (new.id, new.content);
                    END
                """)
                if not fts_exists:
                    connection.execute(
                        "INSERT INTO message_fts(message_fts) VALUES ('rebuild')"
                    )
            except sqlite3.OperationalError as error:
                if "fts5" not in str(error).casefold():
                    raise

            current_version = connection.execute(
                "PRAGMA user_version"
            ).fetchone()[0]
            if current_version < SCHEMA_VERSION:
                connection.execute(
                    f"PRAGMA user_version = {SCHEMA_VERSION}"
                )

            connection.commit()
        except Exception:
            connection.rollback()
            raise


def get_connection():
    connection = _open_connection()

    try:
        _initialize_schema(connection)
        return connection
    except Exception:
        connection.close()
        raise


def initialize_database():
    connection = _open_connection()

    try:
        _initialize_schema(connection)
    finally:
        connection.close()
