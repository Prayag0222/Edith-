import multiprocessing
import os
import stat
import tempfile
import time
from pathlib import Path

import pytest

from app.tools.file_tools import (
    _acquire_file_lock,
    _atomic_write,
    _canonical_lock_path,
    create_file,
)
from app.tools.base import ToolRegistry, ToolSpec
from app.tools.orchestrator import ToolOrchestrator
from app.tools.permissions import PermissionManager


def _hold_lock(lock_path, acquired, release, exited=None):
    try:
        with _acquire_file_lock(lock_path, timeout_seconds=5):
            acquired.set()
            release.wait(10)
    except BaseException:
        raise
    if exited is not None:
        exited.set()


def _crash_after_lock(lock_path, acquired):
    with _acquire_file_lock(lock_path, timeout_seconds=5):
        acquired.set()
        time.sleep(30)


def _append_worker(path, text, ready, start):
    ready.set()
    start.wait(10)
    result = _atomic_write(path, text, append=True)
    if not result["ok"]:
        raise RuntimeError(result)


def _create_worker(path, text, ready, start, queue):
    ready.set()
    start.wait(10)
    queue.put(create_file(path, text))


def _wait_for_acquire(lock_path, waiting, acquired):
    waiting.set()
    with _acquire_file_lock(lock_path, timeout_seconds=5):
        acquired.set()


def _hold_timeout_lock(lock_path, acquired, release):
    with _acquire_file_lock(lock_path, timeout_seconds=5):
        acquired.set()
        release.wait(10)


def _acquire_after_crash(lock_path, acquired):
    with _acquire_file_lock(lock_path, timeout_seconds=3):
        acquired.set()


@pytest.mark.skipif(os.name != "nt", reason="Genuine Windows msvcrt locking test")
def test_two_processes_wait_and_acquire_stable_sidecar_lock():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "document.txt"
        lock_path = _canonical_lock_path(target)
        acquired_a = multiprocessing.Event()
        release_a = multiprocessing.Event()
        exited_a = multiprocessing.Event()

        process_a = multiprocessing.Process(
            target=_hold_lock,
            args=(str(lock_path), acquired_a, release_a, exited_a),
        )
        process_b_waiting = multiprocessing.Event()
        process_b_acquired = multiprocessing.Event()
        process_a.start()
        assert acquired_a.wait(5)
        process_b = multiprocessing.Process(
            target=_wait_for_acquire,
            args=(str(lock_path), process_b_waiting, process_b_acquired),
        )
        process_b.start()
        assert process_b_waiting.wait(5)
        time.sleep(0.15)
        assert not process_b_acquired.is_set()

        release_a.set()
        process_a.join(5)
        process_b.join(5)
        assert process_a.exitcode == 0
        assert process_b.exitcode == 0
        assert process_b_acquired.is_set()
        assert lock_path.exists()


@pytest.mark.skipif(os.name != "nt", reason="Genuine Windows msvcrt locking test")
def test_process_crash_releases_lock_and_next_process_acquires():
    with tempfile.TemporaryDirectory() as root:
        lock_path = Path(root) / "crash.txt.lock"
        acquired = multiprocessing.Event()
        process = multiprocessing.Process(
            target=_crash_after_lock,
            args=(str(lock_path), acquired),
        )
        process.start()
        assert acquired.wait(5)
        process.terminate()
        process.join(5)

        acquired_after = multiprocessing.Event()
        follower = multiprocessing.Process(
            target=_acquire_after_crash,
            args=(str(lock_path), acquired_after),
        )
        follower.start()
        follower.join(5)
        assert follower.exitcode == 0
        assert acquired_after.is_set()
        assert lock_path.exists()


def test_lock_timeout_and_exception_release():
    with tempfile.TemporaryDirectory() as root:
        lock_path = str(Path(root) / "timeout.txt.lock")
        acquired = multiprocessing.Event()
        release = multiprocessing.Event()
        holder = multiprocessing.Process(
            target=_hold_timeout_lock,
            args=(lock_path, acquired, release),
        )
        holder.start()
        assert acquired.wait(5)
        started = time.monotonic()
        try:
            with pytest.raises(TimeoutError):
                with _acquire_file_lock(lock_path, timeout_seconds=0.2):
                    pass
        finally:
            release.set()
        holder.join(5)
        assert holder.exitcode == 0
        assert time.monotonic() - started >= 0.15

        with pytest.raises(RuntimeError):
            with _acquire_file_lock(lock_path, timeout_seconds=1):
                raise RuntimeError("controlled exception")
        with _acquire_file_lock(lock_path, timeout_seconds=1):
            pass
        assert Path(lock_path).exists()


