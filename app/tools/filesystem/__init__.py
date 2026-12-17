"""Filesystem implementation modules.

Public compatibility names remain exported from app.tools.file_tools.
"""

from app.tools.filesystem.path_validation import (
    is_blocked,
    validate_windows_path,
    is_reparse_or_symlink,
    path_chain_has_reparse,
    protected_delete_target,
)
from app.tools.filesystem.errors import classify_os_error
from app.tools.filesystem.locking import (
    acquire_file_lock,
    canonical_lock_path,
    get_lock_timeout,
)
from app.tools.filesystem.atomic_operations import (
    ATOMIC_WRITE_ERRORS,
    calculate_file_hash,
    temporary_file_cleanup,
    safe_os_replace,
    bounded_unlink,
    bounded_rmdir,
)

__all__ = [
    "ATOMIC_WRITE_ERRORS",
    "acquire_file_lock",
    "bounded_rmdir",
    "bounded_unlink",
    "calculate_file_hash",
    "canonical_lock_path",
    "classify_os_error",
    "get_lock_timeout",
    "is_blocked",
    "is_reparse_or_symlink",
    "path_chain_has_reparse",
    "protected_delete_target",
    "safe_os_replace",
    "temporary_file_cleanup",
    "validate_windows_path",
]
