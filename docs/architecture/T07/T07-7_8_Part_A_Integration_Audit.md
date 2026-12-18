# VESPER T07-7/8 — Part A: Full Integration Audit

**Status:** Complete (audit only — no production code modified)
**Phase:** T07-7/8 Part A — Integrated System Verification, Gap Closure, Performance Optimization & Final Acceptance
**Date:** 18 December 2026
**Source of truth:** repository files at `d:\Edith` (branch `dev`, commit `50536fb`) and `docs/architecture/VESPER_T07_Intelligent_Tool_Ecosystem_Plan.md`

---

## 1. Integration Map: Request → Tool Execution Flow

VESPER has three runtime paths from user input to a result. All tool execution shares one pipeline:

```
ToolRegistry → ToolOrchestrator → PermissionManager → Execution Runtime
```

### Path A — Direct LLM response (ordinary conversation)

`VesperAssistant.respond_stream()` (`app/core/assistant.py:194`):

1. `execution_engine.handle_confirmation(user_input)` (assistant.py:206) — intercepts `confirm|reject|approve|yes|no|cancel [<critical>] <token>`. If a pending confirmation matches, it is consumed/dispatched and the assistant returns immediately.
2. `resume task <id>` regex (assistant.py:211-220) → `ExecutionEngine.resume(...)`.
3. `get_memory_context(...)` (assistant.py:223-227) — memory context retrieval via `MemoryService`.
4. `request_understanding_service.understand(user_input, llm)` (assistant.py:228; `request_understanding.py:59`) — asks the LLM to parse intent into `goal, steps, dependencies, ambiguous, clarification_question, is_memory_instruction, memory_content, is_complex`. Short requests (< 9 words, no complex/memory keywords) skip the LLM and return a fallback understanding with `goal = raw` (request_understanding.py:64).
5. `orchestration_controller.start_task(user_input)` → status `RUNNING` (assistant.py:231-232; orchestration_controller.py:18).
6. Memory-instruction branch: if `is_memory_instruction and memory_content`, store via `_process_memory_instruction` and return (assistant.py:257-271). Preserves T-06 behavior.
7. `if understanding.is_complex:` (assistant.py:292) → `ExecutionEngine.run(...)` (Path C).
8. Otherwise: direct `llm.generate_stream(messages, memory_context=..., environment_context=..., task="response")` (assistant.py:311-316). Streaming text chunks to the caller. No tools, no Planner, no agent.

**Entry point:** `VesperAssistant.respond_stream(conversation, llm, memory_manager, user_input)`.
**Dependencies:** `RequestUnderstandingService`, `OrchestrationController`, `EnvironmentInventory`, `ContextAssembler`, `ExecutionEngine`, `MemoryService`.
**Integration points:** LLM client (Ollama/online), execution engine, orchestration controller, memory service, event bus (via task status changes).

### Path B — Simple actions (native multi-turn tool-calling loop)

Inside `OllamaClient._generate_stream()` (`app/llm/client.py:303`):

1. `orchestrator.fast_route(latest_user_query)` (orchestrator.py:387-413) — deterministic hard-coded patterns (open notepad, create youtube.txt, confirm/reject, volume/brightness, blocked-tool keyword). Returns `{"status": "unhandled"}` → continue to LLM.
2. `get_tool_schemas(latest_user_query)` → `ToolRegistry.schemas(query)` (base.py:332-386): relevance scoring (keyword dominant, domain secondary, alias bridging), `DEFAULT_SCHEMA_LIMIT = 8`, blocked/unavailable tools never exposed.
3. POST to `<OLLAMA_BASE_URL>/api/chat` with `stream: true`, selected `tools`, `options.num_ctx = 2048`, `temperature = 0.72` (client.py:511-521).
4. Stream `message.tool_calls`, assembled by index; fragmented name/argument fragments concatenated; malformed → `{}` (client.py:567-588).
5. `normalize_tool_call(raw, "ollama", index)` → `ToolCall(call_id, tool_name, arguments, provider, metadata)` (contracts.py:5). Accepts Ollama/OpenAI-compatible/Gemini shapes. Malformed → denied `ToolCall` with `normalization_error`.
6. Duplicate-call dedup within a batch by `call_key = (name, sorted-JSON arguments)`; prior result reused with a new call_id (no side-effect replay) (client.py:625-631).
7. `open_application` for Chrome skipped if a browser call is also in the batch (client.py:632-640).
8. `orchestrator.dispatch(tool_call, origin="local_interactive")` → `ToolOrchestrator.execute()` (orchestrator.py:67-87):
   - validate name/args, availability, risk classification (`read_only`/`normal`/`confirm`/`blocked`)
   - `PermissionManager.decision(spec, args, origin)` → `allow` / `confirm` / `deny` (permissions.py:77-102)
   - `confirm` → `permissions.queue(...)` (one-shot ID, 30s TTL, in-memory) → returns `confirmation_required`
   - `allow` → `_invoke(spec, args, call_id)` — handler runs in a daemon thread; optional `cancellation_event`/`cancel_event` for cooperative timeout (max 300s); output validated against declared schema, size-bounded (64 KiB default, 1 MiB hard max), control characters cleaned (orchestrator.py:298-348)
   - publishes one `TOOL_EXECUTION` event per call on the core event bus (orchestrator.py:358-385)
