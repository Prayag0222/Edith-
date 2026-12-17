import multiprocessing
import os
import shutil
import stat
import tempfile
import time
from pathlib import Path

import pytest

import app.tools.file_tools as file_tools
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.permissions import PermissionManager


def _copy_file_worker(source, destination, overwrite, queue):
    queue.put(file_tools.copy_file(source, destination, overwrite=overwrite))


def test_copy_text_binary_empty_and_large_files():
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source_dir = root / "source"
        source_dir.mkdir()
        text = source_dir / "unicodé.txt"
        text.write_text("hello\nworld", encoding="utf-8", newline="")
        text_result = file_tools.copy_file(str(text), str(root / "copies"), destination_name="unicodé.txt")
        assert text_result["ok"]
        assert (root / "copies" / "unicodé.txt").read_text(encoding="utf-8", newline="") == "hello\nworld"

        binary = source_dir / "payload.bin"
        binary.write_bytes(bytes(range(256)) * 32)
        binary_result = file_tools.copy_file(str(binary), str(root / "binary.bin"))
        assert binary_result["ok"]
        assert file_tools._sha256_and_size(binary)[0] == file_tools._sha256_and_size(root / "binary.bin")[0]

        empty = source_dir / "empty.bin"
        empty.write_bytes(b"")
        empty_result = file_tools.copy_file(str(empty), str(root / "empty.bin"))
        assert empty_result["ok"] and empty_result["bytes_copied"] == 0

        large = source_dir / "large.bin"
        large.write_bytes(os.urandom(2 * 1024 * 1024))
        large_result = file_tools.copy_file(str(large), str(root / "large.bin"))
        assert large_result["ok"] and large_result["bytes_copied"] == large.stat().st_size


def test_copy_file_metadata_conflict_missing_and_invalid_destination():
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source = root / "source.bin"
        source.write_bytes(b"metadata")
        os.chmod(source, stat.S_IRUSR | stat.S_IWUSR)
        timestamp = 1_700_000_000
        os.utime(source, (timestamp, timestamp))

        destination = root / "destination.bin"
        result = file_tools.copy_file(str(source), str(destination))
        assert result["ok"]
        assert destination.stat().st_size == source.stat().st_size
        assert stat.S_IMODE(destination.stat().st_mode) == stat.S_IMODE(source.stat().st_mode)
        assert int(destination.stat().st_mtime) == timestamp

        conflict = file_tools.copy_file(str(source), str(destination))
        assert conflict["error_code"] == "destination_conflict"
        assert destination.read_bytes() == b"metadata"

        missing = file_tools.copy_file(str(root / "missing.bin"), str(root / "missing-copy.bin"))
        assert missing["error_code"] == "source_not_found"

        invalid = file_tools.copy_file(str(source), str(root))
        assert invalid["error_code"] in {"invalid_destination", "destination_conflict"}
        assert invalid["ok"] is False


def test_recursive_directory_copy_nested_empty_hidden_unicode_and_metadata():
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source = root / "source"
        (source / "nested" / "empty").mkdir(parents=True)
        (source / "nested" / "file.txt").write_text("inside", encoding="utf-8")
        (source / ".hidden").write_bytes(b"hidden")
        (source / "日本語.bin").write_bytes(b"\x00\x01\x02")

        destination = root / "copied"
        result = file_tools.copy_directory(str(source), str(destination))
        assert result["ok"]
        assert result["copied_items"] == 3
        assert (destination / "nested" / "empty").is_dir()
        assert (destination / "nested" / "file.txt").read_text(encoding="utf-8") == "inside"
        assert (destination / ".hidden").read_bytes() == b"hidden"
        assert (destination / "日本語.bin").read_bytes() == b"\x00\x01\x02"

        conflict = file_tools.copy_directory(str(source), str(destination))
        assert conflict["error_code"] == "destination_conflict"


def test_directory_self_copy_destination_descendant_and_existing_file():
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source = root / "tree"
        source.mkdir()
        (source / "a.txt").write_text("a", encoding="utf-8")

        same = file_tools.copy_directory(str(source), str(source))
        assert same["error_code"] == "recursive_self_copy"

        descendant = file_tools.copy_directory(str(source), str(source / "child"))
        assert descendant["error_code"] == "recursive_self_copy"

        existing_file = root / "file-destination"
        existing_file.write_text("keep", encoding="utf-8")
        invalid = file_tools.copy_directory(str(source), str(existing_file))
        assert invalid["error_code"] == "destination_conflict"
        assert existing_file.read_text(encoding="utf-8") == "keep"


