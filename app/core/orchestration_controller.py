import logging
from datetime import datetime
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
        if not isinstance(status, TaskStatus):
            raise ValueError("Task status must be a TaskStatus")
        allowed = {
            TaskStatus.RECEIVED: {TaskStatus.RUNNING, TaskStatus.AWAITING_CLARIFICATION, TaskStatus.FAILED, TaskStatus.CANCELLED},
            TaskStatus.RUNNING: {TaskStatus.AWAITING_CLARIFICATION, TaskStatus.AWAITING_AUTHORIZATION,
                                 TaskStatus.PAUSED, TaskStatus.PARTIALLY_COMPLETED, TaskStatus.COMPLETED,
                                 TaskStatus.FAILED, TaskStatus.CANCELLED},
            TaskStatus.AWAITING_CLARIFICATION: {TaskStatus.RUNNING, TaskStatus.CANCELLED, TaskStatus.FAILED},
            TaskStatus.AWAITING_AUTHORIZATION: {TaskStatus.RUNNING, TaskStatus.PAUSED,
                                                TaskStatus.PARTIALLY_COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED},
            TaskStatus.PAUSED: {TaskStatus.RUNNING, TaskStatus.CANCELLED, TaskStatus.FAILED},
            TaskStatus.PARTIALLY_COMPLETED: {TaskStatus.RUNNING, TaskStatus.COMPLETED, TaskStatus.CANCELLED, TaskStatus.FAILED},
            TaskStatus.COMPLETED: set(), TaskStatus.FAILED: set(), TaskStatus.CANCELLED: set(),
        }
        if status != task.status and status not in allowed[task.status]:
            raise ValueError(f"Invalid task transition: {task.status.value} -> {status.value}")
        if status == TaskStatus.RUNNING and task.started_at is None:
            task.started_at = datetime.utcnow()
        if status == TaskStatus.RUNNING:
            task.completed_at = None
        if status in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED,
                      }:
            task.completed_at = datetime.utcnow()
        task.status = status
        if error:
            task.error = error
        self._emit(EventType.TASK_STATUS_CHANGED, task)

        if status == TaskStatus.COMPLETED:
            self._emit(EventType.TASK_COMPLETED, task)
        elif status == TaskStatus.FAILED:
            self._emit(EventType.TASK_FAILED, task)
        elif status == TaskStatus.AWAITING_AUTHORIZATION:
            self._emit(EventType.TASK_AWAITING_AUTHORIZATION, task)
        elif status == TaskStatus.AWAITING_CLARIFICATION:
            self._emit(EventType.TASK_AWAITING_CLARIFICATION, task)
        elif status == TaskStatus.PAUSED:
            self._emit(EventType.TASK_PAUSED, task)
        elif status == TaskStatus.CANCELLED:
            self._emit(EventType.TASK_CANCELLED, task)

        logger.info(f"Task {task.task_id} status changed to {status}")

    def _emit(self, event_type: EventType, task: Task):
        self.event_bus.publish(Event(
            type=event_type,
            data={"task_id": task.task_id, "status": task.status.value},
            source="OrchestrationController"
        ))

    def report_step(self, task: Task, step_id: str, status: str, *, progress: float):
        if not 0.0 <= float(progress) <= 1.0:
            raise ValueError("Task progress must be in [0, 1]")
        task.current_step = str(step_id)[:64]
        task.progress = float(progress)
        self.event_bus.publish(Event(
            type=EventType.TASK_PROGRESS,
            data={"task_id": task.task_id, "step_id": task.current_step,
                  "step_status": str(status)[:40], "progress": task.progress,
                  "task_status": task.status.value},
            source="OrchestrationController",
        ))
        event_type = {
            "started": EventType.TASK_STEP_STARTED,
            "completed": EventType.TASK_STEP_COMPLETED,
            "failed": EventType.TASK_STEP_FAILED,
        }.get(str(status))
        if event_type is not None:
            self.event_bus.publish(Event(
                type=event_type,
                data={"task_id": task.task_id, "step_id": task.current_step,
                      "progress": task.progress},
                source="OrchestrationController",
            ))
