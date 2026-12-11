# Memory Evaluation and Testing

## Purpose

This guide describes the deterministic Phase 6 memory evaluation suite. It
measures extraction scoring, retrieval, context selection, temporal behavior,
persistence, conflict handling, and the assistant response path with a fixed
dataset.

## Run the evaluation

From the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_memory.py
```

The command prints JSON with aggregate metrics and per-case outcomes. Run the
regression tests with:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_memory_evaluation.py tests\test_memory_search_reliability.py tests\test_memory_consolidation.py tests\test_memory_pipeline.py tests\test_memory_background_worker.py tests\test_memory_extractor.py tests\test_memory_diagnostics.py tests\test_memory_extraction_priority.py tests\test_personal_assistant_recall.py -q
```

Each scenario patches the database path to a new temporary SQLite file. The
suite does not read or modify the configured user database, download an
embedding model, call an online provider, or need a running local model.

## Dataset coverage

`tests/fixtures/memory_evaluation.json` is versioned with the code and includes:

- Exact structured facts and user preferences.
- Historical and updated structured values with explicit dates.
- A multi-turn episodic reference.
- Conflicting current values for one key.
- An unknown-information question.
- Explicit extraction gold labels and fixed fixture predictions.

## Metric definitions

- **Extraction precision/recall:** exact `(type, key, normalized value)` matches
  between the fixture prediction and gold labels.
- **Retrieval precision/recall:** direct structured or episodic retrieval
  evidence matched to the case's expected evidence. Context-only neighbors do
  not count as direct retrieval matches.
- **Context relevance:** proportion of expected evidence represented in the
  constructed LLM memory context.
- **Temporal correctness:** historical and updated-value cases contain the
  expected version and exclude the fixture's forbidden stale value.
- **Persistence reliability:** seeded structured records remain readable after
  reopening the service, and SQLite reports `integrity_check = ok`.
- **Conflict handling:** the context exposes all fixture conflict values with
  `CONFLICT`, and the response path reports the disagreement.
- **End-to-end recall:** the assistant response contains the expected evidence
  for known cases. The unknown case is checked separately for a no-match
  response that does not repeat seeded facts.

## Adapters and limits

The evaluator uses deterministic hashed embeddings, fixed extraction outputs,
and a `ContextEchoLLM` adapter. It executes the real `MemoryService` retrieval
and `VesperAssistant.respond()` paths, so it checks persistence, retrieval,
context assembly, and delivery to response generation. The response adapter
echoes evidence instead of reasoning like a production LLM. Consequently,
end-to-end results validate the application path, not real-model answer
quality.

Extraction predictions are fixed fixtures. They deliberately contain one miss
and two false candidates, so the non-perfect extraction scores verify the
precision/recall calculation; they are not a measurement of an installed
provider's extraction quality. For a real-model benchmark, replace the fixture
adapters with a versioned local model and record its model, prompt, and runtime
configuration alongside the output.

The dataset is intentionally small and deterministic. It provides regression
evidence, not statistically representative production precision or recall.
The retrieval fixture currently contains one known multi-turn false positive,
which appears in the per-case JSON to make that limitation visible.

## Current fixture run

The current fixed dataset reports:

| Metric | Result |
| --- | ---: |
| Extraction precision | 0.50 |
| Extraction recall | 0.67 |
| Retrieval precision | 0.875 |
| Retrieval recall | 1.00 |
| Context relevance | 1.00 |
| Temporal correctness | 1.00 |
| Persistence reliability | 1.00 |
| Conflict handling | 1.00 |
| End-to-end recall through the deterministic assistant adapter | 1.00 |
| Unknown response safety | Pass |

These values are expected fixture results, not a claim about live model
performance.
