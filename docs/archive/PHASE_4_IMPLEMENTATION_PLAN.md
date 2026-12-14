"""
Implementation plan for Phase 4: Independent Model & Provider Management.

Goal:
    Build an independent, reliable Model & Provider Management subsystem for VESPER,
    enabling structured model discovery, configuration, and verification.

Existing Architecture:
    - `RuntimeStateManager`: The authoritative singleton holding inventory and active state.
    - `ModelManager`: Orchestrates model switching, availability probing, and resolution.
    - Configuration: Flat set of environment variables (`ONLINE_API_KEY`, `OLLAMA_MODEL`, etc.).
    - Capabilities: Hardcoded logic inside `ModelManager`.

Identified Gaps:
    - Provider management is implicit/hardcoded in `ModelManager`.
    - No unified, structured provider registry.
    - Model metadata is largely implicit or hardcoded in `ModelDescriptor`.
    - Verification is tied directly to probing logic in `ModelManager`.

Target Architecture:
    - `ProviderManager`: New service to register, configure, and manage providers (authentication, base URLs).
    - `ModelCatalog`: New service to manage the lifecycle of models (discovery, capability metadata, registration).
    - `ModelManager`: Refactored to act as an orchestrator using `ProviderManager` and `ModelCatalog`.
    - `RuntimeStateManager`: Maintained as the authoritative state container.

Implementation Steps:
    1.  [DONE] Create `app/llm/model_catalog.py` for model metadata/capability management.
    2.  [DONE] Create `app/llm/provider_manager.py` for provider registration/authentication.
    3.  Implement provider registration/authentication logic in `ProviderManager`.
    4.  Implement model discovery/capability mapping in `ModelCatalog`.
    5.  Refactor `ModelManager` to use `ProviderManager` and `ModelCatalog` for initialization and operations.
    6.  Update `RuntimeStateManager` (if needed) for backward-compatible metadata access.
    7.  Implement Phase 4 testing strategy (mock APIs, registration tests).
    8.  Create `docs/PHASE_4_MODEL_PROVIDER_MANAGEMENT.md`.

Exclusions:
    - Phase 5 automatic failover/recovery.
    - UI redesign.

Risks:
    - Tight coupling in `ModelManager` might make refactoring complex.
    - Ensuring backward compatibility with existing `ModelDescriptor` usage.
"""
