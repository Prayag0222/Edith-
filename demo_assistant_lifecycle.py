from app.core.assistant import VesperAssistant
from app.core.orchestration_controller import OrchestrationController
from app.core.lifecycle_models import TaskStatus
from app.core.events import event_bus, EventType
import logging

# Setup logging
logging.basicConfig(level=logging.INFO)

# Mocks
class MockLLM:
    def generate_stream(self, messages, memory_context=None):
        yield "Hello! I am VESPER."

class MockConversation:
    def wait_for_persistence(self): pass
    def add_user_message(self, text): return "user_msg_id"
    def add_assistant_message(self, text): return "asst_msg_id"
    def build_messages(self): return []
    def process_user_memory(self, user_input, memory_manager, source_reference): pass

class MockMemoryManager: pass

# Event Listener for verification
events_received = []

def event_callback(event):
    print(f"DEBUG: Event received: {event.type.value}")
    events_received.append(event.type)

def run_assistant_demo():
    print("INFO: Starting Assistant Request Lifecycle Demo")

    # Setup
    event_bus.subscribe(EventType.TASK_CREATED, event_callback)
    event_bus.subscribe(EventType.TASK_STATUS_CHANGED, event_callback)

    controller = OrchestrationController(event_bus)
    assistant = VesperAssistant(orchestration_controller=controller)

    # Run
    user_input = "Hello"
    response = assistant.respond(
        MockConversation(),
        MockLLM(),
        MockMemoryManager(),
        user_input
    )

    print(f"Assistant response: {response}")

    # Verify
    expected_events = [EventType.TASK_CREATED, EventType.TASK_STATUS_CHANGED, EventType.TASK_STATUS_CHANGED]
    print(f"Events received: {events_received}")

    if all(e in events_received for e in expected_events):
        print("INFO: SUCCESS - All lifecycle events received.")
    else:
        print("INFO: FAILURE - Missing lifecycle events.")

if __name__ == "__main__":
    run_assistant_demo()
