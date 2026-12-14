# PHASE 3C: Runtime & System Awareness Implementation Plan

## 1. Current Architecture
VESPER uses a centralized `RuntimeStateManager` (`app.core.runtime_state.runtime_state` singleton) to manage LLM model configurations and provider health. `ModelManager` handles model selection and probing. `ApplicationLifecycle` manages application power states (Active/Sleep/Hibernate/Shutdown).

## 2. Existing Functionality to Preserve
- Authoritative `runtime_state` singleton for LLM/Provider state.
- Thread-safe state access (using `threading.RLock`).
- Phase 3B's atomic switching guarantees.
- `ExtensionManager` and `CapabilityDiscoveryEngine` integration.
- `ApplicationLifecycle` inactivity monitoring.

## 3. Identified Gaps
- **System Resource Monitoring:** Lack of structured, accessible runtime metrics (CPU/RAM usage, process status) for the main VESPER assistant.
- **Unified Status Reporting:** No centralized interface for the assistant to query "How are you doing?" or "What is your current system status?" beyond model availability.
- **Lifecycle Awareness:** Assistant cannot explicitly query the current `ApplicationMode` or inactivity status.

## 4. Proposed Implementation
- Extend `RuntimeStateManager` to include `system_status` (a new `SystemStatus` dataclass).
- Implement a `SystemMonitor` (running in a background thread) to periodically update resource usage in `runtime_state`.
- Update `RuntimeStateManager.describe()` to aggregate `system_status` alongside `provider_health`.
- Expose this structured data to the assistant.

## 5. Files Expected to Change
- `app/core/runtime_state.py`: Add `SystemStatus` and integrate monitoring.
- `app/main.py`: Initialize the `SystemMonitor` background thread.

## 6. Testing Strategy
- **Unit Tests:** Verify `SystemStatus` updates correctly.
- **Concurrency Tests:** Ensure monitoring thread does not block assistant threads via `runtime_state` lock.
- **Integration Tests:** Verify assistant queries return the aggregated status.

## 7. Risks and Compatibility Considerations
- Monitoring must be lightweight (non-blocking).
- Must *not* change existing Phase 3B locking behavior.
- Ensure backwards compatibility of the `describe()` interface.

## 8. Explicit Scope Exclusions
- No changes to Voice, Memory, or TTS.
- No new persistence mechanisms.
- No automatic provider failover (Phase 5).