9. Each result appended as a `role: "tool"` message; one follow-up stream is sent without a `tools` field (client.py:650-664). The model summarizes truthfully.
10. Max 5 tool-call rounds; beyond that, "I completed the authorized tool-call limit..." (client.py:662-664).

**Entry point:** `OllamaClient._generate_stream()` called from `VesperAssistant.respond_stream()` (assistant.py:311).
**Dependencies:** `ToolRegistry`, `ToolOrchestrator`, `PermissionManager`, `EventBus`, `ModelManager`.
**Integration points:** tool registry (schema exposure), orchestrator (authorization + execution), permissions (decision + confirmation queue), event bus (TOOL_EXECUTION traces), model manager (runtime state + inference results).

### Path C — Complex tasks (Planner / ExecutionEngine)

Triggered in `VesperAssistant.respond_stream()` at assistant.py:292: `if understanding.is_complex:` → `ExecutionEngine.run(understanding.goal, llm=llm, context=environment_context, task=task)`.

`ExecutionEngine.run()` (`app/agents/execution_engine.py:36-67`):

1. `Planner.plan(objective, feedback, context, executor, llm)` (planner.py:19-58): asks the LLM for a JSON plan (goal, steps, success_criteria), max 12 steps, each step with `id, description, tool, arguments, depends_on, condition, verification, retry_safe`. Returns `None` if the LLM lacks `generate_for_task` or returns invalid JSON — graceful degradation. Uses `executor.authorized_schemas(objective, limit=12, origin="local_interactive")`.
2. `planning_service.create_execution_checkpoint(...)` (planning/service.py:40-121) — persisted SQLite checkpoint per task (plan structure + step fingerprints, never tool arguments/outputs).
3. `_execute_plan` → topological ordering preserving planner order → `_continue` (execution_engine.py:131-144).
4. Per step: `resolve_references(step.arguments, outputs)` (plan_contracts.py:153-175); auth check (`spec.available`, not `blocked`, `permissions.is_authorized`); side-effecting steps require a `step.verification` read-only check; execute via `executor.execute(step.tool_name, arguments, provider="agent_execution")`.
5. `Verifier.verify_step(step, action, executor)` (verifier.py:12-40): for non-read-only steps, runs an independent read-only verification tool and asserts `equals`/`not_equals`/`contains`/`exists`/`truthy`. Model-authored success text is explicitly not evidence.
6. `confirmation_required` → pause: store full continuation in `self._pending[token]`, set status `AWAITING_AUTHORIZATION`, return. Resumed later via `handle_confirmation` (execution_engine.py:92-130).
7. Replan up to 2 times (`max_replans`) on verification failure; then `_finish(...)` with `partially_completed`/`failed`.

**Entry point:** `ExecutionEngine.run()` called from `VesperAssistant.respond_stream()` (assistant.py:294) and from `Agent._execute_plan()` (agent.py:203).
**Dependencies:** `Planner`, `Verifier`, `ToolOrchestrator`, `PermissionManager`, `PlanningService`, `OrchestrationController`.
**Integration points:** planner → authorized schemas → LLM; execution engine → orchestrator → permissions → handlers; planning service → SQLite persistence; verifier → independent read-only observation.

