import hashlib
import tempfile
from pathlib import Path

import app.tools.file_tools as file_tools
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.permissions import PermissionManager


def _registered_executor(root):
    registry = ToolRegistry()

    def spec(name, handler, risk="normal"):
        return ToolSpec(
            name=name,
            description=name,
            parameters={"type": "object", "properties": {
                "path": {"type": "string"},
                "source": {"type": "string"},
                "destination": {"type": "string"},
                "text": {"type": "string"},
                "recursive": {"type": "boolean"},
                "append": {"type": "boolean"},
                "search_text": {"type": "string"},
                "replacement_text": {"type": "string"},
                "confirmed": {"type": "boolean"},
                "overwrite": {"type": "boolean"},
            }, "required": [], "additionalProperties": False},
            handler=handler,
            domain="filesystem",
            risk=risk,
        )

    registry.register(spec("create_directory", file_tools.create_directory))
    registry.register(spec("create_file", file_tools.create_file))
    registry.register(spec("write_file", file_tools.write_file))
    registry.register(spec("replace_text", file_tools.replace_text))
    registry.register(spec("copy_file", file_tools.copy_file))
    registry.register(spec("move_directory", file_tools.move_directory, "confirm"))
    registry.register(spec("delete_file", file_tools.delete_file))
    registry.register(spec("delete_directory", file_tools.delete_directory))
    return ToolOrchestrator(
        registry,
        permission_manager=PermissionManager.local_interactive(approved_roots=[root]),
    )


def test_file_and_directory_lifecycle_end_to_end():
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        executor = _registered_executor(root)

        created_dir = executor.execute(
            "create_directory", {"path": str(root / "project" / "nested")}
        )
        assert created_dir["ok"]
        source = root / "project" / "nested" / "document.txt"
        created = executor.execute(
            "create_file", {"path": str(source), "text": "before"}
        )
        assert created["ok"]

        replaced = executor.execute(
            "replace_text",
            {"path": str(source), "search_text": "before", "replacement_text": "after"},
        )
        if replaced["status"] == "confirmation_required":
            replaced = executor.confirm(replaced["confirmation_id"])
        assert replaced["ok"]
        assert source.read_text(encoding="utf-8") == "after"

        copy_destination = root / "project" / "document-copy.txt"
        copied = executor.execute(
            "copy_file",
            {"source": str(source), "destination": str(copy_destination)},
        )
        assert copied["ok"]
        assert copy_destination.read_bytes() == source.read_bytes()

        rename = file_tools.move_directory(
            str(root / "project"), str(root / "renamed-project")
        )
        assert rename["ok"]
        assert (root / "renamed-project" / "document-copy.txt").exists()
        assert (root / "renamed-project" / "nested" / "document.txt").exists()

        deleted = executor.execute(
            "delete_file", {"path": str(root / "renamed-project" / "document-copy.txt")}
        )
        if deleted["status"] == "confirmation_required":
            deleted = executor.confirm(deleted["confirmation_id"])
        assert deleted["ok"]

        recursive = executor.execute(
            "delete_directory",
            {"path": str(root / "renamed-project"), "recursive": True},
        )
        if recursive["status"] == "confirmation_required":
            recursive = executor.confirm(recursive["confirmation_id"])
        assert recursive["ok"]
        assert not (root / "renamed-project").exists()


def test_security_and_caller_confirmed_payload():
    with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as outside:
        root = Path(root)
        outside = Path(outside)
        executor = _registered_executor(root)
        source = root / "source.txt"
        source.write_text("keep", encoding="utf-8")

        outside_result = executor.execute(
            "copy_file",
            {"source": str(outside), "destination": str(root / "copy.txt")},
        )
        assert outside_result["status"] == "confirmation_required"

        caller_confirmed = executor.execute(
            "delete_file",
            {"path": str(source), "confirmed": True},
        )
        assert caller_confirmed["status"] == "confirmation_required"
        assert source.read_text(encoding="utf-8") == "keep"

        background = executor.execute(
            "create_directory",
            {"path": str(root / "background")},
            origin="background",
        )
        remote = executor.execute(
            "create_directory",
            {"path": str(root / "remote")},
            origin="remote",
        )
        assert background["status"] == "denied"
        assert remote["status"] == "denied"


def test_destination_conflict_and_controlled_copy_failure(monkeypatch):
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source = root / "source.bin"
        source.write_bytes(b"source")
        existing = root / "existing.bin"
        existing.write_bytes(b"original")

        conflict = file_tools.copy_file(str(source), str(existing))
        assert conflict["error_code"] == "destination_conflict"
        assert existing.read_bytes() == b"original"

        def fail_replace(_source, _destination):
            raise PermissionError("controlled")

        monkeypatch.setattr(file_tools.os, "replace", fail_replace)
        failed = file_tools.copy_file(
            str(source), str(root / "failed.bin")
        )
        assert failed["ok"] is False
        assert not (root / "failed.bin").exists()
        assert not list(root.glob(".vesper_copy_*"))
        assert file_tools._sha256_and_size(source)[0] == hashlib.sha256(b"source").hexdigest()
