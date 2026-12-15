"""
Unified model catalog for VESPER.

Purpose:
    Maintains a catalog of all discovered and configured models, including capability metadata.
"""

import logging
from dataclasses import dataclass, field
from typing import Any
from app.core.runtime_state import ModelDescriptor

logger = logging.getLogger(__name__)

@dataclass
class ModelCapabilities:
    """Advertised and verified capability evidence kept separately."""

    advertised: dict[str, bool] = field(default_factory=dict)
    verified: dict[str, bool] = field(default_factory=dict)

    def keys(self) -> list[str]:
        return [k for k, v in self.advertised.items() if v]

    @property
    def reasoning(self) -> bool:
        return self.advertised.get("reasoning", False)

    @property
    def coding(self) -> bool:
        return self.advertised.get("coding", False)

    @property
    def tool_calling(self) -> bool:
        return self.advertised.get("tool_calling", False)

    @property
    def vision(self) -> bool:
        return self.advertised.get("vision", False)

    def snapshot(self) -> dict[str, dict[str, bool]]:
        return {
            "advertised": dict(self.advertised),
            "verified": dict(self.verified),
        }

class ModelCatalog:
    def __init__(self):
        self._models: dict[str, ModelDescriptor] = {}
        self._capabilities: dict[str, ModelCapabilities] = {}

    def register(
        self,
        descriptor: ModelDescriptor,
        capabilities: dict[str, Any] | None = None,
    ) -> None:
        self._models[descriptor.key] = descriptor
        existing = self._capabilities.get(descriptor.key, ModelCapabilities())
        supplied = capabilities or {}
        if "advertised" in supplied or "verified" in supplied:
            existing.advertised.update(supplied.get("advertised", {}))
            existing.verified.update(supplied.get("verified", {}))
        else:
            # Legacy callers supply bare flags. Keep them as claims only.
            existing.advertised.update(supplied)
        self._capabilities[descriptor.key] = existing
        logger.info(f"Model {descriptor.key} registered in catalog.")

    def register_model_capabilities(
        self, key: str, capabilities: dict[str, Any]
    ) -> None:
        existing = self._capabilities.setdefault(key, ModelCapabilities())
        if "advertised" in capabilities or "verified" in capabilities:
            existing.advertised.update(capabilities.get("advertised", {}))
            existing.verified.update(capabilities.get("verified", {}))
        else:
            existing.advertised.update(capabilities)
        logger.info(f"Capabilities for {key} updated.")

    def record_verification(self, key: str, capability: str, supported: bool) -> None:
        self._capabilities.setdefault(key, ModelCapabilities()).verified[capability] = bool(supported)

    def get_capabilities(self, key: str) -> ModelCapabilities:
        return self._capabilities.get(key, ModelCapabilities())

    def snapshot(self, key: str) -> dict[str, dict[str, bool]]:
        return self.get_capabilities(key).snapshot()

    def get_all(self) -> list[ModelDescriptor]:
        return list(self._models.values())

model_catalog = ModelCatalog()
