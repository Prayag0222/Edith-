# IA-08 Implementation Plan — Agent Orchestration

## Initial audit snapshot (superseded by T-04 closure below)

- `app/core/orchestration_controller.py` creates in-memory lifecycle tasks and emits create/status/complete/fail events. `TaskStatus` in `app/core/lifecycle_models.py` has only received, running, completed, failed and cancelled; it has no transition validation, pause, clarification/authorization wait, partial completion or durable state.
- `app/core/assistant.py` uses IA-05 request understanding and context assembly, but then streams the regular LLM path. It marks a task completed when any response text was generated, even if requested actions were not verified; `task_outcome` remains unknown.
- `app/llm/client.py` dispatches provider tool calls sequentially through IA-06 `ToolOrchestrator`, which preserves authorization. It summarizes tool outputs and asks for confirmation, but does not maintain a multi-step execution checkpoint or verify each step.
- `app/agents/planner.py` is a keyword-based prototype with hardcoded application/file cases. `app/agents/execution_engine.py` runs plan/execute/verify with a bounded attempt count, but replans and may repeat successful side effects, has no task lifecycle/context/cancellation/persistence, and is not used by the production assistant path (it is currently adapted by IA-04 evaluation).
- `app/agents/verifier.py` trusts `ToolResult.success` for most tools. Its application check does not verify the requested process, and file checks confirm inspectability rather than expected content. `ToolResult` lacks the original arguments/step evidence needed for precise verification.
- `app/planning/service.py` and SQLite already persist plan proposals, plans, dependency edges, task states, blockers, evidence links and task event history. Proposals require a user-message approval before activation. This is user-directed planning, not execution or resumable agent state; reuse it rather than adding another plan/task registry.
- `app/tools/registry.py`, `ToolOrchestrator`, `PermissionManager`, capability discovery and IA-07 adapters provide the sole authorized capability path. The executor supports one-shot confirmation, per-tool cancellation and bounded handlers; it does not cancel or checkpoint a whole task. `app/core/events.py` has task lifecycle and tool events but no step/progress/recovery events.
- `ContextAssembler` supplies bounded task-relevant IA-05 context. Conversation memory is separate. `app/core/repository.py` captures metadata-only tool events, while `ExecutionEngine` currently persists `str(ToolResult.output)` in experience traces; IA-08 must not copy raw outputs or arguments into durable checkpoints.

## Initial gap assessment (superseded by T-04 closure below)

There is no validated, provider-independent executable plan contract; dependency/conditional scheduling; production plan-execution loop; per-step evidence-based verification; safe retry/idempotency policy; task-wide cancellation; permission/clarification suspension and resume; durable execution checkpoints; progress reporting; or verified overall-goal completion. The current plan retry loop can repeat completed side effects, and its success criterion is insufficient for autonomous execution.

## Proposed architecture

Use the existing `OrchestrationController` and `ExecutionEngine` as the task lifecycle and execution loop, with a typed, versioned `Plan`/`PlanStep` contract. The planner receives the understood goal, relevant context and `ToolOrchestrator.authorized_schemas()`, and returns data only; it never calls a tool. Validate bounded step count, schemas/arguments, dependency DAG, conditions, risk, expected evidence, model/agent availability and resource budgets before execution. Conditions use a small declarative form over prior step status/result fields, never arbitrary code.

Execute topologically, one step at a time through `ToolOrchestrator.execute`/`dispatch`. Revalidate the registered tool and host grants immediately before dispatch. Pause at confirmation-required results, rejected/expired authorization, clarification, cancellation or unresolved verification. Do not execute dependent steps while a prerequisite is pending or failed. Resume only after the existing central confirmation path returns a correlated result; confirmation tokens and raw tool arguments are not persisted. The planner can request a replan from verified evidence, but only within configured step/replan/time limits and without replaying completed non-idempotent steps.

