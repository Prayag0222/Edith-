# VESPER IA-10 Implementation Plan

## Scope and phase boundary

IA-10 delivers optional authorized integrations and remote access, hardens security without disabling ordinary local work, and validates real Windows workflows. The protected core remains host-controlled. This plan does not start implementation.

## 1. Existing capabilities and locations

- `app/tools/permissions.py` and `app/tools/orchestrator.py` are the shared host authorization and execution boundary. Host grants come from `VESPER_GRANTED_TOOL_PERMISSIONS` in `app/tools/registry.py`; tools are classified only by static `read_only`, `normal`, `confirm`, or `blocked` risk. `normal` and `confirm` both queue one-shot confirmation. Grants are tool-wide scopes, not action-specific policies.
- `app/agents/execution_engine.py` dispatches through the orchestrator and records awaiting-authorization. Fast/deterministic routes are intended to use the same executor. `app/tools/registry.py` includes desktop observation and interaction scopes; many everyday tools are currently `normal`, so they require confirmation. Missing host scope also blocks even read-only actions. This explains over-confirmation: broad tool risk plus absent/broadly configured grants, and the lack of a policy that evaluates operation, target and bounded scope. Do not fix this by bypassing the executor.
- `app/tools/mcp_bridge.py` is intentionally closed for process launch and tool execution because no registered authorization policy exists. Its HTTP method only stores a URL; there is no complete connector lifecycle or secured MCP dispatch in this bridge.
- `app/extensions/registry/manager.py` discovers JSON manifests, performs minimal validation, hardcodes a small permission allowlist, loads Python modules in-process, and can enable registered extensions without a distinct approval gate. There is no isolation or integrity/version trust enforcement evident in this manager.
- `app/tools` provides local system, filesystem, browser, desktop/UIA and development capabilities. IA-07 documentation says UIA is preferred, with optional OCR/visual fallback; browser automation is optional and loopback CDP-only. Existing behavior and limitations should be tested rather than presumed.
- `app/core/events.py`, `app/core/runtime_state.py`, IA-08 task checkpoints and IA-09 metadata-only experience traces provide event, health and task observability. They are not yet a remote session, integration health, or security audit system.
- `app/main.py` owns desktop application startup and initializes the extension manager and shared capability engine. No remote service, device enrollment/session manager, credential vault or remote client was found in inspected code. Cloud model API credentials are configured separately; they are not a general integration secret store.

## 2. Confirmed gaps and audit limits

1. Authorization has no risk policy keyed to actual operation, resource boundary, caller and duration. A `ToolSpec` risk applies to all arguments, and `normal` incurs confirmation on every call. High-level plans can therefore pause repeatedly. Host permission scopes are process configuration, not a scoped time-limited approval policy. Confirmation tokens are one-shot and short-lived, but not grouped into a bounded task policy.
2. There is no safe reusable external connector lifecycle, health/retry policy, scoped credential handling or central integration registration. MCP remains closed rather than bypassing policy.
3. No remote endpoint/device identity, enrollment, encrypted session protocol, revocation or remote-specific capability policy exists. Remote access must be optional and use the same local orchestrator.
4. Extension manifest validation and permission checks are minimal; Python extensions execute in-process. Compatibility, integrity, host approval, revocation semantics and isolation need hardening. Python in-process loading cannot provide a security sandbox.
5. Security controls are distributed across tool-specific path/command/network validation. A focused audit is needed for path boundaries, command restrictions, URL/network destinations, sensitive output handling, secret redaction and fail-closed behavior.
6. Existing tests establish contracts/mocked behavior, not broad installed-app compatibility or complete Windows workflows. The actual installed app inventory and successful app interactions have not been measured in this audit. A bounded host test must discover applications dynamically and record actual evidence.
7. Background worker startup/shutdown and health reporting need a targeted lifecycle audit; current provider health is not operational health for all workers or integrations.

## 3. Risk-based authorization changes

Extend `PermissionManager`, `ToolSpec`/contracts and `ToolOrchestrator` rather than adding another policy engine or executor. Keep host policy authoritative and deny by default when classification is absent or evaluation fails.

