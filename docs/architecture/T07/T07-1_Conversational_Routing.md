# VESPER T-07 — Phase T07-1: Conversational Routing and Lightweight Execution Paths

**Status:** Complete  
**Phase:** T07-1  
**Date:** 18 December 2026

---

## 1. Previous routing problem

`VesperAssistant.respond_stream()` (`app/core/assistant.py`) used two defective routing signals:

- **G1 — Step-count Planner gate:** `if action_request and len(understanding.steps) > 2:` routed any action-like request with three or more generated steps into `ExecutionEngine` (Planner), and blocked genuinely complex tasks with two or fewer steps from entering Planner. This is exactly what the T-07 plan §3.2 forbids: inferring complexity from generated step count.

- **G2 — Regex/keyword action detection:** `action_request` was derived from a broad keyword regex over `understanding.goal` (`assistant.py:277-280`), making regex lists the primary semantic classifier — which the plan §5.2 says to avoid.

- **G3 — Dependency presence as Planner trigger:** The T07-1 implementation initially routed `steps + dependencies` → Planner/ExecutionEngine. This was incorrect: dependencies describe execution order, not task complexity. The T-07 plan §3.2 explicitly assigns "Bounded dependent actions, e.g. create then read a file" to the multi-turn native tool-calling loop, not Planner. Only "Complex/open-ended task" goes to Planner/ExecutionEngine.

## 2. Final routing architecture

The routing decision lives entirely inside `respond_stream` (`app/core/assistant.py:277-309`) and reuses the existing `RequestUnderstanding` result from `RequestUnderstandingService.understand()`:

| Understanding state | Execution path |
|---|---|
| `ambiguous` and `clarification_question` set | Clarification returned; status `AWAITING_CLARIFICATION` |
| `is_memory_instruction` and `memory_content` set | T-06 memory instruction handling; persisted, no Planner, no tools |
| `steps` empty and `is_complex` false (ordinary conversation / general knowledge) | Direct `llm.generate_stream(...)` — no Planner, no tools |
| `steps` present (simple action or bounded dependent sequence, with or without dependencies) and `is_complex` false | Native tool calling via `llm.generate_stream(...)` + `OllamaClient._generate_stream` tool loop — no Planner |
| `is_complex` true (genuinely complex/open-ended task) | `ExecutionEngine.run(...)` → Planner / ExecutionEngine with verification and checkpoints |

`RequestUnderstanding` gains one field — `is_complex: bool = False` (`app/environment/request_understanding.py`) — parsed from the **existing** `understand()` LLM call. No extra LLM classification call is introduced. Short requests (< 9 words without complex/memory keywords) take the fallback path with `goal = raw`, empty `steps`/`dependencies`, and `is_complex = False`, correctly routing to direct LLM.

Step count alone is not the complexity indicator. Dependency presence is not the complexity indicator. The keyword regex was removed as the primary semantic classifier.

## 3. Routing decision behavior (code)

`app/core/assistant.py` `respond_stream`:

```python
# Routing decision (T07-1):
# - Ordinary conversation (no steps, not complex) → direct LLM response via
#   generate_stream. generate_stream may still use native tool
#   calling if the model returns tool calls.
# - Simple action or bounded dependent sequence (steps present,
#   with or without dependencies, not complex) → native tool calling via
#   generate_stream. The model's observation loop inside
#   OllamaClient handles multi-turn tool execution, including
#   dependent sequences such as "open Notepad, create a file,
#   write Hello World".
# - Complex/open-ended task (is_complex set by request understanding)
#   → Planner / ExecutionEngine with verification and checkpoints.
#   Step count, dependency presence, and regex matching alone do not
#   trigger Planner (T-07 plan §3.2, §5.2). Dependencies describe
#   execution order, not task complexity.
if understanding.is_complex:
    managed_execution = True
    result = self.execution_engine.run(...)
    ...
    yield response
    return
# ... direct llm.generate_stream(...) for all other cases
```

`app/environment/request_understanding.py` `understand()`:

```python
is_complex = bool(payload.get("is_complex") is True)
...
return RequestUnderstanding(
    ...
    is_complex=is_complex,
)
```

The `re` import remains in use by the `resume task <id>` regex at `assistant.py:211`, unchanged.

## 4. Files changed

| File | Change |
|---|---|
| `app/core/assistant.py` | Planner gated on `understanding.is_complex` instead of step count / dependency presence / regex. |
| `app/environment/request_understanding.py` | Added `is_complex: bool = False` field to `RequestUnderstanding`; parsed from existing `understand()` LLM call (no extra call). |
| `tests/test_t071_routing.py` | New test file covering all T07-1 routing behaviors (see §6). |
| `tests/test_conversational_memory_instructions.py` | Added `generate_stream_calls` counter to `_UnderstandingLLM`; corrected complex-task test to expect native tool calling. |

