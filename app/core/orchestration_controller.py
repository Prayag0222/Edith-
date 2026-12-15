import logging
from typing import Any, Dict
from app.core.events import event_bus, Event, EventType
from app.core.lifecycle_models import Task, TaskStatus

logger = logging.getLogger(__name__)

class OrchestrationController:
    """
    Coordinates the lifecycle of a task from request to completion.
    Decouples the assistant's conversational flow from the execution logic.
    """

    def __init__(self, event_bus_instance=event_bus):
        self.event_bus = event_bus_instance

    def start_task(self, objective: str) -> Task:
        task = Task(objective=objective)
        self._emit(EventType.TASK_CREATED, task)
        logger.info(f"Task {task.task_id} created for objective: {objective}")
        return task

    def update_task_status(self, task: Task, status: TaskStatus, error: str = None):
        task.status = status
        if error:
            task.error = error
        self._emit(EventType.TASK_STATUS_CHANGED, task)

        if status == TaskStatus.COMPLETED:
            self._emit(EventType.TASK_COMPLETED, task)
        elif status == TaskStatus.FAILED:
            self._emit(EventType.TASK_FAILED, task)

        logger.info(f"Task {task.task_id} status changed to {status}")

    def _emit(self, event_type: EventType, task: Task):
        self.event_bus.publish(Event(
            type=event_type,
            data={"task_id": task.task_id, "status": task.status.value},
            source="OrchestrationController"
        ))
