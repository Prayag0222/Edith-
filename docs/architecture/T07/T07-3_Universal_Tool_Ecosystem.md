# VESPER T-07 — Phase T07-3: Universal Tool Ecosystem Hardening

**Status:** Complete  
**Phase:** T07-3  
**Date:** 18 December 2026

---

## 1. Previous architecture (investigation findings)

VESPER's tool ecosystem is built around a single shared boundary:

```
Model response → normalize_tool_call() → ToolCall
                                           → ToolOrchestrator.dispatch()
                                           → ToolOrchestrator.execute()
                                           → PermissionManager.decision()
                                           → handler (execution runtime)
                                           → ToolResult (call-ID correlated)
```

Components inspected (all confirmed present in code):

| Component | File | Responsibility |
|-----------|------|----------------|
| Tool contract | `app/tools/base.py` | `ToolSpec` (name, description, parameters, handler, domain, risk, keywords, output_schema, permissions, version, availability, timeout, payload bounds); `validate_schema`, `validate_value`; `ToolRegistry` with comprehensive `_validate_spec` |
| Execution boundary | `app/tools/orchestrator.py` | `ToolOrchestrator.execute()` — full pipeline (name → args → registry → availability → risk → permissions → invoke → timeout → output validation → size bound → event); `dispatch(ToolCall)` → `ToolResult` with call-ID correlation; `execute_plan()` sequential; `cancel(call_id)` |
| Authorization | `app/tools/permissions.py` | `PermissionManager.decision()` → allow/confirm/deny; `is_authorized()`; one-shot confirmation queue with TTL |
| Contracts | `app/tools/contracts.py` | `ToolCall`, `ToolResult` dataclasses |
| Provider normalization | `app/tools/provider_normalization.py` | Ollama/OpenAI/Gemini → `ToolCall`; malformed args → `{}`; missing name → denied |
| Structured fallback | `app/tools/structured_fallback.py` | Exact `{tool, arguments}` shape; authorized tool set check |
| Registration | `app/tools/registry.py` | ~50 tools registered across system/media/browser/writing/files/desktop/development domains |

Components that already satisfy T07-3 (no rebuild needed):

- Registration validation (`_validate_spec` rejects missing name/risk/domain/handler/parameters/output_schema, invalid timeouts, timed tools without cancellation event).
- Duplicate registration rejection (`register` raises on existing name).
- Risk classification enforced (`read_only`/`normal`/`confirm`/`blocked`; `blocked` never exposed or executed).
- Permission enforcement (`PermissionManager.decision`; model cannot self-confirm).
- Confirmation flow (one-shot queue, 30s TTL, in-memory).
- Timeout enforcement (max 300s, cooperative cancellation event required).
- Result bounding (max_output_bytes default 64 KiB, hard max 1 MiB; control characters stripped).
- Output validation against declared schema.
- Error propagation (denied/failed status with error_code; handler exceptions caught).
- Cancellation (`ToolOrchestrator.cancel(call_id)`).
- Duplicate call-ID protection within an active execution.
- Per-call `TOOL_EXECUTION` events on the core event bus.
- No automatic provider fallback (T07-2 preserved).
- Blocked-tool enforcement (`confirm_action`/`reject_action` risk="blocked", excluded from schemas).

### Confirmed gaps requiring changes

| # | Gap | Evidence |
|---|-----|----------|
| G4 | Five-schema exposure cap + literal domain-keyword filtering | `base.py:284` — `schemas()` capped at 5, filtered by literal domain keywords only |
| — | No controlled discovery | No mechanism to force-include a tool the model needs that wasn't matched by query |
| — | No relevance scoring | All matching tools treated equally; no ranking |
| G7 | No bounded concurrency | `orchestrator.py` `execute_plan()` was strictly sequential, halting on first failure |
| — | No `depends_on` on `ToolCall` | Contract lacked dependency declaration |

---

## 2. Tool contract decisions

**Preserved (no change):** `ToolSpec` fields (name, description, parameters, handler, domain, risk, keywords, output_schema, permissions, version, available, unavailable_reason, timeout_seconds, max_input_bytes, max_output_bytes). No new metadata fields added — equivalent fields already existed.

**Validation at registration** (already present, hardened where needed):
- Name: bounded identifier `[A-Za-z0-9_][A-Za-z0-9_.-]*`, max 128 chars, non-empty.
- Risk: must be one of `read_only`/`normal`/`confirm`/`blocked`.
- Description: required, non-empty, max 4096 chars.
- Version: required string, max 64 chars.
- Domain: must be in `TOOL_DOMAINS`.
- Permissions: named host-defined scopes, max 32, each max 128 chars.
- Parameters: valid JSON Schema subset, `type` must be `object`.
- Output schema: required, valid.
- Timeout: finite, positive, ≤ 300s; timed tools must accept `cancellation_event` or `cancel_event`.
- Payload bounds: 1 byte to 1 MiB for input/output limits.

