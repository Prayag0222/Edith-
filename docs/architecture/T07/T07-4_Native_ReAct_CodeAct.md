# VESPER T-07 — Phase T07-4: Native Tool Calling, ReAct & CodeAct Strategies

**Status:** Complete  
**Phase:** T07-4  
**Date:** 18 December 2026

---

## 1. Investigation findings

### Existing architecture inspected

| Component | File | Finding |
|-----------|------|---------|
| Native tool-calling loop | `app/llm/client.py:303-684` (`OllamaClient._generate_stream`) | Complete: multi-round (max 5), result reinjection as `role:"tool"`, call-ID correlation, batch duplicate dedup, malformed-args handling, bounded rounds |
| Unified LLM interface | `app/llm/client.py` + `llm/online_client.py` | Ollama + Groq/Gemini, `generate_for_task` + `generate_stream`, `response_format`, `cancellation_event` |
| Tool contract | `app/tools/contracts.py` | `ToolCall`/`ToolResult` with `call_id`, `depends_on` (added T07-3) |
| Registry | `app/tools/base.py`, `registry.py` | `ToolSpec` validation, `ToolRegistry`, ~50 registered tools |
| Orchestrator | `app/tools/orchestrator.py` | `execute()` pipeline, `dispatch()`, `execute_plan()` bounded concurrency (added T07-3), `cancel(call_id)` |
| Permissions | `app/tools/permissions.py` | `decision()` → allow/confirm/deny, one-shot confirmation queue |
| Planner | `app/agents/planner.py` | Bounded JSON plan (max 12 steps), uses `authorized_schemas` |
| ExecutionEngine | `app/agents/execution_engine.py` | Checkpointed execution, verification, resume, confirmation pauses |
| Verifier | `app/agents/verifier.py` | Independent read-only verification, model text not evidence |

### Native tool calling — already hardened (no code change needed)

| Requirement | Evidence | Status |
|-------------|----------|--------|
| Multi-round tool execution | `for round_number in range(5)` at `client.py:609` | ✅ |
| Result reinjection | `role:"tool"` messages with `call_id` at `client.py:650-660` | ✅ |
| Call-ID correlation | `ToolCall.call_id` → `ToolResult.call_id` via `orchestrator.dispatch()` | ✅ |
| Duplicate prevention | Batch-level dedup by `(name, sorted-JSON args)` via `executed_calls` dict at `client.py:625-643` | ✅ |
| Malformed arguments | `normalize_tool_call()` → `{}` + `normalization_error` metadata | ✅ |
| Error handling | Denied with `error_code` in orchestrator `execute()` | ✅ |
| Timeouts | `ToolSpec.timeout_seconds` max 300s, cooperative cancellation event | ✅ |
| Cancellation | `ToolOrchestrator.cancel(call_id)` | ✅ |
| Authorization cannot be bypassed | `confirm_action`/`reject_action` risk="blocked", excluded from model schemas | ✅ |
| No automatic provider fallback | `ModelManager` docstring "deliberately performs NO automatic fallback" | ✅ |
| Bounded execution rounds | Max 5 rounds, then honest limit message | ✅ |
| Truthful final response | Model summarizes from tool results; "couldn't generate a response" on failure | ✅ |

### ReAct — no implementation exists, no demonstrated need

No ReAct code exists anywhere in the codebase. Native tool calling already implements the Reason → Action → Observation loop: the model receives tool schemas, emits a tool call, the runtime executes and returns an observation, the model decides the next step. The Planner/ExecutionEngine handles complex multi-step tasks with independent verification.

ReAct would add no meaningful capability beyond what native tool calling + Planner already provide. Per the plan's constraint ("Add ReAct only for a demonstrated compatibility/quality need"), ReAct is **explicitly deferred** rather than implemented for its own sake.

### CodeAct — no implementation exists, no enforceable sandbox

No CodeAct code exists anywhere in the codebase. No sandboxed Python execution environment exists. There are no enforceable isolation guarantees, no filesystem/network allowlists, no CPU/RAM/time limits, no output limits for generated code, and no approved narrow capability surface.

Generated code must never execute as unrestricted host Python. Since the existing architecture cannot provide these guarantees, CodeAct is **explicitly deferred** rather than built as a weak or simulated sandbox.

---

## 2. Decisions and technical justification

| Decision | Justification |
|----------|---------------|
| Native tool calling stays as the default/primary strategy | Already fully implemented and hardened; verified by existing tests |
| No new strategy interface introduced | Would not remove real duplication; native + Planner cover all three plan §4.4 paths |
| ReAct deferred | No demonstrated benefit; native tool calling already provides Reason→Act→Observe; adding ReAct would be a separate execution system without added value |
| CodeAct deferred | Cannot provide enforceable sandbox guarantees; building a weak/simulated sandbox would violate the plan's security requirement |
| Concurrency opt-in (`max_concurrent` on `execute_plan`) | Default sequential preserves all existing callers; independent read-only calls may run concurrently when explicitly requested (added T07-3) |

