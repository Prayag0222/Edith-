# IA-04 Implementation Plan — Evaluation Foundation

## Audit findings

- IA-03 already provides `ModelManager`/`RuntimeStateManager` inventory and `ModelCatalog` advertised-versus-verified capability evidence. Evaluation results must be stored separately so measured scores do not overwrite either.
- Existing inference paths are `OllamaClient` and `OnlineLLMClient`. Ollama tool calls and online provider calls are normalized to `ToolCall`, but normal generation may execute returned calls; evaluation adapters must capture calls without dispatching them.
- `ToolRegistry` and `ToolOrchestrator` provide schema validation, normalized results, permission queues, and a safe injection seam for isolated test tools.
- Agent coverage is limited: `ExecutionEngine` implements bounded plan/execute/verify retries with a rule-based `Planner`; it is the only substantive existing agent pattern found. The current `Verifier` has incomplete outcome checks. IA-04 should report that coverage instead of inventing ReAct/CodeAct agents.
- Existing `Trace`/`ExperienceRepository` capture execution outcomes but not benchmark cases, model scorecards, latency/resource samples, or repeatable evaluation metadata. The LLM client logs response/first-token timing; `ToolResult.execution_duration` exists but is not populated centrally. `psutil` is already used by the app for hardware/system metrics.

## Proposed changes

1. Add a small `app/evaluation` package with a versioned case format, runner, metric/scoring helpers, and JSON result writer. Inject inference and agent runners so unit tests stay offline and provider-independent.
2. Add opt-in model adapters for configured registry entries. Read `ModelManager` inventory, call the provider without invoking the application tool executor, capture normalized text/tool calls, and record provider/model IDs. Never route or mutate active model state.
3. Add a compact fixture covering instruction adherence, reasoning with checkable answers, function-call selection/arguments, JSON-format validity, coding/debugging checks, bounded context recall, and one multilingual case. Label rubric-scored cases and avoid claiming subjective quality from exact-match scores.
4. Measure repeated-trial pass rates and latency; sample process/system CPU and memory with optional `psutil`. Record unavailable metrics explicitly. Keep actual constrained-JSON support distinct from prompt-only JSON validity.
5. Compare the existing direct tool-call path and `ExecutionEngine` on shared deterministic, side-effect-free scenarios. Leave unsupported ReAct/CodeAct patterns unimplemented and mark them unavailable in scorecards.
6. Measure tools through isolated `ToolRegistry`/`ToolOrchestrator` instances with deterministic handlers. Cover success, exception, invalid arguments, timeout/retry where applicable, and confirmation/blocked-risk behavior without real desktop, filesystem, network, or power actions.
7. Persist versioned JSON results under `data/evaluations/`, including case-set version/hash, model/provider identity, runner, repetitions, timestamps, metrics, and mock/live provenance. Do not store prompts, secrets, or raw conversation traces by default.
8. Add `docs/architecture/model-agent-tool-evaluation.md` and focused tests for scoring, aggregation, provenance, serialization, registry integration, tool permissions, and mocked provider adapters.

## Expected files

- New: `app/evaluation/` runner, case/schema, metrics, adapters, and result storage.
- New: `app/evaluation/datasets/ia04_smoke.json` (small versioned fixture).
- New: `tests/test_evaluation_*.py` focused tests.
- New: `docs/architecture/model-agent-tool-evaluation.md`.
- Existing read-only integration points: `app/llm/model_manager.py`, `app/llm/client.py`, `llm/online_client.py`, `app/tools/base.py`, `app/tools/orchestrator.py`, `app/agents/execution_engine.py`, and `app/core/learning.py`.

## Acceptance tests

- Mocked model adapter results produce deterministic per-case metrics and aggregate scorecards; repeated trials report pass rate and latency without changing active model state or capability evidence.
- Tool-call evaluation captures calls without executing them; malformed calls, handler errors, and permission-required/blocked outcomes are scored distinctly.
- Agent comparison executes only deterministic injected tools and reports the existing execution engine's bounded retry/verification outcome.
- Result JSON round-trips with dataset version/hash and `mock` versus `live` provenance; credentials and raw prompts are absent by default.
- Optional local Ollama smoke evaluation runs only when explicitly requested and reachable. Cloud evaluation is opt-in per configured model; no automatic cloud calls or model downloads.
- Focused evaluation tests and directly affected model registry/provider/tool regressions pass. No full repository suite is planned.

## Scope and limitations

IA-04 measures and reports only; it does not alter model routing, capability claims, agent selection, permissions, or personal-memory traces. Subjective quality needs rubric/human scoring; context limits and generation cost depend on provider metadata; hardware sampling may be unavailable or noisy. Live measurements must be labeled with model, runtime, hardware, repetitions, and provenance.
