# VESPER Architecture Reference

**Version**: 1.0 (Post-Stage 1 Consolidation)
**Date**: 2026-12-14
**Status**: Consolidated from Phases 1-7

---

## A. Project Overview

**VESPER** is a local-first personal AI assistant designed for privacy, reliability, and extensibility. It runs entirely on the user's hardware with optional cloud provider support, maintaining full data sovereignty.

### Architectural Philosophy
- **Local-first**: Core inference defaults to local models (Ollama). Cloud is an explicit opt-in.
- **Deterministic state**: Single authoritative `RuntimeStateManager` singleton.
- **Explicit failover**: No silent fallbacks; user controls model selection.
- **Modular extensions**: Capability-based plugin architecture with strict permissions.
- **Structured memory**: Persistent, queryable knowledge separate from conversation history.

### Technology Stack
- **Language**: Python 3.11+
- **Local LLM**: Ollama (HTTP API)
- **Cloud Providers**: Groq, Google Gemini (optional)
- **Voice**: Piper TTS, Whisper STT (via `voice_v2`)
- **Database**: SQLite (WAL mode)
- **UI**: pywebview (desktop), React/Vite (optional web UI in `edith-ui/`)
- **Embeddings**: Local sentence-transformers (CPU/GPU)

### Core Design Principles
1. **No split authority**: One `RuntimeStateManager` owns all inference state.
2. **Failure honesty**: Report failures; never pretend success.
3. **Explicit user control**: Model switches require explicit request.
4. **Security by default**: Credentials redacted; extensions sandboxed.
5. **Observability**: Structured logging for all critical paths.

---

## B. Personality System

### Architecture
- `app/core/personality/manager.py`: `PersonalityManager` builds system prompts.
- `app/core/personality/identity.py`: Static identity (`VESPER_IDENTITY`).
- `app/core/personality/behavior.py`: Behavioral rules and tone.
- `app/personality/adaptive_humour/`: Adaptive humour learning engine.
  - `humour_engine.py`: Core logic.
  - `humour_memory.py`: Persistence.
  - `humour_preferences.py`: User preference tracking.
  - `humour_signals.py`: Signal extraction.

### Capabilities
- Dynamic system prompt construction.
- Humour style adaptation based on user feedback.
- Identity injection into every inference request.

### Limitations
- Humour adaptation is basic; no long-term personality drift modeling.
- No multi-persona support.

---

## C. Extension & Experience Architecture

### ExtensionManager (`app/extensions/registry/manager.py`)
- Discovers extensions via `manifest.json`.
- Validates manifests and permissions.
- Dynamic loading via `importlib`.
- Runtime permission enforcement through `permission_manager`.

### CapabilityDiscoveryEngine (`app/extensions/registry/capability_engine.py`)
- Maps tool names and extension capabilities.
- Detects capability gaps.
- Proposes declarative skill definitions.

### ExperienceEngine (`app/experience/`)
- `store.py`: Persists execution traces.
- `learning.py`: Extracts learning candidates from traces.
- `worker.py`: Background processing.

### Permissions & Boundaries
- Manifest declares required permissions.
- `ExtensionManager._check_permissions` validates against allowlist.
- Extensions receive `permission_manager` at instantiation for runtime checks.
- No `ALL` or `ROOT` permissions permitted.

---

## D. Runtime & System Awareness

### RuntimeStateManager (`app/core/runtime_state.py`)
**Authoritative singleton** (`runtime_state`). All components import this single instance.

**State Tracked**:
- `active` / `previous` model descriptors.
- `inventory`: Configured models with flags (`installed`, `authenticated`, `reachable`, `inference_verified`).
- `provider_health`: Per-provider probe/inference history.
- `system_resource_status`: CPU / memory.
- `extension_status`: Loaded/enabled extensions.
- `last_switch_at`: Timestamp of last model switch.

**Thread Safety**: Single `threading.RLock` guards all mutations.

### System Monitor (`app/main.py::system_monitor`)
- Background thread (10s interval).
- Updates `runtime_state` with `psutil` metrics.
- Updates extension active status.

---

## E. Model & Provider Management

### ModelManager (`app/llm/model_manager.py`)
- **Inventory discovery**: Reads `settings` + `provider_manager` at startup.
- **Availability probes**: Ollama (`/api/tags`), Groq (`/models`), Gemini (`/models`).
- **Resolution**: Natural-language → `ModelDescriptor`.
- **Switching**: Serialized via `_switch_lock`; verifies reachability before promoting.
- **Previous model**: Preserved for "go back" command.
- **Reporting**: `describe_available()`, `describe_runtime()`.

