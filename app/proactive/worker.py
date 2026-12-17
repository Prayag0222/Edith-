"""Small host-managed polling worker for consented scheduled reminders."""

import threading


class ProactiveWorker:
    def __init__(self, service, *, interval_seconds=30):
        if isinstance(interval_seconds, bool) or not isinstance(interval_seconds, (int, float)) or interval_seconds < 5:
            raise ValueError("Proactive polling interval must be at least five seconds")
        self.service = service
        self.interval_seconds = float(interval_seconds)
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="VESPER-Proactive-Worker", daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            try:
                self.service.collect_due_reminders()
            except Exception:
                import logging
                logging.getLogger(__name__).exception("Proactive reminder check failed")
            self._stop.wait(self.interval_seconds)

    def close(self, timeout=5):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            if self._thread.is_alive():
                raise TimeoutError("Proactive worker did not stop")
