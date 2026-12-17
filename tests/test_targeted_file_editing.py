import multiprocessing
import os
import tempfile
from pathlib import Path

import pytest

from app.tools.file_tools import (
    _acquire_file_lock,
    _canonical_lock_path,
    insert_text_at_line,
    insert_text_at_offset,
    replace_text,
    replace_text_range,
)
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.permissions import PermissionManager


def _edit_worker(path, text):
    replace_text(path, "ITEM", text, occurrence=1)


def _hold_edit_lock(lock_path, acquired, release):
    with _acquire_file_lock(lock_path, timeout_seconds=5):
        acquired.set()
        release.wait(5)


def test_exact_replacement_single_occurrence_and_bom():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "edit.txt"
        target.write_bytes(b"\xef\xbb\xbfhello world")
        result = replace_text(str(target), "world", "VESPER")
        assert result["ok"]
        assert result["match_count"] == 1
        assert result["replaced_count"] == 1
        assert target.read_bytes() == b"\xef\xbb\xbfhello VESPER"


def test_multiple_matches_are_ambiguous_without_occurrence():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "edit.txt"
        target.write_text("x x x", encoding="utf-8")
        result = replace_text(str(target), "x", "y")
        assert result["ok"] is False
        assert result["error_code"] == "ambiguous_match"
        assert result["match_count"] == 3
        assert target.read_text(encoding="utf-8") == "x x x"


def test_explicit_occurrence_missing_text_and_match_count():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "edit.txt"
        target.write_text("a-b-a", encoding="utf-8")
        second = replace_text(str(target), "a", "A", occurrence=2)
        assert second["ok"]
        assert target.read_text(encoding="utf-8") == "a-b-A"

        missing = replace_text(str(target), "missing", "x")
        assert missing["error_code"] == "search_text_not_found"

        mismatch = replace_text(str(target), "A", "z", expected_match_count=2)
        assert mismatch["error_code"] == "match_count_mismatch"
        assert mismatch["expected_match_count"] == 2
        assert mismatch["match_count"] == 1


def test_line_insert_beginning_middle_end_empty_and_boundaries():
    with tempfile.TemporaryDirectory() as root:
        beginning = Path(root) / "begin.txt"
        beginning.write_text("a\nb", encoding="utf-8", newline="")
        assert insert_text_at_line(str(beginning), "first", 1)["ok"]
        assert beginning.read_text(encoding="utf-8", newline="") == "first\na\nb"

        middle = Path(root) / "middle.txt"
        middle.write_bytes(b"a\r\nb")
        assert insert_text_at_line(str(middle), "middle", 2)["ok"]
        assert middle.read_bytes() == b"a\r\nmiddle\r\nb"

        end = Path(root) / "end.txt"
        end.write_text("a", encoding="utf-8")
        assert insert_text_at_line(str(end), "last", 2)["ok"]
        assert end.read_text(encoding="utf-8") == "a\nlast"

        empty = Path(root) / "empty.txt"
        empty.write_bytes(b"")
        assert insert_text_at_line(str(empty), "first", 1)["ok"]
        assert empty.read_text(encoding="utf-8") == "first"

        invalid = insert_text_at_line(str(end), "bad", 99)
        assert invalid["error_code"] == "line_number_out_of_range"
        assert end.read_text(encoding="utf-8") == "a\nlast"


def test_offset_insertion_unicode_boundaries_and_invalid_offsets():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "offset.txt"
        target.write_text("कखग", encoding="utf-8")
        assert insert_text_at_offset(str(target), "-", 1)["ok"]
        assert target.read_text(encoding="utf-8") == "क-खग"
        assert insert_text_at_offset(str(target), "尾", 0)["ok"]
        assert target.read_text(encoding="utf-8") == "尾क-खग"

        invalid = insert_text_at_offset(str(target), "bad", 999)
        assert invalid["error_code"] == "offset_out_of_range"
        assert target.read_text(encoding="utf-8") == "尾क-खग"


