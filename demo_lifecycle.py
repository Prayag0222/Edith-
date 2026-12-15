from app.core.orchestration_controller import OrchestrationController
from app.core.lifecycle_models import TaskStatus
from app.core.events import event_bus, EventType
import logging

# Setup logging to stdout
logging.basicConfig(level=logging.INFO)

def demonstration_callback(event):
    print(f"DEBUG: Received event: {event.type.value} for task {event.data.get('task_id')} with status {event.data.get('status')}")

def run_demo():
    print("INFO:demo:Starting Task Lifecycle Demonstration")
    # Initialize controller and bus
    controller = OrchestrationController(event_bus)
    event_bus.subscribe(EventType.TASK_CREATED, demonstration_callback)
    event_bus.subscribe(EventType.TASK_STATUS_CHANGED, demonstration_callback)
    event_bus.subscribe(EventType.TASK_COMPLETED, demonstration_callback)

    print("--- Starting Demonstration ---")
    task = controller.start_task("Demonstrate lifecycle")
    controller.update_task_status(task, TaskStatus.RUNNING)
    controller.update_task_status(task, TaskStatus.COMPLETED)
    print("--- Demonstration Finished ---")

if __name__ == "__main__":
    run_demo()
