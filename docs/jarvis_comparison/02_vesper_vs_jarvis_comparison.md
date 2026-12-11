# VESPER vs. Jarvis-Level Systems: Detailed Comparison & Path Forward

## Executive Summary

VESPER is a **strong v0.5 voice assistant** with solid foundations (local-first, hybrid LLM, memory, TTS). Jarvis-level systems (Open Jarvis, Stanford Jarvis) add **proactivity, continual learning, multimodal context, long-horizon agency, and social intelligence**. The gap is architectural, not just "better models."

---

## Component-by-Component Comparison

### 1. Wake Word Detection

| Aspect | VESPER | Jarvis-Level | Gap | Path to Close |
|--------|--------|--------------|-----|---------------|
| **Engine** | ONNX (hey_vesper.onnx) | Porcupine / OpenWakeWord / Ensemble | Low | Swap to OpenWakeWord for multi-user, calibration |
| **Multi-user** | Single model | Per-user voice profiles | Medium | Add speaker embedding + profile switching |
| **False positive rate** | Fixed threshold | Adaptive threshold + context | Medium | Context-aware threshold (lower when expecting command) |

**VESPER Code**: `app/voice_v2/integration/wake_word_adapter.py`, `app/voice_v2/engine.py:243`

---

### 2. Speech-to-Text (STT)

| Aspect | VESPER | Jarvis-Level | Gap | Path to Close |
|--------|--------|--------------|-----|---------------|
| **Engine** | Whisper.cpp (Indic-Transcribe-Flex OpenVINO INT8) | Whisper.cpp / faster-whisper / fine-tuned | Low | Already good; add fine-tuning for domain vocab |
| **Streaming** | Full utterance then process | Real-time streaming with partial results | Medium | Implement streaming STT for lower perceived latency |
| **Multilingual** | English + Hindi (basic) | 50+ languages, code-switching | Medium | Add language ID + dynamic model switching |
| **Speaker Diarization** | None | Who spoke when (multi-user) | High | Add pyannote.audio / NeMo diarization |

**VESPER Code**: `app/voice_v2/recognition/stt_engine.py`, `app/voice_v2/engine.py:305`

---

### 3. Natural Language Understanding (CRITICAL GAP)

| Aspect | VESPER | Jarvis-Level | Gap | Path to Close |
|--------|--------|--------------|-----|---------------|
| **Approach** | **LLM-centric**: Single prompt does everything | **Modular pipeline**: Intent → Entities → Dialogue → LLM | **Critical** | Add lightweight intent classifier before LLM |
| **Intent Classification** | Implicit in LLM | Explicit (BERT/DistilBERT/Rasa) | High | Train DistilBERT on assistant intents |
| **Entity Extraction** | LLM does it | SpaCy/Duckling + custom NER | High | Add SpaCy pipeline for structured entities |
| **Dialogue State** | ConversationService (20 msg window) | Dialogue manager (slots, forms, context) | High | Implement slot-filling, multi-turn forms |
| **Out-of-domain** | Hallucinates or fails | Explicit OOD detection + fallback | High | Add confidence threshold + "I don't know" path |

**Why this matters**: Modular NLU enables **proactivity** (detect intent without full LLM), **speed** (fast-path for common intents), **debuggability** (inspect each stage), and **learning** (update intent classifier independently).

**VESPER Code**: `app/llm/client.py` (monolithic), `app/core/behavior.py` (prompt-only)

---

### 4. LLM Integration & Reasoning

| Aspect | VESPER | Jarvis-Level | Gap | Path to Close |
|--------|--------|--------------|-----|---------------|
| **Local Models** | Ollama (edith:latest) | Llama.cpp / Ollama / vLLM / TGI | Low | Already flexible |
| **Model Router** | Online-first (Groq→Gemini→Ollama) | Task-aware routing (code→coder, chat→chat) | Medium | Add capability-aware router |
| **Context Window** | 2048 (Ollama num_ctx) | 128K-1M with compaction/sliding | Medium | Implement MemGPT-style memory mgmt |
| **Reasoning** | Single-pass + 1 tool round | CoT / ToT / ReAct / Self-consistency | High | Add multi-step reasoning modes |
| **Planning** | None (reactive) | Task decomposition + execution graph | **Critical** | Implement planner-executor-verifier loop |
| **Structured Output** | Implicit in prompt | JSON Schema / Pydantic / strict mode | Medium | Use `output_config.format` (Claude API) / `strict: true` |

**VESPER Code**: `app/llm/client.py:213-553`, `llm/online_client.py`

---

### 5. Memory & Knowledge (CRITICAL GAP)

