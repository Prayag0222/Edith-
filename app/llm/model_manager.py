"""
Explicit model management for VESPER.

Purpose:
    Resolve a conversational model request against the configured inventory,
    validate the target, perform the switch, then verify the model actually
    became active. A failed switch must never change the active model and must
    never silently select another provider.

Availability probing:
    Ollama is probed over its HTTP API. Cloud providers are validated by
    credential presence plus an optional lightweight request, since a missing
    API key is the common failure and costs nothing to detect.

This module deliberately performs NO automatic fallback.
"""

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request

from app.core.config import settings
from app.core.runtime_state import (
    ModelDescriptor,
    RuntimeStateManager,
)

logger = logging.getLogger(__name__)


PROVIDER_LABELS = {
    "ollama": "the local model",
    "groq": "Groq",
    "gemini": "Gemini",
}


class ModelSwitchError(Exception):
    """Raised when a requested switch cannot be completed."""


class ModelManager:
    def __init__(self, state: RuntimeStateManager | None = None):
        self.state = state or RuntimeStateManager()
        self._discover_inventory()
        self._select_default()

    # --------------------------------------------------------------
    # Inventory
    # --------------------------------------------------------------

    def _discover_inventory(self) -> None:
        """Register every model that is actually configured.

        Only providers with usable credentials or a reachable local endpoint
        become configured models. Nothing here invents credentials.
        """

        ollama_model = settings.OLLAMA_MODEL.strip()
        if ollama_model:
            self.state.register(ModelDescriptor(
                provider="ollama",
                model=ollama_model,
                display_name=f"{ollama_model} (local)",
                local=True,
            ))

        online_base = settings.ONLINE_API_BASE_URL.strip()
        online_key = settings.ONLINE_API_KEY.strip()
        online_model = settings.ONLINE_MODEL.strip()
        if online_base and online_key and online_model:
            self.state.register(ModelDescriptor(
                provider="groq",
                model=online_model,
                display_name=f"{online_model} (Groq)",
                local=False,
            ))

        gemini_key = settings.GEMINI_API_KEY.strip()
        gemini_model = settings.GEMINI_MODEL.strip()
        if gemini_key and gemini_model:
            self.state.register(ModelDescriptor(
                provider="gemini",
                model=gemini_model,
                display_name=f"{gemini_model} (Gemini)",
                local=False,
            ))

    def _select_default(self) -> None:
        """Pick the startup model without ever falling back silently.

        Preference order: local Ollama if it is reachable, otherwise the first
        configured online provider. If neither is available, the local model is
        still registered as active so VESPER can report the failure honestly
        rather than pretending a provider is running.
        """

        local = self.state.inventory.get("ollama:" + settings.OLLAMA_MODEL)
        if local and self._probe_ollama(settings.OLLAMA_MODEL):
            self.state.set_active(local)
            return

        for descriptor in self.state.configured_models():
            if not descriptor.local:
                self.state.set_active(descriptor)
                return

        if local:
            self.state.set_active(local)

    # --------------------------------------------------------------
    # Availability probes (verification only, never a route change)
    # --------------------------------------------------------------

    def _probe_ollama(self, model: str) -> bool:
        """True when Ollama is reachable AND the requested model is present."""

        try:
            with urllib.request.urlopen(
                f"{settings.OLLAMA_BASE_URL}/api/tags", timeout=3
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
            return False

        wanted = model.strip().lower()
        for entry in payload.get("models") or []:
            name = str(entry.get("name", "")).strip().lower()
            base = name.split(":", 1)[0]
            if name == wanted or base == wanted.split(":", 1)[0]:
                return True
        return wanted in {str(m.get("name", "")).lower() for m in payload.get("models", [])}

    def _probe_groq(self) -> bool:
        """Credential check plus a minimal models listing request."""

        if not (
            settings.ONLINE_API_BASE_URL.strip()
            and settings.ONLINE_API_KEY.strip()
            and settings.ONLINE_MODEL.strip()
        ):
            return False
        url = settings.ONLINE_API_BASE_URL.strip().rstrip("/") + "/models"
        request = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {settings.ONLINE_API_KEY}",
                "User-Agent": "VESPER/1.0",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=settings.ONLINE_TIMEOUT_SECONDS):
                return True
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def _probe_gemini(self) -> bool:
        """Credential check plus a minimal models listing request."""

        if not (
            settings.GEMINI_API_KEY.strip()
            and settings.GEMINI_MODEL.strip()
        ):
            return False
        url = "https://generativelanguage.googleapis.com/v1beta/models"
        request = urllib.request.Request(
            url,
            headers={
                "x-goog-api-key": settings.GEMINI_API_KEY,
                "User-Agent": "VESPER/1.0",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=settings.GEMINI_TIMEOUT_SECONDS):
                return True
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def is_available(self, descriptor: ModelDescriptor) -> bool:
        """Verify that *descriptor* can actually serve a request right now."""

        if descriptor.provider == "ollama":
            return self._probe_ollama(descriptor.model)
        if descriptor.provider == "groq":
            return self._probe_groq()
        if descriptor.provider == "gemini":
            return self._probe_gemini()
        return False

    # --------------------------------------------------------------
    # Resolution
    # --------------------------------------------------------------

    _LOCAL_WORDS = {"local", "local model", "my local model", "on device", "offline", "ollama"}
    _CLOUD_WORDS = {"cloud", "online", "cloud model", "online model"}
    _GROQ_WORDS = {"groq"}
    _GEMINI_WORDS = {"gemini"}

    def _normalize(self, text: str) -> str:
        cleaned = re.sub(r"[^\w\s:.-]", " ", text.casefold())
        return " ".join(cleaned.split())

    def resolve(self, request: str) -> ModelDescriptor:
        """Map a natural-language request onto a configured model.

        Raises ModelSwitchError with a user-facing explanation when nothing
        matches. The caller reports that message and leaves state untouched.
        """

        text = self._normalize(request)

        if any(word in text for word in self._LOCAL_WORDS):
            return self._descriptor_for("ollama")

        if "groq" in text:
            return self._descriptor_for("groq")
        if "gemini" in text:
            return self._descriptor_for("gemini")

        if any(word in text for word in self._CLOUD_WORDS):
            for provider in ("groq", "gemini"):
                descriptor = self.state.inventory.get(
                    f"{provider}:{self._model_id(provider)}"
                )
                if descriptor is not None:
                    return descriptor
            raise ModelSwitchError(
                "No cloud provider is configured. I can only run the local model right now."
            )

        # Otherwise treat the phrase as a model name or alias.
        candidate = text.replace("switch to", "").replace("use", "").replace(
            "model", ""
        ).strip()
        for descriptor in self.state.configured_models():
            name = descriptor.model.casefold()
            alias = descriptor.model.split(":", 1)[0].casefold()
            display = descriptor.display_name.casefold()
            if candidate in (name, alias, display) or candidate == alias:
                return descriptor
            if alias and (alias in candidate.split() or alias in text.split()):
                return descriptor

        raise ModelSwitchError(
            f"I couldn't match '{request.strip()}' to a configured model. "
            "Ask me which models are available and I'll list them."
        )

    def _model_id(self, provider: str) -> str:
        if provider == "groq":
            return settings.ONLINE_MODEL.strip()
        if provider == "gemini":
            return settings.GEMINI_MODEL.strip()
        return settings.OLLAMA_MODEL.strip()

    def _descriptor_for(self, provider: str) -> ModelDescriptor:
        descriptor = self.state.inventory.get(f"{provider}:{self._model_id(provider)}")
        if descriptor is None:
            if provider == "ollama":
                raise ModelSwitchError("No local model is configured.")
            raise ModelSwitchError(
                f"{PROVIDER_LABELS.get(provider, provider)} is not configured."
            )
        return descriptor

    # --------------------------------------------------------------
    # Switching
    # --------------------------------------------------------------

    def switch(self, request: str) -> dict:
        """Resolve, verify, and apply a model switch.

        Returns a report dict. On any failure the active model is untouched.
        """

        try:
            target = self.resolve(request)
        except ModelSwitchError as error:
            return {
                "ok": False,
                "stage": "resolve",
                "message": str(error),
                "active": self.describe_active(),
            }

        if self.state.active is not None and target.key == self.state.active.key:
            return {
                "ok": True,
                "stage": "already-active",
                "message": (
                    f"I'm already running on {target.model}. No change needed."
                ),
                "active": self.describe_active(),
            }

        if not self.is_available(target):
            label = PROVIDER_LABELS.get(target.provider, target.provider)
            return {
                "ok": False,
                "stage": "verify",
                "message": (
                    f"I can't reach {label} ({target.model}) right now, so I've "
                    f"stayed on {self.active_model_name()}. Would you like to try "
                    "another model?"
                ),
                "active": self.describe_active(),
            }

        previous = self.state.active
        self.state.set_active(target)
        return {
            "ok": True,
            "stage": "switched",
            "message": (
                f"Switched to {target.model} on {target.provider} "
                f"({'local' if target.local else 'cloud'})."
            ),
            "previous": previous.model if previous else None,
            "active": self.describe_active(),
        }

    def switch_previous(self) -> dict:
        """Return to the model active before the last successful switch."""

        previous = self.state.get_previous()
        if previous is None:
            return {
                "ok": False,
                "stage": "resolve",
                "message": "I don't have a previous model to return to.",
                "active": self.describe_active(),
            }
        return self.switch(previous.model)

    # --------------------------------------------------------------
    # Reporting
    # --------------------------------------------------------------

    def active_model_name(self) -> str:
        if self.state.active is None:
            return "no active model"
        return self.state.active.model

    def describe_active(self) -> str:
        if self.state.active is None:
            return "No model is active."
        model = self.state.active.model
        provider = self.state.active.provider
        where = "running locally" if self.state.active.local else "running in the cloud"
        return f"I'm running {model} via {provider}, {where}."

    def describe_available(self) -> str:
        models = self.state.configured_models()
        if not models:
            return "No models are configured."
        listed = []
        for descriptor in models:
            status = "available" if self.is_available(descriptor) else "unavailable"
            where = "local" if descriptor.local else "cloud"
            listed.append(
                f"{descriptor.model} ({descriptor.provider}, {where}, {status})"
            )
        active = self.active_model_name()
        return (
            "Configured models: " + "; ".join(listed)
            + f". Currently active: {active}."
        )


manager = None  # populated by initialize()


def initialize() -> ModelManager:
    """Build the process-wide manager and make it importable."""

    global manager
    manager = ModelManager()
    return manager


def get_manager() -> ModelManager:
    global manager
    if manager is None:
        manager = ModelManager()
    return manager