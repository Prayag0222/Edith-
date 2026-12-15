# IA-06 Implementation Plan — Universal Tool Infrastructure

## Targeted audit

- `ToolSpec`/`ToolCall`/`ToolResult` already provide a basic typed interface. `ToolSpec` has name, description, input schema, handler, domain, risk and keywords; output schema, permission declarations, version and availability are absent. Argument validation covers common root/nested types but nested unknown keys and several JSON Schema constraints are not enforced; `bool` currently passes integer validation.
- `ToolRegistry` supports registration, lookup, names and query-filtered schemas. It has no unregister/update/availability operations or registry-level definition validation. `schemas("")` defaults to selected domains and may truncate to five, so it is not a complete capability inventory. It filters blocked-risk specs but does not calculate caller authorization.
- `ToolOrchestrator` is the existing shared dispatcher for `execute`, plans, confirmations and fast routes. It validates inputs and handles risk, but `_execute(..., user_command=True)` skips confirmation for `normal` tools. `execute_plan()` and hard-coded fast routes set this flag, while provider-dispatched tools use `execute()` without it. These routes therefore do not apply one policy. It has no timeout/cooperative cancellation support, structured error taxonomy or per-call duration. Tool events are emitted only for plans on a private `EventBus`, so the core experience repository does not receive them.
- `OllamaClient` and `OnlineLLMClient` both reach the central registry dispatcher, but each parses provider calls and normalizes results separately. Ollama constructs a `ToolCall` then dispatches only name/arguments through `execute_tool`; Online uses a callback that can be any callable. Existing provider conversion tests simulate conversion rather than exercising adapter normalization and dispatch together.
- `PermissionManager` provides expiring one-shot confirmation tokens. The orchestrator rechecks registered risk when consuming a token. This should remain the permission authority; model payloads and extension manifests must not grant permissions.
- `MCPBridge` intentionally denies stdio process launch and tool calls without a registered policy. HTTP server registration stores a URL but does not provide a centrally authorized tool adapter. `ExtensionManager` validates a small static permission allowlist, loads in-process Python code, and exposes manifest capabilities, but does not register extension handlers in `ToolRegistry`; its permission model is separate from the executor.
- Current registered handlers cover system/process/application operations, filesystem, browser, basic screen, media and writing. Terminal, development, network, package-management and generic integration handlers are absent. IA-07 remains the boundary for full desktop/UI automation.
- Existing regression coverage includes argument validation, tool authorization, provider conversion/adapters, tool evaluation and proactive dispatch. `ExecutionEngine` uses `execute_plan`; proactive requests use `execute`; both inherit the differing `user_command` behavior.

## Concrete gaps

1. Normal, planned and fast-route actions have inconsistent confirmation semantics.
2. Tool definitions do not carry a complete, validated contract; registry lifecycle and authorized discovery are incomplete.
3. Provider-specific decoding and dispatch are duplicated; results lack consistent status/duration metadata.
4. Executor timeout/cancellation and per-call event/trace reporting are missing.
5. Extension/MCP discovery is disconnected from the central registry. Existing direct MCP execution is safely denied; extension manifest claims are not executable tools, but their permission policy is not the central one.
6. Several roadmap domains have no generic handlers or domain metadata. No arbitrary shell, package mutation, or IA-07 desktop automation should be opened without explicit policy.

## Proposed changes

1. Extend `ToolSpec` and normalized result contracts with backward-compatible output schema, required permission identifiers, version, availability, and optional execution limits. Harden schema validation for root and nested objects, strict booleans/numbers, enum and array/object constraints; validate definitions when registering.
2. Extend `ToolRegistry` with safe unregister/update, metadata lookup, complete inventory, and authorization-aware schema exposure. Keep its catalog provider-independent and do not expose blocked/unavailable tools.
3. Make `ToolOrchestrator` the only execution boundary. Replace the caller-controlled `user_command` boolean with trusted execution context and a single authorization decision; route plans, fast paths, provider calls, proactive/background calls and confirmations through it. Keep confirmation tokens bound to tool, arguments, version and risk. Return normalized success/denied/confirmation/timeout/error results. Add bounded cooperative cancellation only for handlers that opt into it; do not claim that Python can forcibly stop a running synchronous handler.
4. Add provider-call normalizers for Ollama, OpenAI-compatible/Groq and Gemini that produce `ToolCall`, then dispatch exclusively through the central executor. Remove separate execution/result conversion branches while preserving current tool-call loop limits and provider behavior. Keep a controlled fallback disabled by default until a deterministic structured-output contract and tests exist; never parse free-form model text into executable actions.
5. Publish one execution event for each attempt/result through the shared core event bus and include call id, tool/domain, outcome and duration without raw sensitive arguments. Reuse the existing experience/event trace path.
6. Integrate extension/MCP tools only through registry wrappers with host-defined permissions, risk, schemas and availability. Do not trust permissions declared by an extension/server, execute unregistered handlers, or enable arbitrary MCP stdio commands. Keep unsupported adapters explicitly unavailable/denied.
7. Reuse current handlers and taxonomy. Add domain metadata for existing system, process, application, filesystem, browser and basic desktop/screen tools. Add only generic low-risk capabilities that have safe existing handlers; leave unrestricted terminal, package changes and full desktop automation unavailable pending a separate policy/IA-07 design.

## Affected files

- Modify: `app/tools/contracts.py`, `app/tools/base.py`, `app/tools/orchestrator.py`, `app/tools/permissions.py`.
- Modify: `app/tools/registry.py`, `app/tools/mcp_bridge.py`, `app/extensions/registry/manager.py` only for centrally registered, explicitly authorized adapters.
- Modify: `app/llm/client.py`, `llm/online_client.py` to share normalization and central dispatch.
- Modify: `app/core/events.py` and, if required by the event contract, `app/core/repository.py`.
- Tests: extend `tests/test_argument_validation.py`, `tests/test_tool_authorization.py`, `tests/test_provider_adapters.py`, `tests/test_provider_conversions.py`; add focused registry, executor timeout/event and provider-to-executor integration tests. Run directly affected `tests/test_proactive_intelligence.py`, `tests/test_evaluation_tools_agents.py`, and `tests/test_lifecycle_verification.py` as regressions.
- New documentation: `docs/architecture/universal-tool-infrastructure.md`.

## Focused acceptance tests

- Invalid tool definitions, nested/unknown arguments, bool-vs-number types and output/result normalization fail or succeed as specified.
- Registry registration, lookup, unregister/update, availability and authorized schema exposure remain consistent; blocked/unavailable specs never reach model schemas.
- Normal, confirm and blocked tools receive the same policy decision through direct calls, plans, fast routes, provider dispatch and background/proactive dispatch. Only trusted user confirmation can consume a pending one-shot token; model/extension data cannot confirm or raise risk permissions.
- Ollama/Groq/Gemini-shaped calls normalize to the same `ToolCall` and reach the same executor; malformed names/arguments are denied without handler execution. Normalized `ToolResult` preserves call id, status, error and measured duration.
- Timeout/cancellation tests use a cooperative fake handler; non-cooperative handler limitations remain explicit. Each attempt emits exactly one shared-bus event with sensitive arguments omitted.
- MCP/extension handlers remain unavailable unless registered with host-provided policy; existing bridge-denial tests continue to pass.
- Focused authorization, validation, provider, proactive, evaluation and lifecycle regressions pass. No full-suite run or live external-provider call is planned.

## Scope boundary

This phase centralizes contracts, discovery, authorization, dispatch, normalization and observability. It does not add unrestricted shell/package execution, autonomous planning, automatic tool permission grants, or full visual/Windows UI automation.
