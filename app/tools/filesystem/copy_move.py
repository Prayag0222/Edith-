import os
import shutil
import tempfile
import uuid
import hashlib
from pathlib import Path
from typing import Optional

from app.tools.filesystem.path_validation import (
    is_blocked as _is_blocked,
    validate_windows_path as _validate_windows_path,
    is_reparse_or_symlink as _is_reparse_or_symlink,
    path_chain_has_reparse as _path_chain_has_reparse,
    protected_delete_target as _protected_delete_target_module,
    is_sensitive_path as _is_sensitive_path,
)
from app.tools.filesystem.locking import (
    acquire_file_lock as _acquire_file_lock,
    canonical_lock_path as _canonical_lock_path,
)
from app.tools.filesystem.atomic_operations import (
    ATOMIC_WRITE_ERRORS,
    calculate_file_hash as _calculate_file_hash,
    temporary_file_cleanup as _temporary_file_cleanup,
    safe_os_replace as _safe_os_replace,
    bounded_unlink as _bounded_unlink,
    bounded_rmdir as _bounded_rmdir,
    atomic_replace_locked as _atomic_replace_locked,
    atomic_write as _atomic_write,
)


def _sha256_and_size(path: Path) -> tuple[Optional[str], int]:
    try:
        digest = hashlib.sha256()
        size = 0
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                digest.update(chunk)
        return digest.hexdigest(), size
    except (OSError, PermissionError):
        return None, 0


def _copy_destination_path(source: Path, destination: str, destination_name: str = "") -> Path:
    destination_path = Path(destination).expanduser().resolve()
    if destination_name:
        return (destination_path / destination_name).resolve()
    if destination_path.exists() and destination_path.is_dir():
        return (destination_path / source.name).resolve()
    return destination_path


