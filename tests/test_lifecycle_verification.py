import sys
sys.path.append("D:/Edith")

import unittest
from app.core.lifecycle_models import Task, TaskStatus
from app.core.orchestration_controller import OrchestrationController
from app.core.events import EventBus, Event, EventType

class MockEventBus(EventBus):
    def __init__(self):
        self.events = []

    def publish(self, event: Event):
        self.events.append(event)

class TestTaskLifecycle(unittest.TestCase):
    def setUp(self):
        self.bus = MockEventBus()
        self.controller = OrchestrationController(self.bus)

    def test_task_lifecycle_transitions(self):
        task = self.controller.start_task("Test objective")
        self.assertEqual(task.status, TaskStatus.RECEIVED)

        self.controller.update_task_status(task, TaskStatus.RUNNING)
        self.assertEqual(task.status, TaskStatus.RUNNING)

        self.controller.update_task_status(task, TaskStatus.COMPLETED)
        self.assertEqual(task.status, TaskStatus.COMPLETED)

        # Check events
        event_types = [e.type for e in self.bus.events]
        self.assertIn(EventType.TASK_CREATED, event_types)
        self.assertIn(EventType.TASK_STATUS_CHANGED, event_types)
        self.assertIn(EventType.TASK_COMPLETED, event_types)

    def test_task_failure(self):
        task = self.controller.start_task("Test failure")
        self.controller.update_task_status(task, TaskStatus.FAILED, error="Something went wrong")
        self.assertEqual(task.status, TaskStatus.FAILED)
        self.assertEqual(task.error, "Something went wrong")

if __name__ == "__main__":
    unittest.main()