def test_atomic_append_and_hash_conflict():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "append.txt"
        target.write_bytes(b"A")
        assert _atomic_write(str(target), "B", append=True)["ok"]
        assert _atomic_write(str(target), "C", append=True)["ok"]
        assert target.read_bytes() == b"ABC"
        original_hash = target.read_bytes().__hash__() if False else None

        bad_hash = "0" * 64
        result = _atomic_write(str(target), "D", append=False, expected_hash=bad_hash)
        assert result["ok"] is False
        assert result["error_code"] == "external_modified"
        assert target.read_bytes() == b"ABC"


def test_concurrent_append_processes_preserve_both_payloads():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "concurrent.txt"
        target.write_text("", encoding="utf-8", newline="")
        start = multiprocessing.Event()
        ready = [multiprocessing.Event(), multiprocessing.Event()]
        processes = [
            multiprocessing.Process(
                target=_append_worker,
                args=(str(target), text, ready[index], start),
            )
            for index, text in enumerate(("alpha-", "omega-"))
        ]
        for process in processes:
            process.start()
        assert all(event.wait(5) for event in ready)
        start.set()
        for process in processes:
            process.join(10)
            assert process.exitcode == 0

        content = target.read_text(encoding="utf-8", newline="")
        assert "alpha-" in content
        assert "omega-" in content
        assert len(content) == 12


def test_external_modification_during_write_is_detected():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "external.txt"
        target.write_bytes(b"original")
        original_mkstemp = tempfile.mkstemp

        def modifying_mkstemp(*args, **kwargs):
            target.write_bytes(b"external")
            return original_mkstemp(*args, **kwargs)

        import app.tools.file_tools as file_tools
        file_tools.tempfile.mkstemp = modifying_mkstemp
        try:
            result = file_tools._atomic_write(str(target), "replacement")
        finally:
            file_tools.tempfile.mkstemp = original_mkstemp

        assert result["ok"] is False
        assert result["error_code"] == "external_modified"
        assert target.read_bytes() == b"external"
        assert not list(target.parent.glob(".vesper_atomic_*"))


def test_failed_replace_preserves_original_and_cleans_temp(monkeypatch):
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "replacement.txt"
        target.write_bytes(b"original")
        import app.tools.file_tools as file_tools

        def fail_replace(source, destination):
            raise PermissionError("controlled replacement failure")

        monkeypatch.setattr(file_tools.os, "replace", fail_replace)
        result = file_tools._atomic_write(str(target), "replacement")
        assert result["ok"] is False
        assert target.read_bytes() == b"original"
        assert not list(target.parent.glob(".vesper_atomic_*"))


def test_create_file_race_never_overwrites_existing():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "exclusive.txt"
        start = multiprocessing.Event()
        ready = [multiprocessing.Event(), multiprocessing.Event()]
        queue = multiprocessing.Queue()
        processes = [
            multiprocessing.Process(
                target=_create_worker,
                args=(str(target), text, ready[index], start, queue),
            )
            for index, text in enumerate(("first", "second"))
        ]
        for process in processes:
            process.start()
        assert all(event.wait(5) for event in ready)
        start.set()
        for process in processes:
            process.join(10)
            assert process.exitcode == 0

        results = [queue.get(timeout=5), queue.get(timeout=5)]
        successes = [result for result in results if result["ok"]]
        failures = [result for result in results if not result["ok"]]
        assert len(successes) == 1
        assert len(failures) == 1
        assert failures[0]["error_code"] == "create_exists"
        assert target.read_text(encoding="utf-8") in {"first", "second"}


def test_bom_newline_unicode_and_existing_permissions():
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "unicode.txt"
        target.write_bytes(b"\xef\xbb\xbfhello\r\n")
        os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
        original_mode = stat.S_IMODE(target.stat().st_mode)

        result = _atomic_write(str(target), "\u0915test\nnext", append=True)
        assert result["ok"]
        content = target.read_bytes()
        assert content.startswith(b"\xef\xbb\xbf")
        assert b"\r\n" in content
        assert b"\xe0\xa4" in content
        assert stat.S_IMODE(target.stat().st_mode) == original_mode


def test_confirmed_payload_cannot_bypass_orchestrator_authorization():
    registry = ToolRegistry()
    calls = []
    registry.register(ToolSpec(
        name="write_file",
        description="test write",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "text": {"type": "string"},
                "append": {"type": "boolean"},
            },
            "required": ["path", "text"],
            "additionalProperties": False,
        },
        handler=lambda **kwargs: calls.append(kwargs) or {"ok": True},
        domain="filesystem",
        risk="normal",
    ))
    with tempfile.TemporaryDirectory() as root:
        target = Path(root) / "existing.txt"
        target.write_text("existing", encoding="utf-8")
        executor = ToolOrchestrator(
            registry,
            permission_manager=PermissionManager.local_interactive(approved_roots=[root]),
        )
        result = executor.execute(
            "write_file",
            {"path": str(target), "text": "changed", "append": False,
             "confirmed": True},
        )
        assert result["status"] == "confirmation_required"
        assert calls == []
