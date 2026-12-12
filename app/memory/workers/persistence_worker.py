import logging
import queue
import time

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
RETRY_DELAY = 0.5


class PersistenceWorker:

    def __init__(self, memory_service):
        self.memory_service = memory_service

    def process(self, task):
        receipt = task.get("receipt")
        try:
            message_id = self.memory_service.store_message(
                session_id=task["session_id"],
                role=task["role"],
                content=task["content"],
            )

            if message_id is None:
                raise RuntimeError(
                    "MemoryService returned no message ID"
                )

            logger.info(
                "[MEMORY] Message persisted | role=%s | id=%s",
                task["role"],
                message_id,
            )
            if receipt is not None:
                receipt["message_id"] = message_id
                receipt["error"] = None
                # Signal only on final success so an extraction worker waiting
                # on this receipt never observes a transient first-attempt
                # failure before a retry recovers.
                receipt["event"].set()
            return message_id
        except Exception as error:
            if receipt is not None:
                receipt["error"] = error
            raise

    def _signal_terminal_failure(self, task):
        receipt = task.get("receipt")
        if receipt is not None and not receipt["event"].is_set():
            receipt["event"].set()

    def run(self, task_queue, error_callback):

        while True:
            task = task_queue.get()

            try:
                if task is None:
                    return

                attempts = 0
                while True:
                    try:
                        self.process(task)
                        break
                    except Exception as error:
                        attempts += 1
                        if attempts > MAX_RETRIES:
                            logger.error(
                                "[MEMORY] Persistence failed after %d attempts",
                                attempts,
                            )
                            self._signal_terminal_failure(task)
                            error_callback(task, error)
                            break

                        logger.warning(
                            "[MEMORY] Persistence retry %d/%d after error: %s",
                            attempts,
                            MAX_RETRIES,
                            error,
                        )
                        # Exponential backoff for persistence might be better if it's a DB lock
                        time.sleep(RETRY_DELAY * (2 ** (attempts - 1)))

            except Exception as error:
                self._signal_terminal_failure(task)
                error_callback(task, error)

            finally:
                task_queue.task_done()
