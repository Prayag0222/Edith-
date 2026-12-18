# VESPER T-07 — Phase T07-0: Repository Baseline and Architecture Mapping

**Status:** Investigation only. No application code modified.  
**Source of truth:** repository files at `d:\Edith` (branch `dev`, commit `50536fb`) and `docs/architecture/VESPER_T07_Intelligent_Tool_Ecosystem_Plan.md` (the T-07 plan).  
**Confidence model:** each finding is tagged `[CONFIRMED]` (verified in code), `[ASSUMPTION]`, or `[UNVERIFIED]` (could not be validated live in this environment).

---

## 1. Actual architecture and request-to-tool execution flow

There are three runtime paths from user input to a result. The **unified LLM interface** is `OllamaClient` (`app/llm/client.py`), the **shared tool boundary** is `ToolRegistry` + `ToolOrchestrator` + `PermissionManager` (`app/tools/`), and **complex-task planning** is `Planner` + `ExecutionEngine` + `Verifier` (`app/agents/`).

### Path A — Direct LLM response (ordinary conversation)
`VesperAssistant.respond_stream()` (`app/core/assistant.py:194`):

1. `execution_engine.handle_confirmation(user_input)` — intercepts `confirm|reject|approve|yes|no|cancel [<critical>] <token>` (assistant.py:206-210). If a pending confirmation matches, it is consumed/dispatched and the assistant returns immediately.
2. `resume task <id>` regex (assistant.py:211-220) → `ExecutionEngine.resume(...)`.
3. `request_understanding_service.understand(user_input, llm)` (`app/environment/request_understanding.py:58`) — asks the LLM to parse intent into `goal, steps, dependencies, ambiguous, clarification_question, is_memory_instruction, memory_content, context_kind`. Short requests (< 9 words, no complex/memory keywords) skip the LLM and return a fallback understanding with `goal = raw` (request_understanding.py:63-64).
4. `orchestration_controller.start_task(user_input)` → status `RUNNING` (app/core/orchestration_controller.py:18).
5. Memory-instruction branch: if `is_memory_instruction and memory_content`, store via `_process_memory_instruction` and return "Got it. I'll remember that." (assistant.py:257-271). This preserves T-06 behavior.
6. `action_request` = regex match on `understanding.goal` (assistant.py:277-280) **AND** `len(understanding.steps) > 2`.
7. Otherwise: direct `llm.generate_stream(messages, memory_context=..., environment_context=..., task="response")` (assistant.py:303-319), streaming text chunks to the caller. No tools, no Planner, no agent.

### Path B — Simple actions (native multi-turn tool-calling loop)
Inside `OllamaClient._generate_stream()` (`app/llm/client.py:303`):

1. `orchestrator.fast_route(latest_user_query)` (`app/tools/orchestrator.py:281`) — deterministic hard-coded patterns:
   - `open ... notepad` → `open_application(app_name="notepad")`
   - `create ... youtube.txt` → `create_file(path="YouTube.txt")`
   - `confirm|reject ... <id>` / `confirm critical <id>` → confirmation manager
   - `volume|mute`, `brightness`, `on my screen`, `open|launch|play` → fixed "Done." / screen-text responses (client.py:383-398)
   - blocked-tool keyword match → execute blocked tool (denied)
   - otherwise `{"status": "unhandled"}` → continue to LLM.
   `[CONFIRMED]` — fast_route is not generic; it recognizes only a handful of commands and app names (TOOLS_CALLING_ARCHITECTURE.md §3A).
