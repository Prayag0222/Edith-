# VESPER Adaptive Reasoning and Strategy Experiments

## Scope

The current Phase 11 implementation provides versioned, offline experiments
for memory retrieval parameters. It does not modify the running assistant,
prompt templates, tool routing, or retrieval defaults. Approved experiment
versions remain records for review; there is no active-strategy state or
runtime activation path.

This narrow scope reuses the existing deterministic memory benchmark rather
than introducing an unmeasured self-modification mechanism.

## Strategy lifecycle

`StrategyExperimentService.create_retrieval_version(name, config)` accepts a
configuration containing only `top_k` (1–100) and `min_score` (0–1). The
canonical JSON is hashed and stored immutably. Versions increment per name;
repeating the same name and configuration returns the existing version.

`evaluate(strategy_id)` runs the candidate and default retrieval profile
against the same `tests/fixtures/memory_evaluation.json` dataset. The report
records candidate and baseline metrics, metric-by-metric comparisons, dataset
version and SHA-256, evaluator version, configuration, and timestamp. Passing
requires that the candidate does not regress any configured gate:

- Retrieval precision and recall.
- Context relevance.
- Temporal correctness.
- Persistence reliability.
- Conflict handling.
- End-to-end recall.
- Unknown-response safety.

An evaluation is reproducible for the same strategy configuration, evaluator,
and exact dataset bytes. Different dataset bytes create a distinct evaluation
record.

`review(strategy_id, "approved")` requires a passing evaluation. Rejection is
also recorded explicitly. Neither decision activates the profile. Production
retrieval continues to use its existing defaults.

## Data flow

```text
immutable retrieval config version
              │
              ├── candidate run on deterministic memory dataset
              └── default baseline run on the same dataset
                              │
                              ▼
         versioned metrics + dataset/evaluator provenance
                              │
                    explicit approve/reject
```

The evaluator in `scripts/evaluate_memory.py` uses temporary SQLite databases,
deterministic hashed embeddings, fixture extraction output, and a deterministic
context-echo model. It does not call an external model or inspect live user
memories.

## Storage and interfaces

Schema version 10 adds `reasoning_strategy_versions` and
`strategy_evaluations` to the existing SQLite database. Configuration versions
are immutable. Evaluation reports retain baseline settings, metrics, pass
state, evaluator version, dataset version/hash, and timestamp.

Public API:

- `create_retrieval_version(name, config)`
- `get_version(strategy_id)` and `list_versions(name=None)`
- `evaluate(strategy_id, dataset_path=None)`
- `list_evaluations(strategy_id)`
- `review(strategy_id, decision)`

## Limitations

- The experiment surface covers retrieval `top_k` and `min_score` only.
- The benchmark is deterministic and synthetic. It does not evaluate actual
  production model responses or user satisfaction.
- Passing means no regression on the listed fixture metrics; it does not prove
  statistical significance or generalize to new queries.
- No strategy is activated or applied by assistant runtime code.
- Prompt optimization, tool-selection changes, workflow adaptation, and
  experience-based runtime reasoning are not implemented.
- The framework is not autonomous learning and does not modify source code.

`tests/test_adaptation.py` checks version identity, configuration validation,
benchmark recording, review gates, lack of automatic activation, and migration
compatibility using isolated SQLite databases.