### ProviderManager (`app/llm/provider_manager.py`)
- Registers providers (`ollama`, `groq`, `gemini`).
- Tracks enabled/disabled state.
- Holds base URLs and credentials (from `settings`).

### ModelCatalog (`app/llm/model_catalog.py`)
- Maps model keys → `ModelCapabilities` (reasoning, coding, tool_calling, vision).
- Populated during `ModelManager._discover_inventory`.

---

## F. Automatic Failover & Recovery

### FailoverOrchestrator (`app/llm/failover_orchestrator.py`)
- Invoked from `ModelManager.generate_stream` on inference exception.
- **Classification**:
  - Fatal: Auth errors → no failover.
  - Transient: Timeout, connection, 5xx → failover eligible.
- **Selection**: Iterates `configured_models`, prefers local, checks capabilities.
- **Execution**: Atomic `runtime_state.set_active`, retries request once.

### ProviderRecoveryService (`app/llm/provider_recovery.py`)
- Tracks `consecutive_failures` per provider.
- Cooldown: `BASE_COOLDOWN_SECONDS * 2^(failures - threshold)`.
- `is_in_cooldown(provider)` blocks immediate retry.
- `record_success` resets state.

---

## G. System Integration & Memory

### VesperAssistant (`app/core/assistant.py`)
**Central conversational interface**.
- Injected dependencies: `memory_service`, `runtime_state`.
- Memory context retrieval: `get_memory_context()`.
- Error sanitization: Redacts API keys/tokens from logs.
- Orchestrates `respond_stream` → `llm.generate_stream`.

### MemoryService (`app/memory/service.py`)
- **Conversation memory**: Semantic search + temporal queries.
- **Structured memory**: Key-value facts with validity, confidence, conflicts.
- **Vector storage**: `memory_vectors` + `structured_memory_vectors`.
- **Context builder**: `build_memory_context()` merges both channels, respects token budget.

### MemoryManager (`app/memory/manager.py`)
- High-level extraction and consolidation.
- Runs extraction workers.

### Workers (`app/memory/workers/`)
- `extraction_worker.py`: Extracts structured facts from conversation.
- `persistence_worker.py`: Indexes embeddings.
- `maintenance_worker.py`: Cleanup and consolidation.
- `worker_manager.py`: Coordinates background threads.

### Experience vs. Conversation Separation
- **Conversation** (`messages` table): Raw user/assistant turns.
- **Experience** (`experience_traces` table): Execution metadata, tool usage, outcomes.
- **Structured facts**: Derived from both, stored independently.

---

## H. Security Architecture

### Credential Handling
- All secrets in `app/core/config.py` via `dotenv`.
- Never logged: `VesperAssistant._sanitize_error_for_logging` redacts `api_key`, `token`, `secret`, `Bearer`.
- Provider credentials only in `settings`; never persisted to DB.

### Extension Security
- Manifest validation (`_validate_manifest`).
- Permission allowlist (`_check_permissions`).
- Runtime `permission_manager` injected into extension instances.
- No dynamic code execution from extensions.

### Memory Access
- `MemoryService` methods are the only access path.
- No direct SQL exposure to extensions or external callers.
- Structured memory queries filtered by validity dates and status.

### Execution Restrictions
- No `eval`/`exec` on untrusted input.
- Tool calling via registered `ToolOrchestrator` only.
- Confirmation required for destructive actions.

---

## I. Application Lifecycle

### Startup (`app/main.py::main`)
1. `SingleInstanceGuard` (port lock).
2. `ExtensionManager` + `CapabilityDiscoveryEngine`.
3. `VesperAssistant` (injected deps).
4. `ModelManager` (triggers inventory discovery).
4. `MemoryService` + `MemoryManager` + `BackgroundMemoryWorker`.
5. `ConversationService`.
6. UI (`EdithDesktopWindow`, `EdithUIController`).
7. TTS (`TextToSpeech`).
8. Voice (`VoiceEngine` - wake word + STT).
9. `ApplicationLifecycle` (hibernate timer).
10. System Tray.
11. **Threads**:
    - `system_monitor` (10s).
    - `assistant_runtime` (wake-word loop → continuous conversation).

### Conversation Turn (`run_assistant`)
1. `voice.wait_for_wake_word()`.
2. `voice.listen()` → transcription.
3. `edith.respond_stream()`:
   - `memory_service.get_context()`.
   - `llm.generate_stream()` (with failover).
4. Streaming → TTS queue → `speech_worker`.
5. `conversation.process_user_memory()`.
6. Experience recording.
7. Loop.