2. `get_tool_schemas(latest_user_query)` → `ToolRegistry.schemas(query)` (`app/tools/base.py:284`): domain keyword-filtering (`system`, `browser`, `media`, `writing`, `filesystem`, `desktop`, ...), then if > 5 specs match, score by keyword substring overlap and return top 5. Empty/unmatched query defaults to six local domains. `[CONFIRMED]`
3. POST to `<OLLAMA_BASE_URL>/api/chat` with `stream: true`, selected `tools`, `options.num_ctx = 2048`, `temperature = 0.72`. `[CONFIRMED]` (client.py:511-521)
4. Stream `message.tool_calls`, assembled by index; fragmented name/argument fragments concatenated; string arguments JSON-decoded, malformed → `{}`. `[CONFIRMED]` (client.py:567-588)
5. `normalize_tool_call(raw, "ollama", index)` → `ToolCall(call_id, tool_name, arguments, provider, metadata)` (`app/tools/provider_normalization.py:12`). Accepts Ollama/OpenAI-compatible/Gemini shapes. Malformed → denied `ToolCall` with `normalization_error`.
6. Duplicate-call dedup within a batch by `call_key = (name, sorted-JSON arguments)`; prior result reused with a new call_id (no side-effect replay). `[CONFIRMED]` (client.py:625-631)
7. `open_application` for Chrome skipped if a browser call (`google_search`, `play_youtube`, `search_youtube`, `open_url`, `open_website`) is also in the batch. `[CONFIRMED]` (client.py:632-640)
8. `orchestrator.dispatch(tool_call, origin="local_interactive")` → `ToolOrchestrator.execute()` (`app/tools/orchestrator.py:55`):
   - validate name/args, availability, risk classification (`read_only`/`normal`/`confirm`/`blocked`)
   - `PermissionManager.decision(spec, args, origin)` → `allow` / `confirm` / `deny` (`app/tools/permissions.py:77`)
   - `confirm` → `permissions.queue(...)` (one-shot ID, 30s TTL, in-memory) → returns `confirmation_required`
   - `allow` → `_invoke(spec, args, call_id)` — handler runs in a daemon thread; optional `cancellation_event`/`cancel_event` for cooperative timeout (max 300s); output validated against declared schema, size-bounded (64 KiB default, 1 MiB hard max), control characters cleaned (`app/tools/base.py:197-239`)
   - publishes one `TOOL_EXECUTION` event per call on the core event bus (orchestrator.py:252)
9. Each result appended as a `role: "tool"` message; one follow-up stream is sent **without** a `tools` field (client.py:661-664). The model summarizes truthfully. `[CONFIRMED]`
10. Max 5 tool-call rounds; beyond that, "I completed the authorized tool-call limit..." (client.py:662-664).

### Path C — Complex tasks (Planner / ExecutionEngine)
Triggered in `VesperAssistant.respond_stream()` at assistant.py:284: `if action_request and len(understanding.steps) > 2:` → `ExecutionEngine.run(understanding.goal, llm=llm, context=environment_context, task=task)`.

`ExecutionEngine.run()` (`app/agents/execution_engine.py:36`):
1. `Planner.plan(objective, feedback, context, executor, llm)` (`app/agents/planner.py:19`): asks the LLM for a JSON plan (goal, steps, success_criteria), max 12 steps, each step with `id, description, tool, arguments, depends_on, condition, verification, retry_safe`. Returns `None` if the LLM lacks `generate_for_task` or returns invalid JSON — graceful degradation. `[CONFIRMED]`
2. `planning_service.create_execution_checkpoint(...)` (`app/planning/service.py`) — persisted checkpoint per task.
3. `_execute_plan` → topological ordering preserving planner order → `_continue`.
4. Per step: `resolve_references(step.arguments, outputs)`; auth check (`spec.available`, not `blocked`, `permissions.is_authorized`); side-effecting steps require a `step.verification` read-only check; execute via `executor.execute(step.tool_name, arguments, provider="agent_execution")`.
5. `Verifier.verify_step(step, action, executor)` (`app/agents/verifier.py:12`): for non-read-only steps, runs an independent read-only verification tool and asserts `equals`/`not_equals`/`contains`/`exists`/`truthy`. Model-authored success text is explicitly not evidence (verifier.py docstring).
6. `confirmation_required` → pause: store full continuation in `self._pending[token]`, set status `AWAITING_AUTHORIZATION`, return. Resumed later via `handle_confirmation`. `[CONFIRMED]`
7. Replan up to 2 times (`max_replans`) on verification failure; then `_finish(...)` with `partially_completed`/`failed`.