Duplicate registration raises `ValueError`. `unregister(name)` returns bool.

**No new dependencies introduced.** All changes reuse existing dataclasses and the standard library (`threading`, `concurrent.futures`).

---

## 3. Registration and validation

`ToolRegistry.register(spec)` → `self._validate_spec(spec)` → lock → duplicate check → store.

`ToolRegistry._validate_spec` performs all checks listed above. `add(spec)` is an alias for `register(spec)`.

`set_available(name, available, reason)` toggles availability and records an `unavailable_reason` (max 300 chars). Unavailable and blocked tools are never exposed in `schemas()` or `authorized_schemas()`.

Tests added: `test_registration_requires_valid_name_and_description`, `test_registration_rejects_missing_risk`, `test_registration_rejects_unknown_domain`, `test_registration_validates_parameters_schema`, `test_registration_rejects_output_schema_none`, `test_registration_rejects_invalid_timeout`, `test_registration_rejects_timed_tool_without_cancellation_event`, `test_duplicate_registration_rejected`, `test_unregister_then_reregister_allowed`, `test_schema_has_required_function_fields`, `test_descriptor_includes_risk_and_availability`.

---

## 4. Discovery and exposure

### 4.1 Relevance-based schema exposure (replaces the five-schema cap)

`ToolRegistry.schemas(query="", *, limit=None, include=None)`:

- Default `limit` is now `DEFAULT_SCHEMA_LIMIT = 8` (was hard-coded 5). `None` means no cap.
- Relevance scoring via `_relevance_score()`:
  - Keyword overlap against the query is the **dominant** signal (5.0 per matching keyword).
  - Domain match is a **secondary** signal, weighted by how many domain keywords appear in the query.
  - Domain alias bridging: `files` ↔ `filesystem`, `screen` ↔ `desktop`.
- No LLM call is involved in discovery.
- Blocked tools (`risk == "blocked"`) and unavailable tools are never exposed.
- When nothing scores above zero but a query exists, falls back to broad default domains (`system`, `browser`, `media`, `writing`, `filesystem`, `desktop`) — preserving prior behavior for vague input.
- Empty query returns all available non-blocked schemas (bounded by limit).

### 4.2 Controlled discovery

`include` parameter forces specific tool names into the result (respecting availability/block/authorization). Used when the model needs a capability not initially matched by the query. Wrapper: `ToolRegistry.discover_relevant(query, *, limit=None, include=None)`.

`ToolOrchestrator.authorized_schemas(query, *, limit=None, origin=..., include=None)` passes `include` through to the registry, then filters by `spec.available`, `spec.risk != "blocked"`, and `permissions.is_authorized(spec, origin=origin)`.

`app/tools/registry.py` `get_tool_schemas()` / `get_tools()` accept `include` and forward it.

### 4.3 Capability-aware exposure

The registry itself does not consult `ModelCatalog` (discovery is cheap and model-agnostic). The caller decides exposure using `ModelCatalog.get_capabilities(key).verified["tool_calling"]` / `advertised["tool_calling"]`. This preserves the T07-2 distinction between advertised and verified capabilities without adding a discovery-time LLM classification step.

Tests added: `test_discovery_exposes_relevant_tools_not_every_tool`, `test_empty_query_returns_available_tools_bounded`, `test_blocked_tools_never_exposed_in_discovery`, `test_unavailable_tools_not_exposed`, `test_controlled_include_force_includes_tool`, `test_authorized_schemas_excludes_blocked_and_unauthorized`, `test_discovery_respects_model_tool_calling_capability`.

Pre-existing test `test_browser_search_request_schemas_include_generic_cdp_tools` still passes (keyword signal now dominates so the four CDP browser tools rank in the top 5 for "Open YouTube and search for a tutorial").

---

## 5. Authorization and execution

**Single pipeline preserved:** `ToolRegistry → ToolOrchestrator → PermissionManager → Execution Runtime`. The LLM never authorizes itself or bypasses permission.

`ToolOrchestrator.execute(name, arguments, *, call_id, provider, origin)`:
1. Validates tool name; pops caller-supplied `confirmed` (host-injected marker only).
2. Registry lookup; unavailable → denied; blocked → denied.
3. Argument size check vs `spec.max_input_bytes`; `spec.validate_arguments(args)`.
4. `PermissionManager.decision(spec, args, origin=origin)` → allow / confirm / deny.
5. `confirm` → one-shot confirmation queue (30s TTL) → `confirmation_required`.
6. `allow` → `_invoke(spec, args, call_id)` — handler runs in daemon thread with optional `cancellation_event`/`cancel_event`; timeout enforced (max `spec.timeout_seconds` ≤ 300s); output cleaned (control chars removed), validated against `output_schema`, size-bounded vs `max_output_bytes`.
7. Publishes `TOOL_EXECUTION` event with call ID, tool name, provider, authorization decision, duration, risk.