- Introduce a host-authored policy decision using action class, validated arguments, resource scope, required capability, risk, task/caller context and policy version. Tool handlers must not self-classify after execution, and model/extension payloads cannot set policy, permissions or risk.
- Represent four outcomes: automatic within a declared boundary (low), automatic under bounded host policy (moderate), just-in-time confirmation (high), and strong confirmation or user handoff (critical). Preserve blocked/deny semantics. Refine schemas/contracts for per-operation risk where one tool currently combines distinct effects; never infer safety solely from tool name.
- Establish configurable local scopes for ordinary app launch, observation, navigation and project workspace file changes. Workspace writes must validate resolved paths and symlinks against approved roots. Sensitive directories and externally visible effects remain outside these grants.
- Make approvals exact-action, argument/resource-bound, task-bound, expiring, non-transferable and auditable. Any optional task policy may cover only an explicit set of low/moderate operations, resource roots, limits and expiry; it cannot approve future unrelated calls. Recheck policy immediately before every dispatch, including fast, plan, fallback, background and remote routes.
- Separate observation from interaction and external transmission. Require explicit approval for high-risk changes, software installation, sensitive-data access/transmission and irreversible/privileged actions. Critical actions add stronger confirmation or handoff. Rejection, expiry, cancellation and policy uncertainty fail closed.
- Avoid repeat prompts for actions already authorized by a valid host policy; do not suppress meaningful approval prompts. Record policy ID/version, risk, scope and decision in redacted traces.

## 4. Integration architecture

Add connector contracts under `app/integrations/` only if audit confirms no reusable connector interface exists. A host-owned integration registry/lifecycle should validate identity, version, declared capabilities/scopes and availability; register exposed operations as `ToolSpec`s so every invocation still goes through `ToolOrchestrator`. Use explicit connect/disconnect, bounded health probes, timeouts/retries for safe idempotent requests, revocation and offline behavior. No connector may directly dispatch tools or grant scopes.

For MCP, replace neither safety nor the current closed behavior with raw bridge execution. Define a host-authorized registration flow that validates server identity/transport/configuration and each tool schema, assigns host-owned risk/scopes and routes calls through the central executor. Keep process launch disabled until executable allowlisting, argument isolation, lifecycle, cancellation and consent are in place. No automatic server startup or untrusted tool activation.

Credentials must be references to host-managed secrets, never model-visible values or manifest-provided credentials. First inspect available Windows credential storage and current configuration practices; use an OS-backed store if already available, otherwise document a deliberate dependency/operational choice before implementing. Redact logs/traces and avoid secret-bearing URLs.

## 5. Remote access architecture

Remote access is an optional, separately configured service/client, not a publicly exposed desktop-control endpoint. Enroll devices through explicit local host action with a unique device identity and least-privilege scopes. Use authenticated sessions over TLS with certificate validation, short-lived/revocable tokens, expiry, replay protection, bounded message sizes/rates, and device/session revocation. Do not invent cryptography or expose an unauthenticated listener.

Remote requests become typed requests to the existing task/tool path; authorization is evaluated locally with remote-origin context and the same policy. Initially expose status and narrowly scoped user-approved tasks; desktop interaction, arbitrary commands, secrets and privileged operations remain unavailable remotely unless separately approved by a host policy. On disconnect, cancel safe in-flight work where supported, never treat lost acknowledgement as authorization/success, and reconcile through local task evidence. Local-only startup remains the default. Select and document a transport after inspecting deployability for the Windows laptop; do not require cloud relays or paid services.

## 6. Extension security

Strengthen `ExtensionManager` and manifest contracts: strict schema/size/identifier validation; API and VESPER version compatibility; explicit capability-to-permission mapping; host-controlled install, review and activation; integrity/hash/signature provenance where available; disabled-by-default discovery; safe update/revocation/removal; and registration through the shared tool registry/orchestrator only. Remove hardcoded allowlist as the authorization authority in favor of host policy. Never trust an extension's own manifest as permission approval. Treat in-process Python extensions as trusted code with host-level privileges, not sandboxed code; consider process isolation only as a later, justified stage.

## 7. Security hardening and operations

Audit and tighten resolved filesystem paths, symlink traversal, overwrite/rename conflicts, command argument and working-directory boundaries, URL schemes/hosts/redirects, network destinations, JSON input/output bounds, timeouts/cancellation, sensitive UI handling and secret redaction. Preserve local-first operation and safe UIA/OCR boundaries. Add structured security events with identifiers, action, origin, policy decision, outcome and safe error code; omit raw prompts, credentials, screenshots, OCR text and file contents. Add an emergency stop for future remote/background dispatch and ensure it cannot disable local security checks.

