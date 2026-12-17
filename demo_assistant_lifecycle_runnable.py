import sys
sys.path.append("D:/Edith")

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
    session_id = "test_session"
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
    event_bus.subscribe(EventType.TASK_COMPLETED, event_callback)
    event_bus.subscribe(EventType.TASK_FAILED, event_callback)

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
    print(f"Events received: {[e.value for e in events_received]}")

    if len(events_received) >= 4:
        print("INFO: SUCCESS - All lifecycle events received.")
    else:
        print(f"INFO: FAILURE - Expected 4 events, received {len(events_received)}.")

if __name__ == "__main__":
    run_assistant_demo()
