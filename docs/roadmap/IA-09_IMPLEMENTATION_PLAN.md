# IA-09 Implementation Plan — Experience Learning, Adaptive Intelligence and Proactivity

## Audit scope and existing components

- **Memory and personalization:** `app/memory/` stores conversation messages and embeddings, structured facts/preferences/projects/goals/habits with source evidence, temporal history, semantic/lexical retrieval and background extraction/consolidation. `app/user_model/service.py` and `store.py` build attributed claims and candidate inferences from independent user evidence, preserve contradictory evidence, and require a user message to confirm or reject an inference. The current architecture reference is `docs/EDITH_Memory_System_Technical_Documentation.md` (legacy product naming); `docs/MEMORY_TESTING.md` covers test boundaries.
- **Experience traces:** `app/experience/store.py`, `worker.py`, and `app/conversation/service.py` persist metadata-only assistant-turn traces in SQLite. `app/core/repository.py` separately records tool execution metadata from EventBus events to JSON files. Traces do not yet correlate task IDs, ordered step outcomes, model/agent/plan selection, permission decisions or verification evidence into one task record.
- **Trace contract gap:** IA-08's `app/core/assistant.py` records `ExecutionEngine` statuses such as `completed`, `awaiting_authorization`, and `partially_completed` as `task_outcome`. `ExperienceStore.record()` accepts only `unknown`, `succeeded`, `failed`, and `partially_succeeded`; non-unknown outcomes also require verified evidence. As currently wired, these task traces can be rejected by the background worker. IA-09 must define a canonical status mapping and pass valid evidence references only for verified terminal outcomes.
- **Experience learning:** `app/experience/learning.py` groups identical tool-name sets from explicitly verified success/failure traces, creates candidates after two successes and a 0.67 success ratio, links supporting/contradictory trace IDs, and requires review. It does not capture order, task category or strategy, detect recurring error causes, measure candidates against baselines, or apply reviewed candidates. `docs/LEARNING_ENGINE.md` and `docs/EXPERIENCE_ENGINE.md` describe these limits.
- **Evaluation and adaptation:** `app/evaluation/` provides mock/live model, agent and tool harnesses, versioned datasets, metrics and prompt-free JSON results. `app/memory/database.py` already defines `reasoning_strategy_versions` and `strategy_evaluations`. Evaluation results are not joined to candidates or used for selection. `ModelManager` and `ModelRegistry` expose inventory and explicit model changes; `FailoverOrchestrator` can switch to an available configured model after inference failure, but selection does not use IA-04 evaluation evidence.
- **Proactivity:** `app/proactive/service.py` proposes reviews for active plans and routes requested actions through `ToolOrchestrator`; autonomous allowlists are explicitly rejected. `EventBus` supports event subscriptions/triggers, but the repository has no general scheduled-task service, monitoring policy store, or proactive consent/preferences layer. `tests/test_proactive_intelligence.py` covers suggestions and fail-closed action routing.
- **Extensions/core boundary:** `ExtensionManager` discovers, registers, loads and enables extensions; registered extensions start disabled, and runtime permission checks exist. The current manager's permission allowlist is a stub and `enable_extension()` itself has no explicit approval record. IA-09 must not treat candidate proposals as permission or enablement and should define host-controlled approval before any extension activation.

## Gaps to close

1. Execution evidence is split across uncorrelated task, tool-event, and conversation-turn records; the IA-08 outcome contract mismatch blocks useful task traces.
2. Tool event traces contain only per-call metadata, with no reliable link to verified task outcome, plan step, model or user feedback. Raw arguments/results must not be added by default.
3. Existing learning identifies only coarse tool-set associations. It cannot learn reusable ordered strategies, repeated failure causes, or whether a candidate improves outcomes.
4. Accepted learning candidates have no controlled evaluation, retrieval or bounded influence on future strategy choice. Model evaluation results remain disconnected from model selection.
5. User preference and habit evidence is available, but no deliberate IA-09 policy uses approved, current preferences in task execution or measures whether personalization helps.
6. Proactive behavior is limited to on-demand plan suggestions. There is no consent-backed schedule/monitor lifecycle, quiet-hours/frequency policy, or auditable event-trigger execution path.
7. There is no proposal/review workflow that distinguishes suggested tools/extensions from host-approved, permission-checked capabilities.

