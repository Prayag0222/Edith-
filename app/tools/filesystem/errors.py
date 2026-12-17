import errno
import os
from pathlib import Path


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


def classify_os_error(exc: Exception) -> str:
    if isinstance(exc, TimeoutError):
        return "lock_timeout"
    winerror = getattr(exc, "winerror", None)
    errno_value = getattr(exc, "errno", None)
    if winerror == 5 or isinstance(exc, PermissionError):
        return "access_denied"
    if winerror in {32, 33} or errno_value == 13:
        return "locked"
    if winerror in {112, 39} or errno_value == errno.ENOSPC:
        return "disk_full"
    if isinstance(exc, FileNotFoundError):
        return "not_found"
    if isinstance(exc, IsADirectoryError):
        return "invalid_target"
    if isinstance(exc, FileExistsError):
        return "destination_exists"
    return "io_error"
