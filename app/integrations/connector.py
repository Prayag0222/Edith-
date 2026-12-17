"""Small synchronous connector contract; side effects remain ToolSpecs."""

from __future__ import annotations

from typing import Iterable

from app.tools.base import ToolSpec


class IntegrationConnector:
    """Base contract for an explicitly host-approved integration."""

    integration_id: str
    version: str = "1.0.0"

    def connect(self) -> bool:
        return True

    def health_check(self) -> bool:
        return True

    def disconnect(self) -> None:
        pass

    def tool_specs(self) -> Iterable[ToolSpec]:
        return ()
