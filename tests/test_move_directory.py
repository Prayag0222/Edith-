import os
import tempfile
from pathlib import Path

import pytest

import app.tools.file_tools as file_tools
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.permissions import PermissionManager


@pytest.mark.parametrize("destination_name", [None, "renamed"])
def test_directory_rename_and_move(destination_name):
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source = root / "source"
        (source / "nested" / "empty").mkdir(parents=True)
        (source / "nested" / "data.txt").write_text("data", encoding="utf-8")

        if destination_name:
            destination = root / "moved"
            destination.mkdir()
            result = file_tools.move_directory(
                str(source), str(destination), destination_name=destination_name
            )
            final = destination / destination_name
        else:
            final = root / "renamed"
            result = file_tools.move_directory(str(source), str(final))

        assert result["ok"]
        assert result["move_method"] == "native_atomic_rename"
        assert not source.exists()
        assert (final / "nested" / "empty").is_dir()
        assert (final / "nested" / "data.txt").read_text(encoding="utf-8") == "data"


def test_directory_destination_conflict_equal_and_descendant():
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source = root / "source"
        source.mkdir()
        (source / "data.txt").write_text("keep", encoding="utf-8")
        destination = root / "destination"
        destination.mkdir()
        (destination / "existing.txt").write_text("preserve", encoding="utf-8")

        conflict = file_tools.move_directory(str(source), str(destination))
        assert conflict["error_code"] == "destination_conflict"
        assert (destination / "existing.txt").read_text(encoding="utf-8") == "preserve"
        assert (source / "data.txt").read_text(encoding="utf-8") == "keep"

        equal = file_tools.move_directory(str(source), str(source))
        assert equal["error_code"] == "source_destination_equal"

        descendant = file_tools.move_directory(str(source), str(source / "child"))
        assert descendant["error_code"] == "destination_is_descendant"
        assert (source / "data.txt").read_text(encoding="utf-8") == "keep"


def test_cross_volume_staged_move_and_failure_preserve_source(monkeypatch):
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source = root / "source"
        (source / "nested").mkdir(parents=True)
        (source / "nested" / "data.txt").write_text("data", encoding="utf-8")
        destination = root / "moved"

        monkeypatch.setattr(file_tools, "_directory_move_same_volume",
                            lambda _src, _dst: False)
        moved = file_tools.move_directory(str(source), str(destination))
        assert moved["ok"]
        assert moved["move_method"] == "staged_copy"
        assert not source.exists()
        assert (destination / "nested" / "data.txt").read_text(encoding="utf-8") == "data"

    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source = root / "source"
        source.mkdir()
        (source / "data.txt").write_text("preserve", encoding="utf-8")
        destination = root / "failed"

        monkeypatch.setattr(file_tools, "_directory_move_same_volume",
                            lambda _src, _dst: False)
        monkeypatch.setattr(file_tools, "copy_directory",
                            lambda *args, **kwargs: {
                                "ok": False,
                                "status": "failed",
                                "error": "controlled cross-volume failure",
                                "error_code": "copy_failed",
                            })
        failed = file_tools.move_directory(str(source), str(destination))
        assert failed["error_code"] == "copy_failed"
        assert (source / "data.txt").read_text(encoding="utf-8") == "preserve"


def test_native_move_failure_preserves_source(monkeypatch):
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source = root / "source"
        source.mkdir()
        (source / "data.txt").write_text("preserve", encoding="utf-8")
        destination = root / "destination"

        def fail_replace(_source, _destination):
            raise PermissionError("controlled rename failure")

        monkeypatch.setattr(file_tools.os, "replace", fail_replace)
        result = file_tools.move_directory(str(source), str(destination))
        assert result["ok"] is False
        assert result["error_code"] == "permission_denied"
        assert (source / "data.txt").read_text(encoding="utf-8") == "preserve"
        assert not destination.exists()


def test_move_directory_authorization_approved_roots_and_confirmed_payload():
    registry = ToolRegistry()
    calls = []
    registry.register(ToolSpec(
        name="move_directory",
        description="move fixture",
        parameters={
            "type": "object",
            "properties": {
                "source": {"type": "string"},
                "destination": {"type": "string"},
                "overwrite": {"type": "boolean"},
            },
            "required": ["source", "destination"],
            "additionalProperties": False,
        },
        handler=lambda **kwargs: calls.append(kwargs) or {"ok": True},
        domain="filesystem",
        risk="normal",
    ))
    with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as outside:
        root = Path(root)
        outside = Path(outside)
        source = root / "source"
        source.mkdir()
        destination = root / "destination"
        destination.mkdir()

        executor = ToolOrchestrator(
            registry,
            permission_manager=PermissionManager.local_interactive(approved_roots=[root]),
        )
        outside_source = executor.execute(
            "move_directory",
            {"source": str(outside), "destination": str(destination)},
        )
        outside_destination = executor.execute(
            "move_directory",
            {"source": str(source), "destination": str(outside)},
        )
        caller_confirmed = executor.execute(
            "move_directory",
            {"source": str(source), "destination": str(destination),
             "overwrite": True, "confirmed": True},
        )
        assert outside_source["status"] == "confirmation_required"
        assert outside_destination["status"] == "confirmation_required"
        assert caller_confirmed["status"] == "confirmation_required"
        assert calls == []
