# VESPER T-07 — Phase T07-2: Unified LLM Interface and Tool-Calling Contract

**Status:** Complete  
**Phase:** T07-2  
**Date:** 18 December 2026

---

## 1. Existing architecture

VESPER has two LLM client implementations sharing one execution boundary (`ToolRegistry` → `ToolOrchestrator` → `PermissionManager` → handler):

| Client | File | Methods | Tool calling | Cancellation | Structured output |
|--------|------|---------|-------------|--------------|-------------------|
| `OllamaClient` | `app/llm/client.py` | `generate_stream`, `generate`, `generate_for_task`, `dispatch_tool_call_fallback` | Native via Ollama `tool_calls` | `PriorityRequestLock` serializes all inference | `response_format` → Ollama `format` param |
| `OnlineLLMClient` | `llm/online_client.py` | `generate_stream` only | Groq/Gemini via normalize + orchestrator dispatch | None | None |

Callers of `generate_for_task`/`generate_stream`: `MemoryExtractor` (memory_extraction), `FileOrganizationService` (file_organization), `Planner` (agent_planning), `RequestUnderstandingService` (request_understanding), `VesperAssistant.respond_stream` (response).

`ToolSpec`/`ToolOrchestrator`/`PermissionManager` provide the shared dispatch boundary with:
- `ToolCall(call_id, tool_name, arguments, provider, metadata)` contract
- `ToolResult(call_id, tool_name, success, output, error, execution_duration, status, error_code, metadata)`
- Risk levels: `read_only`, `normal`, `confirm`, `blocked`
- Cooperative cancellation (`cancellation_event`/`cancel_event`, max 300s)
- Input/output size bounds (64 KiB default, 1 MiB hard max)
- One-shot confirmation queue (30s TTL, in-memory)
- Per-call `TOOL_EXECUTION` events on the core event bus

### Problems identified

| # | Problem | Evidence |
|---|---------|----------|
| P1 | `OllamaClient.generate_for_task` did not forward `environment_context` or `response_format` to `generate_stream` | `client.py:703-715` before fix — only `messages, memory_context, task` passed |
| P2 | `OnlineLLMClient` had no `generate_for_task` — only `generate_stream` | `llm/online_client.py` — callers like `MemoryExtractor` only worked with `OllamaClient` |
| P3 | No structured output support — `verify_capability` for `structured_output` always returned `False` | `model_manager.py:316-319` |
| P4 | No cancellation support in `OnlineLLMClient` — unlike `ToolOrchestrator` which supports `cancellation_event`/`cancel_event` | `llm/online_client.py` — no cancellation checks |
| P5 | Tool-call normalization handled Ollama/Groq/Gemini shapes but no tests covered the full contract | `provider_normalization.py` — present but lightly tested |

### Contract inconsistencies addressed

1. **Generation**: `generate_for_task` now consistently forwards `memory_context`, `environment_context`, `response_format`, `task` to `generate_stream` for both Ollama and online providers.
2. **Tool calling**: `ToolCall`/`ToolResult` contract is shared across Ollama (native `tool_calls`), Groq/OpenAI-compatible, and Gemini (`functionCall`/`args`) via `normalize_tool_call`.
3. **Errors**: Provider HTTP errors surface as `RuntimeError` with status code; malformed JSON arguments become `{}` with `normalization_error` metadata; never silently executed.
4. **Timeout/cancellation**: `ToolSpec.timeout_seconds` (max 300s) with cooperative `cancellation_event`/`cancel_event` in `ToolOrchestrator`; `OnlineLLMClient.generate_stream` now accepts `cancellation_event` and checks it per SSE line and per tool call.

---

## 2. Unified contract design

The unified contract is built on existing abstractions — no new framework, no duplicate client:

### Generation

```python
# OllamaClient and OnlineLLMClient both support:
generate_stream(messages, memory_context="", *, task="response",
                environment_context="", response_format=None,
                cancellation_event=None)
generate_for_task(messages, task, memory_context="", *,
                  environment_context="", response_format=None) -> str
```

- `task`: `"response" | "request_understanding" | "memory_extraction" | "tool_call_fallback" | "agent_planning" | "file_organization"` — controls system prompt framing
- `memory_context`: injected as `AVAILABLE MEMORY CONTEXT` section in system prompt
- `environment_context`: injected as `ENVIRONMENT OBSERVATIONS` section
- `response_format`: passed as Ollama `format` param / Gemini `generationConfig.responseMimeType`
- `cancellation_event`: checked per SSE line and per tool-call round

### Tool calling

```
Model response → normalize_tool_call(raw, provider, index) → ToolCall
                                           → ToolOrchestrator.dispatch(call) → ToolResult
                                           → role:"tool" message → model follow-up
```