No other production files modified. Voice/STT/TTS untouched. Dynamic Model Catalog working-tree modifications untouched.

## 5. Tests executed and results

Run: `pytest tests/test_t071_routing.py tests/test_conversational_memory_instructions.py tests/test_agent_orchestration.py`

| Test file | Tests | Result |
|---|---|---|
| `tests/test_t071_routing.py` | 13 | PASS |
| `tests/test_conversational_memory_instructions.py` | 8 | PASS |
| `tests/test_agent_orchestration.py` | 6 | PASS |

All 27 tests pass.

New `tests/test_t071_routing.py` coverage:
1. Ordinary conversation routes directly (no Planner).
2. Simple action (steps, no dependencies) uses native tool calling (no Planner).
3. Simple file operation (steps, no dependencies) uses native tool calling.
4. Bounded dependent sequence (steps with dependencies) uses native tool calling, not Planner (plan §3.2).
5. Three+ steps without dependencies does not enter Planner (G1 fix).
6. Two steps with dependencies uses native tool calling, not Planner (G2/G3 fix).
7. Complex/open-ended task (`is_complex=true`) routes to Planner/ExecutionEngine.
8. `is_complex=true` without steps still routes to Planner.
9. Ambiguous request triggers clarification (no Planner).
10. Memory instruction bypasses Planner and persists (T-06 preserved).
11. One-shot memory instruction still consumed (T-06 preserved).
12. `RequestUnderstandingService` populates `steps` and `dependencies`.
13. `RequestUnderstandingService` parses `is_complex` from the existing `understand()` LLM call — no extra call.

Regression checks (existing): all pass, confirming no regression to T-06 memory handling, native tool-call normalization/correlation, duplicate-call protection, five-round bound, permission/confirmation gates, blocked-tool enforcement, Planner checkpoints/resumption, independent verification, or explicit provider selection.

A broad suite run (130 tests, excluding hardware-dependent voice tests) showed **one pre-existing failure** in `tests/test_experience_engine.py::test_assistant_records_verified_ia08_outcome_with_correlation`, confirmed to fail identically on the clean tree before this change — not a T07-1 regression.

## 6. Performance measurements

No extra LLM calls are introduced:
- Ordinary conversation: exactly one `generate_stream` call (direct).
- Simple action: exactly one `generate_stream` call (native tool loop within `OllamaClient`, max 5 tool-call rounds, unchanged).
- Complex task: one `generate_for_task` for `understand()` + Planner planning + execution engine tool calls (unchanged from prior behavior).

No environment discovery is triggered for `context_kind == "general"` requests (unchanged). No new dependencies, no new abstractions, no additional framework.

Live Ollama was unavailable in this environment, so timing measurements were not taken end-to-end. All results above are automated test results, not live-model verification.

## 7. Live verification limitations

- No live Ollama endpoint reachable → native tool-call loop, Planner planning, and browser CDP could not be exercised end-to-end against live models.
- No cloud credentials present → Groq/Gemini reachability and tool-calling verification not performed.
- No `VESPER_CDP_ENDPOINT` configured → browser automation not live-tested.

## 8. Remaining known limitations

- Short requests (< 9 words without complex/memory keywords) take the `understand()` fallback path with empty `steps`/`dependencies`, correctly routing to direct LLM. This is pre-existing behavior, unchanged.
- Confirmation state remains in-memory only (`PermissionManager._pending`, 30s TTL) — pre-existing, out of scope for T07-1.
- Browser automation CDP path unchanged (T07-6 scope).

## 9. T07-1 acceptance criteria status

| Criterion | Status |
|---|---|
| Ordinary conversation → direct LLM | Satisfied (tested) |
| Simple actions → native tool calling | Satisfied (tested) |
| Simple dependent actions → native tool calling | Satisfied (tested) |
| Complex multi-stage task → Planner when genuinely necessary | Satisfied (tested via `is_complex`) |
| `is_complex` parsed from existing `understand()` call — no extra LLM call | Satisfied (tested) |
| Ambiguous → clarification | Satisfied (tested) |
| Memory instructions preserved | Satisfied (tested) |
| No extra LLM classification call | Satisfied (code review + test) |
| Step count not used as complexity indicator | Satisfied (G1 removed) |
| Dependency presence not used as complexity indicator | Satisfied (G3 corrected) |
| Regex not primary classifier | Satisfied (G2 removed) |
| No new agents/specialist infrastructure | Satisfied |
| Streaming behavior preserved | Satisfied |
| Native tool-calling behavior preserved | Satisfied |
| No regression to T-02/T-03/T-04/T-06 functionality | Satisfied (existing tests pass) |

**T07-1 acceptance criteria are satisfied.** Do not silently move into T07-2.
