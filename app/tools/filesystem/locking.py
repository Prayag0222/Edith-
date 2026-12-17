import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

try:
    import msvcrt
except ImportError:
    msvcrt = None


LOCK_TIMEOUT = 10
_THREAD_LOCKS: dict[str, threading.RLock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def get_lock_timeout(timeout_seconds=None) -> float:
    value = timeout_seconds
    if value is None:
        value = os.environ.get("VESPER_FILE_LOCK_TIMEOUT_SECONDS", LOCK_TIMEOUT)
    try:
        return max(0.001, float(value))
    except (TypeError, ValueError):
        return float(LOCK_TIMEOUT)


def canonical_lock_path(target: Path) -> Path:
    return target.expanduser().resolve().with_name(target.name + ".lock")


@contextmanager
def acquire_file_lock(lock_path: str, timeout_seconds=None):
    lock_path = str(Path(lock_path).expanduser().resolve())
    timeout = get_lock_timeout(timeout_seconds)
    key = os.path.normcase(lock_path)
    with _THREAD_LOCKS_GUARD:
        thread_lock = _THREAD_LOCKS.setdefault(key, threading.RLock())
    thread_lock.acquire()

    fd = -1
    acquired = False
    deadline = time.monotonic() + timeout
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        if os.path.getsize(lock_path) == 0:
            os.write(fd, b"\0")
            os.lseek(fd, 0, os.SEEK_SET)

        if os.name != "nt" or msvcrt is None:
            acquired = True
            yield
            return

        while True:
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                acquired = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        f"Lock acquisition timed out after {timeout:g} seconds"
                    )
                time.sleep(0.05)
        yield
    finally:
        if acquired and os.name == "nt" and msvcrt is not None and fd != -1:
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        if fd != -1:
            os.close(fd)
        thread_lock.release()
