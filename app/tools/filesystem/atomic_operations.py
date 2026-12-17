import hashlib
import os
import tempfile
import time
from pathlib import Path
from typing import Optional

from app.tools.filesystem.errors import classify_os_error
from app.tools.filesystem.locking import acquire_file_lock, canonical_lock_path
from app.tools.filesystem.path_validation import is_blocked


ATOMIC_WRITE_ERRORS = {
    "disk_full": "Disk full",
    "permission_denied": "Permission denied",
    "access_denied": "Access denied",
    "locked": "File locked",
    "file_locked": "File locked",
    "lock_timeout": "Lock acquisition timed out",
    "external_modified": "File changed after it was read",
    "create_exists": "File already exists",
    "replacement_failed": "Atomic replacement failed",
    "encoding_error": "Encoding error",
    "unknown_error": "Unknown error",
}


def calculate_file_hash(path: str) -> Optional[str]:
    try:
        sha256 = hashlib.sha256()
        with open(path, "rb") as handle:
            while True:
                chunk = handle.read(4096)
                if not chunk:
                    break
                sha256.update(chunk)
        return sha256.hexdigest()
    except (FileNotFoundError, PermissionError, IsADirectoryError, OSError):
        return None


def temporary_file_cleanup(temp_path: Optional[str]) -> None:
    if not temp_path:
        return
    try:
        os.unlink(temp_path)
    except (FileNotFoundError, OSError):
        pass


def safe_os_replace(source, destination, attempts: int = 20) -> None:
    last_error = None
    for attempt in range(attempts):
        try:
            os.replace(source, destination)
            return
        except OSError as exc:
            last_error = exc
            if classify_os_error(exc) not in {"locked", "access_denied"}:
                raise
            if attempt + 1 >= attempts:
                raise
            time.sleep(0.05)
    if last_error is not None:
        raise last_error


def bounded_unlink(path: Path, attempts: int = 20) -> None:
    last_error = None
    for attempt in range(attempts):
        try:
            path.unlink()
            return
        except OSError as exc:
            last_error = exc
            if classify_os_error(exc) not in {"locked", "access_denied"}:
                raise
            if attempt + 1 >= attempts:
                raise
            time.sleep(0.05)
    if last_error is not None:
        raise last_error


def bounded_rmdir(path: Path, attempts: int = 20) -> None:
    last_error = None
    for attempt in range(attempts):
        try:
            path.rmdir()
            return
        except OSError as exc:
            last_error = exc
            if classify_os_error(exc) not in {"locked", "access_denied"}:
                raise
            if attempt + 1 >= attempts:
                raise
            time.sleep(0.05)
    if last_error is not None:
        raise last_error


def atomic_replace_locked(target: Path, payload: bytes,
                          original_hash: Optional[str] = None) -> dict:
    temp_fd = -1
    temp_path = None
    try:
        temp_fd, temp_path = tempfile.mkstemp(
            dir=str(target.parent), prefix=".vesper_atomic_", suffix=".tmp"
        )
        with os.fdopen(temp_fd, "wb") as temp_file:
            temp_fd = -1
            temp_file.write(payload)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        if target.exists():
            os.chmod(temp_path, target.stat().st_mode)
            state_hash = calculate_file_hash(str(target))
            if original_hash is not None and state_hash != original_hash:
                temporary_file_cleanup(temp_path)
                return {
                    "ok": False,
                    "status": "conflict",
                    "error": ATOMIC_WRITE_ERRORS["external_modified"],
                    "error_code": "external_modified",
                    "expected_sha256": original_hash,
                    "actual_sha256": state_hash,
                }
        else:
            os.chmod(temp_path, 0o666)
        try:
            safe_os_replace(temp_path, target)
            temp_path = None
        except Exception as exc:
            temporary_file_cleanup(temp_path)
            temp_path = None
            error_code = classify_os_error(exc)
            if error_code not in {"disk_full", "locked", "access_denied", "io_error"}:
                error_code = "replacement_failed"
            return {
                "ok": False,
                "status": "failed",
                "error": ATOMIC_WRITE_ERRORS.get(error_code, "Atomic replacement failed"),
                "error_code": error_code,
            }
        return {
            "ok": True,
            "path": str(target),
            "size": target.stat().st_size,
            "sha256": calculate_file_hash(str(target)),
        }
    except Exception as exc:
        temporary_file_cleanup(temp_path)
        error_code = classify_os_error(exc)
        return {"ok": False, "status": "failed", "error": str(exc),
                "error_code": error_code}
    finally:
        if temp_fd != -1:
            try:
                os.close(temp_fd)
            except OSError:
                pass
        temporary_file_cleanup(temp_path)


def atomic_write(path: str, text: str, append: bool = False, *,
                 expected_hash: Optional[str] = None,
                 expected_sha256: Optional[str] = None,
                 expected_content: Optional[bytes] = None,
                 lock_timeout: Optional[float] = None) -> dict:
    target = Path(path).expanduser().resolve()
    if is_blocked(target):
        return {"ok": False, "error": "Blocked path"}
    target.parent.mkdir(parents=True, exist_ok=True)
    lock_path = canonical_lock_path(target)
    temp_fd = -1
    temp_path = None
    try:
        with acquire_file_lock(str(lock_path), lock_timeout):
            if target.exists():
                if target.is_dir():
                    return {"ok": False, "error": "Path is a folder"}
                try:
                    current_bytes = target.read_bytes()
                except (PermissionError, OSError) as exc:
                    return {"ok": False, "status": "failed",
                            "error": "Permission denied" if isinstance(exc, PermissionError) else str(exc),
                            "error_code": classify_os_error(exc)}
            else:
                current_bytes = None
            original_hash = (
                hashlib.sha256(current_bytes).hexdigest()
                if current_bytes is not None else None
            )
            required_hash = expected_sha256 or expected_hash
            if expected_content is not None:
                if current_bytes != expected_content:
                    return {
                        "ok": False, "status": "conflict",
                        "error": ATOMIC_WRITE_ERRORS["external_modified"],
                        "error_code": "external_modified",
                        "expected_sha256": hashlib.sha256(expected_content).hexdigest(),
                        "actual_sha256": original_hash,
                    }
            elif required_hash is not None:
                normalized = str(required_hash).lower()
                if original_hash != normalized:
                    return {
                        "ok": False, "status": "conflict",
                        "error": ATOMIC_WRITE_ERRORS["external_modified"],
                        "error_code": "external_modified",
                        "expected_sha256": normalized,
                        "actual_sha256": original_hash,
                    }
            payload = (
                (current_bytes or b"") + str(text or "").encode("utf-8")
                if append else str(text or "").encode("utf-8")
            )
            result = atomic_replace_locked(target, payload, original_hash)
            if result["ok"]:
                result.update({
                    "written": True,
                    "append": bool(append),
                    "status": "succeeded",
                })
            return result
    except TimeoutError as exc:
        temporary_file_cleanup(temp_path)
        return {"ok": False, "status": "failed",
                "error": str(exc), "error_code": "lock_timeout"}
    except Exception as exc:
        temporary_file_cleanup(temp_path)
        return {"ok": False, "status": "failed",
                "error": str(exc), "error_code": classify_os_error(exc)}
