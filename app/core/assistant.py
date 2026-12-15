from app.core.personality.identity import VESPER_IDENTITY
from app.core.runtime_state import runtime_state
from app.core.orchestration_controller import OrchestrationController
from app.core.lifecycle_models import TaskStatus
from datetime import datetime, timezone
import time
import logging
import re
from app.environment import (
    ContextAssembler, EnvironmentInventory, RequestUnderstandingService,
)

logger = logging.getLogger(__name__)


class VesperAssistant:
    """VESPER's core conversational interface.

    Integrates memory, runtime state, and inference while enforcing
    security boundaries and component isolation.
    """

    def __init__(
        self,
        extension_manager=None,
        capability_engine=None,
        memory_service=None,
        runtime_state_manager=None,
        orchestration_controller=None,
        request_understanding_service=None,
        environment_inventory=None,
        context_assembler=None,
    ):
        self.name = "VESPER"
        self.creator = "Prayag"
        self.administrator = "Prayag"
        self.identity = VESPER_IDENTITY
        self.extension_manager = extension_manager
        self.capability_engine = capability_engine
        # Injected dependencies for testability and explicit integration
        self.memory_service = memory_service
        self.runtime_state = runtime_state_manager or runtime_state
        self.orchestration_controller = orchestration_controller or OrchestrationController()
        self.request_understanding_service = request_understanding_service or RequestUnderstandingService()
        self.environment_inventory = environment_inventory or EnvironmentInventory()
        self.context_assembler = context_assembler or ContextAssembler()

    def get_identity(self):
        return {
            "name": self.name,
            "creator": self.creator,
            "administrator": self.administrator,
        }

    def get_memory_context(self, user_input: str) -> str:
        """Centralized and secured memory context retrieval."""
        if not self.memory_service:
            return "Memory service unavailable."
        try:
            return self.memory_service.get_context(user_input)
        except Exception as e:
            logger.warning(f"Memory retrieval failed: {e}")
            return "Memory lookup temporarily unavailable."

    def get_self_description(self):
        """Dynamically include active model info in self-description."""
        active_model = self.runtime_state.active_model()
        return (
            f"I am {self.name}, a personal AI assistant "
            f"powered by {active_model}. "
            f"I was created and administered by {self.creator}."
        )

    def get_runtime_info(self) -> dict:
        """Structured runtime view from the authoritative state manager."""
        return self.runtime_state.describe()

    def check_capability(self, capability: str) -> bool:
        """Check if VESPER has the requested capability."""
        if self.capability_engine:
            return self.capability_engine.check_capability_exists(capability)
        return False

    def _sanitize_error_for_logging(self, error: Exception) -> str:
        """Remove sensitive data from error messages before logging."""
        error_str = str(error)
        # Redact common credential patterns
        error_str = re.sub(r'(api[_-]?key|token|secret|password)["\']?\s*[:=]\s*["\']?\w+',
                          r'\1="[REDACTED]"', error_str, flags=re.IGNORECASE)
        error_str = re.sub(r'Bearer\s+\w+', 'Bearer [REDACTED]', error_str)
        return error_str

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

        # Use injected memory service for consistent context retrieval
        memory_context = self.get_memory_context(user_input)
        understanding = self.request_understanding_service.understand(user_input, llm)

        # Start orchestration task
        task = self.orchestration_controller.start_task(user_input)
        self.orchestration_controller.update_task_status(task, TaskStatus.RUNNING)
        logger.info(f"Orchestration task {task.task_id} initiated.")

        source_reference = conversation.add_user_message(user_input)
        messages = conversation.build_messages()
        assistant_reference = None

        response_parts = []
        response_status = "failed"
        task_outcome = "unknown"
        error_type = None

        try:
            if understanding.ambiguous and understanding.clarification_question:
                response = understanding.clarification_question
                response_status = "generated"
                response_parts.append(response)
                yield response
                return
            environment_context = ""
            if understanding.context_kind != "general":
                snapshot = self.environment_inventory.snapshot()
                environment_context = self.context_assembler.assemble(understanding, snapshot)
            try:
                stream = llm.generate_stream(
                    messages,
                    memory_context=memory_context,
                    environment_context=environment_context,
                )
            except TypeError as error:
                # Existing injected/test clients may implement the legacy interface.
                if "environment_context" not in str(error):
                    raise
                stream = llm.generate_stream(messages, memory_context=memory_context)
            for chunk in stream:
                if chunk:
                    response_status = "generated"
                    response_parts.append(chunk)
                    yield chunk
        except Exception as error:
            response_status = "failed"
            error_type = type(error).__name__
            sanitized = self._sanitize_error_for_logging(error)
            logger.error(f"LLM generation failed: {sanitized}")
            raise
        finally:
            ended_at = datetime.now(timezone.utc).isoformat()

            # Handle orchestration status completion
            if response_status == "generated":
                self.orchestration_controller.update_task_status(task, TaskStatus.COMPLETED)
            else:
                self.orchestration_controller.update_task_status(task, TaskStatus.FAILED, error=error_type)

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
