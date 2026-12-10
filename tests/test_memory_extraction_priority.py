import threading
import time
import unittest
from types import SimpleNamespace

from app.llm.client import PriorityRequestLock
from app.memory.workers.extraction_worker import ExtractionWorker


class MemoryExtractionPriorityTests(unittest.TestCase):
    def test_waiting_foreground_request_precedes_waiting_extraction(self):
        request_lock = PriorityRequestLock()
        request_lock.acquire()
        order = []
        background_started = threading.Event()
        foreground_started = threading.Event()

        def run_background():
            with request_lock.background():
                background_started.set()
                with request_lock:
                    order.append("background")

        def run_foreground():
            foreground_started.set()
            with request_lock:
                order.append("foreground")

        background = threading.Thread(target=run_background)
        foreground = threading.Thread(target=run_foreground)
        background.start()
        self.assertTrue(background_started.wait(timeout=1))
        with request_lock._condition:
            self.assertTrue(
                request_lock._condition.wait_for(
                    lambda: request_lock._background_waiters == 1,
                    timeout=1,
                )
            )

        foreground.start()
        self.assertTrue(foreground_started.wait(timeout=1))
        with request_lock._condition:
            self.assertTrue(
                request_lock._condition.wait_for(
                    lambda: request_lock._foreground_waiters == 1,
                    timeout=1,
                )
            )

        request_lock.release()
        foreground.join(timeout=1)
        background.join(timeout=1)

        self.assertFalse(foreground.is_alive())
        self.assertFalse(background.is_alive())
        self.assertEqual(order, ["foreground", "background"])

    def test_extraction_logs_queue_lock_and_execution_durations(self):
        worker = ExtractionWorker(
            SimpleNamespace(process_message=lambda message: [message]),
            SimpleNamespace(request_lock=PriorityRequestLock()),
        )

        with self.assertLogs(
            "app.memory.workers.extraction_worker",
            level="INFO",
        ) as captured:
            worker.process(
                "A durable fact",
                queued_at=time.monotonic() - 0.02,
            )

        log_output = " ".join(captured.output)
        self.assertIn("queue_wait_ms=", log_output)
        self.assertIn("lock_wait_ms=", log_output)
        self.assertRegex(log_output, r"extraction=[\d.]+ms")


if __name__ == "__main__":
    unittest.main()