### Shared infrastructure

| Component | File | Responsibility |
|---|---|---|
| `ToolRegistry` | `app/tools/base.py:210` | Tool registration, validation (`_validate_spec`), relevance-scored schema exposure (`schemas()`), controlled discovery (`discover_relevant()`) |
| `ToolOrchestrator` | `app/tools/orchestrator.py:38` | Execution boundary: validate → authorize → invoke → validate output → size bound → publish `TOOL_EXECUTION` event; `execute_plan()` bounded concurrency; `cancel(call_id)` |
| `PermissionManager` | `app/tools/permissions.py:13` | `decision()` → allow/confirm/deny; `is_authorized()`; one-shot confirmation queue (30s TTL, in-memory); `_local_operation_outcome()` for localhost/private-network + `desktop.interact` confirmation |
| `EventBus` | `app/core/events.py:44` | Task lifecycle events + `TOOL_EXECUTION` traces; proactive triggers |
| `RuntimeStateManager` | `app/core/runtime_state.py:95` | Singleton: active/previous model, inventory, provider health, `metadata_source`/`supports_streaming` |
| `OrchestrationController` | `app/core/orchestration_controller.py:9` | Task lifecycle with bounded status transitions (RECEIVED→RUNNING→…→COMPLETED/FAILED/CANCELLED) |
| `PlanningService` | `app/planning/service.py:34` | SQLite plan/checkpoint persistence (`create_execution_checkpoint`, `update_execution_step`, `get_execution_checkpoint`) |
| `MemoryService` | `app/memory/service.py:180` | Per-session message list (max 20), semantic + structured memory retrieval, context budgeting |

### Browser integration (T07-6)

```
ToolRegistry → ToolOrchestrator → PermissionManager → Browser Adapter
```

- `browser_session.py` — `_PlaywrightThread`: dedicated worker thread owning Playwright sync API event loop; `browser_session` module singleton; `start()`/`stop()`/`is_started()`/`page()`/`new_page()`/`close_page()`/`list_pages()`/`goto()`/`with_page()`.
- `browser_adapter.py` — 12 direct-Playwright tool handlers + `register_browser_tools(registry)`. All handlers marshal Playwright calls onto the worker thread via `browser_session.with_page(tab_index, fn)`.
- `registry.py` (lines 325-373) — registers direct-Playwright browser tools by default (always available); CDP-backed implementations kept as fallback in try/except if direct registration fails.
- CDP path (`browser_automation.py`): `is_configured()` requires `VESPER_CDP_ENDPOINT` (loopback http only) + Playwright; per-call connect/teardown; no launch, no persistent session.
- Legacy path (`browser_tools.py`): `webbrowser`/Chrome-launch + `pyautogui` hotkeys; no LLM-observable page state; duplicate automation stack, untouched.

### Agents & skills integration (T07-5)

- `agent.py` — `AgentManifest`, `ModelPolicy`, `ExecutionBudgets`, `AgentResult`, `Agent`, `ResearchAgent`, `BrowserAgent`, `SystemAgent`.
- `Agent.execute()` → Planner.plan() → ExecutionEngine.run() (or direct single-tool execution). All tool execution through `ToolOrchestrator.dispatch()` → `PermissionManager.decision()`. Agents cannot register tools, grant permissions, or bypass authorization.
- `ExtensionManager` (`manager.py`) reused for registration/discovery/enable/disable/lifecycle; `activation_authorizer` callback required (manifests never self-authorize). `allowed_skills` is reserved metadata with no skill loader.
- Proof agents: `enabled=False` by default; host must explicitly enable.

---

## 2. Components Already Satisfying T07 Requirements