- `normalize_tool_call` accepts Ollama (`function`), OpenAI-compatible/Groq (`function`), Gemini (`functionCall`) shapes
- Fragmented streaming calls are concatenated by index before normalization
- Malformed JSON arguments → `{}`, `normalization_error` metadata, never executed
- Missing tool name → empty name, `tool_name_missing` metadata, denied at dispatch
- Call IDs preserved end-to-end; `ToolResult.call_id` matches `ToolCall.call_id`
- Duplicate call key `(name, sorted-JSON args)` within one model batch: prior result reused with distinct call ID (no side-effect replay) — handled in `OllamaClient._generate_stream`
- Five-round tool-call bound preserved (`client.py:609-664`)

### Errors

| Condition | Handling |
|-----------|----------|
| Auth / 401 / 403 | `RuntimeError(f"Online HTTP error {code}")` — no silent retry |
| Provider unreachable | `RuntimeError("Online request failed")` / `RuntimeError("Gemini request failed")` |
| Malformed response JSON | Skipped line / `RuntimeError` |
| Unsupported capability | `verify_capability` returns `False`; `record_verification` records in `ModelCatalog` |
| Timeout | `ToolOrchestrator` returns `{"status": "timeout", ...}` |
| Cancellation | `ToolOrchestrator.cancel(call_id)` sets event; handler checks it cooperatively |

Meaningful provider errors are never hidden behind generic exceptions — they propagate with status codes and types.

---

## 3. Provider compatibility

| Provider | Native tool calling | Structured output | Cancellation | Status |
|----------|--------------------|-------------------|--------------|--------|
| Ollama | Native `tool_calls` | `format` param via `response_format` | `PriorityRequestLock` + cooperative event | Supported |
| Groq (OpenAI-compatible) | `function` shape → `normalize_tool_call` | `response_format` → `response_format` payload | `cancellation_event` per line/call | Supported |
| Gemini | `functionCall`/`args` shape → `normalize_tool_call` | `responseMimeType` via `response_format` | `cancellation_event` per line/call | Supported |

Requirements met:
1. ✅ Provider-specific tool-call formats normalized to one `ToolCall` contract
2. ✅ Call IDs and result correlation preserved through `ToolResult`
3. ✅ Fragmented streaming tool calls concatenated by index
4. ✅ Malformed JSON arguments → `{}` with `normalization_error`
5. ✅ Advertised vs verified capabilities respected via `ModelCatalog.advertised`/`verified`
6. ✅ No unsupported capabilities claimed — `structured_output` defaults to `False` until verified
7. ✅ No silent provider/model switching — `provider` pin routes to exactly one backend
8. ✅ Explicit model selection via `ModelManager.switch()` / `switch_previous()`

No new providers or dependencies added.

---

## 4. Tool-calling reliability

Verified/hardened:

| Concern | Implementation |
|---------|---------------|
| Multiple tool calls in one response | `ToolOrchestrator.dispatch` per call; sequential within round |
| Sequential dependent calls | `role:"tool"` result messages fed back to model in follow-up round |
| Duplicate-call protection | Batch-level `(name, args)` dedup in `OllamaClient._generate_stream` |
| Missing tool | Denied at `ToolOrchestrator.execute` — `unknown_tool` |
| Invalid arguments | `spec.validate_arguments` → `invalid_arguments` |
| Provider errors during execution | Handler exceptions → `handler_error`; never crash the loop |
| Tool-result reinjection | `role:"tool"` message with `call_id` correlation |
| Bounded tool-call rounds | Max 5 rounds (`client.py:609-664`) |
| Timeout/cancellation | `ToolSpec.timeout_seconds` + `cancellation_event`/`cancel_event` |

All execution flows through `ToolRegistry → ToolOrchestrator → PermissionManager → Execution Runtime`. The LLM never bypasses authorization — `confirm_action`/`reject_action` are blocked and excluded from model schemas.

---

## 5. Structured output

`OllamaClient.generate_stream` passes `response_format` as Ollama `format` param; `OnlineLLMClient.generate_stream` passes it as Groq `response_format` payload / Gemini `generationConfig.responseMimeType`. `generate_for_task` forwards `response_format` on both clients.

`dispatch_structured_fallback` (`app/tools/structured_fallback.py`) validates:
- Exact `{tool, arguments}` shape (no extra keys, no missing keys)
- Tool name in authorized schema set
- Arguments is a dict
- Malformed JSON → `invalid_fallback_response` denied
- Missing tool → `no_tool`
- Unauthorized tool → `tool_not_authorized` denied
- Never treats malformed model output as trusted execution instructions

---

## 6. Performance decisions

| Decision | Rationale |
|----------|-----------|
| No repeated model discovery during requests | `ModelManager.refresh_inventory()` cached 60s; probes cached 5s |
| No repeated schema construction | `ToolRegistry.schemas()` computes per-request but results are small; `get_tool_schemas` called once per request |
| No unnecessary serialization | `ToolResult` serialized once per call; no double-encoding |
| No redundant inference calls | `generate_for_task` is single-call; `generate_stream` max 5 tool rounds |
| No oversized tool responses | `max_output_bytes` 64 KiB default, 1 MiB hard max |
| No duplicate provider abstraction layers | Single `OllamaClient` + `OnlineLLMClient`; both share `ToolOrchestrator` |

No end-to-end timing measurements taken — live Ollama was unavailable in this environment. All results are automated test results, not live-model verification.

