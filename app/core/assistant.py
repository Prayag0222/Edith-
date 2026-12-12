from app.core.personality.identity import VESPER_IDENTITY
from app.core.runtime_state import runtime_state
from datetime import datetime, timezone
import time


class VesperAssistant:
    def __init__(self, extension_manager=None, capability_engine=None):
        self.name = "VESPER"
        self.creator = "Prayag"
        self.administrator = "Prayag"
        self.identity = VESPER_IDENTITY
        self.extension_manager = extension_manager
        self.capability_engine = capability_engine

    def get_identity(self):
        return {
            "name": self.name,
            "creator": self.creator,
            "administrator": self.administrator,
        }

    def get_self_description(self):
        # Dynamically include active model info in self-description.
        return (
            f"I am {self.name}, a personal AI assistant"
            f" powered by {runtime_state.active_model()}."
            f" I was created and administered by {self.creator}."
        )

    def get_runtime_info(self) -> dict:
        """Structured runtime view from the authoritative state manager."""
        return runtime_state.describe()

    def check_capability(self, capability: str) -> bool:
        """Check if VESPER has the requested capability."""
        if self.capability_engine:
            return self.capability_engine.check_capability_exists(capability)
        return False

    def respond_stream(
        self,
        conversation,
        llm,
        memory_manager,
        user_input,
    ):
        started_monotonic = time.perf_counter()
        started_at = datetime.now(timezone.utc).isoformat()
        conversation.wait_for_persistence()
        memory_context = conversation.memory_service.get_context(
            user_input
        )

        source_reference = conversation.add_user_message(user_input)
        messages = conversation.build_messages()
        assistant_reference = None

        response_parts = []

        response_status = "failed"
        task_outcome = "unknown"
        error_type = None
        try:
            for chunk in llm.generate_stream(
                messages,
                memory_context=memory_context,
            ):
                if chunk:
                    response_status = "generated"
                    response_parts.append(chunk)
                    yield chunk
        except Exception as error:
            response_status = "failed"
            error_type = type(error).__name__
            raise
        finally:
            ended_at = datetime.now(timezone.utc).isoformat()
            response = "".join(response_parts).strip()
            if response:
                assistant_reference = conversation.add_assistant_message(response)
            conversation.process_user_memory(
                user_input,
                memory_manager,
                source_reference=source_reference,
            )
            record = getattr(conversation, "record_experience", None)
            if callable(record):
                try:
                    record({
                        "session_id": conversation.session_id,
                        "user_message_id": source_reference,
                        "assistant_message_id": assistant_reference,
                        "started_at": started_at,
                        "ended_at": ended_at,
                        "duration_ms": (time.perf_counter() - started_monotonic) * 1000,
                        "response_status": response_status,
                        "task_outcome": task_outcome,
                        "error_type": error_type,
                    })
                except Exception:
                    pass

    def respond(
        self,
        conversation,
        llm,
        memory_manager,
        user_input,
    ):
        return "".join(
            self.respond_stream(
                conversation,
                llm,
                memory_manager,
                user_input,
            )
        ).strip()


EdithAssistant = VesperAssistant
