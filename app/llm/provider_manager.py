"""
Provider Management for VESPER.

Purpose:
    Unified registration, configuration, and credential management for AI providers.
"""

import logging
from dataclasses import dataclass, field
from typing import Dict, Any

logger = logging.getLogger(__name__)

@dataclass
class ProviderConfig:
    name: str
    enabled: bool = True
    base_url: str = ""
    credentials: Dict[str, Any] = field(default_factory=dict)

class ProviderManager:
    def __init__(self):
        self._providers: Dict[str, ProviderConfig] = {}

    def register_provider(self, name: str, base_url: str = "") -> bool:
        if name in self._providers:
            return False
        self._providers[name] = ProviderConfig(name=name, base_url=base_url)
        return True

    def configure_provider(self, name: str, config: Dict[str, Any]) -> bool:
        p = self._providers.get(name)
        if not p:
            return False
        if "base_url" in config:
            p.base_url = config["base_url"]
        if "credentials" in config:
            p.credentials.update(config["credentials"])
        return True

    def get_provider(self, name: str) -> ProviderConfig | None:
        return self._providers.get(name)

    def is_provider_available(self, name: str) -> bool:
        return name in self._providers

    def is_provider_enabled(self, name: str) -> bool:
        p = self._providers.get(name)
        return bool(p and p.enabled)

    def disable_provider(self, name: str) -> bool:
        p = self._providers.get(name)
        if not p:
            return False
        p.enabled = False
        return True

    def enable_provider(self, name: str) -> bool:
        p = self._providers.get(name)
        if not p:
            return False
        p.enabled = True
        return True

provider_manager = ProviderManager()