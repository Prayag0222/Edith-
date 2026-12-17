# Universal Tool Infrastructure

## Architecture

IA-06 extends the existing `ToolSpec`, `ToolRegistry`, `ToolCall`, `ToolResult`, `PermissionManager`, and `ToolOrchestrator`. There is one provider-independent dispatch boundary. Ollama, Groq/OpenAI-compatible, Gemini, fast routes, planned execution, proactive calls, and structured fallback calls all resolve to registered tools and use that boundary.

## Contracts and registry

`ToolSpec` describes a bounded identifier, purpose, object input schema, output schema, required host permission scopes, risk, version, availability, capability domain, handler, and input/output limits. The registry validates definitions on registration, supports lookup, descriptors, unregistration, and availability changes. Provider-facing schemas omit blocked or unavailable tools; `ToolOrchestrator.authorized_schemas()` also excludes tools whose permission scopes are not granted by host configuration.

Schema validation covers supported JSON types, required and unknown object keys, nested values, numeric/string/array/object constraints, enums, and finite numbers. Boolean values do not pass integer fields. Input and output payloads are limited to 64 KiB by default and may be configured per tool up to a 1 MiB hard maximum. Output is checked against the declared schema and serialized before it is returned; malformed, non-JSON, oversized, or control-character-bearing results fail safely.

## Authorization and execution

Risk levels are host-authored metadata:

- `read_only`: executes after argument validation and host permission checks.
- `normal` and `confirm`: queue a one-shot confirmation bound to the exact tool arguments, version, and risk. The registered tool is revalidated when confirmed.
- `blocked`: never exposed to providers and always denied at dispatch.

No caller-controlled `user_command` flag remains. Fast routes and plans use the same policy as native provider calls. A plan stops at its first failed or confirmation-required step. Only explicit confirmation consumes a pending request; model tool payloads cannot invoke the blocked confirmation tool or grant scopes. Required permission scopes are configured by host code through `PermissionManager`, never by a model or extension manifest.

The executor returns `ToolResult` with call id, status, error code, provider metadata, and measured duration. It publishes one event per attempted call through the shared core event bus. Trace metadata contains tool identity, outcome, provider, timing, and call id; raw tool arguments are not recorded.

Handlers may opt into a finite executor timeout of at most 300 seconds by accepting `cancellation_event` (or `cancel_event`). The executor signals the event on timeout or explicit cancellation. Python cannot forcibly stop a handler that ignores that event; such a handler may continue in its daemon thread, so it must not opt into cooperative timeout unless it checks cancellation before side effects.

## Provider calls and fallback

`normalize_tool_call()` accepts Ollama, OpenAI-compatible/Groq, and Gemini function-call shapes and creates the same internal `ToolCall`. Malformed names or arguments produce a denied result without handler execution. Both production adapter loops dispatch through `ToolOrchestrator`; arbitrary executor callbacks are rejected.

For models without native tool calling, `OllamaClient.dispatch_tool_call_fallback()` offers an explicit JSON-only path. The response must be exactly one `{tool, arguments}` object, name an authorized schema, and pass normal central validation and authorization. It accepts no markdown, duplicate keys, extra properties, or free-form command parsing. This path is opt-in and does not change model routing.

## Capability domains and integrations

The registry supports system, process, application, filesystem, terminal, desktop, browser, development, network, package, integration, media, writing, and general domains. Existing tools are tagged as system/process/application/filesystem/basic desktop/browser/media/writing capabilities. Domains without safe existing handlers are available for future registration but do not imply an executable capability. Full desktop/UI automation remains IA-07.

The capability engine now reports registered, available tools rather than enabled extension manifest claims. MCP process launch and direct MCP calls remain denied because they lack a host-defined schema and policy binding. Extension-provided Python handlers are not automatically exposed as tools; they must be explicitly registered by trusted host code with a `ToolSpec`, permissions, and risk. Extension manifests cannot grant themselves permission.

## Configuration and limitations

No new dependency or provider credential is required. Existing tool registrations default to version `1.0.0`, a generic object result schema, and 64 KiB input/output bounds. Hosts can declare permission grants when constructing `PermissionManager`; there is no model-facing grant operation. Normal-risk operations require a fresh confirmation, which may add a user turn. Non-cooperative handlers cannot be forcibly cancelled. The structured fallback is deterministic at the parser/dispatch boundary but model selection of a tool remains probabilistic; all returned calls still pass through registry validation and authorization.

## Verification provenance

IA-06 unit and adapter tests use synthetic handlers and mocked provider response payloads. They establish normalization, central dispatch, validation, authorization, result bounds, cancellation signalling, and event behavior. No live cloud provider call or production tool action is part of these tests.
