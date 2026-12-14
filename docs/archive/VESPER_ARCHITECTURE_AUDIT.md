# VESPER Architecture Audit

## 1. Executive Summary
VESPER is currently at a critical architectural juncture. While the system demonstrates functional core capabilities (voice interaction, memory, basic conversational intelligence), the architecture suffers from distributed responsibility, intertwined concerns, and fragile integration points, particularly around model selection and error handling. This mission aims to solidify the foundation for a modular, expandable, and resilient AI assistant.

## 2. Current Architecture Overview
The current system is structured as a monolithic application with functional separation:
*   **Core Logic (`app/core/`):** Contains identity, behavior, personality definitions, and configuration.
*   **LLM Orchestration (`app/llm/`):** Contains the core client (`app/llm/client.py`), online provider clients (`llm/online_client.py`), and a model manager (`app/llm/model_manager.py`).
*   **Memory System (`app/memory/`):** A sophisticated subsystem for episodic, semantic, and procedural memory.
*   **Application Entry (`app/main.py`):** Orchestrates the startup of various subsystems (assistant, UI, voice, TTS, memory, etc.).

## 3. Confirmed Architectural Problems
### 3.1 Distributed Personality/Identity
*   Personality instructions and identity definitions are split across `identity.py`, `behavior.py`, and `personality.py`.
*   System prompt construction in `PersonalityManager` is coupled to specific runtime configurations.
*   No strict separation between "what VESPER is" and "how VESPER behaves."

### 3.2 Tight Coupling in LLM/Model Management
*   The `OllamaClient` in `client.py` is misnamed as it handles generic inference calls, including cloud providers.
*   `ModelManager` and `client.py` have complex, circular, or hard-to-follow interactions.
*   Failover logic is missing, leading to brittle inference that halts on provider issues.

### 3.3 Memory Extraction Reliability
*   The `MemoryExtractor` attempts to parse LLM outputs as JSON without explicitly validating that the output *is* from the model and *not* a provider error message.
*   If an LLM provider (e.g., Groq) returns an error string instead of the expected JSON structure, the extractor fails and retries unnecessarily, leading to degradation.

### 3.4 Runtime State Awareness
*   VESPER currently relies heavily on LLM inference to self-identify its active model, rather than querying a reliable, centralized `RuntimeStateManager`.

## 4. Proposed Architectural Changes
To achieve the goals, we will implement the following changes:

### 4.1 Modular Capability Boundaries
*   Define a strict **Protected Core** for identity, personality orchestration, and runtime awareness.
*   Introduce an **Extensions Manager** to handle expandable capabilities (`skills/`, `tools/`, `integrations/`) without direct modification of the protected core.

### 4.2 Centralized Personality & Identity
*   Reorganize `app/core/personality/` to hold a cleaner, modular system for identity, behavior, and tone orchestration.
*   Implement a unified system-prompt builder that is provider-agnostic.

### 4.3 Adaptive Humour Subsystem
*   Implement a new subsystem `app/personality/adaptive_humour/` that stores learned humour preferences in a way that respects the boundaries between personality rules (code) and preferences (runtime data).

### 4.4 Resilient Model Management & Failover
*   Decouple `ModelManager` from `client.py`.
*   Implement an `ActiveModelOrchestrator` that manages failover logic, health checks, and state synchronization across all configured providers.

### 4.5 Robust Memory Extraction
*   Modify `MemoryExtractor` to explicitly handle errors from providers *before* JSON parsing.
*   Introduce an explicit result contract (e.g., structured `Result` or `Either` type) for LLM calls used in memory extraction.

## 5. Implementation Roadmap
1.  **Architecture Mapping & Cleanup:** (Current Phase)
2.  **Personality System:** Centralize identity and behavior into a unified architecture.
3.  **Adaptive Humour:** Build the learning and retrieval engines.
4.  **Runtime Management:** Formalize the registry and state manager.
5.  **Failover Logic:** Implement provider circuit breakers and failover.
6.  **Memory Extraction Fix:** Robust error handling in the extractor.
7.  **Extension Foundation:** Implement the manager and boundaries.
8.  **Testing & Documentation:** Full suite verification and final reporting.