`ToolOrchestrator.dispatch(call, *, origin)` → `ToolResult` with `call_id` correlation, `error_code`, `status`, `execution_duration`, `metadata` (provider, confirmation_id, confirmation_command). Malformed/normalization-error calls denied at dispatch without execution.

Tests added: `test_malformed_arguments_rejected`, `test_unknown_tool_denied`, `test_provider_normalization_malformed_args_do_not_execute`, `test_permission_missing_denies_execution`, `test_confirmation_required_then_execute`, `test_confirmation_cannot_be_reused`, `test_duplicate_call_ids_not_active_concurrently`, `test_output_too_large_rejected`, `test_control_characters_removed_from_output`, `test_handler_failure_propagates_as_denied`, `test_structured_fallback_rejects_unauthorized_tool`, `test_timeout_is_cooperative`, `test_cancellation_by_call_id`, `test_cancel_missing_call_id_returns_false`, `test_normal_tool_cannot_confirm_itself`.

---

## 6. Concurrency decisions

**Implemented:** bounded concurrency via `ToolOrchestrator.execute_plan(tool_calls, *, origin, max_concurrent=None)`.

- Default (`max_concurrent=None` or `≤ 1`): legacy sequential behavior — halt on first failure, preserving all existing callers (`test_agent_orchestration`, `test_universal_tool_infrastructure`).
- `max_concurrent > 1`: DAG-aware bounded concurrency using `ThreadPoolExecutor`:
  - Independent read-only operations execute concurrently (bounded by `max_concurrent`).
  - Dependent operations preserve ordering via `ToolCall.depends_on` (a call waits for its dependency call IDs to complete).
  - If any dependency fails, dependents are skipped with `status="not_executed"`, `error_code="dependency_failed"`.
  - Confirmation-required operations are not treated as successful execution; downstream dependents wait.
  - Unresolved dependencies (cycle or missing call ID) fail closed with `error_code="unresolved_dependency"`.
  - Call-ID/result correlation preserved through `ToolResult` aligned with input order.
  - Cancellation and per-call timeouts respected (each dispatch is independent).
  - Duplicate side effects not replayed here (dedup remains at the OllamaClient batch level by `(name, sorted-JSON args)`).

`MAX_CONCURRENT_CALLS = 4` (constant, bounded between 1 and 8).

`ToolCall` gained `depends_on: tuple[str, ...]` and `with_dependency(*ids)` helper.

**Not parallelized merely for theoretical speed:** default remains sequential; opt-in via `max_concurrent`.

**Measurement:** 8 handlers × 50ms sleep — sequential 404.65 ms, concurrent (max_concurrent=4) 102.56 ms, ~3.95× speedup. Schema construction + discovery: ~0.47 ms for 100+ registered tools with limit=8. Registration+validation of 100 specs: ~2.9 ms.

Tests added: `test_concurrent_independent_calls_run_together`, `test_depends_on_preserves_ordering`, `test_dependent_call_skipped_when_dependency_fails`, `test_concurrency_default_is_sequential_halt`, `test_unresolved_dependency_fails_closed`, `test_max_concurrent_constant_is_sensible`, `test_duplicate_call_ids_not_active_concurrently`.

---

## 7. Performance measurements (Phase 6)

All measurements are automated/local (no live model endpoint):

| Metric | Result |
|--------|--------|
| Registration + validation (100 specs) | ~2.9 ms |
| Schema construction + discovery (query, limit=8) | ~0.47 ms |
| Authorized schemas (with permission filter) | ~0.48 ms |
| Schemas exposed per query | 8 (DEFAULT_SCHEMA_LIMIT, was hard-coded 5) |
| Concurrent execution (8 handlers × 50ms, max_concurrent=4) | ~103 ms vs ~405 ms sequential (~3.95×) |
| Timeout enforcement | cooperative, max 300s |
| Output bounding | 64 KiB default, 1 MiB hard max |

No schemas are rebuilt unnecessarily (spec.schema() deep-copies parameters; result serialization is single-pass). No repeated capability discovery during normal requests (ModelCatalog discovery cached 60s, probes 5s — pre-existing from T07-2).

---

## 8. Files created and modified

### Created
- `tests/test_t073_universal_tool_ecosystem.py` — 41 tests covering all T07-3 requirements.

