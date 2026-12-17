# Filesystem Module Architecture

## Purpose

The filesystem implementation is split by responsibility under `app/tools/filesystem/`. `app/tools/file_tools.py` remains a compatibility facade so existing imports, private test hooks and registered handlers continue to work.

## Modules

- `path_validation.py`: canonical/safe path checks, Windows reserved names, reparse-point checks, blocked/protected targets.
- `errors.py`: shared OS-error classification and atomic error strings.
- `locking.py`: stable sidecar lock identities, Windows `msvcrt` locking and lock timeout behavior.
- `atomic_operations.py`: SHA-256 hashing, temporary-file cleanup, bounded OS replacement and atomic write primitives.
- `file_operations.py`: read, search, list, create-file, write, create-directory and inspect operations.
- `editing.py`: exact replacement and line/offset/range editing.
- `copy_move.py`: file/directory copy, directory rename/move and file move operations.
- `deletion.py`: file and recursive/empty-directory deletion.
- `directory_operations.py`: compatibility namespace for directory-facing operations.

## Public Interface

The tool registry continues to expose the same tool names and schemas. Registry handlers route through the responsibility modules, while `app/tools/file_tools.py` reexports the public and compatibility-private names.

No module bypasses `ToolOrchestrator` or `PermissionManager`. Approved roots, confirmation, origin isolation and handler schemas remain centralized.

## Dependency Direction

```text
registry
  -> filesystem responsibility modules
  -> path_validation
  -> locking
  -> atomic_operations
  -> errors
```

Operation modules may use atomic/locking/path primitives. Shared primitives do not import registry, permission or organization modules. This avoids circular authorization dependencies.

## Security Boundaries

- Path validation and reparse detection are used before filesystem operations.
- Locking covers complete read/modify/replace sequences.
- Atomic write and copy promotion retain existing destination data on controlled failure.
- Deletion remains permanent and confirmation-aware.
- External applications are not prevented by cooperative locks; hash/state checks and conflict errors are the detection boundary.

## Compatibility

Existing direct imports such as `app.tools.file_tools.copy_file`, private hash helpers and test monkeypatch hooks remain available. Extracted modules preserve those names for behavior-compatible tests and callers.
