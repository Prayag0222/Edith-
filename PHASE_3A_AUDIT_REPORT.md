# Phase 3A: Runtime & System Awareness Audit Report

## 1. Executive Summary
This read-only audit of VESPER's runtime awareness revealed a critical architectural risk: **split authority over runtime state**. The application uses two separate, unlinked `RuntimeStateManager` instances—one in `app.core.runtime_state` (the core singleton) and another inside `ModelManager`. This causes contradictions between the model VESPER believes it is running (reported by `VesperAssistant`) and the model actually executing inference (`OllamaClient`).

## 2. Architectural Findings

### 2.1 Runtime State Ownership
*   **The Problem:** `app/llm/model_manager.py` defines its own `state = RuntimeStateManager()`. `app/core/assistant.py` imports `runtime_state` from `app.core.runtime_state`. These are distinct instances.
*   **Consequence:** `VesperAssistant.get_self_description` reports the state of the core singleton, while `OllamaClient` uses the state managed by `ModelManager`. They are never synchronized.

### 2.2 Model Awareness & Provider Integration
*   **Model Inventory:** `ModelManager` successfully discovers configured models from environment variables.
*   **Verification:** Ollama probing (via `/api/tags`) is robust. Cloud probing (Groq/Gemini) only checks credentials and base-url connectivity, not actual inference capability.
*   **Failover:** No automatic failover is implemented. Failures halt inference until manual intervention (as designed in `ModelManager`).

### 2.3 Extension & Capability Awareness
*   **Integration:** While `ExtensionManager` and `CapabilityDiscoveryEngine` exist, they are not wired into the production startup (`app/main.py`) or the assistant's inference loop. They appear only in integration tests.
*   **Permission Enforcement:** The `PermissionManager` is a TTL-based confirmation queue, not a capability-based authorization system for extensions.

### 2.4 Assistant Integration
*   `VesperAssistant` is decoupled from the `ExtensionManager` and `CapabilityEngine` through optional injection, but these are never injected in production, leaving these components dormant.

## 3. Recommended Phase 3B Implementation Plan (Minimal)
Do NOT implement yet. Order of operations:

1.  **Unify Runtime State:**
    *   Inject the `app.core.runtime_state.runtime_state` singleton into `ModelManager` on initialization.
    *   Remove `RuntimeStateManager` instantiation from `ModelManager`.
2.  **Formalize Provider Health:**
    *   Update `ModelDescriptor` to include status fields: `configured`, `installed`, `reachable`, `inference_verified`.
    *   Add a provider health-monitoring loop to `ModelManager` to update these states.
3.  **Bridge Extensions:**
    *   Instantiate `ExtensionManager` and `CapabilityDiscoveryEngine` in `app/main.py`.
    *   Inject them into `VesperAssistant`.
    *   Update `respond_stream` to perform capability lookup before generation.
4.  **Assistant Integration:**
    *   Refactor `VesperAssistant` to query `ExtensionManager` for capabilities before proceeding with inference.

## 4. Architectural Risks
*   **Stale State:** Without thread-safe synchronization, runtime state can easily become stale if multiple components attempt to update it.
*   **Fragile Tests:** The lack of an `__init__.py` in `tests/` makes regression testing inconsistent.
