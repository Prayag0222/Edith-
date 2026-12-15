# Model, Agent, and Tool Evaluation

## Purpose and boundaries

IA-04 adds repeatable measurement without changing IA-03 inventory, advertised/verified capability evidence, active model, routing, permissions, or personal-memory traces. `ModelManager` supplies model identity. `OllamaClient`/`OnlineLLMClient` remain production inference paths; evaluation adapters call provider request interfaces directly so returned tool calls are captured but never sent to the application executor. `ToolRegistry`, `ToolOrchestrator`, `ExecutionEngine`, `ToolResult`, and optional `psutil` provide the execution and measurement seams.

## Evaluation types

- **Models:** `ModelEvaluationHarness` accepts an adapter and versioned `EvaluationCase` set. The default fixture covers instruction following, checkable reasoning (final numeric answer), tool-call shape, prompt-only JSON validity, code/debugging checks, bounded context recall, and a Spanish response.
- **Agents:** `AgentEvaluationHarness` compares injected strategy runners on shared cases. `execution_engine_runner` adapts the existing bounded `ExecutionEngine`; direct tool-call runners can use the same isolated executor. This measures the supplied runners only. The current rule-based planner does not provide ReAct or CodeAct implementations.
- **Tools:** `ToolEvaluationHarness` uses a fresh registry/orchestrator per trial, an explicit allowlist for normal-risk tools, and separate permission-expectation cases. Retry counts and recovered outcomes are recorded.

The dataset is `app/evaluation/datasets/ia04_smoke.json`, versioned and SHA-256 identified. Mechanical checks are exact/checkable. Subjective reasoning, code quality, and multilingual quality need human rubric evaluation and are not inferred from the smoke fixture's pass rate.

## Running an evaluation

Call a harness explicitly and state its provenance. For example, a local model run loads the versioned fixture, resolves a configured descriptor from `ModelManager`, constructs `OllamaEvaluationAdapter` with the configured base URL, calls `ModelEvaluationHarness.run(..., provenance="live")`, and saves the returned record with `EvaluationResultStore`. Mocked runs use `provenance="mock"`. The harness does not choose a model or call the cloud automatically.

## Adapters and execution

`OllamaEvaluationAdapter` sends one bounded non-streaming chat request with deterministic temperature and optional function definitions. `OnlineEvaluationAdapter` is available for explicitly invoked Groq-compatible or Gemini evaluation. Neither adapter calls VESPER's tool executor. Cloud adapters do not run automatically; users must explicitly select and invoke them. No adapter downloads models or changes runtime selection.

`format_mode` labels JSON tests. The smoke test requests JSON through its prompt and checks parseability, required keys, and types. This is prompt-only JSON validity; it does not establish provider constrained-output support.

## Metrics

- Model: per-case/category pass rate, repeated-trial consistency, mean/median latency, provider usage counters when returned, hardware summary, and best-effort resource deltas.
- Agent: expected outcome/tool coverage, attempts, and latency per injected strategy.
- Tool: pass/success/error rates, repeated-trial consistency, latency, retries/recovery, and expected versus actual confirmation/denial outcomes.

Resource samples include VESPER process RSS and system available memory/CPU where `psutil` is available. Ollama runs outside the VESPER process; its GPU/runner memory may not be captured. Missing samples are represented as unavailable, not zero.

## Result format and privacy

`EvaluationResultStore` writes versioned JSON under `data/evaluations/` using unique filenames and atomic replacement. Results include schema version, UTC time, `mock`/`live` provenance, model identity, dataset version/hash, repetitions, trial outcomes, and aggregates. Raw prompts and generated text are omitted by default; model response usage counters may be retained. Providers, runtimes, hardware, and case-set version should accompany any comparison.

Mocked tests establish harness behavior only. Live measurements require an explicit adapter invocation and are reported as `live`. Scores do not update `ModelCatalog` and are not used for adaptive selection in IA-04.

## Limitations

The smoke set is intentionally small and is not a benchmark leaderboard. Exact checks underrepresent valid varied answers; subjective scoring is not automated. Tool-call evaluation scores returned call names/arguments independently from executing them. Tool tests use safe or synthetic handlers and cannot establish desktop/system-wide reliability. Repeated measurements vary with concurrent workloads, model load state, provider service, context, and hardware. Cloud inference can incur cost and is always opt-in.
