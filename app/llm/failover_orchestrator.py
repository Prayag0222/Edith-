"""
Failover Orchestrator for VESPER.

Purpose:
    Detects inference failures, evaluates alternatives, and triggers safe model switches.
"""

import logging
from typing import Optional, Dict, Any
from app.core.runtime_state import ModelDescriptor, runtime_state
from app.llm.model_manager import get_manager
from app.llm.provider_recovery import provider_recovery

logger = logging.getLogger(__name__)

class FailoverOrchestrator:
    def __init__(self):
        self._manager = None

    @property
    def manager(self):
        if self._manager is None:
            from app.llm.model_manager import get_manager
            self._manager = get_manager()
        return self._manager

    def handle_inference_failure(self, provider: str, model: str, error: str) -> Optional[ModelDescriptor]:
        """Classify failure and attempt failover if appropriate."""
        logger.warning(f"Inference failure for {provider}:{model}: {error}")

        # Track failure in recovery service
        provider_recovery.record_failure(provider)

        # 1. Classify error (Is it retryable or provider-fatal?)
        if "Authentication" in error or "Invalid" in error:
            logger.info("Fatal provider error; avoiding immediate failover.")
            return None

        # 2. Select alternative
        active = self.manager.state.active
        candidates = self.manager.state.configured_models()

        for candidate in candidates:
            if candidate.key != active.key and self.manager.is_available(candidate):
                # 3. Capability check (simplified for now, could be enhanced)
                logger.info(f"Failover: Selecting alternative {candidate.key}")
                self.manager.state.set_active(candidate)
                return candidate

        logger.error("No suitable alternative model found for failover.")
        return None

failover_orchestrator = FailoverOrchestrator()
