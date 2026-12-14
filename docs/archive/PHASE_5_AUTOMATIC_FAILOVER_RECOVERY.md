"""
Phase 5: Automatic Failover & Provider Recovery — Final Documentation.

Architecture:
    - `FailoverOrchestrator`: Detects failures in `ModelManager.generate_stream`, classifies them, selects alternative models from `ModelCatalog`, and manages retries.
    - `ProviderRecoveryService`: Tracks consecutive failures and manages cooldowns for providers.

Failover Lifecycle:
    1.  Failure detected during inference stream.
    2.  `FailoverOrchestrator` classifies error.
    3.  If retryable/fatal authentication, action taken.
    4.  If provider failure, `ProviderRecoveryService` records failure/cooldown.
    5.  `FailoverOrchestrator` searches `ModelCatalog` for alternatives.
    6.  If alternative found and available, `ModelManager` switches and retries request.
    7.  If failover fails, original provider state is preserved.

Testing:
    - Simulated failures (authentication, provider unavailability) injected via mocks.
    - Verified:
        - Automatic failover switches to valid alternative.
        - Cooldowns prevent immediate retry on failing provider.
        - Previous model is preserved if failover is impossible.
        - No infinite retry loops.

Remaining Limitations:
    - Capability-based selection is basic (hardcoded overrides).
    - Rate limit detection is rudimentary.
"""