Audit application startup/shutdown to make workers and optional services lifecycle-owned, health-visible and cleanly stopped. Report connector/remote states as unavailable when not configured or unreachable; offline mode must not block local capabilities.

## 8. Real Windows compatibility validation

Build a repeatable, bounded harness around existing discovery and central tools; do not hardcode app names into generic capabilities. Discover the installed apps on the actual host, then choose safe representatives by available category: browsers, IDE/development, file manager, text editor, office/productivity, media, communication and system utility. Record absent categories as unavailable, not failures or support claims.

Use disposable files/directories under a temporary test root and harmless app actions. Validate launch, active-window identification, observation, UIA control discovery, OCR fallback only where needed, a harmless interaction and independent post-action verification. Exercise filesystem create/read/edit/directory/rename/copy/move/content verification/conflict handling within the temporary root. Include denial tests for out-of-scope paths and privileged/destructive operations. Do not send messages, publish, make purchases, install software or modify user data. Each record includes request, selected capability, policy decision, actual result, independent verification and failure reason, with sensitive values redacted.

Maintain separate labels for mocked unit tests, local service integration tests, actual Windows application tests, and end-to-end workflow evidence. A passing representative app does not imply category-wide compatibility. Actual app names/results must be filled from host discovery at execution time.

## 9. Files and focused tests

Likely modifications, subject to implementation-stage confirmation:

- `app/tools/permissions.py`, `app/tools/contracts.py`, `app/tools/orchestrator.py`, `app/tools/registry.py`: policy decision contract, risk metadata and uniform route enforcement.
- `app/extensions/registry/manager.py` and manifest contract/tests: host approval, compatibility and lifecycle.
- `app/tools/mcp_bridge.py` and new `app/integrations/` modules: gated connector registration/lifecycle and central dispatch.
- New optional remote service/client modules and startup configuration only after transport and threat model are accepted.
- `app/main.py` and worker lifecycle only for optional service ownership and clean shutdown.
- Focused `tests/test_tool_authorization.py` (or current permission/orchestrator tests), `tests/test_agent_orchestration.py`, `tests/test_desktop_interaction.py`, extension manager tests, MCP/integration contract tests, remote authentication/session tests, and a separately invoked Windows compatibility harness.
- `docs/architecture/authorization-policy.md`, `docs/architecture/integrations.md`, `docs/architecture/remote-access.md`, `docs/architecture/extension-security.md`, and a concise Windows compatibility/evidence report, each created alongside its substantial feature.

Acceptance tests must prove: low-risk actions within host scopes execute without confirmation; out-of-scope actions deny; moderate operations obey root/limit policy; high and critical operations require appropriately scoped approval; approval cannot transfer across arguments, task, expiry or origin; all routes share decisions; malformed/unclassified policy fails closed; no model/extension grants permissions; connector revocation removes exposure; remote devices authenticate, expire and revoke; remote calls cannot bypass local policy; secrets are absent from traces; extension activation is host controlled; offline local behavior works; and bounded real Windows tests independently verify harmless outcomes.

## 10. Incremental implementation sequence

1. **Authorization and over-confirmation:** map every execution route and current host grants, define risk/action scopes and threat cases, implement centralized policy, then focused authorization/orchestration regression tests. Do not proceed while a route bypasses policy.
2. **Local security baseline:** path/network/command and secret redaction audit; structured security events; extension manifest and activation controls. Document and test each feature.
3. **Integration foundation:** connector contract, host registration and health/lifecycle; safely enable a minimal MCP path only after policy binding. No live external account required for unit tests.
4. **Remote access:** threat model and transport decision first; implement optional enrollment/session/revocation and constrained status/task operations with authentication tests. No default listener.
5. **Real-world validation:** execute mocked and local tests, then bounded real Windows app/filesystem workflows; record only observed results and known incompatibilities.
6. **Operations and completion:** verify startup/shutdown, offline behavior, diagnostics, docs, acceptance evidence and roadmap phase protocol. No IA-11 work.

## 11. Constraints and open implementation decisions

Windows execution depends on user-session availability, installed app metadata, UI Automation providers, DPI/monitor configuration and local policies. Elevated/UAC secure desktop control remains unsupported. Remote computer operation requires the laptop to be powered, awake, running the optional service and connected. Network exposure, device enrollment UX, OS credential-store availability, and any external-service accounts must be resolved from the actual host/deployment constraints before implementation. No live provider, app, integration or remote capability will be claimed without execution evidence.
