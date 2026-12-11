import logging


logger = logging.getLogger(__name__)


class MemoryMaintenanceWorker:
    """Run bounded structured-memory consolidation off the response path."""

    def __init__(self, structured_memory):
        self.structured_memory = structured_memory

    def process(self, memory_keys=None):
        result = self.structured_memory.consolidate(memory_keys=memory_keys)
        logger.info(
            "[MEMORY] maintenance consolidated=%d unresolved_conflicts=%d",
            result.get("consolidated", 0),
            len(result.get("conflicts", [])),
        )
        return result

    def run(self, task_queue, error_callback):
        while True:
            task = task_queue.get()
            try:
                if task is None:
                    return
                self.process(task.get("memory_keys"))
            except Exception as error:
                error_callback(task, error)
            finally:
                task_queue.task_done()
