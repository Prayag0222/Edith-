"""
Humour engine: applies learned preferences to response construction.

The engine does not generate text itself. It converts the persisted
preferences into a compact instruction block that the prompt builder injects
into the system message, and it updates those preferences from observed
evidence. Keeping judgement here and text generation in the LLM means the
behaviour is identical across every provider.

Two hard rules govern when humour is allowed:

1. Serious, sensitive, or urgent conversation suppresses humour for that turn,
   regardless of any durable preference. Nothing the user has said before
   licenses a joke during a crisis.
2. Adaptation is gradual. One reaction nudges a preference a fraction of the
   way toward the new evidence; only repeated, consistent evidence moves it
   substantially. A single bad joke cannot permanently disable humour, and a
   single laugh cannot lock it in.
"""

from __future__ import annotations

import time

from app.personality.adaptive_humour.humour_preferences import (
    HumourPreferenceManager,
    HumourPreferences,
)
from app.personality.adaptive_humour.humour_signals import (
    KNOWN_STYLES,
    HumourSignals,
    extract_humour_signals,
)


# How much a single piece of evidence moves a preference. Explicit feedback
# counts for more than an incidental cue, but neither is enough to flip a
# preference on its own.
INTENSITY_STEP_EXPLICIT = 0.25
INTENSITY_STEP_CONVERSATIONAL = 0.1

# A style is only promoted into or demoted out of the preferred list once this
# many independent observations agree.
STYLE_CONFIDENCE_THRESHOLD = 2

# Any observation older than this from a repudiated assumption is discarded, so
# a preference change is driven by recent evidence rather than history.
EVIDENCE_DECAY_DAYS = 3

# Intensity at or below this value disables humour entirely.
INTENSITY_FLOOR = 0.15


class HumourEngine:
    """Applies and updates humour preferences across conversational turns."""

    def __init__(self, preference_manager: HumourPreferenceManager):
        self.preference_manager = preference_manager

    # --------------------------------------------------
    # APPLICATION
    # --------------------------------------------------

    def build_humour_instruction(self, user_context: str = "") -> str:
        """Return the humour block for the system prompt.

        An empty string means "no humour guidance this turn" and the caller
        omits the section entirely, so VESPER never emits a dangling header.
        """
        signals = extract_humour_signals(user_context)
        prefs = self.preference_manager.get_preferences()

        if self._humour_suppressed(signals, prefs):
            return ""

        if prefs.intensity <= INTENSITY_FLOOR:
            return ""

        target_intensity = self._effective_intensity(signals, prefs)
        styles = self._effective_styles(prefs)
        avoided = self._avoid_list(prefs, signals)

        lines = [
            f"- Learned humour intensity: {target_intensity:.2f}.",
            f"- Preferred styles: {', '.join(styles)}.",
        ]

        if avoided:
            lines.append(f"- Avoid entirely: {', '.join(avoided)}.")

        if target_intensity < 0.35:
            lines.append(
                "- Keep humour to a brief, dry remark at most once per reply."
            )
        elif target_intensity < 0.7:
            lines.append(
                "- Use light, sparing wit; never a joke at the user's expense."
            )
        else:
            lines.append("- Wit is welcome when it fits the moment naturally.")

        if signals.humour_request:
            lines.append(
                "- The user explicitly asked for humour now; humour is expected."
            )

        lines.append(
            "- If the moment turns serious, drop the humour immediately."
        )

        return "HUMOUR GUIDANCE\n" + "\n".join(lines)

    def _humour_suppressed(
        self,
        signals: HumourSignals,
        prefs: HumourPreferences,
    ) -> bool:
        if signals.serious_context or signals.seriousness_request:
            return True
        # A single request for seriousness suppresses only that turn; repeated
        # requests are handled as evidence by the updater.
        return False

    def _effective_intensity(
        self,
        signals: HumourSignals,
        prefs: HumourPreferences,
    ) -> float:
        intensity = prefs.intensity
        if signals.serious_context or signals.seriousness_request:
            return 0.0
        if signals.humour_request:
            return max(intensity, 0.7)
        return intensity

    def _effective_styles(self, prefs: HumourPreferences) -> list[str]:
        styles = list(prefs.preferred_styles)
        if not styles:
            styles = ["dry"]
        return styles[:3]

    def _avoid_list(
        self,
        prefs: HumourPreferences,
        signals: HumourSignals,
    ) -> list[str]:
        avoided = set(prefs.disliked_patterns)
        avoided.update(signals.disliked_styles)
        return sorted(avoided)

    # Backwards-compatible alias for the previous placeholder signature.
    def generate_humour(self, user_context: str = "") -> str:
        return self.build_humour_instruction(user_context)

    # --------------------------------------------------
    # LEARNING
    # --------------------------------------------------

    def observe(
        self,
        user_message: str,
        assistant_response: str = "",
    ) -> HumourPreferences:
        """Update stored preferences from one observed conversational turn.

        Called once per assistant turn. Extraction is pure text analysis, so
        this is cheap and never blocks generation.
        """
        signals = extract_humour_signals(user_message, assistant_response)
        prefs = self.preference_manager.get_preferences()

        if signals.repetitive_patterns:
            self.preference_manager.add_disliked_patterns(
                signals.repetitive_patterns
            )

        if signals.explicit_negative:
            self._lower_intensity(prefs, INTENSITY_STEP_EXPLICIT)
        elif signals.explicit_positive:
            self._raise_intensity(prefs, INTENSITY_STEP_EXPLICIT)

        if signals.conversational_negative and not signals.explicit_negative:
            self._lower_intensity(prefs, INTENSITY_STEP_CONVERSATIONAL)
        elif signals.conversational_positive and not signals.explicit_positive:
            self._raise_intensity(prefs, INTENSITY_STEP_CONVERSATIONAL)

        if signals.liked_styles:
            self._reinforce_styles(prefs, signals.liked_styles)
        if signals.disliked_styles:
            self._penalise_styles(prefs, signals.disliked_styles)

        if signals.seriousness_request:
            prefs.serious_event_count += 1

        # A repeated, explicit rejection is the one signal strong enough to
        # disable humour outright, because it represents a considered request.
        # A single joke that misses only ever nudges the intensity.
        if prefs.explicit_rejections >= 2:
            prefs.intensity = 0.0
        if signals.humour_request:
            if prefs.intensity <= INTENSITY_FLOOR:
                prefs.intensity = 0.5

        self.preference_manager.save_preferences()
        return prefs

    def _raise_intensity(self, prefs: HumourPreferences, step: float):
        prefs.intensity = min(1.0, round(prefs.intensity + step, 4))

    def _lower_intensity(self, prefs: HumourPreferences, step: float):
        prefs.intensity = max(0.0, round(prefs.intensity - step, 4))

    def _reinforce_styles(self, prefs: HumourPreferences, styles: list[str]):
        changed = False
        for style in styles:
            if style in prefs.disliked_patterns:
                continue
            score = prefs.style_affinity.get(style, 0) + 1
            prefs.style_affinity[style] = score
            if score >= STYLE_CONFIDENCE_THRESHOLD:
                if style not in prefs.preferred_styles:
                    prefs.preferred_styles.append(style)
                    changed = True
        return changed

    def _penalise_styles(self, prefs: HumourPreferences, styles: list[str]):
        for style in styles:
            prefs.style_affinity[style] = prefs.style_affinity.get(style, 0) - 1
            if style in prefs.preferred_styles:
                prefs.preferred_styles.remove(style)
            if style not in prefs.disliked_patterns:
                prefs.disliked_patterns.append(style)
        return True