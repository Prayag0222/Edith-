# IA-09 Experience Learning and Adaptive Intelligence

## Evidence and trace capture

The existing SQLite `experience_traces` store remains the task-level record. IA-09 adds task correlation, model/provider, agent and strategy labels, ordered tool names, bounded step evidence, recovery count, and best-effort VESPER process/system memory deltas. `ExperienceStore` validates and strips unrecognized step fields; prompts, arguments, tool outputs, screenshots and user-feedback text are not copied into these fields. User feedback is categorical (`positive`, `negative`, `correction`) and must reference a persisted user message.

`VesperAssistant` maps IA-08 outcomes to the experience schema. Ordinary turns, pending approvals, failed planning and tasks lacking verifier evidence remain `unknown`. A completed task is labeled `succeeded` only with verified step evidence; partial status requires at least one successfully verified step. The stored outcome evidence contains only a source label and verified marker. This avoids treating generated text or raw execution status as a task label.

## Learning candidates

`LearningEngine` continues to use verified traces and existing `learning_candidates` evidence links. It groups recorded successful ordered tool sequences by strategy label and may surface a successful strategy after at least two successes and a 0.67 success ratio. Two or more independently recorded verified failures can surface a `repeated_failure_pattern`. Supporting and contradictory trace IDs remain visible, and candidates require explicit review. A candidate is not executed or injected into a plan automatically. Task failures without an independent outcome signal remain unlabeled and are excluded.

`UserModelService` remains the owner of durable user claims and preference inferences. It attributes claims to user messages, uses independent-session evidence for inferences, retains contradictory evidence and historical state, and requires explicit user review before confirming an inferred preference. Ordinary structured preferences continue to be retrievable through existing memory search; IA-09 does not promote execution patterns into personal facts.

## Evaluation and adaptation

`ModelRecommendationService` reads only saved IA-04 model evaluation JSON with `provenance=live`. It compares a candidate and named baseline on the same versioned dataset/hash and task category, requires repeated trials, and filters for higher pass rate, non-regressed reliability when measured, and a bounded latency ratio. It returns a recommendation with its evidence, not a routing change. The host or user must use the existing explicit `ModelManager` switch flow to change the active model. Mock runs, mismatched datasets and single-run measurements cannot trigger recommendations.

Existing `app/adaptation/StrategyExperimentService` continues to run fixed retrieval configurations against a fixture and baseline, recording versioned results and review decisions. It does not make a live retrieval change. Model, tool and agent selection remain recommendations/evidence only; there is no self-tuning or automatic extension activation.

## Proactive policies

`ProactiveService` stores one-time reminders and EventBus event suggestions in `proactive_policies`. Creating a policy requires a host-provided consent validator and a persisted user-message reference. The application validator accepts scope-specific user requests such as “remind me” or “notify me when”; model output cannot create the consent record. Policies can be listed and revoked. Reminders support timezone-aware due times, cooldown bounds and quiet hours. Event suggestions subscribe to a specific existing `EventType` and honor cooldown/quiet hours. `ProactiveWorker` polls due reminders and publishes `PROACTIVE_SUGGESTION`; the Windows tray displays the bounded suggestion. Suggestions never execute tools. Any separately requested action still uses `ToolOrchestrator`, permission checks and confirmation.

## Capability proposals and protected core

`CapabilityProposalService` stores tool, integration, extension or strategy proposals only when linked to verified trace IDs. A user message can approve or reject the proposal record, but approval does not install, load, enable or execute code. Any future extension change must still pass through host-controlled `ExtensionManager` validation, permission review and explicit activation. No learning component can grant permissions or rewrite protected source.

## Limits and privacy

The trace is metadata-only and best-effort; current execution capture does not include raw arguments/results, model prompt content, GPU consumption or reliable external-provider resource use. A task failure is not labeled `failed` unless an independent outcome contract supplies that label. Successful and failure patterns are descriptive associations, not causal evidence. Live model recommendations depend on comparable evaluation datasets/hardware and are advisory. The scheduler supports one-time reminders and event-type suggestions; it does not perform continuous system/resource monitoring, recurring habit detection, autonomous research or unattended tool actions. Proactive notifications require explicit consent and platform tray notification support.
