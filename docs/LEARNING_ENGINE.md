# VESPER Learning Engine

## Purpose and boundary

The Learning Engine turns repeated, explicitly verified experience outcomes
into reviewable strategy and failure-pattern candidates. It does not train
model weights, rewrite prompts, execute tools, or modify assistant behavior.
It runs only when `LearningEngine.analyze()` is explicitly called; it is not on
the response path.

## Evidence and rule

`app/experience/learning.py` reads `experience_traces` and accepts only rows
whose task outcome is `succeeded` or `failed` and whose `outcome_evidence`
contains a non-empty source and `verified=true`. It groups rows by ordered
tool sequence and strategy label when available; legacy traces use the sorted
tool-name set. Successful strategies require at least two successful traces
and a success ratio of at least 0.67. Repeated failure patterns require at
least two verified failed traces and a failure ratio of at least 0.67.
The ratio is confidence for this observed association, not proof that the
tools caused the outcome.

Each candidate stores its type, tool sequence, confidence, status, and timestamps.
`learning_candidate_evidence` retains trace IDs and labels successes as
supporting and explicit failures as contradictory; evidence roles are reversed
for repeated failure patterns. Unknown outcomes and response generation status
are never treated as task labels. Repeated analysis
uses unique trace references and does not inflate evidence counts. New
verified traces can update an unreviewed candidate; review status is retained.

Candidates are user-reviewed with `review(candidate_id, "accepted")` or
`review(candidate_id, "rejected")`. Acceptance does not make the candidate an
active strategy or user fact. Model recommendations are generated separately
from repeated live IA-04 evaluations and never change the active route.

## Capability boundaries

- **Pattern detection:** repeated ordered strategy/tool patterns and failure
  patterns are reviewable; they remain descriptive associations, not causes.
- **Strategy evaluation:** not implemented. The confidence value is a
  descriptive success ratio over this group; there is no baseline, controlled
  comparison, or task-normalized evaluation.
- **Causal reasoning:** not implemented. The evidence does not establish that
  a strategy caused success or failure.
- **Strategy adaptation:** not implemented. Accepted candidates are review
  records only; they are not retrieved for tasks, activated, or used to change
  tool selection, prompts, or assistant behavior.

This is therefore an evidence-backed pattern detector, not a self-improving
execution policy.

## Interfaces

- `LearningEngine.analyze()` returns candidates that qualify or existing
  candidates whose evidence was revisited.
- `LearningEngine.list_candidates(status=None)` returns candidates and their
  supporting/contradictory trace references.
- `LearningEngine.review(candidate_id, decision)` records one explicit review.

The analyzer stores no prompts, responses, or summaries. Candidate generation
uses only verified outcomes and tool names. IA-09 traces add task/model/step
correlation, verification source, recovery count and best-effort resource deltas;
raw prompts, arguments and results remain omitted.
have an empty tool list and unknown task outcome, so they do not qualify.

## Storage and compatibility

Schema version 8 adds `learning_candidates` and
`learning_candidate_evidence` inside the existing SQLite database. The
migration is additive and preserves all existing trace, memory, and message
rows. Evidence links are foreign-keyed to traces and are removed only if the
referenced trace is explicitly deleted.

## Evaluation and limitations

Tests use temporary SQLite databases. They cover verified outcome filtering,
candidate thresholds, confidence, idempotent reprocessing, contradictory
traces, review and rejection, and preservation of reviewed status. The current
rule recognizes only identical recorded tool sets. It cannot identify tool
ordering, task similarity, causal success, repeated mistake reasons, or
feedback meaning. These require richer trace events and outcome capture.