### Shared infrastructure
- `ModelManager` (`app/llm/model_manager.py`): explicit model switching, **no automatic fallback** (model_manager.py:15-16 docstring). Probes Ollama (`/api_tags`), Groq/Gemini (`/models` listing). Caches discovery 60s, probes 5s.
- `ModelCatalog` (`app/llm/model_catalog.py`): `advertised` vs `verified` capability dicts (`tool_calling`, `structured_output`, `reasoning`, `coding`, `vision`). `verify_capability()` actually probes a model (ollama native tool call; groq/gemini via `OnlineLLMClient`).
- `RuntimeStateManager` (`app/core/runtime_state.py`): single active/previous model, inventory, provider health; `metadata_source` and `supports_streaming` fields added in the working tree (uncommitted).
- `ConversationService` (`app/conversation/service.py`): per-session message list (max 20), memory-service persistence, background-worker option.
- `EventBus` (`app/core/events.py`): task lifecycle and tool-execution events.

---

## 2. Existing components that already satisfy T-07

| T-07 requirement | Existing component | Evidence | Confidence |
|---|---|---|---|
| One shared tool registry + one execution pipeline | `ToolRegistry` / `ToolOrchestrator` / `PermissionManager` | `app/tools/base.py`, `orchestrator.py`, `permissions.py`; single shared `registry`/`orchestrator` in `registry.py:22,383` | [CONFIRMED] |
| Native function calling as default | `OllamaClient._generate_stream` tool loop | `app/llm/client.py:303-667` | [CONFIRMED] |
| Planner/ExecutionEngine for complex tasks | `Planner`, `ExecutionEngine`, `Verifier` | `app/agents/planner.py`, `execution_engine.py`, `verifier.py` | [CONFIRMED] |
| Native/ReAct/CodeAct as strategies over one ecosystem | Native implemented; ReAct/CodeAct absent (optional/deferred per plan §4.4) | codebase has native only | [CONFIRMED] (native), [CONFIRMED] (ReAct/CodeAct absent) |
| Dynamic Model Catalog w/ advertised vs verified | `ModelCatalog`, `ModelDescriptor`, `verify_capability` | `app/llm/model_catalog.py`, `model_manager.py:293-333` | [CONFIRMED] |
| No automatic provider fallback | `ModelManager` | `app/llm/model_manager.py:15-16` docstring | [CONFIRMED] |
| Conversational routing (conversation / action / memory) | `VesperAssistant.respond_stream` + `RequestUnderstandingService` | `app/core/assistant.py:194`, `app/environment/request_understanding.py` | [CONFIRMED] |
| Confirmation / approval gates | `PermissionManager.queue/confirm/reject`, `confirm_action`/`reject_action` blocked | `app/tools/permissions.py`, `registry.py:391-406` | [CONFIRMED] |
| Tool result tracing / event emission | `ToolOrchestrator._publish` on `event_bus` | `app/tools/orchestrator.py:252-279` | [CONFIRMED] |
| Structured JSON fallback for non-native models | `dispatch_structured_fallback` | `app/tools/structured_fallback.py` | [CONFIRMED] |
| Cooperative cancellation + bounded timeouts | `ToolSpec.timeout_seconds`, `cancellation_event`/`cancel_event` | `app/tools/base.py:154,230-235`, `orchestrator.py:192-221` | [CONFIRMED] |
| Browser automation via CDP | `browser_automation.py` (Playwright `connect_over_cdp`) | `app/tools/browser_automation.py` | [CONFIRMED] (code exists; live endpoint not present here) |
| Memory-instruction handling / one-shot consume | `_process_memory_instruction`, `_consume_instruction` | `app/core/assistant.py:87-192` | [CONFIRMED] |
| Protected Core / extension boundary | `ExtensionRegistry`, `CapabilityEngine` | `app/extensions/registry/manager.py`, `capability_engine.py` | [CONFIRMED] (boundary exists; extension-provided tools not auto-exposed per universal-tool-infrastructure.md §3) |

---

## 3. Confirmed gaps and defects

### G1 — Step-count Planner gate (CONFIRMED defect)
`respond_stream` routes to `ExecutionEngine` only when `action_request and len(understanding.steps) > 2` (assistant.py:284). This is exactly what T-07 §3.2 forbids: inferring complexity from "generated step count." A simple 3-step action (e.g. "open Notepad, create a file, type text") is forced through Planner; a genuinely complex 2-step request goes to the native loop. **Must be repaired in T07-1.**

