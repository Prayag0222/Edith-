# Intelligence Orchestration Architecture

## Purpose
This document defines the architecture for the intelligence orchestration layer in VESPER. It provides a centralized, extensible mechanism for managing task lifecycles, structured event communication, and state transitions, decoupling the assistant’s conversational logic from execution details.

## Responsibilities
- **Task Management:** Coordinate task state transitions (`RECEIVED` -> `RUNNING` -> `COMPLETED`/`FAILED`).
- **Event Orchestration:** Publish lifecycle events (e.g., `TASK_CREATED`, `TASK_STATUS_CHANGED`) to the `EventBus` for observability and proactive triggers.
- **Interface Consistency:** Provide a unified interface for the assistant and other components to interact with active tasks.

## Architecture Components
- **`OrchestrationController` (`app/core/orchestration_controller.py`):** The central engine coordinating task creation, state updates, and event emission.
- **Task Models (`app/core/lifecycle_models.py`):** Defines the `Task` dataclass and `TaskStatus` enumeration for the state machine.
- **`EventBus`:** A centralized event bus for decoupling components and enabling async event handling.
- **`VesperAssistant` Integration (`app/core/assistant.py`):** Integrates the `OrchestrationController` to manage the lifecycle of user-initiated tasks.

## Interfaces and Contracts
- `OrchestrationController.start_task(objective: str) -> Task`
- `OrchestrationController.update_task_status(task: Task, status: TaskStatus, error: str = None)`

## Execution Flow
1. **Request:** `VesperAssistant` receives a user request.
2. **Task Initiation:** `VesperAssistant` invokes `OrchestrationController.start_task()` to create a new `Task`.
3. **Execution:** The assistant processes the request.
4. **Lifecycle Updates:** The `OrchestrationController` updates `TaskStatus` and emits events (e.g., `TASK_STATUS_CHANGED`) via `EventBus`.
5. **Completion:** The task state is set to `COMPLETED` or `FAILED`.

## Implementation Decisions
- Tasks are managed via dataclasses for state immutability; state transitions are explicit via `update_task_status`.
- Events are structured using `EventType` enums to ensure type-safe and reliable communication.
- No new infrastructure (like Redis/MQTT) was introduced to maintain simplicity, relying on the in-process event mechanism.
