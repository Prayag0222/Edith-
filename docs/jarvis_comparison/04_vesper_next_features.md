# VESPER Next: Feature Proposal & Roadmap to Jarvis-Level

## Current State: VESPER v0.5
Solid local-first voice assistant with hybrid LLM, memory, tools, and hibernation.

## Target State: VESPER v1.0 "Jarvis-Class"
Proactive, continually learning, multimodal, long-horizon agent that feels like a colleague.

---

## Phase 1: Foundation Repair (Months 1-2)
*Prerequisites for everything else. No new features until these are solid.*

### F1.1 Full-Duplex Audio Pipeline
**Problem**: Current half-duplex (speak → listen) prevents natural conversation, barge-in, interruption.
**Solution**:
- Redesign `VoiceEngine` to run VAD *during* TTS playback
- Add TTS cancellation (stop synthesis mid-chunk on user speech)
- Implement cancellation tokens in LLM stream (`asyncio.CancelledError` handling)
- Move echo cancellation from post-hoc double-discard to real-time (WebRTC AEC or DeepFilterNet)
- Add barge-in state machine: SPEAKING → (user speaks) → LISTENING (cancel TTS, process)

**Files to modify**: `app/voice_v2/engine.py`, `app/voice/tts.py`, `app/main.py:306-424`, `app/core/lifecycle.py`
**Success metric**: User can interrupt VESPER mid-sentence; latency <200ms from speech start to TTS stop.

### F1.2 Local-First Model Router (Invert Current Default)
**Problem**: `HYBRID_ONLINE_ENABLED=true` default means online models rescue weak local behavior; you never feel local limitations.
**Solution**:
- Change default: `HYBRID_ONLINE_ENABLED=false` (opt-in, not opt-out)
- Add capability-aware router: code → coder model, chat → chat model, vision → VL model
- Implement local model registry with capability tags
- Online fallback only on explicit user request or capability mismatch

**Files to modify**: `app/llm/client.py`, `app/core/config.py`
**Success metric**: 90% of interactions handled locally; user sees clear "Going online for X" notice when escalating.

### F1.3 Observability & Evaluation Harness
**Problem**: No way to measure if changes help or hurt.
**Solution**:
- Structured logging (JSON) at every boundary: wake, STT, NLU, LLM, tool, memory, TTS
- Metrics: wake latency, STT WER, first token, first audio, tool success rate, memory recall precision
- Evaluation suite: scripted utterances covering wake, commands, memory recall, multi-step tasks
- Regression gate: no merge if eval score drops >5%
- Tracing: OpenTelemetry spans across entire request lifecycle

**Files to create**: `app/observability/`, `tests/eval/`, `scripts/benchmark.py`
**Success metric**: One command runs full eval; CI blocks regression.

### F1.4 Security & Credential Hygiene
**Problem**: Hardcoded API key in `app/core/config.py:69`.
**Solution**:
- Remove hardcoded default; require `ONLINE_API_KEY` env var
- Add startup validation: refuse to start if online enabled but no key
- Audit tool risk levels: destructive tools (file delete, system power) must be `confirm` or `blocked`
- Add permission audit log: every tool call, risk level, user confirmation

**Files to modify**: `app/core/config.py`, `app/tools/permissions.py`, `app/tools/orchestrator.py`
**Success metric**: No secrets in repo; all risky actions require explicit confirmation.

---

## Phase 2: Agency (Months 3-4)
*Core "Jarvis" capabilities: planning, execution, verification, recovery.*

### F2.1 Planner-Executor-Verifier (PEV) Loop
**Problem**: Single tool round + follow-up can't handle multi-step tasks.
**Solution**:
- **Planner**: LLM decomposes goal into DAG of steps with dependencies
- **Executor**: Runs steps in order/parallel; sandboxes each step (Docker/Firecracker)
- **Verifier**: LLM + automated checks validate each step result
- **Replan**: On failure, verifier returns error + hint → planner revises
- **Checkpointing**: Persist task state; resume after crash/restart
- **Progress narration**: Spoken updates ("Found the file. Extracting numbers. Writing report.")

**Files to create**: `app/agency/planner.py`, `app/agency/executor.py`, `app/agency/verifier.py`, `app/agency/task_manager.py`
**Success metric**: "Research X, summarize, email me" completes end-to-end with recovery from mid-task failure.