### Shutdown
- `request_shutdown()` → `lifecycle.shutdown()`.
- Tray stop, UI close, Voice close, Worker close.
- `ExitStack` callbacks.

---

## J. Directory Structure

```
D:\Edith\
├── app/
│   ├── core/                 # Runtime state, personality, config, lifecycle
│   ├── llm/                  # ModelManager, ProviderManager, ModelCatalog, Failover
│   ├── memory/               # MemoryService, Manager, Workers, Vector/Structured storage
│   ├── conversation/         # ConversationService
│   ├── experience/           # ExperienceEngine, Learning
│   ├── extensions/           # ExtensionManager, CapabilityEngine, SkillBuilder
│   ├── knowledge/            # Knowledge ingestion/retrieval
│   ├── planning/             # Planning engine
│   ├── proactive/            # Proactive intelligence
│   ├── tools/                # Tool registry, orchestrator, permissions
│   ├── ui/                   # Desktop window, system tray, state manager
│   ├── user_model/           # User preference learning
│   ├── voice/                # Legacy voice (Piper/Whisper)
│   ├── voice_v2/             # New voice architecture (OpenVINO STT, Piper TTS)
│   ├── adaptation/           # Adaptive engine
│   └── main.py               # Application entry point
├── docs/
│   ├── VESPER_ARCHITECTURE.md    # THIS FILE (consolidated reference)
│   ├── README.md                 # User-facing documentation
│   └── archive/                  # Historical phase docs (moved here)
├── models/                     # Local model files (ONNX, GGUF)
├── data/                       # SQLite databases
├── scripts/                    # Maintenance scripts
├── tests/                      # Unit and integration tests
├── requirements.txt            # Python dependencies
├── Start_EDITH.bat             # Windows launcher
└── README.md                   # Project overview
```

---

## K. Public Interfaces

| Component | Key Methods |
|-----------|-------------|
| `runtime_state` (singleton) | `describe()`, `set_active()`, `note_probe_result()`, `update_resource_status()` |
| `ModelManager` | `switch(request)`, `switch_previous()`, `describe_available()`, `is_available()` |
| `ProviderManager` | `register_provider()`, `is_provider_enabled()`, `get_provider()` |
| `ModelCatalog` | `get_capabilities(key)`, `register_model_capabilities()` |
| `FailoverOrchestrator` | `handle_inference_failure(provider, model, error)` |
| `ProviderRecovery` | `record_failure()`, `is_in_cooldown()`, `reset()` |
| `MemoryService` | `get_context(text)`, `search_structured_memories()`, `store_message()` |
| `VesperAssistant` | `respond_stream()`, `get_self_description()`, `get_runtime_info()` |
| `ExtensionManager` | `discover_extensions()`, `load_extension()`, `enable_extension()` |

---

## L. Testing Architecture

- **Unit**: `tests/test_*.py` (memory, personality, extensions, runtime, model mgmt).
- **Integration**: `tests/test_phase_*_integration.py` (cross-subsystem).
- **Memory**: `test_memory_end_to_end.py`, `test_memory_pipeline.py`, `test_memory_search_reliability.py`.
- **Failover**: `tests/test_phase_4_management.py`, `tests/test_phase_7_failover.py`.
- **Voice**: `tests/test_voice_*.py`, `tests/edith_voice_benchmark.py`.
- **Fixtures**: `tests/fixtures/memory_evaluation.json`.

**Run**: `python -m pytest tests/` or `python -I -m unittest discover tests`.

---

## M. Known Limitations

1. **No multi-user support**: Single administrator/creator hardcoded.
2. **Voice_v2 dependency gaps**: `sentencepiece` missing for Indic STT; warm-up deferred.
3. **Failover capability matching**: Basic; does not validate context window compatibility.
4. **Rate-limit handling**: Rudimentary; no provider-specific backoff headers parsing.
5. **Extension hot-reload**: Not supported; requires restart.
6. **Database connection leaks**: `ResourceWarning` on unclosed connections under test load.
7. **No automated model discovery**: Ollama tags only probed on demand.
8. **Knowledge engine**: Ingestion exists; retrieval not wired into assistant context.

---

## N. Future Development

- Multi-user / multi-session support.
- Automated local model discovery and tag management.
- Advanced capability-aware failover (context window, quantization).
- Extension marketplace / remote manifest fetching.
- Full knowledge engine integration (RAG over user documents).
- Voice_v2 stabilization (fix `sentencepiece`, optimize OpenVINO pipeline).
- Web UI parity with desktop (`edith-ui/`).

---

*Generated during Stage 1 consolidation. Supersedes all individual Phase 1–7 documents.*