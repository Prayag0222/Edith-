# IA-01: Research, Architecture Audit and Capability Mapping

## 1. Executive Summary
This report documents the findings from a comprehensive technical audit of the VESPER repository, performed to establish an evidence-based baseline for the project. The audit confirms the existence of functional foundations for tool execution and personality, but reveals significant gaps in planning, verification, and automated environment awareness, aligning with the "Critical" gaps identified in the project roadmap.

## 2. Existing Architecture Map (Conceptual)
*   **Intelligence:** LLM-centric (direct prompt-based orchestration).
*   **Orchestration:** Monolithic `OrchestratorAgent`.
*   **Tool Execution:** Unified `ToolOrchestrator` with `PermissionManager` and `EventBus` (basic).
*   **Agenting:** Limited/Reactive (`ExecutionEngine` -> `Planner` -> `Verifier`).
*   **Environment:** Static discovery (`ApplicationRegistry` based on local scan).

## 3. Component Inventory
*   **Core Orchestration:** `app/core/assistant.py` (entry point), `app/core/runtime_state.py` (model config).
*   **Tool Infrastructure:** `app/tools/orchestrator.py` (central executor), `app/tools/registry.py` (tool registry), `app/tools/contracts.py` (schemas).
*   **Agenting/Logic:** `app/agents/execution_engine.py` (plan-execute-verify loop), `app/agents/planner.py` (simple rule-based), `app/agents/verifier.py` (basic heuristic-based).
*   **System Awareness:** `app/tools/app_discovery.py` (registry/path scanner).
*   **Events:** `app/core/events.py` (basic pub/sub).

## 4. Existing Capability Inventory
*   **Tool Domains:** System (status, volume), Media (playback control), Browser (search, navigation), Writing (text insertion), Files (CRUD), Screen (capture/OCR).
*   **Registry:** Dynamic registration supported via `ToolRegistry`.
*   **Permissions:** Basic queue-based confirmation system in `app/tools/permissions.py`.

## 5. Verified Working Components
*   **Tool Registry:** Functional; tools register correctly.
*   **Basic Execution:** `orchestrator.execute` handles standard tool calls.
*   **Permission Manager:** Queue/confirmation pattern is implemented.
*   **Assistant Core:** `VesperAssistant` correctly manages LLM calls and memory context injection.

## 6. Incomplete or Disconnected Components
*   **Planning:** The `Planner` is currently rule-based and not agentic/LLM-driven.
*   **Verification:** `Verifier` lacks robust system checks (e.g., cannot effectively verify specific application process launches).
*   **Proactivity:** `EventBus` exists but lacks connected proactive triggers.
*   **Experience/Learning:** Passive logging exists in `app/experience`, but no active mining/training loop.

## 7. Missing Capabilities
*   **Automated Intent/Entity NLU:** Request understanding is implicitly handled by the LLM prompt.
*   **Semantic Memory Consolidation:** Memory is structured but not yet semantically consolidated for experience learning.
*   **Robust Sandbox/Isolation:** Security is currently based on Python-level tool guards, not OS-level process isolation.

## 8. Duplicate/Overlapping Infrastructure
*   None explicitly detected, but `app/tools/registry.py` and `app/tools/orchestrator.py` currently manage tight coupling between the registry and the orchestrator that might need loosening for true provider-independent agenting.

## 9. Security and Permission Gaps
*   Permissions are currently based on `risk` classification in the `ToolRegistry`. There is no sandboxed code execution, making high-risk tool operations inherently dependent on LLM correctness/safety.

## 10. OpenJarvis-to-VESPER Mapping
*   **Tool/Contract:** Strong alignment with VESPER's existing `ToolSpec` and `contracts.py`.
*   **Orchestration:** VESPER's `ToolOrchestrator` requires refactoring into a more modular engine (mapping to OpenJarvis `Orchestrator`).
*   **Learning:** VESPER's current passive logging must evolve into an active `learning` pipeline (OpenJarvis `Trace` mechanism).

## 11. Implementation Sequence Recommendation
1.  **IA-02:** Establish Unified Orchestration lifecycle (Events + Planning Loop).
2.  **IA-03/04:** Implement LLM-driven Planner and robust Verifier.
3.  **IA-05:** Connect Proactive Triggers to EventBus.
4.  **IA-06+:** Build Experience-driven learning loop.

## 12. IA-01 Acceptance Criteria
*   [x] Repo audited.
*   [x] Existing components verified.
*   [x] Audit report created.

## 13. Evidence and Test Results
*   `app.tools.registry` contains 30+ registered tools.
*   `run_verification.py` sanity tests for application launching were investigated; the test infrastructure exists but requires strengthening of the `Verifier` system checks.
*   `app.core.events` is implemented but requires integration with the orchestrator for full lifecycle observability.