### F2.2 Skill/Plugin System
**Problem**: Hardcoded tool registry is not extensible.
**Solution**:
- Define `Skill` interface: `name`, `intents`, `entities`, `handle()`, `permissions`
- Plugin discovery: directory scan or manifest (YAML/JSON)
- Hot-reload: add/remove skills without restart
- Permission model: each skill declares required OS permissions
- Marketplace: local skill repository with versioning

**Files to create**: `app/skills/base.py`, `app/skills/loader.py`, `app/skills/registry.py`
**Success metric**: Add "weather" skill as plugin; works without modifying core code.

### F2.3 MCP Integration (Wake Up Dormant Bridge)
**Problem**: `MCPBridge` instantiated but unused at `app/tools/registry.py:138`.
**Solution**:
- Wire MCP bridge into tool schema generation
- Support MCP stdio servers (filesystem, git, databases)
- Support MCP HTTP servers
- Tool discovery: query MCP servers for capabilities at startup
- Security: blocklist destructive MCP tools by default

**Files to modify**: `app/tools/mcp_bridge.py`, `app/tools/registry.py`, `app/llm/client.py`
**Success metric**: "Read my TODO.md" via MCP filesystem server works.

### F2.4 Sandboxed Execution Environment
**Problem**: Tools run in main process; a bad tool can crash VESPER or access data.
**Solution**:
- Docker-based sandbox for code execution tools
- Resource limits: CPU, memory, timeout, network access
- File system isolation: read-only mounts for sensitive dirs
- Network isolation: allowlist for API calls

**Files to create**: `app/sandbox/`, `docker/sandbox.Dockerfile`
**Success metric**: Malicious/buggy tool code cannot crash VESPER or access unauthorized files.

---

## Phase 3: Memory & Learning (Months 5-6)
*Memory that learns, adapts, and proactively helps.*

### F3.1 MemGPT-Style Memory Management
**Problem**: Fixed 2048 context window; no memory hierarchy.
**Solution**:
- **Working memory**: Current conversation (sliding window)
- **Episodic memory**: Vector search with time-weighted decay
- **Semantic memory**: Structured facts with confidence scores
- **Archival memory**: Long-term storage, retrieval on demand
- **Memory operations**: LLM can read/write/consolidate/forget via tools
- **Proactive recall**: Salience scoring surfaces relevant memories unprompted

**Files to create**: `app/memory/memgpt_manager.py`, `app/memory/working_memory.py`, `app/memory/archival.py`
**Success metric**: Handles 100+ turn conversation without context loss; recalls relevant facts from weeks ago.

### F3.2 Knowledge Graph Integration
**Problem**: Flat facts don't capture relationships.
**Solution**:
- Neo4j backend for entity relationships
- Ingest: extract entities + relations from conversations
- Query: Cypher queries for structured questions
- Fusion: combine graph + vector + working memory in prompt

**Files to create**: `app/memory/knowledge_graph.py`, `app/memory/graph_extractor.py`
**Success metric**: "Who works on Project X?" → graph query → accurate answer.

### F3.3 Continual Learning Loop
**Problem**: Static extraction; no learning from corrections.
**Solution**:
- **Conversational correction**: "Actually I meant X" → update fact, mark old as stale
- **Preference learning**: Track choices (dark roast, concise answers) → adapt behavior
- **Vocabulary adaptation**: Learn user's codenames, project terms
- **Confidence tracking**: Facts have confidence scores; low confidence triggers verification
- **Memory consolidation**: Merge duplicates, decay stale, promote important

**Files to create**: `app/learning/preference_learner.py`, `app/memory/consolidator.py`
**Success metric**: After 3 corrections, VESPER stops making the same mistake; learns project codenames in 1 week.

### F3.4 RAG Pipeline for Documents
**Problem**: Can't ingest and query documents.
**Solution**:
- Ingestion: PDF, DOCX, TXT, code files → chunk → embed → index
- Retrieval: semantic + keyword + graph hybrid
- Citation: answers cite source chunks
- Refresh: watch directories for new/changed docs

**Files to create**: `app/rag/ingester.py`, `app/rag/retriever.py`, `app/rag/watcher.py`
**Success metric**: Upload research paper → ask questions → answers cite page numbers.

---

## Phase 4: Proactivity & Social Intelligence (Months 7-8)
*Acts before asked. Knows when to speak (and when not to).*

