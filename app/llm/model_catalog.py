"""
Unified model catalog for VESPER.

Purpose:
    Maintains a catalog of all discovered and configured models, including capability metadata.
"""

import logging
from dataclasses import dataclass
from typing import Any
from app.core.runtime_state import ModelDescriptor

logger = logging.getLogger(__name__)

@dataclass
class ModelCapabilities:
    reasoning: bool = False
    coding: bool = False
    tool_calling: bool = False
    vision: bool = False

    def keys(self) -> list[str]:
        return [k for k, v in self.__dict__.items() if v]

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
        self._capabilities[descriptor.key] = ModelCapabilities(**(capabilities or {}))
        logger.info(f"Model {descriptor.key} registered in catalog.")

    def register_model_capabilities(
        self, key: str, capabilities: dict[str, Any]
    ) -> None:
        self._capabilities[key] = ModelCapabilities(**capabilities)
        logger.info(f"Capabilities for {key} updated.")

    def get_capabilities(self, key: str) -> ModelCapabilities:
        return self._capabilities.get(key, ModelCapabilities())

    def get_all(self) -> list[ModelDescriptor]:
        return list(self._models.values())

model_catalog = ModelCatalog()