### G2 — Regex/word-count action detection (CONFIRMED)
`action_request` is a keyword regex over `understanding.goal` plus a step-count test (assistant.py:277-280). T-07 §5.2 says do not let regex lists or word count become the primary semantic classifier, and avoid redundant inference calls. The `understand()` LLM call already happens for most requests; the regex layer is redundant and imprecise.

### G3 — Browser adapter is CDP-dependent and not self-launching (CONFIRMED)
`browser_automation.is_configured()` requires both `VESPER_CDP_ENDPOINT` (validated loopback `http://host:port/`, `_endpoint()` at browser_automation.py:12-24) **and** Playwright installed. Each tool call (`_session()` at browser_automation.py:36) starts a Playwright manager, connects over CDP, operates on existing pages/tabs, then stops the manager. There is **no persistent CDP session**, no browser launch, no screenshot/vision in the CDP path, no accessibility tree — only `innerText` (8000-char cap) and heuristic semantic locators. `browser_tools.py` (`webbrowser`/`pyautogui`) opens Chrome but produces no LLM-observable page state. Live verification against a running CDP endpoint was **not possible** in this environment.

### G4 — Schema exposure capped at 5 and keyword-only (CONFIRMED)
`ToolRegistry.schemas()` returns at most 5 schemas and filters by literal domain keywords (base.py:284-322). Relevant tools can be omitted; there is no capability- or allowlist-based discovery from `ModelCatalog`, and no "controlled discovery" when a needed capability is not initially exposed (T-07 §5.4).

### G5 — No agent manifest / AgentManager / specialist agents (CONFIRMED absence)
No `AgentManager`, no agent manifest/registry, no specialist worker infrastructure. Proof agents (Research, Browser, System/Computer) from T-07 §6.3 do not exist. Extension registry exists but extension-provided Python handlers are **not** auto-exposed as tools (universal-tool-infrastructure.md §3).

### G6 — No on-demand skill loading (CONFIRMED absence)
Skills are mentioned in docs but there is no skill metadata/loader; no on-demand skill injection (T-07 §4.2 says load on demand, do not inject every skill into every prompt).

### G7 — No parallel execution of independent calls (CONFIRMED)
Native loop executes one batch sequentially; `ExecutionEngine.execute_plan` halts at the first failed/confirmation step (orchestrator.py:113-129). No bounded concurrency for independent operations (T-07 §5.6).