### F4.1 Event Bus & Trigger System
**Problem**: Reactive only; no initiative.
**Solution**:
- **Event sources**: Calendar, email, file changes, system state, sensors, webhooks
- **Event bus**: Redis Streams or MQTT for pub/sub
- **Trigger engine**: Rules (when X and Y then Z), cron schedules, state machines
- **Routine engine**: YAML-defined multi-step automations

**Files to create**: `app/events/bus.py`, `app/events/sources/`, `app/triggers/engine.py`, `app/routines/`
**Success metric**: Calendar event in 5 min → auto-opens notes; build fails → offers help.

### F4.2 Context Awareness
**Problem**: No understanding of user's situation.
**Solution**:
- **Screen context**: OCR + VL model understands what's on screen
- **App context**: Active window, recent commands, git status
- **Time context**: Calendar, work hours, commute
- **Sensor context**: Location (optional), ambient noise, activity

**Files to create**: `app/context/screen.py`, `app/context/apps.py`, `app/context/calendar.py`
**Success metric**: "Help me with this" → understands code on screen, suggests fix.

### F4.3 Interruption & Politeness Management
**Problem**: Interrupts at wrong times or stays silent when it should speak.
**Solution**:
- **Urgency scoring**: How important is this notification?
- **Context cost**: Is user in a call? Focused? Busy?
- **Politeness model**: Wait for pause, queue low-urgency, speak high-urgency
- **User feedback**: "Don't interrupt during calls" → learns preference

**Files to create**: `app/social/interruption_manager.py`, `app/social/politeness.py`
**Success metric**: Never interrupts during active call; surfaces urgent alerts immediately.

### F4.4 Predictive Assistance
**Problem**: Waits for explicit commands.
**Solution**:
- **Pattern learning**: "Checks email at 9 AM" → proactive at 8:55
- **Next action prediction**: Based on time, context, history
- **Need anticipation**: "You have a meeting about X. Here are related docs."

**Files to create**: `app/proactive/predictor.py`, `app/proactive/patterns.py`
**Success metric**: 70% of proactive suggestions rated "useful" by user.

---

## Phase 5: Multimodal & Expressiveness (Months 9-10)
*See, understand, and express like a colleague.*

### F5.1 Screen Understanding (Vision-Language)
**Problem**: Blind to visual context.
**Solution**:
- Screen capture on demand or on trigger
- VL model (LLaVA, Qwen-VL) describes screen content
- OCR for text extraction
- UI understanding: buttons, forms, error messages

**Files to create**: `app/vision/screen_capture.py`, `app/vision/vl_client.py`
**Success metric**: "What's this error?" → reads error on screen → suggests fix.

### F5.2 Expressive TTS
**Problem**: Flat, monotone voice.
**Solution**:
- Evaluate StyleTTS2, Bark, or fine-tuned Piper
- Prosody control: emphasis, pauses, emotion
- Context-aware tone: urgent vs casual vs professional
- Multilingual expressiveness (EN + HI)

**Files to modify**: `app/voice/tts.py`, `app/voice/expressive_tts.py` (new)
**Success metric**: Users rate voice "natural" in blind test vs. human.

### F5.3 Speaker Diarization & Multi-User
**Problem**: Single-user assumption.
**Solution**:
- Speaker diarization: who is speaking now
- Voice profiles: personalized wake word, TTS voice, memory
- Guest mode: limited access, no memory write

**Files to create**: `app/audio/diarization.py`, `app/core/user_profiles.py`
**Success metric**: Correctly identifies 2 speakers; switches profile automatically.

---

## Phase 6: Scale & Harden (Months 11-12)
*Production-grade reliability and extensibility.*

### F6.1 Microservice Extraction
**Problem**: Monolithic Python process; one crash kills everything.
**Solution**:
- Extract services: STT, TTS, NLU, Memory, LLM, Tools
- Communication: gRPC or Redis Streams
- Independent deployment and scaling
- Health checks and auto-restart

**Files to create**: `services/stt/`, `services/tts/`, `services/nlu/`, `services/memory/`
**Success metric**: STT service crashes → auto-restarts → VESPER continues.

### F6.2 Plugin Marketplace
**Problem**: No community extensibility.
**Solution**:
- Plugin manifest standard
- Local registry with versioning
- Permission review and sandboxing
- Update mechanism

**Files to create**: `app/marketplace/`, `docs/plugin_development.md`
**Success metric**: Third-party plugin installs and runs safely.

