# Phase 3B: Implementation Plan — Runtime & System Awareness

This plan addresses the critical runtime-state authority split and foundational model awareness issues identified during the Phase 3A Audit.

## 1. Unified Runtime State Management (Priority: High)
*   **Goal:** Establish `app.core.runtime_state.runtime_state` as the sole authority for active model, inventory, and previous-model state.
*   **Action:**
    *   Refactor `ModelManager` (in `app/llm/model_manager.py`) to accept the `runtime_state` singleton in its `__init__` rather than creating a new `RuntimeStateManager`.
    *   Ensure `OllamaClient` and all `OnlineLLMClient` instances receive the updated `ModelManager` which references the unified state.
    *   Update `VesperAssistant` and `ModelManager` methods to rely *exclusively* on the singleton.

## 2. Model & Provider Awareness (Priority: Medium)
*   **Goal:** Improve inference-verified state and provider health monitoring.
*   **Action:**
    *   Extend `ModelDescriptor` (in `app/core/runtime_state.py`) to include `last_verified_at: datetime | None` and `is_reachable: bool`.
    *   Update `ModelManager` probes to update these fields in the `ModelDescriptor`.
    *   Add a simple `provider_health` registry in `RuntimeStateManager` to persist failure counts and last-seen-alive timestamps for cloud providers, preventing repeated attempts on known-dead endpoints.

## 3. Extension & Capability Integration (Priority: Low)
*   **Goal:** Bridge the `ExtensionManager` and `CapabilityDiscoveryEngine` into the main runtime.
*   **Action:**
    *   Inject `ExtensionManager` and `CapabilityDiscoveryEngine` into `VesperAssistant` during `app/main.py` startup.
    *   Update `VesperAssistant`'s `get_self_description` and `check_capability` to use these injected components.
    *   Wire the `ExtensionManager` into `ModelManager` so capabilities can optionally influence model routing if requested (future-proofing).

## 4. Automated Testing (Priority: High)
*   **Goal:** Replace fragile integration tests with reliable unit and regression tests.
*   **Action:**
    *   Add `tests/__init__.py` to allow consistent module discovery.
    *   Write a mock-based test suite for `ModelManager` that verifies `runtime_state` singleton updates.
    *   Write a unit test for `ModelDescriptor` health updates.
    *   Add a test case in `tests/test_phase_3b_integration.py` demonstrating successful extension loading and capability check *without* manual registry hacking.
