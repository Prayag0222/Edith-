import logging
import queue
import threading
import time

logger = logging.getLogger(__name__)

MAX_RETRIES = 2
RETRY_DELAY = 1.0


class ExtractionWorker:

    def __init__(self, memory_manager, llm=None, maintenance_submitter=None):

        self.memory_manager = memory_manager
        self.maintenance_submitter = maintenance_submitter

        self.llm_lock = (
            getattr(llm, "request_lock", None)
            or threading.RLock()
        )

    def process(self, user_message, queued_at=None, source_reference=None):
        started_at = time.monotonic()
        queue_wait_ms = (
            max(0.0, started_at - queued_at) * 1000
            if queued_at is not None
            else 0.0
        )
        lock_wait_started = time.monotonic()
        lock_wait_ms = 0.0
        execution_started = None

        source_message_id = None
        if isinstance(source_reference, int) and not isinstance(
            source_reference,
            bool,
        ):
            source_message_id = source_reference
        elif isinstance(source_reference, dict):
            receipt_event = source_reference.get("event")
            if receipt_event is not None:
                receipt_event.wait()
            if source_reference.get("error") is not None:
                raise RuntimeError(
                    "Cannot attribute extraction because source persistence failed."
                ) from source_reference["error"]
            source_message_id = source_reference.get("message_id")

        def extract():
            if source_message_id is None:
                return self.memory_manager.process_message(user_message)
            return self.memory_manager.process_message(
                user_message,
                source_message_id=source_message_id,
            )

        background_context = getattr(self.llm_lock, "background", None)

        try:
            if callable(background_context):
                with background_context():
                    with self.llm_lock:
                        lock_wait_ms = (
                            time.monotonic() - lock_wait_started
                        ) * 1000
                        execution_started = time.monotonic()
                        result = extract()
            else:
                with self.llm_lock:
                    lock_wait_ms = (
                        time.monotonic() - lock_wait_started
                    ) * 1000
                    execution_started = time.monotonic()
                    result = extract()
        except Exception:
            execution_ms = (
                (time.monotonic() - execution_started) * 1000
                if execution_started is not None
                else 0.0
            )
            stats = getattr(
                self.memory_manager,
                "last_extraction_stats",
                {},
            ) or {}
            logger.info(
                "[MEMORY] extraction=%.1fms extracted=%d saved=%d "
                "status=failed queue_wait_ms=%.1f lock_wait_ms=%.1f",
                execution_ms,
                int(stats.get("extracted", 0)),
                int(stats.get("saved", 0)),
                queue_wait_ms,
                lock_wait_ms,
            )
            raise

        saved_count = len(result) if result is not None else 0
        execution_ms = (time.monotonic() - execution_started) * 1000
        stats = getattr(
            self.memory_manager,
            "last_extraction_stats",
            {},
        ) or {}
        extracted_count = int(
            stats.get("extracted", saved_count)
        )
        saved_count = int(stats.get("saved", saved_count))

        logger.info(
            "[MEMORY] extraction=%.1fms extracted=%d saved=%d "
            "status=success queue_wait_ms=%.1f lock_wait_ms=%.1f",
            execution_ms,
            extracted_count,
            saved_count,
            queue_wait_ms,
            lock_wait_ms,
        )

        if saved_count and callable(self.maintenance_submitter):
            memory_keys = [
                (item["type"], item["key"])
                for item in (result or [])
                if isinstance(item, dict)
                and isinstance(item.get("type"), str)
                and isinstance(item.get("key"), str)
            ]
            if memory_keys:
                try:
                    self.maintenance_submitter(memory_keys)
                except Exception:
                    logger.warning(
                        "[MEMORY] Could not schedule background consolidation",
                        exc_info=True,
                    )

        return saved_count

    def run(self, task_queue, error_callback):

        while True:
            task = task_queue.get()

            try:
                if task is None:
                    return

                if isinstance(task, dict):
                    user_message = task["message"]
                    queued_at = task.get("queued_at")
                    source_reference = task.get("source_reference")
                else:
                    user_message = task
                    queued_at = None
                    source_reference = None

                attempts = 0
                while True:
                    try:
                        self.process(
                            user_message,
                            queued_at=queued_at,
                            source_reference=source_reference,
                        )
                        break
                    except Exception as error:
                        attempts += 1
                        if attempts > MAX_RETRIES:
                            logger.error(
                                "[MEMORY] Extraction failed after %d attempts",
                                attempts,
                            )
                            error_callback(task, error)
                            break

                        logger.warning(
                            "[MEMORY] Extraction retry %d/%d after error: %s",
                            attempts,
                            MAX_RETRIES,
                            error,
                        )
                        time.sleep(RETRY_DELAY * attempts)

            except Exception as error:
                error_callback(task, error)

            finally:
                task_queue.task_done()
