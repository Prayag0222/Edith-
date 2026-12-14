"""
Implementation plan for Phase 6: System Integration, Memory Routing & Security.

Goal:
    Integrate existing subsystems into a coherent, secure architecture and strengthen security boundaries.

Existing Architecture:
    - `VesperAssistant` (assistant.py): Main entry point for conversational interaction.
    - `RuntimeStateManager` (runtime_state.py): Authoritative singleton for inference configuration.
    - Memory subsystem (`app/memory/`): Structured and vector-based storage.
    - Experience/Learning systems (`app/experience/`): Background workers and learning loops.
    - Extension registry (`app/extensions/`): Plugin management.

Identified Gaps/Integration Issues:
    - Assistant needs to consistently utilize structured memory for context, not just generic LLM prompts.
    - Security boundaries for memory access need enforcement.
    - Extension permission mechanisms need validation against recent changes.
    - Runtime consistency: ensure all components respect `RuntimeStateManager` state.

Proposed Integration Changes:
    - `VesperAssistant`: Refactor to centralize memory context retrieval and runtime state injection.
    - Memory: Ensure routing prevents unauthorized access to conversational experience records vs. knowledge records.
    - Security: Centralize credential redaction in `Assistant` logging.
    - Runtime: Ensure all background tasks use the same authoritative `RuntimeStateManager`.

Security Improvements:
    - Sanitize logs for sensitive credentials from providers.
    - Enforce permission checks for extension-triggered actions.

Testing Strategy:
    - Integration tests: Verify `VesperAssistant` interaction with memory and runtime state.
    - Security tests: Verify credential disclosure in logs and unauthorized memory access.
    - Regression tests: Ensure Phases 1-5 functionality remains unchanged.

Risks/Exclusions:
    - Do NOT rebuild memory.
    - Do NOT redesign voice/STT/TTS or tool-calling.
    - Ensure no circular dependencies arise from refactoring `VesperAssistant`.

Supersedes: None. This is a new plan file specifically for Phase 6.
Links: Will be linked from `docs/PHASE_6_SYSTEM_INTEGRATION_SECURITY.md`.
Reason for new file: Established project practice (each phase has its own implementation plan).
Verbatim User Instruction: "Create `docs/PHASE_6_IMPLEMENTATION_PLAN.md`."
"""
