import errno
import os
import tempfile
from pathlib import Path

import pytest

import app.tools.file_tools as file_tools


@pytest.mark.skipif(os.name != "nt", reason="Windows path syntax validation")
@pytest.mark.parametrize(
    ("value", "invalid"),
    [
        ("CON", True),
        ("COM1.txt", True),
        ("name.", True),
        ("name ", True),
        ("bad<name.txt", True),
        ("safe_日本語 file.txt", False),
        ("X" * 300 + ".txt", True),
    ],
)
def test_windows_reserved_trailing_and_unicode_names(value, invalid):
    reason = file_tools._validate_windows_path(value)
    assert (reason == "invalid_path") is invalid


@pytest.mark.parametrize(
    ("errno_value", "winerror", "expected"),
    [
        (errno.EACCES, 5, "access_denied"),
        (13, 32, "locked"),
        (28, 112, "disk_full"),
        (None, None, "io_error"),
    ],
)
def test_os_error_classification(errno_value, winerror, expected):
    exc = OSError()
    if errno_value is not None:
        exc.errno = errno_value
    if winerror is not None:
        exc.winerror = winerror
    assert file_tools._classify_os_error(exc) == expected


def test_read_file_streaming_limit_and_large_hash():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "large.txt"
        target.write_bytes(b"x" * (2 * 1024 * 1024))
        result = file_tools.read_file(str(target), max_chars=32)
        assert result["ok"]
        assert len(result["text"]) == 32
        assert result["truncated"] is True
        assert result["size"] == 2 * 1024 * 1024

        sha256, size = file_tools._sha256_and_size(target)
        assert sha256 is not None
        assert size == 2 * 1024 * 1024


def test_sharing_violation_retry_and_disk_full_atomic_cleanup(monkeypatch):
    calls = {"replace": 0}

    def locked_then_success(source, destination):
        calls["replace"] += 1
        if calls["replace"] == 1:
            exc = OSError("sharing violation")
            exc.winerror = 32
            raise exc

    monkeypatch.setattr(file_tools.os, "replace", locked_then_success)
    with tempfile.TemporaryDirectory() as root:
        source = Path(root) / "source.tmp"
        destination = Path(root) / "destination.txt"
        source.write_bytes(b"data")
        file_tools._safe_os_replace(str(source), str(destination), attempts=2)

    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "atomic.txt"
        target.write_bytes(b"original")
        original_fsync = file_tools.os.fsync

        def fail_fsync(_fd):
            exc = OSError("disk full")
            exc.errno = 28
            raise exc

        monkeypatch.setattr(file_tools.os, "fsync", fail_fsync)
        result = file_tools._atomic_write(str(target), "new")
        monkeypatch.setattr(file_tools.os, "fsync", original_fsync)
        assert result["ok"] is False
        assert target.read_bytes() == b"original"
        assert not list(target.parent.glob(".vesper_atomic_*"))


@pytest.mark.skipif(os.name != "nt", reason="Windows case-insensitive collision")
def test_windows_case_insensitive_create_collision():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "Name.txt"
        target.write_text("existing", encoding="utf-8")
        collision = file_tools.create_file(str(Path(root) / "name.txt"), "new")
        assert collision["error_code"] == "create_exists"
        assert target.read_text(encoding="utf-8") == "existing"


@pytest.mark.skipif(os.name != "nt", reason="Windows long Unicode filenames")
def test_windows_unicode_and_long_filename_copy():
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        name = ("日" * 80) + "_edge.txt"
        source = root / name
        source.write_bytes(b"unicode-and-long")
        destination = root / ("目标_" + ("长" * 80) + ".txt")
        result = file_tools.copy_file(str(source), str(destination))
        assert result["ok"]
        assert destination.read_bytes() == b"unicode-and-long"