## Proposed architecture

Reuse SQLite, `ExperienceStore`/worker, `EventBus`, `LearningEngine`, `UserModelService`, IA-04 evaluation harnesses/results, `ModelRegistry`/`ModelManager`, `PlanningService`, `ProactiveService`, `ToolOrchestrator`, and `ExtensionManager`. Do not add another memory store, model registry, task executor or scheduler framework without a demonstrated platform need.

Maintain four separately governed records:

1. **Execution evidence:** normalized task and step records linked by task/trace IDs. Store timestamps, model/provider/agent/strategy IDs, ordered tool names, permission decisions, latency, retry/recovery counts, verification status/source IDs, canonical outcome and optional user feedback. Use argument fingerprints and bounded/redacted error codes; omit raw prompts, tool arguments, results, screenshots, OCR and credentials unless a later explicit consented use case requires them.
2. **Learning candidates:** evidence-linked patterns, failure classifications, strategy proposals and user-model inferences. Candidates retain sample counts, support/contradiction, applicability and confidence; a single run cannot establish durable procedure.
3. **Validated reusable knowledge:** promote only after independent verified examples, conflict/outdated checks, and a review or reproducible evaluation threshold. Reuse structured memory history, evidence links, `learning_candidates`, and `reasoning_strategy_versions` where they fit; add schema only for missing trace correlation or candidate/evaluation relations.
4. **Active preferences/policies:** use explicit user preferences and reviewed inferences through `UserModelService`; maintain a separate host-controlled record for proactive consent, scope, schedule, quiet hours and revocation. Neither model output nor learned candidates may grant permissions.

Learning flow: `ToolOrchestrator`/`ExecutionEngine` events → canonical task evidence and independently verified outcome → deterministic trace analysis → reviewable candidate → evaluation against a fixed baseline/dataset → host/user approval where behavior changes → bounded retrieval of approved policy → continued measurement and rollback. Unknown outcomes remain unlabeled. Track dataset, evaluator, strategy version, provenance and confidence intervals/counts; label mock and live results separately. Begin with recommendations/shadow comparisons; do not silently change active routing.

## Incremental implementation stages

### Stage 1 — Evidence integrity and task correlation

- Normalize IA-08 lifecycle outcomes to the `ExperienceStore` contract. Pass minimal evidence references from verified engine outcomes; use `unknown` for conversational, pending, or unverified turns.
- Correlate task IDs, model/provider identity, ordered step/tool events, retries, authorization outcomes, verification references and final status. Reuse EventBus; add compact typed fields or a linked execution-step table only where current tables cannot represent the relation.
- Make trace writes robust to unsupported labels and preserve worker error reporting. Define retention/deletion behavior and a redaction policy before increasing captured fields.

### Stage 2 — Reviewable experience and failure analysis

- Extend `LearningEngine` to group by bounded task category and ordered strategy fingerprints, detect repeated verified failure/error classes, and link every candidate to independent traces. Keep unknown outcomes and model claims out of training labels.
- Add explicit review states for candidate procedures and remediation suggestions. Accepted candidates remain inactive until evaluated; contradictory/outdated evidence lowers confidence and marks stale candidates for re-review.

### Stage 3 — Measured adaptive recommendations

- Connect approved candidates and `ModelEvaluationHarness`/`AgentEvaluationHarness` results to `reasoning_strategy_versions` and `strategy_evaluations`.
- Compare against a named baseline on the same versioned dataset and report sample size, reliability, latency/cost/resource limits and provenance. Start in shadow/recommendation mode; require explicit host-controlled activation and retain rollback/version history.
- Offer measured model/tool/strategy suggestions through existing selection interfaces. Do not activate cloud providers, incur API charges, download models, change tool permissions or automatically rewrite routing from small samples.

### Stage 4 — Governed personalization

- Reuse explicit structured preferences and reviewed `UserModelService` inferences in `ContextAssembler` or task policy. Require current evidence, respect historical/conflicting values, and expose correction/deletion/forget controls.
- Keep sensitive facts opt-in and task context bounded. Evaluate personalization against a non-personalized baseline using consented, non-sensitive test cases; user feedback remains distinct from independently verified task success.

### Stage 5 — Consent-based proactive suggestions and proposals

