# IA-05 Implementation Plan — Understanding, Context, and Environment

## Existing components

- `VesperAssistant.respond_stream()` receives raw user text, retrieves relevant memory through `MemoryService`, creates the IA-02 task lifecycle, and passes conversation plus memory context to `OllamaClient`. Intent remains implicit in model prompting; there is no typed request-understanding result or clarification decision interface.
- `ConversationService` retains a bounded recent message list. `MemoryService` provides relevance-ranked episodic/structured context with temporal/conflict labels and token/character budgeting. Reuse it; do not duplicate memory retrieval.
- `ApplicationRegistry`/`ApplicationIndex` in `app/tools/app_discovery.py` is a mature cached, thread-safe resolver. It scans Start Menu shortcuts, Windows App Paths and Uninstall registry keys, and PATH; derives aliases, handles ambiguity/fuzzy matches, and refreshes by TTL or explicit `refresh=True`.
- `system_tools.get_system_status()` reports CPU/RAM percentages, battery when available, C:/D: disk use, top processes, and only the foreground window title. `list_processes()` reports bounded PID/name pairs. `psutil` is already used; these are read-only and can be extended.
- `RuntimeStateManager` stores a small CPU/memory status and model inventory, not a general OS/environment inventory. `CapabilityDiscoveryEngine` inventories tool schemas and extensions, not applications, hardware, or task context.
- No task-relevant environment context assembler exists. Existing `tests/test_phase_3c_system_awareness.py` only verifies runtime resource/extension state; repository search found no focused application-discovery or request-understanding tests.

## Missing functionality

- Structured goal, constraints, subtask/dependency, ambiguity, and clarification fields before execution; no explicit separation of user instructions from quoted/environmental content.
- A coherent, timestamped environment snapshot spanning OS/hardware/storage, processes/resource use, installed and running applications, windows, and available runtimes.
- Application discovery for packaged/UWP applications and AUMIDs; no package inventory, source health, change diff, or notification for added/removed applications. Current refresh replaces the cached index, so partial source failure can resemble removal.
- Process executable path, parent relationship, per-process CPU/memory, and association with open windows. No all-window inventory; only foreground title is exposed.
- Task-relevant context selection that combines the user's request, existing memory retrieval, environment facts, and available tools without injecting a full system dump.

## Proposed architecture

1. Add a typed `RequestUnderstanding` value and an injectable understanding service. Keep raw request text authoritative; extract goal, constraints, ordered subtasks/dependencies, ambiguity/questions, and references to untrusted quoted/environmental data. Validate output and leave execution/permission decisions to the existing central paths. Reuse the configured LLM only when structured understanding is needed; preserve a safe raw-request fallback on parse/provider failure.
2. Add a read-only `EnvironmentInventoryService` and typed snapshot/change records. It aggregates OS/hardware, process/window, runtime, and the existing `ApplicationRegistry`; it is not another application registry. Snapshots carry capture time and per-source success/error/permission status. Detect added/removed entries only for sources that completed successfully.
3. Extend `app_discovery` with packaged-app/AUMID and supported package-manager sources where available, plus per-source status and inventory comparison. Preserve current sources, resolver behavior, aliases, and cache API. Do not treat an unavailable source as evidence of removal.
4. Extend read-only system discovery using existing `psutil` and standard Windows APIs for OS/CPU/RAM/storage, process details, network interfaces, and window titles. Report unavailable fields as unknown. Keep environment values and discovered document/window text out of prompts unless task-relevant; never collect or inject secrets.
5. Add a task-aware `ContextAssembler` that selects environment sections by task kind (application, system, development, or general) and returns source-labeled structured observations. Label environmental observations as untrusted data. Reuse `MemoryService.get_context()` separately and pass bounded environment context through the existing assistant/LLM flow.
6. Keep capability lookup on `CapabilityDiscoveryEngine`/`ToolRegistry`; use it as an input to relevance selection without conflating tools with the environment inventory. No autonomous planning, desktop interaction, or routing changes.

## Affected files

- Modify: `app/core/assistant.py` (inject request/context services and integrate their results before model invocation).
- Modify: `app/llm/client.py` (accept and delimit bounded environment context, clearly marked as untrusted observations).
- Modify: `app/tools/app_discovery.py` (additional sources, source status, refresh diff while preserving the existing registry/resolver).
- Modify: `app/tools/system_tools.py` and `app/tools/registry.py` (extend/register read-only inventory access through the existing permission-controlled path).
- New: `app/environment/` typed request understanding, environment snapshot/discovery, and context assembly modules.
- Tests: new focused tests for request parsing/fallback, app source merging/failure/refresh changes, process/system adapters, and context relevance/untrusted labels; extend `tests/test_phase_3c_system_awareness.py` where appropriate.
- New documentation: `docs/architecture/environment-intelligence.md`.

## Implementation sequence

1. Define request/snapshot/context contracts and source-status semantics.
2. Extend and test the existing application discovery collectors and refresh diff.
3. Add read-only system/process/window/runtime collectors and snapshot aggregation.
4. Add bounded task-relevant context assembly and untrusted-data labeling.
5. Integrate request understanding and assembled context into `VesperAssistant` while preserving memory and IA-02 lifecycle behavior.
6. Add architecture documentation; run focused tests and a small live read-only discovery check if the local platform permits it.

## Focused acceptance tests

- Request understanding parses valid structured output, preserves raw text, identifies constraints/dependencies/ambiguity, marks quoted environmental data untrusted, and falls back without executing when output is malformed or unavailable.
- Application sources merge/deduplicate generically; alias/ambiguity behavior stays intact; refresh reports additions/removals only when the relevant source succeeded and preserves last-known entries on source failure.
- System/process collectors return a stable schema with unknown fields on unavailable APIs, enforce bounded process counts, and expose no environment-variable values or secrets.
- Context assembly selects relevant sections for application/system/development requests, respects size limits, separates memory from environment data, and labels environmental observations untrusted.
- Assistant integration passes structured context to the existing LLM path without changing permission/execution routing; directly affected IA-02 lifecycle and memory-context regressions pass.
- Focused request, application-discovery, environment, process/system, and context tests pass. No full-suite run; live platform results are reported separately from mocks.

## Scope notes

Inventory and context are observational, read-only capabilities. Unknown, denied, stale, or failed sources remain explicit instead of being represented as absent. No application-specific operation registry, universal desktop interaction, autonomous execution loop, or adaptive selection is introduced.
