# PHASE 1: Personality & Adaptive Humour Intelligence

## Architecture
VESPER uses a centralized `PersonalityManager` to ensure consistent behaviour across all LLM providers (Ollama, Gemini, etc.).

### Components
- `PersonalityManager`: Central orchestrator, builds the system prompt injecting identity, runtime context, and humour guidance.
- `HumourEngine`: Manages humour application and adaptation. Suppresses humour in serious contexts and uses learned preferences.
- `HumourPreferenceManager`: Persists humour preferences in `StructuredMemoryService`.
- `HumourSignals`: Pure text analysis module to extract user sentiment towards humour from conversational turns.

## Humour Intelligence
Humour adaptation is gradual, evidence-based, and persistent.

### Decision Flow
1. **Context Analysis**: `HumourEngine` receives user input and checks for "serious context" (keywords indicating crisis or urgent professional need). If found, humour is suppressed immediately.
2. **Preference Retrieval**: Valid preferences are loaded from persistent `StructuredMemoryService`.
3. **Application**: `HumourEngine` converts preferences into a compact instruction block for the system prompt.
4. **Signal Extraction**: Conversational signals (e.g., explicit feedback, requests, laughing) are extracted by `HumourSignals` at the end of the turn.
5. **Adaptation**: `HumourEngine` updates stored preferences based on signals (e.g., higher intensity on positive feedback, lower on negative).

## Testing
Comprehensive automated tests are established for both personality consistency and adaptive humour.

### Execution Results
- `app/personality/adaptive_humour/tests/test_adaptive_humour.py`:
  - `test_preference_persistence`: Confirms humour preferences survive re-initialization.
  - `test_humour_engine_adaptation`: Confirms humour intensity and style application and suppression.
  - Result: **OK**
- `app/core/personality/tests/test_personality.py`:
  - `test_behavior_present`: Verifies behaviour rules are included.
  - `test_identity_contains_name`: Verifies identity consistency.
  - `test_system_prompt_generation`: Verifies system prompt structure.
  - Result: **OK**

## Known Limitations
- Adaptation requires repeated, consistent user signals to make large preference shifts.
- Humour suppression relies on detecting specific patterns and serious keywords; it may not detect all serious contexts.
