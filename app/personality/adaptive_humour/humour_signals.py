"""
Humour signal extraction.

Turns a single user utterance (and, optionally, the assistant reply that
prompted it) into structured evidence about VESPER's humour. The extractor is
deliberately conservative: it only reports a signal when the wording is
unambiguous, because the preference model treats every reported signal as
evidence that accumulates over time. A single joke that lands badly must never
be allowed to rewrite a durable preference on its own.

No LLM calls and no storage happen here. This module is pure text analysis so
it stays cheap to run on every turn and trivial to unit-test.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


# Canonical humour styles VESPER knows how to talk about.
KNOWN_STYLES = ("dry", "witty", "sarcastic", "puns", "playful", "deadpan")

# Style synonyms mapped onto the canonical vocabulary above.
_STYLE_ALIASES = {
    "dry": "dry",
    "deadpan": "dry",
    "witty": "witty",
    "wit": "witty",
    "clever": "witty",
    "sarcastic": "sarcastic",
    "sarcasm": "sarcastic",
    "pun": "puns",
    "puns": "puns",
    "wordplay": "puns",
    "playful": "playful",
    "silly": "playful",
    "goofy": "playful",
}


@dataclass
class HumourSignals:
    """Evidence extracted from one conversational turn."""

    # Explicit, unambiguous statements about humour itself.
    explicit_positive: bool = False
    explicit_negative: bool = False

    # Softer conversational cues, e.g. laughing along.
    conversational_positive: bool = False
    conversational_negative: bool = False

    # The user asked for humour right now.
    humour_request: bool = False
    # The user asked for seriousness right now.
    seriousness_request: bool = False

    # The current conversation is not a safe place for jokes.
    serious_context: bool = False

    # Canonical style names the user praised or rejected.
    liked_styles: list[str] = field(default_factory=list)
    disliked_styles: list[str] = field(default_factory=list)

    # Free-form humour patterns the user called repetitive or unwelcome.
    repetitive_patterns: list[str] = field(default_factory=list)

    @property
    def has_feedback(self) -> bool:
        """True when the turn carries any humour-relevant evidence."""
        return any(
            (
                self.explicit_positive,
                self.explicit_negative,
                self.conversational_positive,
                self.conversational_negative,
                self.humour_request,
                self.seriousness_request,
                self.liked_styles,
                self.disliked_styles,
                self.repetitive_patterns,
            )
        )


def _matches(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


_EXPLICIT_POSITIVE = (
    r"\b(?:i (?:really )?(?:love|like|enjoy|appreciate) (?:your )?"
    r"(?:jokes?|humou?r|wit|banter|sarcasm))\b",
    r"\b(?:that|this) (?:was|is) (?:really |so |pretty )?"
    r"(?:funny|hilarious|witty|amusing)\b",
    r"\b(?:you(?:'re| are) (?:really |so |pretty )?funny)\b",
    r"\b(?:keep (?:the )?(?:jokes?|humou?r|banter) coming)\b",
    r"\b(?:more (?:jokes?|humou?r|banter))\b",
    r"\b(?:good (?:one|joke))\b",
)

_EXPLICIT_NEGATIVE = (
    r"\b(?:stop (?:the )?(?:jokes?|joking|humou?r|banter|sarcasm))\b",
    r"\b(?:no more (?:jokes?|humou?r|banter|sarcasm))\b",
    r"\b(?:that|this) (?:was|is) not funny\b",
    r"\b(?:not funny)\b",
    r"\b(?:i (?:don'?t|do not) (?:like|enjoy|want) (?:your )?"
    r"(?:jokes?|humou?r|sarcasm|banter))\b",
    r"\b(?:i hate (?:your )?(?:jokes?|humou?r|sarcasm))\b",
    r"\b(?:stop being (?:funny|sarcastic|witty))\b",
    r"\b(?:enough (?:with the )?(?:jokes?|humou?r|sarcasm))\b",
    r"\b(?:less (?:jokes?|humou?r|sarcasm))\b",
    r"\b(?:cut the (?:jokes?|sarcasm|wisecracks))\b",
)

_HUMOUR_REQUEST = (
    r"\b(?:tell me a joke)\b",
    r"\b(?:make me laugh)\b",
    r"\b(?:say something funny)\b",
    r"\b(?:be funny|be witty)\b",
    r"\b(?:another joke)\b",
)

_SERIOUSNESS_REQUEST = (
    r"\b(?:be serious)\b",
    r"\b(?:let'?s be serious)\b",
    r"\b(?:this is serious)\b",
    r"\b(?:i'?m serious|i am serious)\b",
    r"\b(?:no jokes? (?:right now|please|today))\b",
    r"\b(?:serious answers? only)\b",
    r"\b(?:just (?:give me )?(?:the )?(?:facts|answer))\b",
)

_CONVERSATIONAL_POSITIVE = (
    r"\b(?:haha|hahaha|lol|lmao|rofl)\b",
    r"\b(?:that'?s (?:a )?good one)\b",
    r"\b(?:cracked me up|made me laugh|made my day)\b",
)

_REPETITION = (
    r"\b(?:same joke(?:s)? (?:again|every time))\b",
    r"\b(?:that joke again)\b",
    r"\b(?:you (?:keep|always) (?:repeating|using) (?:the )?"
    r"(?:same )?(?:jokes?|lines?|puns?))\b",
    r"\b(?:stop repeating (?:the )?(?:jokes?|same))\b",
    r"\b(?:getting (?:old|repetitive))\b",
    r"\b(?:heard (?:that|this) one before)\b",
)

# Serious/sensitive/urgent subject matter. Deliberately high-precision: these
# only suppress humour for the current turn, they never change a preference.
_SERIOUS_CONTEXT = (
    r"\b(?:emergency|urgent|critical|asap)\b",
    r"\b(?:died|death|funeral|passed away|grief|grieving|mourning)\b",
    r"\b(?:cancer|tumou?r|diagnos\w+|hospital|surgery|heart attack)\b",
    r"\b(?:depress\w+|suicid\w+|self[- ]harm|anxiety attack|panic attack)\b",
    r"\b(?:i'?m (?:really |so )?(?:sad|upset|angry|furious|devastated|heartbroken))\b",
    r"\b(?:i (?:lost|lose) my job|fired|laid off)\b",
    r"\b(?:divorce|breakup|broke up|left me)\b",
    r"\b(?:production (?:is )?down|outage|data loss|security breach)\b",
    r"\b(?:deadline|exam tomorrow|interview tomorrow)\b",
)


def _styles_in(text: str) -> list[str]:
    found = []
    for alias, style in _STYLE_ALIASES.items():
        if _matches(rf"\b{re.escape(alias)}\b", text) and style not in found:
            found.append(style)
    return found


def extract_humour_signals(
    user_message: str,
    assistant_response: str = "",
) -> HumourSignals:
    """Extract humour evidence from a single conversational turn.

    ``assistant_response`` is used only to recognise which humour pattern the
    user is reacting to when they call it repetitive; it is never treated as
    evidence on its own.
    """
    signals = HumourSignals()
    text = (user_message or "").strip()
    if not text:
        return signals

    signals.serious_context = any(
        _matches(pattern, text) for pattern in _SERIOUS_CONTEXT
    )

    signals.explicit_positive = any(
        _matches(pattern, text) for pattern in _EXPLICIT_POSITIVE
    )
    signals.explicit_negative = any(
        _matches(pattern, text) for pattern in _EXPLICIT_NEGATIVE
    )
    signals.conversational_positive = any(
        _matches(pattern, text) for pattern in _CONVERSATIONAL_POSITIVE
    )
    signals.humour_request = any(
        _matches(pattern, text) for pattern in _HUMOUR_REQUEST
    )
    signals.seriousness_request = any(
        _matches(pattern, text) for pattern in _SERIOUSNESS_REQUEST
    )

    # "Not funny" is a rejection, never a compliment, even if it also contains
    # a style word. Explicit rejection wins over any positive cue in the same
    # sentence so one utterance cannot move the model in both directions.
    if signals.explicit_negative:
        signals.explicit_positive = False
        signals.conversational_positive = False

    styles = _styles_in(text)
    if signals.explicit_negative or signals.seriousness_request:
        signals.disliked_styles = styles
    elif signals.explicit_positive or signals.conversational_positive:
        signals.liked_styles = styles

    if any(_matches(pattern, text) for pattern in _REPETITION):
        pattern_text = (assistant_response or "").strip()
        if pattern_text:
            # Store a short, normalised fingerprint of the offending reply so
            # the engine can steer away from it later.
            fingerprint = " ".join(pattern_text.split())[:160]
            signals.repetitive_patterns.append(fingerprint)
        signals.conversational_negative = True

    return signals