| T07 requirement | Existing component | File | Confidence |
|---|---|---|---|
| One shared tool registry + one execution pipeline | `ToolRegistry` / `ToolOrchestrator` / `PermissionManager` | `app/tools/base.py`, `orchestrator.py`, `permissions.py` | [CONFIRMED] |
| Native function calling as default | `OllamaClient._generate_stream` tool loop | `app/llm/client.py:303-684` | [CONFIRMED] |
| Planner/ExecutionEngine for complex tasks | `Planner`, `ExecutionEngine`, `Verifier` | `app/agents/planner.py`, `execution_engine.py`, `verifier.py` | [CONFIRMED] |
| Dynamic Model Catalog (advertised vs verified) | `ModelCatalog`, `ModelDescriptor`, `verify_capability` | `app/llm/model_catalog.py`, `model_manager.py` | [CONFIRMED] |
| No automatic provider fallback | `ModelManager` | `app/llm/model_manager.py:15-16` | [CONFIRMED] |
| Conversational routing (conversation / action / memory) | `VesperAssistant.respond_stream` + `RequestUnderstandingService` | `app/core/assistant.py:194`, `request_understanding.py` | [CONFIRMED] |
| Confirmation / approval gates | `PermissionManager.queue/confirm/reject` | `app/tools/permissions.py` | [CONFIRMED] |
| Tool result tracing / event emission | `ToolOrchestrator._publish` on `event_bus` | `app/tools/orchestrator.py:358-385` | [CONFIRMED] |
| Cooperative cancellation + bounded timeouts | `ToolSpec.timeout_seconds`, `cancellation_event`/`cancel_event` | `app/tools/base.py:154,230-235`, `orchestrator.py:192-221` | [CONFIRMED] |
| Browser automation via Direct Playwright | `browser_session.py` + `browser_adapter.py` | `app/tools/browser_session.py`, `browser_adapter.py` | [CONFIRMED] (live-tested via T07-6) |
| Browser via CDP (fallback) | `browser_automation.py` | `app/tools/browser_automation.py` | [CONFIRMED] (code exists; no live endpoint here) |
| Agent manifest + registry + proof agents | `AgentManifest`, `Agent`, `ResearchAgent`/`BrowserAgent`/`SystemAgent` | `app/agents/agent.py` | [CONFIRMED] |
| Extension boundary + activation authorizer | `ExtensionManager`, `activation_authorizer` | `app/extensions/registry/manager.py` | [CONFIRMED] |
| Memory-instruction handling / one-shot consume | `_process_memory_instruction`, `_consume_instruction` | `app/core/assistant.py:87-192` | [CONFIRMED] |
| Task lifecycle + bounded status transitions | `OrchestrationController`, `Task`, `TaskStatus` | `app/core/orchestration_controller.py`, `lifecycle_models.py` | [CONFIRMED] |
| Plan/checkpoint persistence | `PlanningService` | `app/planning/service.py` | [CONFIRMED] |
| Event bus + TOOL_EXECUTION traces | `EventBus`, `EventType.TOOL_EXECUTION` | `app/core/events.py` | [CONFIRMED] |
| Runtime model state + health | `RuntimeStateManager`, `ProviderHealth` | `app/core/runtime_state.py` | [CONFIRMED] |

---

## 3. Verified Gaps and Defects

Only verified issues are listed (no hypotheticals). Each cites file/line evidence.