def copy_file(source: str = "", destination: str = "", destination_name: str = "",
              overwrite: bool = False, confirmed: bool = False):
    operation = "copy_file"
    if not source:
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Source path is required", "error_code": "invalid_source"}
    if not destination:
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Destination path is required", "error_code": "invalid_destination"}

    src = Path(source).expanduser().resolve()
    dst = _copy_destination_path(src, destination, destination_name)
    if _is_blocked(src) or _is_blocked(dst):
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Blocked path", "error_code": "blocked_path",
                "source": str(src), "destination": str(dst)}
    if not src.exists():
        return {"ok": False, "status": "not_found", "operation": operation,
                "error": "Source file not found", "error_code": "source_not_found",
                "source": str(src), "destination": str(dst)}
    if not src.is_file() or src.is_dir():
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Source is not a regular file", "error_code": "invalid_source",
                "source": str(src), "destination": str(dst)}
    if _is_reparse_or_symlink(src) or _path_chain_has_reparse(src) or _path_chain_has_reparse(dst):
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Symbolic links and reparse points are not supported",
                "error_code": "reparse_point", "source": str(src), "destination": str(dst)}
    if dst == src:
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Source and destination are the same file",
                "error_code": "invalid_destination",
                "source": str(src), "destination": str(dst)}

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "status": "failed", "operation": operation,
                "error": str(exc), "error_code": "invalid_destination",
                "source": str(src), "destination": str(dst)}

    source_lock = _canonical_lock_path(src)
    destination_lock = _canonical_lock_path(dst)
    temp_fd = -1
    staging = None
    try:
        with _acquire_file_lock(str(source_lock)):
            with _acquire_file_lock(str(destination_lock)):
                if dst.exists():
                    if dst.is_dir():
                        return {"ok": False, "status": "destination_conflict",
                                "operation": operation, "error": "Destination is a directory",
                                "error_code": "destination_conflict",
                                "source": str(src), "destination": str(dst)}
                    if not overwrite:
                        return {"ok": False, "status": "destination_conflict",
                                "operation": operation, "error": "Destination already exists",
                                "error_code": "destination_conflict",
                                "source": str(src), "destination": str(dst)}
                    if not confirmed:
                        return {"ok": False, "status": "confirmation_required",
                                "operation": operation, "tool": "copy_file",
                                "error": "Overwrite requires explicit central authorization",
                                "error_code": "overwrite_confirmation_required",
                                "source": str(src), "destination": str(dst)}

                source_hash_before, source_size = _sha256_and_size(src)
                if source_hash_before is None:
                    return {"ok": False, "status": "failed", "operation": operation,
                            "error": "Source file could not be read",
                            "error_code": "source_read_failed",
                            "source": str(src), "destination": str(dst)}

                temp_fd, staging = tempfile.mkstemp(
                    dir=str(dst.parent), prefix=".vesper_copy_", suffix=".tmp"
                )
                os.close(temp_fd)
                temp_fd = -1
                shutil.copy2(str(src), staging)

                copied_hash, copied_size = _sha256_and_size(Path(staging))
                source_hash_after, source_size_after = _sha256_and_size(src)
                if (copied_size != source_size or copied_size != source_size_after
                        or copied_hash != source_hash_before
                        or source_hash_after != source_hash_before):
                    _temporary_file_cleanup(staging)
                    staging = None
                    return {"ok": False, "status": "failed", "operation": operation,
                            "error": "Source changed or staged content failed verification",
                            "error_code": "copy_verification_failed",
                            "source": str(src), "destination": str(dst),
                            "bytes_copied": copied_size,
                            "copied_items": 1, "verified": False}

                if dst.exists() and not overwrite:
                    _temporary_file_cleanup(staging)
                    staging = None
                    return {"ok": False, "status": "destination_conflict",
                            "operation": operation, "error": "Destination was created concurrently",
                            "error_code": "destination_conflict",
                            "source": str(src), "destination": str(dst)}
                try:
                    _safe_os_replace(staging, dst)
                    staging = None
                except Exception as exc:
                    _temporary_file_cleanup(staging)
                    staging = None
                    return {"ok": False, "status": "failed", "operation": operation,
                            "error": str(exc),
                            "error_code": "permission_denied" if isinstance(exc, PermissionError) else "copy_failed",
                            "source": str(src), "destination": str(dst)}

                final_hash, final_size = _sha256_and_size(dst)
                if final_size != copied_size or final_hash != copied_hash:
                    return {"ok": False, "status": "failed", "operation": operation,
                            "error": "Destination verification failed",
                            "error_code": "copy_verification_failed",
                            "source": str(src), "destination": str(dst),
                            "bytes_copied": copied_size,
                            "copied_items": 1, "verified": False}
                return {"ok": True, "status": "succeeded", "operation": operation,
                        "source": str(src), "destination": str(dst),
                        "copied_items": 1, "bytes_copied": final_size,
                        "sha256": final_hash, "verified": True}
    except TimeoutError as exc:
        _temporary_file_cleanup(staging)
        return {"ok": False, "status": "failed", "operation": operation,
                "error": str(exc), "error_code": "lock_timeout",
                "source": str(src), "destination": str(dst)}
    except (PermissionError, OSError) as exc:
        _temporary_file_cleanup(staging)
        return {"ok": False, "status": "failed", "operation": operation,
                "error": str(exc),
                "error_code": "permission_denied" if isinstance(exc, PermissionError) else "copy_failed",
                "source": str(src), "destination": str(dst),
                "copied_items": 0, "bytes_copied": 0, "verified": False}
    finally:
        if temp_fd != -1:
            try:
                os.close(temp_fd)
            except OSError:
                pass
        _temporary_file_cleanup(staging)