---

## 7. Files changed

| File | Change |
|------|--------|
| `app/llm/client.py` | `OllamaClient.generate_for_task` now forwards `environment_context` and `response_format` to `generate_stream` |
| `llm/online_client.py` | Added `generate_for_task`; `generate_stream` accepts `memory_context`, `environment_context`, `response_format`, `cancellation_event`; `_groq_request`/`_gemini_request` support `response_format` and `cancellation_event` |
| `tests/test_t072_unified_llm_interface.py` | New: 21 tests covering unified contract |

No other production files modified. Voice/STT/TTS untouched. Dynamic Model Catalog working-tree modifications untouched.

---

## 8. Tests executed and results

Run: `pytest tests/test_t072_unified_llm_interface.py tests/test_t071_routing.py`

| Test file | Tests | Result |
|---|---|---|
| `tests/test_t072_unified_llm_interface.py` | 21 | PASS |
| `tests/test_t071_routing.py` | 13 | PASS |

All 34 tests pass.

New `tests/test_t072_unified_llm_interface.py` coverage:
1. `OllamaClient.generate_for_task` passes `environment_context` and `response_format`
2. Backward-compatible defaults for existing callers
3. `OnlineLLMClient.generate_for_task` exists and forwards kwargs
4. `OnlineLLMClient.generate_for_task` returns single string
5. Ollama/Groq/Gemini tool-call shape normalization
6. Malformed arguments → `{}`
7. Missing tool name → denied
8. Duplicate call protection within batch
9. Multiple tool calls in one response
10. Unknown tool denied, not executed
11. Result call-ID correlation
12. Structured-output fallback: valid shape, malformed JSON, wrong shape, unauthorized tool, no-tool
13. Online client raises on unavailable provider
14. Online client pins requested provider (no fallback)
15. Orchestrator cancellation by call ID
16. Orchestrator rejects invalid timeout (> 300s)
17. T07-1 regression: `is_complex=true` → Planner
18. T07-1 regression: steps+dependencies without `is_complex` → native tool

Regression checks (existing): `test_conversational_memory_instructions.py`, `test_agent_orchestration.py`, `test_universal_tool_infrastructure.py`, `test_provider_adapters.py`, `test_provider_conversions.py`, `test_tool_authorization.py` — all pass.

Broad suite (428 passed): 6 pre-existing failures confirmed on clean tree before changes (`test_experience_engine.py`, `test_memory_diagnostics.py` ×2, `test_phase_2c_integration.py`, `test_proactive_intelligence.py`, `test_schema_v13_migration.py`) — not T07-2 regressions.

---

## 9. Live verification status

- No live Ollama endpoint reachable → native tool-call loop, Planner planning not end-to-end live-tested
- No cloud credentials → Groq/Gemini reachability and tool-calling not live-tested
- No `VESPER_CDP_ENDPOINT` → browser automation not live-tested
- All results above are automated (mocked) test results, not live-model verification

---

## 10. Remaining known limitations

- Short requests (< 9 words without complex/memory keywords) take `understand()` fallback with empty `steps`/`dependencies`, `is_complex=False` — correctly routes to direct LLM (pre-existing, unchanged)
- Confirmation state remains in-memory only (`PermissionManager._pending`, 30s TTL) — pre-existing, out of scope for T07-2
- `structured_output` capability defaults to `False` until `verify_capability` is explicitly invoked — no production adapter requests constrained JSON yet
- Browser automation CDP path unchanged (T07-6 scope)

---

## 11. T07-2 acceptance assessment

| Criterion | Status |
|---|---|
| Unified generation contract (text + streaming + completion + provider metadata) | Satisfied |
| Unified tool-calling contract (call ID, name, args, provider, result, correlation) | Satisfied |
| Consistent error handling (auth, rate limits, unavailability, unsupported, malformed, timeout, cancel) | Satisfied |
| Provider compatibility: Ollama / Groq / Gemini tool-call normalization | Satisfied |
| Call-ID and result correlation preserved | Satisfied |
| Fragmented streaming tool-call handling | Satisfied |
| Malformed JSON arguments handled safely | Satisfied |
| Advertised vs verified capabilities respected | Satisfied |
| No silent provider/model switching | Satisfied |
| Explicit model selection preserved | Satisfied |
| Multiple tool calls in one response | Satisfied |
| Sequential dependent tool calls | Satisfied |
| Duplicate-call protection | Satisfied |
| Missing tool handling | Satisfied |
| Invalid arguments handling | Satisfied |
| Provider errors during execution | Satisfied |
| Tool-result reinjection | Satisfied |
| Five-round tool-call bound preserved | Satisfied |
| Timeout and cancellation behavior | Satisfied |
| Final response generation after tool execution | Satisfied |
| Structured-output fallback consistent | Satisfied |
| No automatic provider fallback | Satisfied |
| T07-1 routing regression preserved | Satisfied |
| No new providers or dependencies | Satisfied |

**T07-2 acceptance criteria are satisfied.** Do not silently move into T07-3.