| ID | Area | Finding | Severity | Evidence |
|---|---|---|---|---|
| G1 | Telemetry / observability | Only one `[PERF]` log line per `generate_stream` call (`client.py:292-299`). No end-to-end request ID, call ID, authorization decision, duration, retry, or verification tracing across Paths A/B/C. T07 §8.1/§8.3 requires request IDs, agent IDs, call IDs, authorization decisions, durations, retries. | Medium | `app/llm/client.py:292-299` — single `[PERF]` line; no request/call ID propagation through orchestrator events beyond `call_id` |
| G2 | Confirmation persistence | `PermissionManager._pending` is an in-memory dict with 30s default TTL; expired/consumed IDs are gone. No persistence across restarts. (Pre-existing operational limit, noted in T07-0 baseline G8.) | Low | `app/tools/permissions.py:43, 300-343` — `_pending: Dict[str, Tuple[dict, float]]`, no database write |
| G3 | Skill loader absent | `AgentManifest.allowed_skills` is reserved metadata, but no skill on-demand loading infrastructure exists. `SkillBuilder.generate_skill()`/`save_skill()` exist (`skill_builder.py:10-38`) but nothing loads/injects skills into prompts or agent execution. | Medium | `app/extensions/registry/skill_builder.py` — generates/saves skill definitions only; no loader; `AgentManifest.allowed_skills` never consulted in `agent.py` |
| G4 | Structured output unverified | `structured_output` capability defaults to `False`; `verify_capability()` returns `False` for it (`model_manager.py:316-319`). No production adapter requests constrained JSON yet. T07 §5.1 lists structured output as part of the unified contract target. | Low | `app/llm/model_manager.py:316-319` — `supported = False`; comment: "No production adapter currently requests constrained JSON" |
| G5 | CDP reconnection overhead | The CDP fallback path (`browser_automation.py`) starts + stops a Playwright manager on every tool call (`_session()` at lines 36-48). Direct Playwright is primary (T07-6 complete), but the CDP path retains per-call reconnection overhead (P7 bottleneck). | Low | `app/tools/browser_automation.py:36-48` — `manager.stop()` in `finally` on every call |
| G6 | Environment snapshot weight | `EnvironmentInventory.snapshot()` can be heavy (`psutil.cpu_percent(interval=0.05)`, process enumeration, `EnumWindows`, PowerShell `Get-StartApps`, `nvidia-smi`). Called whenever `context_kind != "general"` (assistant.py:274-276). | Medium | `app/core/assistant.py:274-276`; `app/environment/discovery.py:30-155` |
| G7 | Schema exposure cap | `ToolRegistry.schemas()` default `limit = DEFAULT_SCHEMA_LIMIT = 8`; `None` means no cap. Relevant tools can still be omitted for broad queries; no capability-aware automatic exposure from `ModelCatalog`. | Low | `app/tools/base.py:348, 386` — `limit` default 8; discovery does not consult `ModelCatalog` verified capabilities |
| G8 | Native loop sequential | The OllamaClient native tool loop executes one batch sequentially per round (max 5 rounds). Bounded concurrency exists only in `ToolOrchestrator.execute_plan()` (opt-in `max_concurrent`), not in the native LLM tool-calling loop. | Low | `app/llm/client.py:609-664` — `for round_number in range(5)` sequential |
| G9 | No AXTree snapshots | Playwright sync API does not expose the accessibility tree directly. Semantic role/name locators from `inspect_interactive_elements` cover the same need (T07-6 deferred capability), but no AXTree path exists. | Low | `app/tools/browser_adapter.py:235-289` — DOM/querySelector-based inspection only |
| G10 | No persistent browser profile | Browser session is in-memory only; cookies/profile are not persisted across restarts. (T07-6 deferred capability.) | Low | `app/tools/browser_session.py:144-152` — `new_context()` with no `storage_state`/`user_data_dir` |

**Pre-existing issues confirmed NOT regressions (out of scope for Part A fixes):**
- `delete_file` not registered (G9 in T07-0 baseline) — `registry.py:217-220` shows it IS now registered; this was resolved.
- `Verifier.verify` IA-04 strictness (G11 in T07-0) — `verifier.py:42-50` unchanged; pre-existing, out of scope.
- `test_experience_engine.py` single pre-existing failure — confirmed on clean tree, not a T07 regression.

---

## 4. Test Coverage Map

| Test file | Module(s) covered | Count | Result | Type |
|---|---|---|---|---|
| `tests/test_t071_routing.py` | `app/core/assistant.py` routing, `request_understanding.py` | 13 | PASS | Unit/mocked |
| `tests/test_t072_unified_llm_interface.py` | `app/llm/client.py`, `llm/online_client.py`, contracts | 21 | PASS | Unit/mocked |
| `tests/test_t073_universal_tool_ecosystem.py` | `app/tools/base.py`, `orchestrator.py`, `registry.py`, `permissions.py` | 41 | PASS | Unit/mocked |
| `tests/test_t075_agent_skill_infrastructure.py` | `app/agents/agent.py` | 14 | PASS | Unit/mocked |
| `tests/test_t076_browser_live_verification.py` | `app/tools/browser_adapter.py`, `browser_session.py` through shared pipeline | 17 | PASS | 4 unit + 13 live integration |
| `tests/test_agent_orchestration.py` | `ExecutionEngine`, `Planner`, `Verifier` | 6 | PASS | Unit/mocked |
| `tests/test_tool_authorization.py` | `PermissionManager` | 8 | PASS | Unit/mocked |
| `tests/test_tool_authorization_runnable.py` | `PermissionManager` | 8 | PASS | Unit/mocked |
| `tests/test_universal_tool_infrastructure.py` | Tool registry/orchestrator | 17 | PASS | Unit/mocked |
| `tests/test_conversational_memory_instructions.py` | Memory instruction handling | 8 | PASS | Unit/mocked |
| `tests/test_browser_automation.py` | CDP browser adapter (mocked) | — | PASS | Unit/mocked |
| `app/extensions/registry/tests/` | `ExtensionManager`, `SkillBuilder`, `CapabilityDiscoveryEngine` | 8 | PASS | Unit/mocked |

