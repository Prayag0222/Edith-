# VESPER Experience Engine

## Purpose and boundary

The experience engine records operational outcomes for assistant turns. These
records are separate from episodic and structured personal memory and are not
included in memory retrieval or response prompts. Existing conversation rows
remain the source of turn text; experience rows link to them by message ID.

## Current capture flow

`VesperAssistant.respond_stream()` measures a turn and records its
`response_status` as `generated` when at least one non-empty chunk arrives, or
`failed` when response generation raises or produces no chunks. In its
`finally` path it submits a trace
through `ConversationService.record_experience()`. The existing
`BackgroundMemoryWorker` owns an `ExperienceWorker`, which persists it with
`ExperienceStore`. This write is independent of the foreground LLM stream.

The trace stores session and message references, UTC timestamps, elapsed time,
response status, task outcome, exception class, and a JSON list of tool names. The response pipeline
does not yet expose per-turn tool execution events, so tool names are empty.
No task or result text is captured by default. The store API permits explicit
summaries and feedback for later authorized integrations, but callers must
avoid placing sensitive text there without a clear need.

## Response status and task outcome

These fields describe different things:

- `response_status` describes generation: `generated` or `failed`.
- `task_outcome` describes the requested task: `unknown`, `succeeded`,
  `failed`, or `partially_succeeded`.

Normal assistant turns default to `task_outcome=unknown`, regardless of whether
they generated a response or raised an exception. Response generation alone
does not establish task completion. `succeeded` is valid only when a trusted
external signal explicitly verifies completion, such as a user confirmation or
a tool/system result whose contract verifies the requested postcondition.
`failed` and `partially_succeeded` likewise require explicit verified evidence
of that outcome. The evidence metadata stores only its `source` and
`verified=true` marker; the store rejects non-unknown outcomes without both.
VESPER's assistant integration currently supplies no such evidence.

Unknown is a valid and expected outcome: many conversational turns do not
request a verifiable task, and a generated answer is not proof that the user
goal was achieved. Future Learning Engine components should treat `unknown` as
unlabeled evidence, not success or failure, and should evaluate only explicit
verified outcomes as outcome labels.

## Storage and retention

SQLite table `experience_traces` is created additively by the existing schema
initializer. Foreign keys to conversation messages use `ON DELETE SET NULL`,
so removing a message does not delete its trace. Indexes support session and
time ordering. Schema version 5 added `response_status`, `task_outcome`, and
`outcome_evidence` to existing trace tables with additive `ALTER TABLE` steps;
schema version 6 added the user-model evidence and candidate-inference tables;
schema version 7 distinguishes supporting from contradictory inference evidence.
Legacy `status` values and rows remain intact. Existing `success` and `error`
statuses backfill the observable response state; legacy `empty` rows retain a
NULL response status because that value cannot be safely mapped. All migrated
task outcomes default to `unknown`. No existing memory or conversation row is
changed by this feature. Schema version 8 adds `learning_candidates` and
`learning_candidate_evidence`; prior traces are not rewritten.

## Interfaces

- `ExperienceStore.record(...)` validates both statuses, evidence, and duration, stores the
  trace, and resolves asynchronous message persistence receipts in its worker.
- `ExperienceStore.get(trace_id)` and `list_for_session(session_id, limit)`
  return decoded tool-name lists.
- `ExperienceWorker.submit(trace)` queues writes; `wait_until_idle()` is
  available for lifecycle coordination and tests; `close()` drains and stops.
- `BackgroundMemoryWorker` starts, reports, drains, and closes this worker with
  the other background workers.
- `LearningEngine.analyze()` groups only verified `succeeded` and `failed`
  traces that share a non-empty tool-name set. It creates a reviewable
  candidate after at least two successes and confidence of at least 0.67.
  Successful traces are supporting references and failed traces are
  contradictory references. Unknown outcomes, response status, task text and
  result text do not contribute.
- `LearningEngine.review(id, decision)` marks a candidate `accepted` or
  `rejected`. This is a review record only; it does not execute a strategy,
  change assistant behavior, or promote a candidate into a user fact.
- Re-running analysis is idempotent by trace reference. Existing evidence is
  not counted again, and reviewed candidates keep their review status.

The current Learning Engine performs narrow pattern detection over identical
tool sets. It does not evaluate strategies against a baseline, establish causal
relationships, or adapt future execution. An accepted candidate is not an
active strategy.

## Errors and performance

Experience writes use a dedicated thread. Store failures are logged and
retained by the worker; they do not interrupt response streaming. Worker
shutdown drains queued writes and raises if persistence failed, matching the
application's existing explicit cleanup behavior. Trace capture adds only
timestamp/clock reads and a queue submission to the response path.

## OpenJarvis comparison

OpenJarvis's current implementation has a `TraceCollector` agent wrapper that
turns inference, tool, and memory events into ordered trace steps, then saves
complete traces through a SQLite `TraceStore`. Its learning documentation
describes analyzing those traces to improve routing and skill strategies. This
is a useful reference because it shows why ordered step-level records matter
for later evaluation. VESPER's current request pipeline does not expose an
equivalent event stream or verified user outcome, so the initial learning
rules operate only on explicitly verified labels and recorded tool sets. They
do not establish causality or suggest ordering between tools. See the
OpenJarvis repository at https://github.com/open-jarvis/OpenJarvis. Relevant
source paths are `src/openjarvis/traces/collector.py` (`TraceCollector`),
`src/openjarvis/traces/store.py` (`TraceStore`), and
`docs/architecture/overview.md`.

## Tests and limitations

`tests/test_experience_engine.py` checks isolated SQLite persistence, links to
conversation messages, absence of prompt/response text columns, response/task
status independence, verified outcome validation, legacy migration,
background capture, and worker persistence. This implementation does not
capture tool steps, decisions, or verified outcomes from live assistant turns.
The current deterministic rule has limited signal because live traces have no
tool names or verified task labels. It does not yet analyze feedback text,
identify repeated mistakes, retrieve strategies for new tasks, or evaluate
assistant responses. There is no retention policy.
