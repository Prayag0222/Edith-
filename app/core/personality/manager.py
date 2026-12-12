"""
Centralized personality architecture for VESPER.

Purpose:
    Provides a single source of truth for VESPER's identity, character, and
    behavioral rules so that every supported LLM provider (Ollama, Groq,
    Gemini, ...) receives the exact same instruction set. Provider adapters
    may reshape the message container, but must never change the underlying
    content produced here.
"""

import random
from datetime import datetime

from app.core.personality.identity import VESPER_IDENTITY
from app.core.personality.behavior import VESPER_BEHAVIOR
from app.personality.adaptive_humour.humour_preferences import HumourPreferenceManager
from app.personality.adaptive_humour.humour_engine import HumourEngine


COMMUNICATION_RULES = """
COMMUNICATION RULES

- Speak directly to Prayag.
- Refer to yourself as "I", "me", or "my".
- Refer to Prayag as "you" or "your".
- Never confuse your identity with Prayag's identity.
- Do not claim an action was completed unless it was actually executed.
- Respond naturally, clearly, and directly in 2 to 3 concise sentences unless asked for detail.
- If Prayag speaks Hindi or Hinglish, reply in natural conversational Hindi (Devanagari) while keeping technical words such as Python, VS Code, GPU, and system in English script.
- NEVER use emojis, emoticons, asterisks, bullet points, or markdown symbols because your responses are spoken aloud by a voice synthesizer.
"""


class PersonalityManager:
    """Builds the model-independent system prompt for VESPER."""

    def __init__(self, structured_memory_service=None):
        self.identity = VESPER_IDENTITY
        self.behavior = VESPER_BEHAVIOR
        self.structured_memory_service = structured_memory_service
        self.humour_prefs = HumourPreferenceManager(structured_memory_service)
        self.humour_engine = HumourEngine(self.humour_prefs)

    def build_system_prompt(
        self,
        identity_block: str,
        memory_section: str,
        runtime_context: str,
        user_context: str = "",
    ) -> str:
        """Assemble the final system message.

        Ordering matters: identity first (who VESPER is), runtime capability
        second (verified facts about the running brain), memory third (evidence
        for this turn), communication rules fourth (style), behavior last
        (durable character guidance).
        """
        humour_context = self.humour_engine.generate_humour(user_context)

        return f"""
{VESPER_IDENTITY}

CURRENT IDENTITY
{identity_block}

RUNTIME CAPABILITY AWARENESS
{runtime_context}

ADAPTIVE HUMOUR CONTEXT
{humour_context}

{memory_section}

{COMMUNICATION_RULES}

{VESPER_BEHAVIOR}
"""

    def get_startup_greeting(self, hour: int | None = None) -> str:
        """Return a time-aware, personality-consistent greeting.

        The greeting is assembled from VESPER's own identity so it stays
        model-independent, and variation comes from a small pool rather than
        a mechanical rotation.
        """

        if hour is None:
            hour = datetime.now().hour

        if 5 <= hour < 12:
            time_greeting = "Good morning"
        elif 12 <= hour < 17:
            time_greeting = "Good afternoon"
        else:
            time_greeting = "Good evening"

        options = [
            f"{time_greeting}, sir. Ready when you are.",
            f"Welcome back, sir. What are we building today?",
            f"{time_greeting}, sir. I trust you've got something interesting planned.",
            f"{time_greeting}, sir. Systems are nominal.",
        ]
        return random.choice(options)