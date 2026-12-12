"""
Runtime capability awareness for VESPER.

Purpose:
    Tracks which provider and model are *actually* active so that VESPER can
    answer questions about its own brain from verified runtime state rather
    than from LLM assumptions. Also holds the configured model inventory and
    the previous-model slot used by explicit "return to previous" switches.

This module contains no networking. Availability probes live in
`app.llm.model_manager` so that state and verification stay separate.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ModelDescriptor:
    """A single configured model."""

    provider: str          # "ollama" | "groq" | "gemini"
    model: str             # provider-native model id
    display_name: str      # human-friendly alias used in conversation
    local: bool            # True for Ollama, False for cloud providers
    configured: bool = True

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.model}"


@dataclass
class RuntimeStateManager:
    """Authoritative record of VESPER's current inference configuration."""

    active: ModelDescriptor | None = None
    previous: ModelDescriptor | None = None
    inventory: dict[str, ModelDescriptor] = field(default_factory=dict)

    def register(self, descriptor: ModelDescriptor) -> None:
        self.inventory[descriptor.key] = descriptor

    def set_active(self, descriptor: ModelDescriptor) -> None:
        """Promote *descriptor* to active, remembering the previous one."""
        if self.active is not None and self.active.key != descriptor.key:
            self.previous = self.active
        self.active = descriptor

    def get_previous(self) -> ModelDescriptor | None:
        return self.previous

    def active_provider(self) -> str:
        return self.active.provider if self.active else "unknown"

    def active_model(self) -> str:
        return self.active.model if self.active else "unknown"

    def is_local(self) -> bool:
        return bool(self.active and self.active.local)

    def configured_models(self) -> list[ModelDescriptor]:
        return [m for m in self.inventory.values() if m.configured]

    def runtime_context(self) -> str:
        """Text block injected into the system prompt.

        Kept compact and factual so the model can quote it directly.
        """
        if self.active is None:
            active_line = "Active model: not yet initialized"
        else:
            active_line = (
                f"Active model: {self.active.model} "
                f"(provider: {self.active.provider}, "
                f"local: {'yes' if self.active.local else 'no'})"
            )
        inventory = ", ".join(
            f"{m.display_name}" for m in self.configured_models()
        ) or "none configured"
        return (
            f"{active_line}\n"
            f"Configured models: {inventory}\n"
            "Answer questions about your current model/provider from this "
            "block only. Never guess."
        )

# Singleton instance for the whole application
runtime_state = RuntimeStateManager()