### G8 — Confirmation state is in-memory only (CONFIRMED)
`PermissionManager._pending` is a dict with a 30s default TTL; expired/consumed IDs are gone (permissions.py:301-343). No persistence across restarts (T-07 does not require this, but it's a operational limit worth noting).

### G9 — `delete_file` not registered; file deletion unavailable via tools (CONFIRMED)
`delete_file` helper exists (`app/tools/filesystem/deletion.py`) but is not registered in `registry.py`; direct calls are hard-blocked (TOOLS_CALLING_ARCHITECTURE.md §5). Consistent with T-07 caution, but a functional gap if deletion is needed.

### G10 — No prompt-injection countermeasures in browser flow (CONFIRMED gap)
`inspect_interactive_elements` marks results `"untrusted_page_data": True`, but there is no explicit instruction-boundary or prompt-injection defense in the tool loop (T-07 §7.5 requires page instructions cannot override user intent/system policy). Credentials/cookies are not explicitly excluded from model context beyond general guidance.

### G11 — Planner `verify` helper is overly strict (CONFIRMED)
`Verifier.verify` (IA-04 compat, verifier.py:42) passes only if **all** results are successful `read_only` calls — it fails for any side-effecting success, so it is not a general verification gate.

### G12 — No per-request telemetry beyond one PERF log line (CONFIRMED gap)
`OllamaClient.generate_stream` logs one `[PERF]` line (client.py:292-299). T-07 §8.1/§8.3 requires request IDs, agent IDs, call IDs, authorization decisions, durations, retries — not yet instrumented end-to-end.

### A1 — Cloud live discovery unverified (ASSUMPTION / UNVERIFIED)
T-07 plan says cloud model discovery was "mock-tested but not live-verified." No cloud credentials are present in this environment, so Groq/Gemini reachability and tool-calling verification could not be tested here.

### A2 — `verify_capability` is opt-in/manual (ASSUMPTION)
Model capability verification (`ModelManager.verify_capability`) is not invoked automatically during normal routing; it is an explicit operation. Whether it's called in production paths is unverified in this session.

### U1 — Live Ollama not running in this environment (UNVERIFIED)
No Ollama endpoint was reachable here, so the native tool-calling loop, Planner LLM planning, and browser CDP could not be exercised end-to-end against live models.

---

## 4. Previous milestone functionality that must be preserved

Per the T-07 plan §2 and §13, these must not be regressed:

- **T-01** architecture decisions (one main brain, native tool calling default, ReAct optional, CodeAct sandboxed).
- **T-02** authorization & security: `PermissionManager`, confirmation gates, blocked-tool enforcement, model cannot self-confirm (`confirm_action`/`reject_action` blocked and excluded from schemas).
- **T-03** Windows/Desktop/Filesystem: `system_tools`, `desktop_interaction`, `windows_uia`, `file_tools`, `screen_tools`, `media_tools`, application discovery/inventory.
- **T-04** Agent Workflows: `Planner`/`ExecutionEngine`/`Verifier` bounded single-agent workflows, checkpoints, resume, confirmation pauses.
- **T-05/T-06** Memory: conversational memory instructions, one-shot consume, structured memory, `process_user_memory` (do not alter routing for memory instructions).
- **Dynamic Model Catalog**: `ModelCatalog` advertised/verified capabilities, `ModelDescriptor` metadata, `metadata_source`/`supports_streaming` (in working tree).
- **Native tool calling**: Ollama `tool_calls` loop, normalization, duplicate protection, result reinjection, 5-round bound.
- **No automatic fallback**: explicit provider switching only; failures reported, never silently switched.
- **Voice**: explicitly out of scope for T-07 (plan §10); leave voice code untouched.

---

## 5. Browser technology assessment: existing CDP vs Playwright

### Existing implementation (CONFIRMED)
`app/tools/browser_automation.py` is a **CDP client** using Playwright's sync API:
- `is_configured()` → requires `VESPER_CDP_ENDPOINT` (loopback http only) + `playwright.sync_api` importable.
- `_session()` → `sync_playwright().start()` → `chromium.connect_over_cdp(endpoint)` → collect pages → **`manager.stop()` in `finally`**. Every tool call opens and tears down a Playwright connection.
- Tools: `list_tabs`, `read_page_text` (innerText, 8000 chars), `inspect_interactive_elements` (heuristic role/placeholder/css locators, `untrusted_page_data: True`), `navigate`, `scroll`, `interact` (click/fill/press_key/download with single-element locator resolution and post-action URL/title verification), `_save_download` (50 MiB cap, to `~/Downloads`).
- No launch, no persistent session, no screenshot, no accessibility tree, no vision, no multi-tab lifecycle beyond list/navigate on an existing tab index (0-29).

`app/tools/browser_tools.py` is a **separate, non-CDP path**: `webbrowser`/Chrome-launch + `pyautogui` hotkeys (Ctrl+T, Ctrl+W, Alt+Tab). It opens Chrome/search/YouTube but returns no page state to the LLM. This is a **duplicate automation stack** with no LLM observability.

### T-07 plan position (§7)
- Keep **Playwright as the likely low-level engine** unless benchmark evidence shows a materially better fit.
- Build a **thin VESPER browser adapter** over the existing `ToolRegistry`/`ToolOrchestrator`, exposing generic browser primitives.
- Preferred design: accessibility/semantic snapshots by default, stable element references with freshness checks, targeted text/DOM extraction, screenshots/vision only when needed, deterministic locator actions.
- **Retain CDP only where needed** for existing Chromium session connection or advanced Chromium features; avoid duplicate automation stacks.
- Do **not** install Playwright MCP just because it's popular; MCP remains future work unless separately approved.

### Candidates not adopted (from plan §7.2)
| Candidate | Position | Status in repo |
|---|---|---|
| Playwright library (direct) | Baseline | CDP wrapper exists; direct launch/session mgmt missing |
| Playwright MCP | Borrow patterns, don't adopt | Not installed |
| Playwright CLI | Study token-efficiency | Not installed |
| Stagehand | Strong optional semantic layer | Not installed; verify version/local-model quality |
| browser-use | Evaluate, not default | Not installed |
| BrowserGym/AgentLab | Evaluation ideas only | Not installed |

**Assessment:** The existing CDP code satisfies the *idea* of browser automation but fails T-07's operational requirements: no self-launch, no persistent authenticated session, no accessibility/DOM observations, no vision fallback, per-call reconnection overhead, and a duplicate `browser_tools.py` stack. The plan's recommendation (Playwright direct + thin adapter + a11y/DOM first) is sound. A Playwright benchmark against representative local tasks (T07-6) should decide the engine before any dependency is added.

---

## 6. Performance bottlenecks (supported by code)

| # | Bottleneck | Evidence | Severity |
|---|---|---|---|
| P1 | `EnvironmentInventory.snapshot()` can be heavy: `psutil.cpu_percent(interval=0.05)`, process enumeration (40), `EnumWindows` (60), PowerShell `Get-StartApps` (up to 300 packaged apps), `nvidia-smi` subprocess. Called whenever `context_kind != "general"` (assistant.py:275). | `app/environment/discovery.py:30-155`, `assistant.py:275` | High (adds latency to every non-general request) |
| P2 | `system_tools.get_system_status()` calls `psutil.cpu_percent(interval=0.2)` — a 200 ms blocking wait. | `app/tools/system_tools.py:35` | Medium |
| P3 | No cached stable schemas/model metadata: `get_tool_schemas` re-runs domain filtering + keyword sort every request; model capability metadata not cached beyond the 60s discovery cache. | `app/tools/base.py:284`, `model_manager.py:72-78` | Medium |
| P4 | Sequential tool execution; no bounded parallelism for independent calls. | `orchestrator.py:113-129`, client loop | Medium |
| P5 | Ollama loop re-sends full conversation + schemas each round; max 5 rounds; follow-up stream has no tools (one extra inference for summary). | `client.py:608-664` | Medium |
| P6 | `OllamaClient.generate_stream` holds `PriorityRequestLock` for the whole inference — serializes all inference. | `client.py:48-109, 269-278` | Medium |
| P7 | Browser: each CDP tool call starts + stops a Playwright manager (connection overhead per call). | `browser_automation.py:36-48` | Medium |
| P8 | No end-to-end telemetry (request ID, call ID, authorization decision, duration, retry) beyond a single `[PERF]` log line. | `client.py:292-299` | Medium |

No measurements were taken in this environment (no live Ollama, no browser endpoint), so all bottleneck claims are **code-supported, not measured** (T-07 §8.1: do not assume the bottleneck from anecdotes). T07-1/T07-8 should instrument and measure.

---

## 7. Prioritized implementation sequence (T07-1 onward)

Following the plan's phase order (§9), each phase depends on the previous one:

1. **T07-1 — Conversational routing and lightweight paths.** Repair the `len(steps) > 2` Planner gate (G1) and regex action detection (G2): ordinary conversation → direct LLM; simple actions → native tool loop; genuinely complex tasks → Planner/ExecutionEngine. Preserve T-06 memory-instruction routing and clarification for ambiguity. Avoid redundant classifier calls.
2. **T07-2 — Unified LLM interface and tool contract.** Normalize provider tool-call formats in adapters (already partially done via `normalize_tool_call`), preserve call IDs/result correlation, bound tool rounds, handle malformed args/missing tools/provider errors/timeouts/cancellation, no silent fallback or false capability claims.
3. **T07-3 — Universal tool ecosystem hardening.** Standardize schemas/result/error semantics, verify category/risk/permissions/side-effect metadata, validate tools at registration, add controlled capability-based discovery (replace/augment keyword-only 5-schema cap), keep one registry and one authorized pipeline, add bounded concurrency only if safe, return bounded structured results.
4. **T07-4 — Native, ReAct, CodeAct strategies.** Native stays primary. Add a strategy interface only if it removes real duplication. ReAct only for a demonstrated need; all ReAct actions through registered authorized tools. CodeAct evaluated separately — sandboxed or **deferred** if safe sandboxing is unavailable.
5. **T07-5 — Modular agent and skill infrastructure.** Agent manifest + registry + `AgentManager`; skill metadata + on-demand loading; bounded delegation + typed I/O; shared registry/orchestrator/permissions; context isolation and memory policy; timeout/cancellation budgets. Prove with Research Agent, Browser Agent, System/Computer Agent.
6. **T07-6 — Browser technology decision and automation.** Benchmark Playwright direct (launch, persistent session, a11y/DOM snapshots, vision fallback) vs the existing CDP wrapper; select one primary engine + thin VESPER adapter; expose generic browser primitives through the shared registry; integrate permissions/traces; no site-specific workflows, no duplicate MCP stack. Remove or subsume `browser_tools.py` pyautogui path.
7. **T07-7 — Integrated agentic workflows and regression.** Focused + regression tests for the 12 acceptance scenarios (plan §7.7); critical local-model live tests; browser live workflows; no authorization bypass; diff check clean; performance comparison documented.
8. **T07-8 — Final performance and acceptance review.** Measure routing, Planner/delegation rate, model calls, tool rounds, schema/context size, agent overhead, parallelism, browser latency, CPU/RAM/VRAM, failure/retry/cancel, security boundaries. Label each capability implemented/unit-tested/live-tested/partially verified/blocked/deferred.

---

## 8. Files likely to require modification (next phase)

**Core routing / LLM interface:**
- `app/core/assistant.py` — routing gate (G1/G2), memory-instruction placement, direct-vs-Planner decision.
- `app/llm/client.py` — unified contract, tool-loop bounds, error handling, telemetry hooks.
- `app/environment/request_understanding.py` — classifier refinement (avoid word-count/regex as primary).

**Tool ecosystem:**
- `app/tools/registry.py` — schema/domain/discovery (G4), capability-based exposure.
- `app/tools/orchestrator.py` — authorization, bounded concurrency (P4), result bounding, duplicate protection.
- `app/tools/permissions.py` — confirmation TTL/persistence (G8), approval policy.
- `app/tools/provider_normalization.py` — provider format normalization (already covers Ollama/OpenAI/Gemini).
- `app/tools/structured_fallback.py` — fallback path (keep, already central).

**Agents / planning:**
- `app/agents/planner.py` — step limits, schema exposure to Planner.
- `app/agents/execution_engine.py` — replay protection, parallel steps, resume semantics.
- `app/agents/verifier.py` — verification, IA-04 `verify` strictness (G11).

**Browser:**
- `app/tools/browser_automation.py` — adapter rework, persistent session, a11y/DOM, vision option.
- `app/tools/browser_tools.py` — remove/subsume the pyautogui duplicate stack.

**Model catalog:**
- `app/llm/model_catalog.py`, `app/llm/model_manager.py` — capability metadata, `verify_advertised_capabilities` wiring into routing (A2).

**New files (to create):**
- Agent manifest/registry + `AgentManager` (T07-5).
- Skill metadata + on-demand skill loader (T07-5).
- Thin browser adapter + generic browser tool specs (T07-6).
- Telemetry/trace instrumentation (T07-2/T07-8).

**Tests to add (per CLAUDE.md pre-write rule):** routing, tool-call loop, Planner gating, confirmation flow, browser adapter, orchestrator concurrency/authorization.

---

## How findings map to the required report items

1. **Actual architecture & flow** — Section 1 (Paths A/B/C, shared infrastructure).  
2. **Components satisfying T-07** — Section 2 (mapping table).  
3. **Confirmed gaps & defects** — Section 3 (G1–G12; A1/A2 assumptions; U1 unverified).  
4. **Previous milestone functionality to preserve** — Section 4.  
5. **Browser technology assessment (CDP vs Playwright)** — Section 5.  
6. **Performance bottlenecks** — Section 6 (code-supported, not measured).  
7. **Prioritized implementation sequence T07-1 onward** — Section 7.  
8. **Files likely to require modification** — Section 8.

---

## Confidence summary

- **[CONFIRMED]**: verified by reading the repository code (all file paths and line references above).  
- **[ASSUMPTION]**: reasonable inference from code structure; not directly tested.  
- **[UNVERIFIED]**: could not be validated live (no Ollama, no CDP endpoint, no cloud credentials in this environment).

No application code was modified during this baseline. The working tree contains unrelated pre-existing modifications to `app/core/runtime_state.py`, `app/llm/model_manager.py`, and `docs/architecture/model-registry.md` (Dynamic Model Catalog work from a prior session) which are out of scope for T07-0 and were not touched.