| Aspect | VESPER | Jarvis-Level | Gap | Path to Close |
|--------|--------|--------------|-----|---------------|
| **Short-term** | 20-message window | Sliding window + working memory | Medium | Increase window, add working memory buffer |
| **Episodic** | Vector search (SQLite + embeddings) | Vector DB (Chroma/Qdrant) + time-weighted | Medium | Migrate to ChromaDB/Qdrant |
| **Semantic/Structured** | Key-value facts (SQLite) | Knowledge Graph (Neo4j) + structured KB | **High** | Add KG for entity relationships |
| **RAG** | None | Full RAG pipeline (ingest→chunk→embed→retrieve) | **High** | Build document ingestion pipeline |
| **Continual Learning** | Static extraction only | LoRA adapters / Experience replay / EWC | **Critical** | Implement preference learning loop |
| **Memory Operations** | Read-only at inference | Read + Write + Consolidate + Forget | **Critical** | Add memory management actions |
| **Proactive Recall** | None | Surfaces relevant memory unprompted | **Critical** | Add memory salience scoring |

**VESPER Code**: `app/memory/service.py`, `app/memory/manager.py`, `app/memory/workers/`

---

### 6. Text-to-Speech

| Aspect | VESPER | Jarvis-Level | Gap | Path to Close |
|--------|--------|--------------|-----|---------------|
| **Engine** | Piper (Lessac EN, Priyamvada HI) | Piper / Coqui / StyleTTS2 / Bark | Low | Good base |
| **Expressiveness** | Flat, monotone | Prosody, emotion, speaking style | Medium | Add StyleTTS2 or fine-tune Piper |
| **Voice Cloning** | None | RVC / so-vits-svc / OpenVoice | Medium | Optional: add for personalization |
| **Streaming** | Chunked (good) | Sub-100ms first audio | Low | Optimize Piper streaming |
| **Interruption** | None (half-duplex) | Barge-in support | **Critical** | Requires full-duplex audio (see §8) |

**VESPER Code**: `app/voice/tts.py`

---

### 7. Tool Use & Action System (CRITICAL GAP)

| Aspect | VESPER | Jarvis-Level | Gap | Path to Close |
|--------|--------|--------------|-----|---------------|
| **Architecture** | Fast-route regex + Orchestrator | Planner → Executor → Verifier | **Critical** | Implement 3-stage loop |
| **Planning** | None | Task decomposition (CoT/ToT) | **Critical** | Add LLM planner with step budget |
| **Execution** | Direct function calls | Sandbox (Docker/Firecracker/WASM) | High | Add isolated execution environment |
| **Verification** | None | Self-correction, result validation | **Critical** | Add verifier agent/step |
| **Skill System** | Hardcoded tools registry | Modular plugin marketplace | High | Design plugin interface |
| **MCP Integration** | Dormant (instantiated, unused) | First-class MCP client + server | Medium | Wire up MCP bridge |
| **Long-Horizon Tasks** | Single turn only | Multi-step with checkpointing | **Critical** | Add task persistence + resume |

**VESPER Code**: `app/tools/orchestrator.py`, `app/tools/registry.py`, `app/tools/mcp_bridge.py`

---

### 8. Audio Architecture & Duplex (CRITICAL GAP)

| Aspect | VESPER | Jarvis-Level | Gap | Path to Close |
|--------|--------|--------------|-----|---------------|
| **Duplex** | Half-duplex (speak → listen) | Full-duplex (simultaneous) | **Critical** | Redesign audio pipeline |
| **Barge-in** | None | VAD during TTS + cancellation | **Critical** | Add TTS cancellation + concurrent VAD |
| **Echo Cancellation** | Post-TTS double-discard | Real-time AEC (WebRTC/DeepFilterNet) | High | Move AEC to real-time |
| **Speaker Diarization** | None | Who is speaking now | High | Add diarization |
| **Noise Robustness** | GTCRN denoiser | Multi-mic beamforming + denoising | Medium | Add array processing if HW supports |

**VESPER Code**: `app/voice_v2/engine.py`, `app/voice/tts.py:543-659`, `app/main.py:306-414`

---

### 9. Proactivity & Initiative (CRITICAL GAP - MISSING ENTIRELY)

