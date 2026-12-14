"""
Phase 4 Implementation: Model & Provider Management

Architecture:
    - `ProviderManager`: Centralized management of AI providers (registration, config).
    - `ModelCatalog`: Centralized catalog of models with capability metadata.
    - `ModelManager`: Orchestrator utilizing `ProviderManager` and `ModelCatalog`.
    - `RuntimeStateManager`: Authoritative state container (singleton preserved).

Components:
    - `app.llm.provider_manager.ProviderManager`
    - `app.llm.model_catalog.ModelCatalog`

Provider Lifecycle:
    - Registered at startup via `ProviderManager`.
    - Configuration and credentials managed via `settings`.

Model Discovery Lifecycle:
    - Registered into `ModelCatalog`.
    - Capabilities associated in `ModelCatalog`.
    - Availability probed via `ModelManager`.

Assistant Integration:
    - `VesperAssistant` utilizes `runtime_state` to access structured info.

Limitations:
    - Phase 5 (Automatic failover) is explicitly excluded.
"""