**Modules with NO dedicated test coverage:**
- `app/core/events.py` (EventBus) — no test file found
- `app/core/runtime_state.py` (RuntimeStateManager) — no test file found
- `app/core/orchestration_controller.py` — no test file found
- `app/core/lifecycle_models.py` — no test file found
- `app/planning/service.py` (PlanningService) — no test file found
- `app/memory/service.py` (MemoryService) — covered indirectly by `test_memory_*.py` but no dedicated T07 test
- `app/llm/model_manager.py` — covered by `test_model_registry.py`, `test_model_catalog.py` but no T07-specific telemetry test
- `app/llm/model_catalog.py` — `tests/test_model_catalog.py` exists
- `app/tools/browser_session.py` — covered by `test_t076_browser_live_verification.py` live tests
- `app/agents/verifier.py` — covered indirectly by `test_agent_orchestration.py`
- `app/agents/planner.py` — covered indirectly by `test_agent_orchestration.py`

---

## 5. Live Verification Status

| Capability | Live-tested? | Method | Evidence |
|---|---|---|---|
| Browser launch/close/navigate/inspect/fill/click/scroll/screenshot/tabs | Yes | Real headless Chromium + local HTTP test pages through `ToolRegistry → ToolOrchestrator → PermissionManager` | `tests/test_t076_browser_live_verification.py` — 13 live tests, 17 total passed |
| Prompt-injection resistance (hidden div not exposed) | Yes | Same live browser test | `test_prompt_injection_not_exposed` |
| Authorization blocks unauthorized browser action | Yes | Same live browser test | `test_authorization_blocks_unauthorized_browser_action` |
| BrowserAgent manifest / cannot bypass PermissionManager | Yes | Same live browser test | `test_browser_agent_manifest_uses_shared_tools`, `test_browser_agent_cannot_bypass_permission_manager` |
| Native tool-calling loop (Ollama) | No | No live Ollama endpoint in this environment | Mocked unit tests only |
| Planner/ExecutionEngine (LLM planning) | No | No live Ollama endpoint | Mocked unit tests only |
| Conversational routing (is_complex gate) | No | No live LLM | Mocked unit tests only |
| Cloud model discovery (Groq/Gemini) | No | No cloud credentials | Not testable here |
| CDP browser endpoint | No | No `VESPER_CDP_ENDPOINT` configured | Code exists, not live-tested here |

**Rule:** Never claim live verification when only mocks were used. All T07-6 live results are from real Chromium; everything else is mocked/unit.

---

## 6. Recommendations for Parts B–J

Preserve working architecture; make targeted changes only. No new architectural expansion. Do not modify unrelated working-tree changes.

### Part B — Conversational Intelligence
- Verify ordinary conversation routes direct (no Planner/agent/tool) — already tested in `test_t071_routing.py`.
- Verify simple desktop action → native tool call — already covered.
- Verify clarification for ambiguity — already covered.
- **No code change needed** unless Part A gaps surface a defect. G1 (telemetry) would add observability to routing decisions.

### Part C — Agent / Skill Lifecycle (target: Level 4 maturity, do not claim until implemented)
- **G3 (skill loader):** Build the on-demand skill loading infrastructure so `AgentManifest.allowed_skills` is consulted. `SkillBuilder` exists; a loader that reads skill manifests and injects skill content into agent context (bounded, on-demand) is the missing piece.
- **Skill maturity:** Current state is Level 1-2 (manifests exist, agents disabled by default). Level 4 (autonomous capability evolution) must not be claimed.
- **No new agent types** — proof agents (Research, Browser, System) already exist; do not expand the collection.