| Aspect | VESPER | Jarvis-Level | Gap | Path to Close |
|--------|--------|--------------|-----|---------------|
| **Event Bus** | None | MQTT / Redis / local pub-sub | **Critical** | Build event bus |
| **Triggers** | None | Time, state, webhook, sensor | **Critical** | Implement trigger system |
| **Routines** | None | YAML/JSON automation | High | Add routine engine |
| **Context Awareness** | None | Calendar, location, apps, screen | **Critical** | Integrate OS sensors |
| **Prediction** | None | Next action, need anticipation | **Critical** | Add prediction model |
| **Interruption Mgmt** | None | Politeness, urgency scoring | High | Implement social intelligence |

---

### 10. Personalization & Learning (CRITICAL GAP)

| Aspect | VESPER | Jarvis-Level | Gap | Path to Close |
|--------|--------|--------------|-----|---------------|
| **User Profiles** | Single user | Multi-user + guest mode | Medium | Add profile switching |
| **Preference Learning** | Static extraction | RLHF / Preference alignment / Bandits | **Critical** | Implement learning loop |
| **Vocabulary Adaptation** | None | Learns user's terms/codenames | High | Add custom tokenizer vocab |
| **Behavior Adaptation** | Fixed prompts | Few-shot prompt tuning / LoRA | **Critical** | Add adaptation pipeline |
| **Privacy** | Local-first (but online default) | Federated / Local-only training | Medium | Enforce local-only mode |

---

### 11. Multimodal Context (HIGH GAP)

| Aspect | VESPER | Jarvis-Level | Gap | Path to Close |
|--------|--------|--------------|-----|---------------|
| **Vision** | None | Screen understanding (OCR + VL) | High | Add screen capture + VL model |
| **Camera** | None | Face/gesture/environment | High | Optional: add webcam pipeline |
| **Sensors** | None | Location, motion, ambient | Medium | OS API integration |
| **Fusion** | None | Early/late multimodal fusion | High | Requires unified encoder |

---

### 12. System Architecture

| Aspect | VESPER | Jarvis-Level | Gap | Path to Close |
|--------|--------|--------------|-----|---------------|
| **Process Model** | Single Python process | Microservices / modular daemons | Medium | Extract services (STT, TTS, Memory, NLU) |
| **Communication** | Function calls / Queues | gRPC / MQTT / Redis Streams | Medium | Define service contracts |
| **Observability** | Basic logging | Metrics, tracing, alerting | Medium | Add Prometheus/Grafana |
| **Deployment** | Batch file + venv | Docker / K8s / Systemd | Low | Containerize |
| **Updates** | Manual | OTA / Rolling updates | Low | Add update mechanism |

---

## Priority Roadmap: What to Build First

### Phase 1: Foundation (Do These First - Enable Everything Else)
1. **Full-Duplex Audio** → Enables barge-in, natural conversation
2. **Event Bus** → Enables proactivity, triggers, routines
3. **Modular NLU Pipeline** → Enables fast-path, debuggability, learning
4. **MemGPT-style Memory Management** → Enables long context, proactive recall

### Phase 2: Agency (Core "Jarvis" Capabilities)
5. **Planner-Executor-Verifier Loop** → Multi-step tasks with recovery
6. **Knowledge Graph + RAG** → Structured, queryable knowledge
7. **Continual Learning Loop** → Preference learning, vocabulary adaptation

### Phase 3: Intelligence (Polish & Differentiation)
8. **Multimodal Context** (screen → understanding)
9. **Expressive TTS** (prosody, emotion)
10. **Social Intelligence** (interruption management, politeness)

### Phase 4: Scale & Harden
11. **Microservice Extraction** (independent scaling, deployment)
12. **Observability & Evaluation** (automated regression testing)
13. **Plugin Marketplace** (community extensibility)

---

## VESPER-Specific Advantages to Preserve

Don't lose these while adding Jarvis capabilities:
- ✅ **PriorityRequestLock** - foreground/background inference separation
- ✅ **Hybrid LLM routing** - online/local with fallback (just invert default)
- ✅ **Sentence-chunked TTS streaming** - low perceived latency
- ✅ **Structured fact extraction** - good base for KG
- ✅ **Hibernation** - resource-aware (keeps wake monitor alive)
- ✅ **Fast-route regex** - instant system commands
- ✅ **Dual-language TTS** - EN/HI base for multilingual

---

## Technical Debt to Address First

Before adding features, fix these (they block everything above):
1. **Online-first default** → Change to local-first (`HYBRID_ONLINE_ENABLED=false` default)
2. **Hardcoded API key** in `app/core/config.py:69` → Remove, enforce env-only
3. **Half-duplex loop** in `app/main.py:170-424` → Redesign for cancellation
4. **MCP Bridge dormant** → Wire up or remove
5. **Single-threaded assistant** → Async/await or proper thread pool
6. **No eval harness** → Build benchmark suite before changing behavior