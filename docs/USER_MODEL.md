# VESPER User Model

## Purpose

The user model organizes VESPER's existing structured memories and maintains a
source-linked evidence ledger. It organizes preferences, goals, habits,
projects, relationships, and facts while carrying provenance, confidence, and
temporal state. It does not copy conversation text or create a second database
for profile claims.

## Data flow and interface

`StructuredMemoryService.remember()` records an evidence row in the same
transaction as each sourced user claim. Repeating an upsert with the same
message ID is idempotent; a distinct message adds a separate evidence row and
is marked as a reaffirmation. Contradictory values continue through the
existing structured-memory history path, so the earlier claim and its evidence
remain available.

`UserModelService.get_profile(include_history=True)` reads structured records
through `StructuredMemoryService.get_all()`, loads their evidence, and resolves
source message roles in batched SQLite lookups. The profile returns:

- `claims`: one entry per structured memory, with memory ID, dimension, type,
  key/value, confidence, evidence count and references, explicit evidence
  attribution, observation pattern, epistemic state, temporal state, source
  message ID, and validity dates.
- `dimensions`: categorized claim lists. Unsupported dimensions are present as
  empty lists so absence is not presented as a user attribute.
- `uncertainties` and `outdated_assumptions`: explicit subsets for consumers.
- `repeated_observations`: claims with at least two distinct source messages.
- `inferences`: separately stored candidates with category, confidence,
  timestamps, supporting evidence, contradictory evidence, and review status.
  Candidates remain separate from explicit claims unless an explicit review
  marks the inference confirmed; even then, it is not copied to structured
  memory.

An existing record is labeled `explicit_user_statement` only when its linked
source rows exist and have role `user`; independent recurrence is represented
separately as `observation_pattern=repeated_observation`. Missing sources and
non-user sources are labeled `unknown` and epistemically uncertain. A confidence score below
0.7 or missing confidence also marks a claim uncertain. A historical row or a
record whose `valid_to` date has passed is marked outdated. Confidence is not
treated as verification.

## Candidate inference policy

`generate_candidate_inferences()` applies conservative deterministic rules
after evidence from at least two distinct conversation sessions:

- Repeated `response_style`, `communication_style`, or `verbosity`
  preferences can produce a `communication_preferences` candidate.
- Repeated explicit goals can produce a `priorities_and_goals` candidate.
- Repeated project claims can produce a `recurring_interests` candidate.
- Repeated habit claims can produce a `working_patterns` candidate.

Candidate confidence is based on the mean confidence of unique supporting
evidence, at most one source per conversation session, and capped by each rule.
Multiple statements in one session remain visible in the evidence ledger but
do not count as independent observations or add extra weight to the inference.
Replaying an existing source does not add evidence or change confidence. A new
independent source can update the confidence estimate; evidence count alone
does not boost it. Conflicting source evidence is linked with the
`contradictory` role and remains visible.

`propose_inference(...)` can store other candidates, but supporting evidence
must include one source from each of two or more distinct non-null conversation
sessions, and each reference must resolve to user-sourced ledger evidence.
`review_inference(...)` records
confirmation or rejection against a user-message ID; it does not rewrite or
promote a structured fact.

Technical capabilities and knowledge areas remain empty unless explicitly
represented by supported source-backed memory; project mentions alone do not
establish skill or expertise. Candidate generation is opt-in and deterministic;
it does not call an LLM, train a model, or run in the response path. A later
explicit claim with a conflicting key remains current according to
structured-memory update rules, while candidates retain the conflict and its
evidence reference.

Consumers should use only current claims for present-tense personalization,
keep uncertain claims qualified, and treat outdated records as history. This
phase does not inject the profile into prompts, change retrieval, or perform
learning or model updates.

## Storage, performance, and tests

Schema version 6 added `structured_memory_evidence`,
`user_model_inferences`, and `user_model_inference_evidence`; schema version 7
adds a supporting/contradictory role to inference evidence links. These remain
in the existing SQLite database. The migration backfills only the latest valid user-message
source still present on each legacy structured memory; older supports cannot
be reconstructed and are not fabricated. Existing memory rows and message
history are preserved. Profile reads batch source-role lookups (up to 900 IDs
per query) and do not return raw source-message content.

`tests/test_user_model.py` uses an isolated temporary SQLite database to check
multiple sources, session independence, repeated evidence processing,
duplicate rejection, multiple inference categories, candidate
provenance/confidence, contradictory evidence, historical changes, candidate
review/rejection, migration, unsupported dimensions, uncertainty, and no raw
message text in the profile.
