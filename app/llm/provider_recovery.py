"""
Provider recovery service for VESPER.

Purpose:
    Tracks provider health, manages cooldowns, and triggers health checks.
    Used by ModelManager to decide when a provider can be retried.
"""

import time
import logging

logger = logging.getLogger(__name__)

class ProviderRecoveryService:
    def __init__(self, cooldown_seconds: float = 60.0):
        self.cooldown_seconds = cooldown_seconds
        self._failures = {}  # provider -> {'last_failure': float, 'count': int}

    def record_failure(self, provider: str):
        """Records a failure for the provider and starts cooldown."""
        now = time.time()
        self._failures[provider] = {
            'last_failure': now,
            'count': self._failures.get(provider, {}).get('count', 0) + 1
        }
        logger.warning(f"Provider {provider} failed. Cooldown initiated.")

    def is_in_cooldown(self, provider: str) -> bool:
        """Checks if the provider is currently in cooldown."""
        if provider not in self._failures:
            return False

        last_failure = self._failures[provider].get('last_failure', 0)
        return (time.time() - last_failure) < self.cooldown_seconds

    def reset(self, provider: str):
        """Resets the provider health status."""
        if provider in self._failures:
            del self._failures[provider]
            logger.info(f"Provider {provider} health reset.")

provider_recovery = ProviderRecoveryService()