def test_line_range_replacement_inclusive_and_invalid_range():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "range.txt"
        target.write_bytes("a\r\nb\r\nc".encode("utf-8"))
        result = replace_text_range(str(target), 2, 2, "B")
        assert result["ok"]
        assert target.read_bytes() == b"a\r\nB\r\nc"

        invalid = replace_text_range(str(target), 1, 99, "bad")
        assert invalid["error_code"] == "line_range_out_of_range"
        assert target.read_bytes() == b"a\r\nB\r\nc"

        reversed_result = replace_text_range(str(target), 3, 2, "bad")
        assert reversed_result["error_code"] == "invalid_line_range"


@pytest.mark.skipif(os.name != "nt", reason="Windows CRLF and multiprocessing validation")
def test_windows_crlf_bom_and_unicode_multibyte():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "windows.txt"
        target.write_bytes(b"\xef\xbb\xbfone\r\ntwo\r\n")
        assert replace_text(str(target), "two", "दोनो")["ok"]
        assert target.read_bytes().startswith(b"\xef\xbb\xbf")
        assert b"\r\n" in target.read_bytes()
        assert "दोनो" in target.read_text(encoding="utf-8-sig")


def test_failed_atomic_replace_preserves_original(monkeypatch):
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "failure.txt"
        target.write_text("ITEM", encoding="utf-8")

        import app.tools.file_tools as file_tools

        def fail_replace(source, destination):
            raise PermissionError("controlled replacement failure")

        monkeypatch.setattr(file_tools.os, "replace", fail_replace)
        result = replace_text(str(target), "ITEM", "NEW")
        assert result["ok"] is False
        assert result["error_code"] in {
            "access_denied", "permission_denied", "replacement_failed"
        }
        assert target.read_text(encoding="utf-8") == "ITEM"
        assert not list(target.parent.glob(".vesper_atomic_*"))


@pytest.mark.skipif(os.name != "nt", reason="Windows msvcrt lock validation")
def test_editor_waits_for_windows_lock_and_times_out(monkeypatch):
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "locked.txt"
        target.write_text("ITEM", encoding="utf-8")
        lock_path = _canonical_lock_path(target)
        monkeypatch.setenv("VESPER_FILE_LOCK_TIMEOUT_SECONDS", "0.2")

        acquired = multiprocessing.Event()
        release = multiprocessing.Event()
        process = multiprocessing.Process(
            target=_hold_edit_lock,
            args=(str(lock_path), acquired, release),
        )
        process.start()
        assert acquired.wait(5)
        result = replace_text(str(target), "ITEM", "NEW")
        assert result["error_code"] == "lock_timeout"
        assert target.read_text(encoding="utf-8") == "ITEM"
        release.set()
        process.join(5)
        assert process.exitcode == 0
        assert lock_path.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows multiprocessing validation")
def test_concurrent_edit_processes_modify_the_latest_content():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "concurrent-edit.txt"
        target.write_text("ITEM", encoding="utf-8")
        first = multiprocessing.Process(target=_edit_worker, args=(str(target), "ONE"))
        second = multiprocessing.Process(target=_edit_worker, args=(str(target), "TWO"))
        first.start()
        second.start()
        first.join(10)
        second.join(10)
        assert first.exitcode == 0
        assert second.exitcode == 0
        assert target.read_text(encoding="utf-8") in {"ONE", "TWO"}


def test_approved_root_and_confirmed_payload_authorization():
    registry = ToolRegistry()
    calls = []
    registry.register(ToolSpec(
        name="replace_text",
        description="test",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "search_text": {"type": "string"},
                "replacement_text": {"type": "string"},
            },
            "required": ["path", "search_text", "replacement_text"],
            "additionalProperties": False,
        },
        handler=lambda **kwargs: calls.append(kwargs) or {"ok": True},
        domain="filesystem",
        risk="normal",
    ))
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "auth.txt"
        target.write_text("ITEM", encoding="utf-8")
        executor = ToolOrchestrator(
            registry,
            permission_manager=PermissionManager.local_interactive(approved_roots=[root]),
        )
        result = executor.execute(
            "replace_text",
            {"path": str(target), "search_text": "ITEM",
             "replacement_text": "NEW", "confirmed": True},
        )
        assert result["status"] == "confirmation_required"
        assert calls == []