### Part D — Real Browser and Agentic Workflows
- Browser live workflows already pass (T07-6). No change needed.
- Agentic workflows through `Agent.execute()` + `ExecutionEngine` already exist; verify end-to-end with mocked LLM.

### Part E — Multi-Agent / Tool Integration
- Verify BrowserAgent + ResearchAgent can delegate sequentially through `Agent.delegate()` with bounded depth.
- Verify all tools flow through the single pipeline (already enforced).

### Part F — Memory / Learning Integration
- Verify memory-instruction routing is preserved (T-06) — already tested.
- Verify `process_user_memory` and `get_context` integration with `respond_stream` (assistant.py:376-380).
- **No learning system** — T-07 establishes telemetry only; threshold learning is a later milestone (plan §8.4).

### Part G — Security / Failure Recovery
- **G2 (confirmation persistence):** Consider persisting confirmations if cross-restart durability is needed. Not required by T-07; document as a known limit.
- Verify authorization blocks unauthorized actions (already tested via `test_t076` + `test_tool_authorization.py`).
- Verify blocked tools never exposed (`risk="blocked"`, `confirm_action`/`reject_action` excluded from schemas).
- Verify no LLM/extension self-grant: `confirm_action`/`reject_action` risk="blocked"; `ExtensionManager.activation_authorizer` required; agents cannot self-authorize.

### Part H — Performance Optimization
- **G1 (telemetry):** Add end-to-end tracing (request ID, call ID, authorization decision, duration, retry) — this is the highest-value performance/observability gap.
- **G6 (environment snapshot):** Measure whether `EnvironmentInventory.snapshot()` adds latency to non-general requests; consider caching or on-demand only.
- **G5 (CDP reconnection):** Document that Direct Playwright is primary; CDP fallback retains per-call overhead but is not on the critical path.
- Measure browser latency, CPU/RAM/VRAM, failure/retry/cancel behavior (T07-8 scope).
- No claims without measurement (plan §8.1).

### Part I — Acceptance Test Suite
- Add tests for modules with no coverage: `events.py`, `runtime_state.py`, `orchestration_controller.py`, `lifecycle_models.py`, `planning/service.py`.
- Add telemetry tests if G1 is addressed.
- Add skill loader tests if G3 is addressed.
- Keep live browser tests (T07-6) as the browser acceptance suite.
- Do not weaken authorization to make tests pass (directive rule).

### Part J — Final Acceptance Report
- Output: `docs/architecture/T07/T07-7_8_Final_Integration_Performance_Acceptance.md`
- Classify each capability: PASS / LIMITED / NOT VERIFIED / BLOCKED / DEFERRED.
- Label each as implemented / unit-tested / live-tested / partially verified / blocked / deferred.
- Never describe mocked tests as live model verification.
- Update main T07 plan only after acceptance.

---

## 7. Execution Order Confirmation

Per the T07-7/8 directive, Part A (integration audit) is complete. **No production code changes have been made.** The next step per execution order is Part B (conversational intelligence verification), which can proceed using existing tested components without code changes unless a defect is surfaced.

---

## 8. Files Read During This Audit

`app/core/assistant.py`, `app/environment/request_understanding.py`, `app/llm/client.py`, `app/llm/model_manager.py`, `app/llm/model_catalog.py`, `llm/online_client.py`, `app/tools/base.py`, `app/tools/contracts.py`, `app/tools/registry.py`, `app/tools/orchestrator.py`, `app/tools/permissions.py`, `app/tools/browser_session.py`, `app/tools/browser_adapter.py`, `app/tools/browser_automation.py`, `app/tools/browser_tools.py`, `app/agents/agent.py`, `app/agents/planner.py`, `app/agents/execution_engine.py`, `app/agents/verifier.py`, `app/agents/plan_contracts.py`, `app/extensions/registry/manager.py`, `app/extensions/registry/skill_builder.py`, `app/extensions/registry/capability_engine.py`, `app/core/events.py`, `app/core/runtime_state.py`, `app/core/orchestration_controller.py`, `app/core/lifecycle_models.py`, `app/conversation/service.py`, `app/planning/service.py`, `app/memory/service.py`.