### F6.3 Continuous Evaluation & A/B Testing
**Problem**: Changes may regress behavior.
**Solution**:
- Automated eval suite runs on every change
- A/B testing framework for prompt/model changes
- User feedback collection and analysis
- Rollback mechanism for regressions

**Files to create**: `app/eval/runner.py`, `app/eval/ab_test.py`
**Success metric**: Regression detected before user impact; rollback in <5 min.

---

## What We Explicitly Will NOT Build (Scope Guardrails)

- ❌ **AGI / Human-level general intelligence** - Research problem, not engineering
- ❌ **Fully autonomous without guardrails** - Always human-in-the-loop for risky actions
- ❌ **Surveillance features** - No always-on camera/mic without explicit consent
- ❌ **Social media integration** - Privacy and scope creep
- ❌ **Replacing professional judgment** - Medical, legal, financial advice
- ❌ **Cloud-only dependency** - Local-first is non-negotiable

---

## Success Metrics (How We Know We're Jarvis-Level)

| Metric | Current (v0.5) | Target (v1.0) | How to Measure |
|--------|----------------|---------------|----------------|
| **Wake latency** | ~500ms | <200ms | Time from speech to detection |
| **First audio latency** | ~2s | <800ms | Time from end of speech to first TTS |
| **Barge-in support** | None | <200ms | Time from user speech to TTS stop |
| **Multi-step task success** | Single tool only | 5+ steps with recovery | Eval suite task completion rate |
| **Memory recall precision** | ~70% | >90% | Precision@5 on memory queries |
| **Learning from corrections** | None | <3 corrections to adapt | Count corrections to behavior change |
| **Proactive suggestion usefulness** | N/A | >70% useful | User feedback rating |
| **Uptime** | Manual restart | 99.9% (auto-recovery) | Service health monitoring |
| **Local-only capability** | Partial (online default) | 90%+ local | % of interactions handled locally |
| **User "colleague" rating** | N/A | >4/5 | Monthly user survey |

---

## Risk Register

| Risk | Likelihood | Impact | Mitigation |
|------|------------|--------|------------|
| **Scope creep** | High | High | Strict phase gates; no new features until phase complete |
| **Local model too weak** | Medium | High | Invest in model fine-tuning; accept online escalation for hard tasks |
| **Proactivity becomes annoying** | Medium | High | Conservative default; user feedback loop; easy disable |
| **Privacy breach** | Low | Critical | Local-only mode; audit logs; permission sandboxing |
| **Complexity overwhelms single dev** | High | High | Modular architecture; extensive documentation; incremental delivery |
| **Memory grows unbounded** | Medium | Medium | Decay policies; consolidation; user-controlled deletion |
| **Tool security** | Medium | Critical | Sandboxing; permission model; audit logs |

---

## Resource Requirements

### Compute (Local-First Target)
- **GPU**: RTX 4060 8GB minimum (RTX 4090 24GB recommended for larger models)
- **RAM**: 32GB minimum, 64GB recommended
- **Storage**: 500GB SSD (models + vector DB + logs)
- **CPU**: 8+ cores for audio processing and sandboxing

### Development
- **Time**: 12 months part-time (20 hrs/week) or 6 months full-time
- **Team**: 1 senior engineer + 1 ML engineer + 1 designer (part-time)
- **Budget**: Hardware ($2-5K) + API costs (optional, $50-200/mo)

---

## Getting Started (This Week)

1. **Fix the foundation** (Phase 1):
   - Change `HYBRID_ONLINE_ENABLED` default to `false`
   - Remove hardcoded API key
   - Add structured logging at all boundaries
   - Build minimal eval suite (10 test utterances)

2. **Read and understand**:
   - VESPER codebase end-to-end (use the architecture docs)
   - MemGPT paper (memory management)
   - ReAct paper (agent loop)

3. **Build the first new feature**:
   - Full-duplex audio (barge-in) - this unlocks everything else
   - Start with VAD during TTS, then add cancellation

4. **Measure everything**:
   - Baseline latency, WER, memory recall before changes
   - Track metrics after every change
   - Never merge a regression

---

## The Path to Jarvis is Incremental

Don't try to build all of this at once. Each phase must be **working, tested, and understood** before moving to the next. The difference between a demo and a product is the foundation - and VESPER already has a better foundation than most.

**Start with Phase 1. Make it perfect. Then Phase 2. One step at a time.**