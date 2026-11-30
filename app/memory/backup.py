import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import settings
from app.memory.database import get_connection


logger = logging.getLogger(__name__)

_BACKUP_LOCK = threading.Lock()
_BACKUP_THREAD = None


def backup_database():
    if (
        not settings.EDITH_CLOUD_BACKUP_ENABLED
        or not settings.EDITH_CLOUD_BACKUP_DIR.strip()
    ):
        return None

    temporary_path = None
    source = None
    destination = None

    try:
        backup_dir = Path(
            settings.EDITH_CLOUD_BACKUP_DIR
        ).expanduser()
        timestamp = datetime.now(timezone.utc).strftime(
            "%Y%m%dT%H%M%S_%fZ"
        )
        backup_path = backup_dir / f"edith_memory_{timestamp}.db"
        temporary_path = backup_path.with_suffix(".db.tmp")

        backup_dir.mkdir(parents=True, exist_ok=True)
        source = get_connection()
        destination = sqlite3.connect(temporary_path, timeout=5)
        destination.execute("PRAGMA busy_timeout = 5000")
        source.backup(destination)
        destination.close()
        destination = None
        source.close()
        source = None
        temporary_path.replace(backup_path)

        keep = max(1, settings.EDITH_CLOUD_BACKUP_KEEP)
        snapshots = sorted(
            backup_dir.glob("edith_memory_*.db"),
            key=lambda path: path.name,
            reverse=True,
        )
        for old_snapshot in snapshots[keep:]:
            old_snapshot.unlink()

        logger.info(
            "[MEMORY] Database backup created | path=%s",
            backup_path,
        )
        return backup_path
    except Exception:
        logger.exception("[MEMORY] Database backup failed")
        return None
    finally:
        if destination is not None:
            try:
                destination.close()
            except Exception:
                logger.warning(
                    "[MEMORY] Failed to close backup destination",
                    exc_info=True,
                )
        if source is not None:
            try:
                source.close()
            except Exception:
                logger.warning(
                    "[MEMORY] Failed to close backup source",
                    exc_info=True,
                )
        try:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()
        except Exception:
            logger.warning(
                "[MEMORY] Failed to remove partial backup file",
                exc_info=True,
            )


def schedule_backup():
    global _BACKUP_THREAD

    if (
        not settings.EDITH_CLOUD_BACKUP_ENABLED
        or not settings.EDITH_CLOUD_BACKUP_DIR.strip()
    ):
        return None

    with _BACKUP_LOCK:
        if _BACKUP_THREAD is not None and _BACKUP_THREAD.is_alive():
            return _BACKUP_THREAD

        try:
            _BACKUP_THREAD = threading.Thread(
                target=backup_database,
                name="EDITH-Memory-Backup",
                daemon=True,
            )
            _BACKUP_THREAD.start()
            return _BACKUP_THREAD
        except Exception:
            logger.exception(
                "[MEMORY] Could not schedule database backup"
            )
            _BACKUP_THREAD = None
            return None