@pytest.mark.skipif(os.name != "nt", reason="Windows symlink/reparse behavior")
def test_symlink_and_junction_are_rejected():
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source = root / "source"
        source.mkdir()
        real = root / "real"
        real.mkdir()
        link = source / "link"
        try:
            link.symlink_to(real, target_is_directory=True)
        except OSError:
            pytest.skip("Windows directory symlink privilege unavailable")

        result = file_tools.copy_directory(str(source), str(root / "copied"))
        assert result["error_code"] == "reparse_point"
        assert not (root / "copied").exists()


def test_partial_directory_copy_failure_cleans_staging(monkeypatch):
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source = root / "source"
        source.mkdir()
        (source / "one.txt").write_text("one", encoding="utf-8")
        (source / "two.txt").write_text("two", encoding="utf-8")
        original_copy2 = shutil.copy2

        def fail_second(source_file, destination, *args, **kwargs):
            if Path(source_file).name == "two.txt":
                raise PermissionError("controlled partial-copy failure")
            return original_copy2(source_file, destination, *args, **kwargs)

        monkeypatch.setattr(file_tools.shutil, "copy2", fail_second)
        destination = root / "copied"
        result = file_tools.copy_directory(str(source), str(destination))
        assert result["ok"] is False
        assert result["error_code"] == "permission_denied"
        assert not destination.exists()
        assert not list(root.glob(".vesper_copy_dir_*"))


def test_failed_file_copy_preserves_existing_destination(monkeypatch):
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source = root / "source.bin"
        source.write_bytes(b"source")
        destination = root / "destination.bin"
        destination.write_bytes(b"original")

        def fail_copy2(source_file, staging):
            raise PermissionError("controlled copy failure")

        monkeypatch.setattr(file_tools.shutil, "copy2", fail_copy2)
        result = file_tools.copy_file(
            str(source), str(destination), overwrite=True, confirmed=True
        )
        assert result["ok"] is False
        assert destination.read_bytes() == b"original"
        assert not list(root.glob(".vesper_copy_*"))


@pytest.mark.skipif(os.name != "nt", reason="Windows multiprocessing validation")
def test_concurrent_destination_creation_is_not_silent():
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        source = root / "source.bin"
        source.write_bytes(b"payload")
        destination = root / "destination.bin"
        queue = multiprocessing.Queue()
        processes = [
            multiprocessing.Process(
                target=_copy_file_worker,
                args=(str(source), str(destination), False, queue),
            )
            for _ in range(2)
        ]
        for process in processes:
            process.start()
        for process in processes:
            process.join(10)
            assert process.exitcode == 0

        results = [queue.get(timeout=5), queue.get(timeout=5)]
        success_count = sum(1 for result in results if result["ok"])
        conflict_count = sum(
            1 for result in results
            if result.get("error_code") == "destination_conflict"
        )
        assert success_count == 1
        assert conflict_count == 1
        assert destination.read_bytes() == b"payload"


def test_copy_authorization_approved_roots_and_confirmed_payload():
    registry = ToolRegistry()
    calls = []

    for name in ("copy_file", "copy_directory"):
        registry.register(ToolSpec(
            name=name,
            description="copy fixture",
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
        source = root / "source.txt"
        source.write_text("source", encoding="utf-8")
        existing = root / "existing.txt"
        existing.write_text("existing", encoding="utf-8")
        executor = ToolOrchestrator(
            registry,
            permission_manager=PermissionManager.local_interactive(approved_roots=[root]),
        )

        outside_source = executor.execute(
            "copy_file",
            {"source": str(outside), "destination": str(root / "copy.txt")},
        )
        assert outside_source["status"] == "confirmation_required"

        outside_destination = executor.execute(
            "copy_file",
            {"source": str(source), "destination": str(outside / "copy.txt")},
        )
        assert outside_destination["status"] == "confirmation_required"

        overwrite = executor.execute(
            "copy_file",
            {"source": str(source), "destination": str(existing),
             "overwrite": True, "confirmed": True},
        )
        assert overwrite["status"] == "confirmation_required"
        assert calls == []