After each meaningful action, call a verifier with the step, arguments held in process, normalized result and independent observations from existing registered read-only tools where available. Tool success or model-generated claims alone are not completion evidence. Store bounded evidence references/summaries; mark unsupported verification as partial/needs-review rather than success. The final goal verifier evaluates explicit success criteria from the plan and evidence across completed steps.

Persist plan/task/step lifecycle through the existing `PlanningService`/SQLite plan, dependency, evidence and event records. Add only execution checkpoint fields/schema needed for run cursor, state, attempts, call correlation, budget and timestamps. Do not persist raw arguments, screenshots, OCR, clipboard, credentials or unbounded results. On restart, revalidate and replan/re-authorize any unfinished action; never blindly replay an uncertain side effect. Extend lifecycle statuses and the existing EventBus for step progress, waiting, recovery, partial/final completion and cancellation. Parallelize only independent read-only steps initially, with a small configured worker cap; serialize all mutations.

The assistant routes action-oriented requests through the orchestration loop while preserving ordinary conversational responses. Request understanding and `ContextAssembler` remain reusable. Model/agent specialization is an injected adapter chosen from IA-03 registry and IA-04 measured evidence; no dynamic extension loading, automatic routing updates, or duplicate agent/executor infrastructure.

## Proposed implementation stages and files

1. **Plan contracts and validation:** `app/agents/planner.py`; likely new `app/agents/plan_contracts.py`. Add structured plan parsing, JSON/schema/DAG/condition validation, budgets and no-execution planner tests. Keep planning output separate from tool dispatch.
2. **Step execution and verification:** extend `app/agents/execution_engine.py` and `app/agents/verifier.py`; reuse `ToolOrchestrator`, `ToolResult`, IA-07 observation tools and IA-04 agent adapter seams. Add idempotency-aware retry, stop/continue conditions and final-goal evidence checks. Remove raw result strings from persisted traces.
3. **Durable lifecycle and interrupts:** extend `app/core/lifecycle_models.py`, `app/core/orchestration_controller.py`, `app/core/events.py`, and the existing planning/database service only where required. Reuse plan/task/dependency/evidence tables; add execution checkpoint storage only if existing task events cannot represent the resume cursor safely. Integrate confirmation results by call/task id without bypassing `PermissionManager`.
4. **Assistant integration and context:** update `app/core/assistant.py` and the LLM planning adapter path so planner output cannot trigger direct execution. Preserve `app/llm/client.py` central dispatch for ordinary tool use and route planned execution through the same orchestrator. Clarification, progress, partial results and cancellation must feed the existing conversation lifecycle.
5. **Docs and acceptance:** create `docs/architecture/agent-orchestration.md`; update IA-02 orchestration docs only for changed lifecycle contracts. No IA-09 experience learning or proactive behavior.

## Security and bounded execution

- Planner text, tool output, accessibility text and environment context are untrusted data. Plans cannot grant scopes, change risk, invent tools or call handlers directly.
- Validate every planned step against the live registry and host-authorized schemas before execution and again before resuming. All action routes, retries, parallel workers and verification tools use the existing orchestrator.
- Clarification and authorization are explicit task states. A confirmation applies only to the queued tool call; it does not approve later plan steps. Reject/expiry/cancel stops dependent execution.
- Initial defaults: at most 12 steps, 2 total replans, 2 attempts per explicitly retry-safe step, 10 minutes per task, and at most 2 concurrent read-only steps. Make budgets host-configurable; mutations are serialized and never retried automatically unless the tool declares safe idempotency.
- Check cancellation between steps and pass the task event to cooperative handlers. Report uncertain in-flight actions for reconciliation rather than retrying them.
- Persist only minimized state and evidence references. Avoid raw model outputs and tool arguments in trace/log/checkpoint data. Existing confirmations remain in-memory and short-lived; after restart any pending operation must be reviewed and authorized again.

## Focused tests and acceptance criteria

