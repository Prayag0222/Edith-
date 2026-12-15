# IA-01: Technical Evidence Report

## 1. ARCHITECTURE DEPENDENCY MAP
The system is built on a loosely coupled architecture leveraging dependency injection, primarily initialized in `app/main.py`.

*   **VesperAssistant** (`app/core/assistant.py`) is the core interface. It is injected with `MemoryService` and `CapabilityDiscoveryEngine`.
*   **ToolOrchestrator** (`app/tools/orchestrator.py`) is injected with a `ToolRegistry` and manages a `PermissionManager` and `EventBus`.
*   **ExecutionEngine** (`app/agents/execution_engine.py`) orchestrates the `Planner`, `ToolOrchestrator`, and `Verifier`.
*   **ApplicationRegistry** (`app/tools/app_discovery.py`) is a singleton used by `system_tools` for application resolution.

**Communication Flow:** `Assistant` → `ToolOrchestrator` → `ToolRegistry` → `Handler` → `PermissionManager`.
**Disconnected/Hollow:** `Verifier` exists but is logically incomplete and not integrated into the main assistant loop. `EventBus` is present but used minimally.

## 2. TOOL INFRASTRUCTURE
*   **Contracts:** `ToolSpec` (`app/tools/base.py`) defines a formal contract (Name, Description, Schema, Handler, Risk).
*   **Execution Path:** Centralized in `ToolOrchestrator._execute`.
*   **Security:** `PermissionManager` enforces `normal`/`confirm` risk levels.
*   **Provider Independence:** Validated by `ToolOrchestrator` handling the tool call independent of LLM client (`OllamaClient`).
*   **Error Handling:** `try...except` block in `ToolOrchestrator` catches `PermissionError` and general exceptions, returning normalized results.

## 3. AGENT EXECUTION
*   **Request-to-Tool Flow:** `User Input` → `VesperAssistant` → `OllamaClient` → `ToolOrchestrator.execute` → `ToolHandler`.
*   **Planning:** The `Planner` agent performs deterministic decomposition for hardcoded inputs and uses regex for file creation. It is NOT currently integrated into the assistant loop for arbitrary task decomposition.

## 4. COMPUTER AWARENESS
*   **Application Discovery:** Highly capable. Uses Windows registry, Start Menu, and PATH to build a thread-safe, cached index with alias derivation and fuzzy matching.
*   **Operational Control:** `open_application` and `system_tools` are implemented via native `subprocess` and Windows APIs.
*   **Visibility:** `screen_tools` includes `capture_screen` (native PowerShell/mss/pyautogui fallback) and `read_screen` (Tesseract/RapidOCR).

## 5. SECURITY
*   **Permission Enforcement:** Centralized in `ToolOrchestrator`. Tool handlers are not directly called; they are routed through the `PermissionGate`.
*   **Attack Surfaces:** Subprocess calls in `screen_tools` and `open_folder` are guarded by path validation against known system directories.

## 6. EXPERIENCE AND LEARNING
*   **Trace System:** `Trace` objects are recorded in `app/core/learning.py` and saved to `app/core/repository.py`.
*   **Current State:** Passive logging only. No active mining or training loop.

## 7. TEST EVIDENCE
*   **Test Command:** `pytest` (ran via the environment). Results: 31 passed, 1 failed.
*   **Failure Analysis:** `tests/test_tool_authorization.py::ToolAuthorizationTests::test_fast_route_uses_registered_dispatch_and_user_confirmation` FAILED due to `TypeError: 'NoneType' object is not subscriptable` in the `fast_route` implementation when it returns `None`.

## 8. CAPABILITY GAP MATRIX
| Capability | Existing Implementation | Status | Missing | Phase |
| :--- | :--- | :--- | :--- | :--- |
| **Orchestration** | Monolithic Orchestrator | Partial | True Agent Loop | IA-02 |
| **Agent Planning** | Hardcoded | Partial | Generative Planner | IA-08 |
| **Verification** | Hollow `Verifier` | Incomplete | Evidence-backed verification | IA-04 |
| **Proactivity** | EventBus (unused) | Incomplete | Trigger-action loop | IA-05 |

## 9. OPENJARVIS RESEARCH
*   **Tool Registry:** OpenJarvis uses a more dynamic registry. VESPER's current registry is functional but needs MCP integration.
*   **Event Bus:** OpenJarvis uses MQTT/Redis for decoupled interaction. VESPER's `EventBus` is an in-memory primitive; it needs enhancement for cross-process events.

## 10. FINAL ARCHITECTURAL RECOMMENDATIONS
*   **Critical Weakness:** The `Verifier` and `Planner` are disconnected from the primary execution path.
*   **Preserve:** `ApplicationRegistry` and `PermissionManager`.
*   **Refactor:** Consolidate `ToolOrchestrator` and `registry` logic to reduce dependency bloat.
*   **Build:** Implement the true Event Bus trigger loop and integration of `ExecutionEngine` into `Assistant`.