### Modified
- `app/tools/base.py` — `_DOMAIN_WORDS` + `_DEFAULT_FALLBACK_DOMAINS` module constants; `DEFAULT_SCHEMA_LIMIT = 8`; `_relevance_score()`; `schemas()` rewritten with relevance scoring + `limit`/`include` params (replaces hard 5-cap); `discover_relevant()` wrapper.
- `app/tools/contracts.py` — `ToolCall.depends_on` field + `with_dependency()` helper; `replace` import.
- `app/tools/orchestrator.py` — `Iterable` import; `MAX_CONCURRENT_CALLS = 4`; `authorized_schemas()` passes `include` through; `execute_plan()` rewritten with DAG-aware bounded concurrency (legacy sequential default preserved).
- `app/tools/registry.py` — `Iterable` import; `get_tool_schemas()`/`get_tools()` accept `include` param.

### Documentation
- `docs/architecture/T07/T07-3_Universal_Tool_Ecosystem.md` (this file).

No other production files modified. Voice/STT/TTS untouched. Dynamic Model Catalog working-tree modifications untouched.

---

## 9. Tests and exact results

Run: `pytest tests/test_t073_universal_tool_ecosystem.py tests/test_t071_routing.py tests/test_t072_unified_llm_interface.py tests/test_universal_tool_infrastructure.py tests/test_tool_authorization.py tests/test_tool_authorization_runnable.py tests/test_agent_orchestration.py tests/test_conversational_memory_instructions.py`

| Test file | Tests | Result |
|-----------|-------|--------|
| `tests/test_t073_universal_tool_ecosystem.py` | 41 | PASS |
| `tests/test_t071_routing.py` | 13 | PASS |
| `tests/test_t072_unified_llm_interface.py` | 21 | PASS |
| `tests/test_universal_tool_infrastructure.py` | 17 | PASS |
| `tests/test_tool_authorization.py` | 8 | PASS |
| `tests/test_tool_authorization_runnable.py` | 8 | PASS |
| `tests/test_agent_orchestration.py` | 6 | PASS |
| `tests/test_conversational_memory_instructions.py` | 8 | PASS |
| **Total** | **122** | **PASS** |

Broader regression (browser, desktop, app_discovery, system_tools, argument_validation, provider_adapters, provider_conversions, local_interactive_authorization, model_registry, model_catalog): 88 additional tests PASS.

Grand total across the T07 regression set: **210 passed**.

### Live verification status
- No live Ollama endpoint reachable → native tool-call loop not end-to-end live-tested.
- No cloud credentials → Groq/Gemini not live-tested.
- No `VESPER_CDP_ENDPOINT` → browser automation not live-tested.
- All results above are automated (mocked) test results, not live-model verification.

All tests are mocked/unit tests; none were weakened to obtain passing results.

---

## 10. Remaining limitations

- Confirmation state remains in-memory only (`PermissionManager._pending`, 30s TTL) — pre-existing, out of scope for T07-3.
- Concurrency is opt-in (`max_concurrent`); default remains sequential halt-on-first-failure to preserve existing callers.
- Discovery does not consult `ModelCatalog` verified capabilities automatically; the caller decides exposure (preserves T07-2 advertised/verified distinction without adding a discovery-time LLM classification step).
- No persistence of confirmations across restarts (pre-existing operational limit).
- Live verification against Ollama/cloud/browser endpoint was not possible in this environment.

---

## 11. T07-3 acceptance assessment

| Criterion (plan §9 / §10) | Status |
|---------------------------|--------|
| Tools register without assistant routing edits | Satisfied |
| Invalid schemas fail clearly at registration | Satisfied (tested) |
| Duplicate registrations rejected | Satisfied (tested) |
| Every call uses PermissionManager | Satisfied (pre-existing, regression-tested) |
| Approvals cannot be bypassed | Satisfied (confirm_action/reject_action blocked; model cannot self-confirm) |
| Independent calls correlate via call ID | Satisfied (ToolCall/ToolResult contract) |
| Dependent/conflicting calls remain ordered | Satisfied (depends_on + execute_plan waves) |
| Failure/timeout/cancel/duplicate tests pass | Satisfied (tested) |
| Overhead measured | Satisfied (~0.47 ms discovery; ~2.9 ms registration; ~3.95× concurrency) |
| One registry, one authorized execution pipeline | Satisfied (preserved) |
| Blocked tools never exposed as executable | Satisfied (tested) |
| T07-1 routing (is_complex) preserved | Satisfied (regression tests pass) |
| T07-2 unified LLM interface preserved | Satisfied (regression tests pass) |
| No voice/STT/TTS changes | Satisfied |
| No unrelated working-tree changes touched | Satisfied |

**T07-3 acceptance criteria are satisfied.** Stop after T07-3. Do not begin T07-4.