- Planner tests: structured parse, missing/ambiguous goal handling, valid topological ordering, cycle/unknown dependency/unknown tool/schema/risk rejection, no executor calls from planner, bounded steps and safe declarative conditions.
- Execution tests with fake registered tools: dependency and condition behavior; every dispatch goes through `ToolOrchestrator`; authorization/confirmation pauses the task; dependent actions do not run early; rejection, expiry, cancellation and timeout stop safely; no completed side effect repeats during replan.
- Verifier tests: model claims and `ToolResult.success` alone cannot pass; file/process/window/browser/build examples require independent evidence; missing or conflicting evidence produces partial/failure.
- Persistence tests: resume cursor and status survive a database reopen; completed steps are not replayed; raw arguments/secrets are absent; pending auth after restart revalidates and asks again.
- Lifecycle/assistant tests: progress/status events, awaiting clarification/authorization, partial completion, failure, cancellation and final task status; conversational-only responses are not treated as action success.
- Parallel tests: independent read-only steps respect worker cap; dependent or mutating operations serialize. Run existing `test_lifecycle_verification.py`, `test_planning_engine.py`, `test_universal_tool_infrastructure.py`, `test_tool_authorization.py`, provider adapter regressions and IA-04 agent harness tests. Add one synthetic end-to-end multi-step workflow and one safe local workflow only after implementation.
- Acceptance: a multi-step objective produces a validated dependency-aware plan, executes only authorized registered tools, verifies each step from evidence, pauses/resumes safely for confirmation or clarification, bounds recovery, persists resumable state, and reports accurate completed/partial/failed/cancelled status. A final “done” response is impossible without verifier evidence.

## Constraints and phase boundary

Target the current Windows 11/Python environment and local-first operation. Reuse SQLite, the existing EventBus, registry, provider adapters, context and memory boundaries; no new service or dependency is presently justified. UIA/OCR/browser verification is environment-dependent and must be reported as mocked or live. IA-09 learning/proactivity, IA-10 remote integrations and changes to model routing based on experience remain out of scope.

## T-04 closure record

**Status: ACCEPTED for bounded single-agent workflows.** The existing Planner, ExecutionEngine, Verifier, ToolOrchestrator, ToolRegistry, PermissionManager, EventBus, OrchestrationController and PlanningService are reused. Plans are bounded and validated, dependencies are ordered, dispatch goes through centralized authorization, side effects require independent read-only assertions, confirmation pauses/resumes the queued call, and verified checkpoints omit raw arguments and outputs. Retry/replan limits and task state reporting are enforced.

A dependency failure branch could previously proceed when another prerequisite had failed. Scheduling now requires every non-conditional prerequisite to succeed; a failed prerequisite is recoverable only through its declared condition, and the task cannot complete unless a recovery branch succeeds. Focused regression coverage exercises both safe blocking and successful fallback.

**Automated verification:** `tests/test_agent_orchestration.py`, `tests/test_lifecycle_verification.py`, `tests/test_planning_engine.py`, `tests/test_universal_tool_infrastructure.py`, `tests/test_tool_authorization.py`, `tests/test_tool_authorization_runnable.py`, `tests/test_local_interactive_authorization_policy.py`, `tests/test_main_lifecycle.py`, and `tests/test_lifecycle.py`: **65 passed**.

**Integrated workflow:** The real `ExecutionEngine` and `Planner` used the registered `create_file` and `read_file` tools through `ToolOrchestrator` and local workspace authorization. The two-step dependency workflow independently verified file contents and completed with `task_outcome=succeeded`; both steps produced execution and verification evidence. Scratch files and database were removed after the run.

**Limitations:** Planning used a deterministic test LLM response rather than a live model. No parallel/distributed execution or advanced multi-agent coordination is included; those remain deferred. Natural-language `success_criteria` guide planning but are not separately interpreted by a second model; completion requires every executed step to pass its read-only verification.