def copy_directory(source: str = "", destination: str = "", destination_name: str = "",
                   overwrite: bool = False, confirmed: bool = False):
    operation = "copy_directory"
    if not source:
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Source path is required", "error_code": "invalid_source"}
    if not destination:
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Destination path is required", "error_code": "invalid_destination"}

    src = Path(source).expanduser().resolve()
    if destination_name:
        dst = (Path(destination).expanduser().resolve() / destination_name).resolve()
    else:
        dst = Path(destination).expanduser().resolve()

    if _is_blocked(src) or _is_blocked(dst):
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Blocked path", "error_code": "blocked_path",
                "source": str(src), "destination": str(dst)}
    if not src.exists():
        return {"ok": False, "status": "not_found", "operation": operation,
                "error": "Source directory not found", "error_code": "source_not_found",
                "source": str(src), "destination": str(dst)}
    if not src.is_dir():
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Source is not a directory", "error_code": "invalid_source",
                "source": str(src), "destination": str(dst)}
    if _is_reparse_or_symlink(src) or _path_chain_has_reparse(src) or _path_chain_has_reparse(dst):
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Symbolic links and reparse points are not supported",
                "error_code": "reparse_point", "source": str(src), "destination": str(dst)}

    try:
        if dst == src or dst.is_relative_to(src):
            return {"ok": False, "status": "failed", "operation": operation,
                    "error": "Destination cannot equal or be inside the source directory",
                    "error_code": "recursive_self_copy",
                    "source": str(src), "destination": str(dst)}
    except AttributeError:
        try:
            dst.relative_to(src)
            return {"ok": False, "status": "failed", "operation": operation,
                    "error": "Destination cannot equal or be inside the source directory",
                    "error_code": "recursive_self_copy",
                    "source": str(src), "destination": str(dst)}
        except ValueError:
            pass

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "status": "failed", "operation": operation,
                "error": str(exc), "error_code": "invalid_destination",
                "source": str(src), "destination": str(dst)}

    destination_lock = _canonical_lock_path(dst)
    staging = None
    backup = None
    copied_items = 0
    bytes_copied = 0
    try:
        with _acquire_file_lock(str(destination_lock)):
            if dst.exists():
                if not dst.is_dir():
                    return {"ok": False, "status": "destination_conflict",
                            "operation": operation, "error": "Destination is not a directory",
                            "error_code": "destination_conflict",
                            "source": str(src), "destination": str(dst)}
                if not overwrite:
                    return {"ok": False, "status": "destination_conflict",
                            "operation": operation, "error": "Destination directory already exists",
                            "error_code": "destination_conflict",
                            "source": str(src), "destination": str(dst)}
                if not confirmed:
                    return {"ok": False, "status": "confirmation_required",
                            "operation": operation, "tool": "copy_directory",
                            "error": "Overwrite requires explicit central authorization",
                            "error_code": "overwrite_confirmation_required",
                            "source": str(src), "destination": str(dst)}

            staging = Path(tempfile.mkdtemp(
                dir=str(dst.parent), prefix=".vesper_copy_dir_"
            ))
            walk_errors = []

            def on_walk_error(exc):
                walk_errors.append(exc)

            for current, dirnames, filenames in os.walk(src, topdown=True,
                                                       onerror=on_walk_error,
                                                       followlinks=False):
                current_path = Path(current)
                if _is_reparse_or_symlink(current_path):
                    shutil.rmtree(staging, ignore_errors=True)
                    staging = None
                    return {"ok": False, "status": "failed", "operation": operation,
                            "error": "A directory reparse point or symbolic link was found",
                            "error_code": "reparse_point",
                            "source": str(src), "destination": str(dst)}

                rel_dir = current_path.relative_to(src)
                staged_dir = staging if str(rel_dir) == "." else staging / rel_dir
                staged_dir.mkdir(parents=True, exist_ok=True)

                safe_dirnames = []
                for dirname in dirnames:
                    child = current_path / dirname
                    if _is_reparse_or_symlink(child):
                        shutil.rmtree(staging, ignore_errors=True)
                        staging = None
                        return {"ok": False, "status": "failed", "operation": operation,
                                "error": "A directory reparse point or symbolic link was found",
                                "error_code": "reparse_point",
                                "source": str(src), "destination": str(dst)}
                    safe_dirnames.append(dirname)
                dirnames[:] = safe_dirnames

                for dirname in safe_dirnames:
                    (staged_dir / dirname).mkdir(parents=True, exist_ok=True)

                for filename in filenames:
                    source_file = current_path / filename
                    if _is_reparse_or_symlink(source_file):
                        shutil.rmtree(staging, ignore_errors=True)
                        staging = None
                        return {"ok": False, "status": "failed", "operation": operation,
                                "error": "A file reparse point or symbolic link was found",
                                "error_code": "reparse_point",
                                "source": str(src), "destination": str(dst)}
                    staged_file = staged_dir / filename
                    source_hash_before, source_size = _sha256_and_size(source_file)
                    if source_hash_before is None:
                        shutil.rmtree(staging, ignore_errors=True)
                        staging = None
                        return {"ok": False, "status": "failed", "operation": operation,
                                "error": f"Source file could not be read: {source_file}",
                                "error_code": "source_read_failed",
                                "source": str(src), "destination": str(dst),
                                "copied_items": copied_items, "bytes_copied": bytes_copied,
                                "verified": False}
                    shutil.copy2(str(source_file), str(staged_file))
                    staged_hash, staged_size = _sha256_and_size(staged_file)
                    source_hash_after, source_size_after = _sha256_and_size(source_file)
                    if (staged_hash != source_hash_before or staged_size != source_size
                            or source_hash_after != source_hash_before
                            or source_size_after != source_size):
                        shutil.rmtree(staging, ignore_errors=True)
                        staging = None
                        return {"ok": False, "status": "failed", "operation": operation,
                                "error": "A source file changed or verification failed",
                                "error_code": "copy_verification_failed",
                                "source": str(src), "destination": str(dst),
                                "copied_items": copied_items, "bytes_copied": bytes_copied,
                                "verified": False}
                    copied_items += 1
                    bytes_copied += staged_size

            if walk_errors:
                shutil.rmtree(staging, ignore_errors=True)
                staging = None
                return {"ok": False, "status": "failed", "operation": operation,
                        "error": "One or more source directories could not be accessed",
                        "error_code": "source_read_failed",
                        "source": str(src), "destination": str(dst),
                        "copied_items": copied_items, "bytes_copied": bytes_copied,
                        "verified": False}

            try:
                shutil.copystat(str(src), str(staging), follow_symlinks=False)
            except (OSError, PermissionError):
                pass

            if dst.exists() and not overwrite:
                shutil.rmtree(staging, ignore_errors=True)
                staging = None
                return {"ok": False, "status": "destination_conflict",
                        "operation": operation, "error": "Destination was created concurrently",
                        "error_code": "destination_conflict",
                        "source": str(src), "destination": str(dst),
                        "copied_items": copied_items, "bytes_copied": bytes_copied,
                        "verified": False}

            if dst.exists() and overwrite:
                backup = dst.parent / f".vesper_copy_backup_{uuid.uuid4().hex}"
                _safe_os_replace(dst, backup)
            try:
                _safe_os_replace(staging, dst)
                staging = None
            except Exception as exc:
                if backup is not None and backup.exists():
                    try:
                        _safe_os_replace(backup, dst)
                        backup = None
                    except OSError:
                        pass
                if staging is not None:
                    shutil.rmtree(staging, ignore_errors=True)
                    staging = None
                return {"ok": False, "status": "failed", "operation": operation,
                        "error": str(exc),
                        "error_code": "permission_denied" if isinstance(exc, PermissionError) else "copy_failed",
                        "source": str(src), "destination": str(dst),
                        "copied_items": copied_items, "bytes_copied": bytes_copied,
                        "verified": False}

            if backup is not None:
                try:
                    if backup.is_dir():
                        shutil.rmtree(backup)
                    else:
                        backup.unlink()
                except OSError:
                    pass
                backup = None

            return {"ok": True, "status": "succeeded", "operation": operation,
                    "source": str(src), "destination": str(dst),
                    "copied_items": copied_items, "bytes_copied": bytes_copied,
                    "verified": True}
    except TimeoutError as exc:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        return {"ok": False, "status": "failed", "operation": operation,
                "error": str(exc), "error_code": "lock_timeout",
                "source": str(src), "destination": str(dst),
                "copied_items": copied_items, "bytes_copied": bytes_copied,
                "verified": False}
    except (PermissionError, OSError) as exc:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        return {"ok": False, "status": "failed", "operation": operation,
                "error": str(exc),
                "error_code": "permission_denied" if isinstance(exc, PermissionError) else "copy_failed",
                "source": str(src), "destination": str(dst),
                "copied_items": copied_items, "bytes_copied": bytes_copied,
                "verified": False}
    finally:
        if staging is not None:
            if staging.is_dir():
                shutil.rmtree(staging, ignore_errors=True)
            else:
                staging.unlink(missing_ok=True)