- Extend `ProactiveService` with user-controlled monitoring/reminder subscriptions, frequency/quiet-hour limits, deduplication, expiry and revocation. Reuse EventBus and existing worker lifecycle; start with reviewable reminders/suggestions and no autonomous side effects.
- Route any approved action through `ToolOrchestrator`, its existing permission grants and confirmation policy. Add event-triggered or scheduled execution only for individually configured, narrowly scoped policies with audit records and cancellation.
- Add a proposal record/review step for missing capabilities/extensions. `ExtensionManager` remains the only installer/loader; host approval and normal manifest/permission validation are required before registration/activation. Never execute generated code or self-enable an extension.

## Security and core protection

- Treat user feedback, tool output, web/application content and model-generated candidates as untrusted input. Escape/label them and keep instruction authority with the user and host.
- Never infer verified success from generated text, an HTTP response alone, or a model score; require execution evidence and a declared verification source.
- Store the minimum metadata needed for analysis. Redact secrets, bound fields, scope access, document local retention/deletion, and do not use raw private transcripts as evaluation datasets by default.
- Learning can propose and rank; only host code can authorize tools, change permissions, activate extensions, enable monitors, or change active model configuration. Maintain deterministic baselines, audit logs and rollback.
- Proactive monitoring is disabled until the user opts into a stated scope. Suggestions are rate-limited and dismissible; actions require existing central authorization and any required confirmation.

## Files expected to change

- Existing: `app/core/assistant.py`, `app/conversation/service.py`, `app/core/events.py`, `app/core/repository.py`, `app/experience/store.py`, `worker.py`, `learning.py`, `app/memory/database.py`, `app/evaluation/results.py`, `app/evaluation/models.py`, `app/user_model/service.py`, `app/proactive/service.py`, and limited interfaces in `app/llm/model_manager.py` / `app/extensions/registry/manager.py`.
- New only if needed after Stage 1: a typed experience-analysis service or proactive-policy store; avoid duplicating existing candidate, user-model, evaluation or permission stores.
- Documentation: create `docs/architecture/experience-learning-and-adaptive-intelligence.md`; update `docs/LEARNING_ENGINE.md` and `docs/EXPERIENCE_ENGINE.md` only where current behavior changes.
- Tests: focused files for trace contracts/correlation, candidate evidence thresholds and conflict handling, strategy baseline evaluation, personalization consent/conflict behavior, proactive scheduling/authorization/revocation, and extension proposal approval. Prefer extending existing `test_experience_engine.py`, `test_learning_engine.py`, `test_user_model.py`, `test_evaluation_*.py`, and `test_proactive_intelligence.py`.

## Focused acceptance tests

- A completed IA-08 task produces a persisted trace with canonical status, correlated task/step IDs, model/strategy/tool metadata and verified evidence; pending/unverified tasks remain `unknown` and do not create success candidates.
- Trace capture is idempotent/correlated, bounded and redacted. Private prompt, raw arguments, results and secrets do not appear in persisted learning records; worker failures remain observable and do not break response handling.
- One successful or model-claimed task cannot create validated procedural knowledge. Multiple independent verified runs create only reviewable candidates; failures and contradictory evidence are retained and reduce confidence or mark stale candidates.
- A candidate strategy/model is recommended only after passing a repeatable comparison against the same baseline/dataset with explicit provenance. No default model/provider route changes; host activation and rollback are tested.
- Explicit user preferences are applied within bounded relevant context; inferred preferences require review, contradictions/outdated evidence are surfaced, and opt-out/correction/deletion takes effect.
- Proactive suggestions require enabled consent, honor scope, schedule, quiet hours, rate limits and revocation; event/scheduled actions use the central executor and cannot self-authorize.
- Extension proposals remain inert until host review; rejected or unauthorized proposals cannot register, load or enable code.
- Run only these focused tests and directly affected existing memory, experience, evaluation, model-management and authorization regressions. No full test suite; report mocked versus live behavior and avoid paid inference calls by default.

## Phase boundary and completion evidence

IA-09 adds evidence-based experience use, governed personalization, measured recommendations and consent-controlled proactive behavior. It does not allow protected-core code rewriting, self-granted permissions, automatic extension installation, unrestricted background execution, or automatic routing changes from unvalidated candidates. Completion reporting must separately list implemented, tested, live-verified, not implemented, limitations and deferred work; live model or monitoring behavior must not be claimed without exercising it through VESPER.