No production code changes were required for T07-4 because the native tool-calling path was already hardened in T07-2/T07-3.

---

## 3. Implemented capabilities

None added in this phase — all capabilities were already implemented:

- Native multi-round tool calling with result reinjection (Ollama + Groq/Gemini via `OnlineLLMClient`)
- Call-ID/result correlation through `ToolCall`/`ToolResult`
- Duplicate-call protection within a model batch
- Malformed arguments → `{}` with `normalization_error`, never executed
- Timeout enforcement (max 300s), cooperative cancellation
- Authorization gates: `PermissionManager.decision()` on every call; `confirm_action`/`reject_action` blocked and excluded from schemas
- No automatic provider fallback
- Bounded execution rounds (max 5 for native loop)

---

## 4. Deferred capabilities and reasons

| Capability | Reason for deferral |
|------------|-------------------|
| ReAct strategy | No demonstrated capability gap; native tool calling + Planner already cover Reason→Act→Observe and complex multi-step planning |
| CodeAct strategy | No enforceable sandbox exists; cannot guarantee isolation, filesystem/network restrictions, CPU/RAM/time limits, or approved-capability-only access |

Both deferrals are explicit decisions, not omissions. If a concrete compatibility/quality need for ReAct or a verified sandbox for CodeAct emerges, either can be added later through the existing `ToolRegistry → ToolOrchestrator → PermissionManager` pipeline without creating competing execution systems.

---

## 5. Security guarantees and limitations

**Guarantees:**
- Every tool call flows through `PermissionManager.decision()` — the LLM cannot authorize itself
- `confirm_action` and `reject_action` have `risk="blocked"` and are excluded from model-exposed schemas
- Blocked tools are never exposed as executable capabilities
- Malformed tool calls are denied at dispatch, never executed
- Duplicate `(name, args)` within a batch reuses the prior result without side-effect replay
- Timeouts are enforced cooperatively (max 300s); cancellation is via `cancel(call_id)`
- Outputs are validated against declared schemas and size-bounded (64 KiB default, 1 MiB hard max)

**Limitations:**
- No live Ollama/cloud endpoint available in this environment — all verification is via mocked/automated tests
- CodeAct sandbox not available; generated code execution remains out of scope
- ReAct not implemented; no separate ReAct execution path exists

---

## 6. Tests and verification results

### Regression tests run (all passing)

| Test file | Tests | Result |
|-----------|-------|--------|
| `tests/test_universal_tool_infrastructure.py` | 17 | PASS |
| `tests/test_t072_unified_llm_interface.py` | 21 | PASS |
| `tests/test_t071_routing.py` | 13 | PASS |
| `tests/test_agent_orchestration.py` | 6 | PASS |
| `tests/test_tool_authorization.py` | 8 | PASS |
| `tests/test_tool_authorization_runnable.py` | 8 | PASS |
| **Total** | **71** | **PASS** |

No new test file was created because no new production code was added — all T07-4 behaviors are covered by existing regression tests (T07-2 covered the unified interface/tool contract; T07-3 covered the ecosystem hardening).

### Performance measurement

Sequential native tool-call execution overhead: **0.023 ms per call** (20 calls = 0.455 ms total). This measures orchestrator dispatch overhead only; actual handler execution and LLM round-trips dominate real-world latency.

### Live verification status

- No live Ollama endpoint reachable → native tool-call loop not end-to-end live-tested
- No cloud credentials → Groq/Gemini not live-tested
- All results above are automated (mocked) test results, not live-model verification

---

## 7. Files changed

**No production files were modified.** All T07-4 capabilities were already implemented in prior phases.

**Documentation created:**
- `docs/architecture/T07/T07-4_Native_ReAct_CodeAct.md` (this file)

No test files created or modified. No unrelated working-tree changes touched. Voice/STT/TTS untouched.

---

## 8. T07-4 acceptance assessment

| Completion criterion | Status |
|----------------------|--------|
| Native tool calling verified and hardened where necessary | Satisfied — already hardened; 71 regression tests pass |
| ReAct implemented only if justified, otherwise explicitly deferred | Satisfied — explicitly deferred (no demonstrated need) |
| CodeAct implemented only with enforceable sandbox, otherwise explicitly deferred | Satisfied — explicitly deferred (no enforceable sandbox exists) |
| Relevant regression tests pass | Satisfied — 71 passed |
| Documentation accurately reflects implementation | Satisfied — this document |

**T07-4 acceptance criteria are satisfied.** Stop after T07-4. Do not begin T07-5.