def _directory_inventory(root: Path) -> dict:
    directories = []
    files = []
    bytes_total = 0
    if not root.exists() or not root.is_dir():
        return {"directories": directories, "files": files, "bytes": bytes_total}
    for current, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        for dirname in dirnames:
            child = current_path / dirname
            if _is_reparse_or_symlink(child):
                continue
            directories.append(str(child.relative_to(root)).replace("\\", "/"))
        for filename in filenames:
            child = current_path / filename
            if _is_reparse_or_symlink(child):
                continue
            sha256, size = _sha256_and_size(child)
            bytes_total += size
            files.append({
                "relative": str(child.relative_to(root)).replace("\\", "/"),
                "size": size,
                "sha256": sha256,
            })
    return {"directories": sorted(directories), "files": sorted(files, key=lambda item: item["relative"]),
            "bytes": bytes_total}


def _directory_trees_match(left: Path, right: Path) -> tuple[bool, dict]:
    left_inventory = _directory_inventory(left)
    right_inventory = _directory_inventory(right)
    match = left_inventory == right_inventory
    return match, {"source": left_inventory, "destination": right_inventory}


def _directory_move_same_volume(src: Path, dst: Path) -> bool:
    try:
        if src.drive and dst.drive:
            return src.drive.casefold() == dst.drive.casefold()
        return src.stat().st_dev == dst.stat().st_dev
    except OSError:
        return False


