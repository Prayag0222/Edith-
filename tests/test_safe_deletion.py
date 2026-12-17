import os
import tempfile
from pathlib import Path

import pytest

import app.tools.file_tools as file_tools
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.permissions import PermissionManager


@pytest.mark.parametrize("recursive", [False])
def test_file_delete_missing_and_empty_directory(recursive):
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        file = root / "delete.txt"
        file.write_text("delete", encoding="utf-8")
        denied = file_tools.delete_file(str(file), confirmed=False)
        assert denied["status"] == "confirmation_required"
        assert file.exists()

        deleted = file_tools.delete_file(str(file), confirmed=True)
        assert deleted["ok"]
        assert deleted["recoverable"] is False
        assert not file.exists()

        missing = file_tools.delete_file(str(root / "missing.txt"), confirmed=True)
        assert missing["error_code"] == "file_not_found"

        directory = root / "empty"
        directory.mkdir()
        empty = file_tools.delete_directory(str(directory), recursive=False, confirmed=False)
        assert empty["ok"]
        assert not directory.exists()


def test_nonempty_directory_requires_recursive_confirmation_and_recursive_delete():
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        directory = root / "tree"
        (directory / "nested" / "empty").mkdir(parents=True)
        (directory / "nested" / "file.txt").write_text("data", encoding="utf-8")

        not_recursive = file_tools.delete_directory(str(directory), recursive=False)
        assert not_recursive["error_code"] == "directory_not_empty"
        assert directory.exists()

        not_confirmed = file_tools.delete_directory(str(directory), recursive=True)
        assert not_confirmed["status"] == "confirmation_required"
        assert (directory / "nested" / "file.txt").exists()

        deleted = file_tools.delete_directory(str(directory), recursive=True, confirmed=True)
        assert deleted["ok"]
        assert deleted["deleted_items"] >= 3
        assert not directory.exists()


def test_missing_and_protected_targets_are_rejected():
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        missing = file_tools.delete_directory(str(root / "missing"), recursive=True, confirmed=True)
        assert missing["error_code"] == "directory_not_found"

        protected = file_tools.delete_directory(str(Path(root.anchor)), recursive=True, confirmed=True)
        assert protected["error_code"] == "protected_target"

        profile = file_tools.delete_directory(str(Path.home()), recursive=True, confirmed=True)
        assert profile["error_code"] == "protected_target"


@pytest.mark.skipif(os.name != "nt", reason="Windows symlink/reparse behavior")
def test_symlink_target_is_rejected():
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        real = root / "real"
        real.mkdir()
        (real / "keep.txt").write_text("keep", encoding="utf-8")
        link = root / "link"
        try:
            link.symlink_to(real, target_is_directory=True)
        except OSError:
            pytest.skip("Windows directory symlink privilege unavailable")

        result = file_tools.delete_directory(str(link), recursive=True, confirmed=True)
        assert result["error_code"] == "reparse_point"
        assert (real / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_partial_recursive_delete_failure_preserves_remaining(monkeypatch):
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        directory = root / "tree"
        directory.mkdir()
        locked = directory / "locked.txt"
        other = directory / "other.txt"
        locked.write_text("locked", encoding="utf-8")
        other.write_text("other", encoding="utf-8")

        original_unlink = Path.unlink

        def fail_locked(self, *args, **kwargs):
            if self.name == "locked.txt":
                raise PermissionError("controlled locked file")
            return original_unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", fail_locked)
        result = file_tools.delete_directory(
            str(directory), recursive=True, confirmed=True
        )
        assert result["status"] == "partial_failure"
        assert result["error_code"] == "permission_denied"
        assert locked.read_text(encoding="utf-8") == "locked"
        assert directory.exists()


def test_caller_confirmed_cannot_bypass_central_delete_authorization():
    registry = ToolRegistry()
    calls = []
    registry.register(ToolSpec(
        name="delete_directory",
        description="delete fixture",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "recursive": {"type": "boolean"},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        handler=lambda **kwargs: calls.append(kwargs) or {"ok": True},
        domain="filesystem",
        risk="normal",
    ))

    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        directory = root / "tree"
        directory.mkdir()
        (directory / "data.txt").write_text("data", encoding="utf-8")
        executor = ToolOrchestrator(
            registry,
            permission_manager=PermissionManager.local_interactive(approved_roots=[root]),
        )
        recursive = executor.execute(
            "delete_directory",
            {"path": str(directory), "recursive": True, "confirmed": True},
        )
        assert recursive["status"] == "confirmation_required"
        assert calls == []
        assert (directory / "data.txt").exists()


@pytest.mark.parametrize("origin", ["background", "remote"])
def test_delete_directory_origin_isolation(origin):
    registry = ToolRegistry()
    registry.register(ToolSpec(
        name="delete_directory",
        description="delete fixture",
        parameters={"type": "object", "properties": {"path": {"type": "string"}},
                    "required": ["path"], "additionalProperties": False},
        handler=lambda **kwargs: {"ok": True},
        domain="filesystem",
        risk="normal",
    ))
    executor = ToolOrchestrator(
        registry,
        permission_manager=PermissionManager.local_interactive(),
    )
    result = executor.execute(
        "delete_directory",
        {"path": "D:/Edith/tests/tmp_workspace/delete-test"},
        origin=origin,
    )
    assert result["status"] == "denied"
