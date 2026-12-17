# IA-02: Intelligence Controller and Orchestration Foundation - Implementation Plan

## 1. Executive Summary
This phase establishes the foundational lifecycle management for VESPER tasks, moving away from monolithic, ad-hoc assistant handling toward a structured, observable orchestration model.

## 2. Existing Architecture
*   **Assistant:** `app/core/assistant.py` currently handles conversation flow, memory, and LLM orchestration monolithically.
*   **Orchestration:** `app/tools/orchestrator.py` handles tool execution but lacks awareness of broader task state.
*   **Event System:** `app/core/events.py` is available but underutilized.

## 3. Identified Gaps
*   **Task State Management:** No formal object exists to track the lifecycle of a user request (e.g., from NLU to completion).
*   **Decoupled Orchestration:** Current implementation couples conversational logic tightly with execution logic in `VesperAssistant.respond_stream`.
*   **Observability:** Limited event hooks prevent the UI or external monitors from tracking task progress or failures effectively.

## 4. Proposed Changes

### 4.1. Task Lifecycle Model (`app/core/lifecycle_models.py` - New)
Introduce a `Task` dataclass to encapsulate task state, ID, and metadata.
*   `states`: `RECEIVED`, `PLANNING`, `EXECUTING`, `COMPLETED`, `FAILED`.

### 4.2. Orchestration Controller (`app/core/orchestration_controller.py` - New)
A new controller that `VesperAssistant` will delegate to for task handling.
*   Responsibilities: Initialize task, manage state, invoke planner/executor, handle errors.

### 4.3. Event Contract Integration
Standardize event types for the `EventBus` to emit lifecycle transitions:
*   `TASK_STARTED`, `TASK_PLANNED`, `TASK_EXECUTED`, `TASK_COMPLETED`, `TASK_FAILED`.

### 4.4. Bug Fix (Fast Route)
Resolve `TypeError` in `ToolOrchestrator.fast_route` by ensuring it returns a dictionary result or explicit status even when no route is found, preventing the reported test failure.

## 5. Affected Files
*   **New:** `app/core/lifecycle_models.py`, `app/core/orchestration_controller.py`
*   **Modify:** `app/core/assistant.py` (Delegation to Controller), `app/tools/orchestrator.py` (Fix `fast_route`)

## 6. Dependencies
*   Depends on `EventBus` (`app/core/events.py`).
*   Requires no new infrastructure.

## 7. Implementation Sequence
1.  Fix `ToolOrchestrator.fast_route` (repro test fix).
2.  Implement `Task` models and `EventBus` enhancements.
3.  Implement `OrchestrationController`.
4.  Refactor `VesperAssistant` to use the controller.

## 8. Verification Plan
*   **Test Fix:** Verify `tests/test_tool_authorization.py` passes.
*   **Lifecycle:** Create new tests to verify state transitions (e.g., `RECEIVED` -> `COMPLETED`).
*   **Observability:** Verify `EventBus` publishes expected lifecycle events.

## 9. IA-02 Acceptance Criteria
- [ ] Task lifecycle is managed via a dedicated controller.
- [ ] Events are published for all significant task state transitions.
- [ ] Test failure in `test_tool_authorization.py` is resolved.
- [ ] Assistant delegates task execution rather than handling it inline.