def _same_volume_for_operation(src: Path, dst: Path) -> bool:
    try:
        import app.tools.file_tools as facade
        hook = getattr(facade, "_directory_move_same_volume", None)
        if callable(hook):
            return bool(hook(src, dst))
    except Exception:
        pass
    return _directory_move_same_volume(src, dst)


def _copy_directory_for_operation(source: str, destination: str, *,
                                  overwrite: bool, confirmed: bool) -> dict:
    try:
        import app.tools.file_tools as facade
        hook = getattr(facade, "copy_directory", None)
        if callable(hook):
            hook_result = hook(source, destination, overwrite=overwrite, confirmed=confirmed)
            if isinstance(hook_result, dict):
                return hook_result
    except Exception:
        pass
    return copy_directory(source, destination, overwrite=overwrite, confirmed=confirmed)


def move_directory(source: str = "", destination: str = "", destination_name: str = "",
                   overwrite: bool = False, confirmed: bool = False):
    operation = "move_directory"
    if not source:
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Source path is required", "error_code": "invalid_source"}
    if not destination:
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Destination path is required", "error_code": "invalid_destination"}

    src = Path(source).expanduser().resolve()
    if destination_name:
        dst = (Path(destination).expanduser().resolve() / destination_name).resolve()
    else:
        dst = Path(destination).expanduser().resolve()

    if _is_blocked(src) or _is_blocked(dst):
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Blocked path", "error_code": "blocked_path",
                "source": str(src), "destination": str(dst)}
    if not src.exists():
        return {"ok": False, "status": "not_found", "operation": operation,
                "error": "Source directory not found", "error_code": "source_not_found",
                "source": str(src), "destination": str(dst)}
    if not src.is_dir():
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Source is not a directory", "error_code": "invalid_source",
                "source": str(src), "destination": str(dst)}
    if _is_reparse_or_symlink(src) or _path_chain_has_reparse(src) or _path_chain_has_reparse(dst):
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Symbolic links and reparse points are not supported",
                "error_code": "reparse_point",
                "source": str(src), "destination": str(dst)}
    if dst == src:
        return {"ok": False, "status": "failed", "operation": operation,
                "error": "Source and destination are the same directory",
                "error_code": "source_destination_equal",
                "source": str(src), "destination": str(dst)}
    try:
        if dst.is_relative_to(src):
            return {"ok": False, "status": "failed", "operation": operation,
                    "error": "Destination cannot be inside the source directory",
                    "error_code": "destination_is_descendant",
                    "source": str(src), "destination": str(dst)}
    except AttributeError:
        try:
            dst.relative_to(src)
            return {"ok": False, "status": "failed", "operation": operation,
                    "error": "Destination cannot be inside the source directory",
                    "error_code": "destination_is_descendant",
                    "source": str(src), "destination": str(dst)}
        except ValueError:
            pass

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "status": "failed", "operation": operation,
                "error": str(exc), "error_code": "invalid_destination",
                "source": str(src), "destination": str(dst)}

    source_inventory = _directory_inventory(src)
    if not _same_volume_for_operation(src, dst):
        try:
            with _acquire_file_lock(str(_canonical_lock_path(src))):
                copy_result = _copy_directory_for_operation(
                    str(src), str(dst), overwrite=overwrite, confirmed=confirmed
                )
        except TimeoutError as exc:
            return {"ok": False, "status": "failed", "operation": operation,
                    "error": str(exc), "error_code": "lock_timeout",
                    "source": str(src), "destination": str(dst),
                    "move_method": "staged_copy",
                    "source_preserved": True, "verified": False}
        if not copy_result["ok"]:
            copy_result.setdefault("operation", operation)
            copy_result.setdefault("source", str(src))
            copy_result.setdefault("destination", str(dst))
            copy_result["move_method"] = "staged_copy"
            copy_result["source_preserved"] = src.exists()
            copy_result["verified"] = False
            return copy_result

        dst_inventory = _directory_inventory(dst)
        if dst_inventory != source_inventory:
            return {"ok": False, "status": "failed", "operation": operation,
                    "error": "Cross-volume destination failed verification",
                    "error_code": "move_verification_failed",
                    "source": str(src), "destination": str(dst),
                    "move_method": "staged_copy",
                    "source_preserved": True, "verified": False}
        try:
            shutil.rmtree(src)
        except Exception as exc:
            return {"ok": False, "status": "failed", "operation": operation,
                    "error": f"Destination verified but source cleanup failed: {exc}",
                    "error_code": "source_cleanup_failed",
                    "source": str(src), "destination": str(dst),
                    "move_method": "staged_copy",
                    "source_preserved": True, "verified": True}
        return {"ok": True, "status": "succeeded", "operation": operation,
                "source": str(src), "destination": str(dst),
                "move_method": "staged_copy",
                "copied_items": len(source_inventory["files"]),
                "bytes_copied": source_inventory["bytes"],
                "verified": True}

    source_lock = _canonical_lock_path(src)
    destination_lock = _canonical_lock_path(dst)
    backup = None
    try:
        with _acquire_file_lock(str(source_lock)):
            with _acquire_file_lock(str(destination_lock)):
                if dst.exists():
                    if not dst.is_dir():
                        return {"ok": False, "status": "destination_conflict",
                                "operation": operation, "error": "Destination is not a directory",
                                "error_code": "destination_conflict",
                                "source": str(src), "destination": str(dst)}
                    if not overwrite:
                        return {"ok": False, "status": "destination_conflict",
                                "operation": operation, "error": "Destination directory already exists",
                                "error_code": "destination_conflict",
                                "source": str(src), "destination": str(dst)}
                    if not confirmed:
                        return {"ok": False, "status": "confirmation_required",
                                "operation": operation, "tool": "move_directory",
                                "error": "Overwrite requires explicit central authorization",
                                "error_code": "overwrite_confirmation_required",
                                "source": str(src), "destination": str(dst)}

                source_inventory = _directory_inventory(src)

                if _same_volume_for_operation(src, dst):
                    if dst.exists():
                        backup = dst.parent / f".vesper_move_backup_{uuid.uuid4().hex}"
                        _safe_os_replace(dst, backup)
                    try:
                        _safe_os_replace(src, dst)
                    except Exception as exc:
                        if backup is not None and backup.exists():
                            try:
                                _safe_os_replace(backup, dst)
                                backup = None
                            except OSError:
                                pass
                        return {"ok": False, "status": "failed", "operation": operation,
                                "error": str(exc),
                                "error_code": "permission_denied" if isinstance(exc, PermissionError) else "move_failed",
                                "source": str(src), "destination": str(dst),
                                "verified": False}

                    dst_inventory = _directory_inventory(dst)
                    if dst_inventory != source_inventory:
                        try:
                            _safe_os_replace(dst, src)
                            if backup is not None and backup.exists():
                                _safe_os_replace(backup, dst)
                                backup = None
                        except OSError:
                            pass
                        return {"ok": False, "status": "failed", "operation": operation,
                                "error": "Moved directory failed verification",
                                "error_code": "move_verification_failed",
                                "source": str(src), "destination": str(dst),
                                "verified": False,
                                "verification": {"source": source_inventory,
                                                 "destination": dst_inventory}}

                    if backup is not None:
                        try:
                            shutil.rmtree(backup)
                        except OSError:
                            pass
                        backup = None
                    return {"ok": True, "status": "succeeded", "operation": operation,
                            "source": str(src), "destination": str(dst),
                            "move_method": "native_atomic_rename",
                            "copied_items": len(source_inventory["files"]),
                            "bytes_copied": source_inventory["bytes"],
                            "verified": True}

    except TimeoutError as exc:
        if backup is not None:
            try:
                if backup.exists() and not dst.exists():
                    _safe_os_replace(backup, dst)
            except OSError:
                pass
        return {"ok": False, "status": "failed", "operation": operation,
                "error": str(exc), "error_code": "lock_timeout",
                "source": str(src), "destination": str(dst),
                "source_preserved": src.exists(), "verified": False}
    except (PermissionError, OSError) as exc:
        if backup is not None:
            try:
                if backup.exists() and not dst.exists():
                    _safe_os_replace(backup, dst)
            except OSError:
                pass
        return {"ok": False, "status": "failed", "operation": operation,
                "error": str(exc),
                "error_code": "permission_denied" if isinstance(exc, PermissionError) else "move_failed",
                "source": str(src), "destination": str(dst),
                "source_preserved": src.exists(), "verified": False}


def move_file(source: str = "", destination: str = "", overwrite: bool = False, confirmed: bool = False):
    # Validate source and destination paths
    src = Path(source).expanduser().resolve()
    dst = Path(destination).expanduser().resolve()

    # Block traversal and sensitive paths
    if _is_blocked(src) or _is_blocked(dst):
        return {"ok": False, "error": "Blocked path"}

    # Check source existence
    if not src.exists():
        return {"ok": False, "error": "Source not found"}

    # Handle destination existence
    if dst.exists():
        if dst.is_dir():
            return {"ok": False, "error": "Destination is a directory"}
        if not overwrite:
            return {"ok": False, "status": "destination_exists", "error": "Destination exists"}

    # Ensure destination parent exists
    dst.parent.mkdir(parents=True, exist_ok=True)

    try:
        shutil.move(str(src), str(dst))
        return {"ok": True, "source": str(src), "destination": str(dst)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

