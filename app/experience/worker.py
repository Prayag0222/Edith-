import logging
import queue
import threading

logger = logging.getLogger(__name__)


class ExperienceWorker:
    """Single background writer for experience trace events."""

    def __init__(self, store):
        self.store = store
        self.tasks = queue.Queue()
        self.errors = []
        self._error_lock = threading.Lock()
        self._closed = False
        self.thread = threading.Thread(
            target=self._run,
            name="VESPER-Experience-Worker",
            daemon=False,
        )
        self.thread.start()

    def submit(self, trace):
        if self._closed:
            raise RuntimeError("Experience worker is shutting down")
        self.tasks.put(dict(trace))

    def _run(self):
        while True:
            task = self.tasks.get()
            try:
                if task is None:
                    return
                self.store.record(**task)
            except Exception as error:
                with self._error_lock:
                    self.errors.append(error)
                logger.exception("[EXPERIENCE] Trace persistence failed")
            finally:
                self.tasks.task_done()

    def wait_until_idle(self, raise_errors=False):
        self.tasks.join()
        if raise_errors:
            with self._error_lock:
                errors, self.errors = self.errors, []
            if errors:
                raise RuntimeError(
                    f"Experience worker encountered {len(errors)} failure(s)"
                ) from errors[0]

    def close(self, timeout=10):
        if self._closed:
            return
        self._closed = True
        self.tasks.join()
        self.tasks.put(None)
        self.thread.join(timeout)
        if self.thread.is_alive():
            raise TimeoutError("Experience worker did not stop")
        self.wait_until_idle(raise_errors=True)
