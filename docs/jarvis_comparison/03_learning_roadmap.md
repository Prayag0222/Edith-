# Learning Roadmap: From Engineering Student to Jarvis-Level AI Builder

## Philosophy: Build → Break → Understand → Fix

**Rule**: Never jump ahead. Each stage must be **working, understood, and debuggable** before moving to the next. If you hit an error you can't explain, stop and learn the underlying concept.

---

## Prerequisites (Start Here - 2-4 weeks)

### 1. Python Mastery (The Foundation)
**Goal**: Write clean, debuggable Python without Googling syntax.

| Topic | What to Learn | Resources | Verification |
|-------|---------------|-----------|--------------|
| **Core Python** | Types, functions, classes, decorators, context managers, generators, async/await | [Python Official Tutorial](https://docs.python.org/3/tutorial/) → [Real Python](https://realpython.com/) | Build a CLI tool with args, config file, logging |
| **Debugging** | `pdb`, `ipdb`, `pytest --pdb`, VS Code debugger, logging, profiling | [Real Python Debugging](https://realpython.com/python-debugging-pdb/) | Debug a mystery bug in 10 min without print statements |
| **Testing** | `pytest`, fixtures, mocking, parametrize, coverage | [pytest docs](https://docs.pytest.org/) | Write tests that catch a bug before you fix it |
| **Packaging** | `pyproject.toml`, `uv`/`pip`, virtual envs, editable installs | [Python Packaging Guide](https://packaging.python.org/) | Publish a package to TestPyPI |
| **Type Hints** | `typing`, `mypy`, `pyright`, protocols, generics | [mypy docs](https://mypy.readthedocs.io/) | 100% typed module, `mypy --strict` passes |

**Practice Project**: Build a **configurable task runner** - YAML config → runs commands → logs → retries → notifications. No AI, just solid engineering.

---

### 2. Systems & OS Fundamentals (2-3 weeks)
**Goal**: Understand what happens when your code runs.

| Topic | What to Learn | Resources | Verification |
|-------|---------------|-----------|--------------|
| **Linux/WSL** | File system, permissions, processes, signals, pipes, systemd | [Linux Journey](https://linuxjourney.com/) | Deploy a service with systemd |
| **Networking** | TCP/UDP, HTTP/REST, WebSockets, gRPC, DNS, TLS | [Computer Networking: A Top-Down Approach](https://www.pearson.com/en-us/subject-catalog/p/computer-networking-a-top-down-approach/P200000003441.html) (Ch 1-3) | Write a raw HTTP client from sockets |
| **Concurrency** | Threads, processes, asyncio, locks, queues, deadlocks, GIL | [Real Python Concurrency](https://realpython.com/python-concurrency/) | Build a thread-safe cache with TTL |
| **Containers** | Docker, Docker Compose, multi-stage builds, volumes | [Docker Docs](https://docs.docker.com/) | Containerize your task runner |
| **Observability** | Logging (structlog), metrics (Prometheus), tracing (OpenTelemetry) | [OpenTelemetry Python](https://opentelemetry.io/docs/instrumentation/python/) | Add metrics to your task runner |

---

### 3. Audio & Signal Processing Basics (2 weeks)
**Goal**: Understand the voice pipeline at signal level.

| Topic | What to Learn | Resources | Verification |
|-------|---------------|-----------|--------------|
| **Digital Audio** | Sample rate, bit depth, channels, PCM, WAV, quantization | [DSP Guide Ch 3](https://www.dspguide.com/ch3.htm) | Generate/play a sine wave with `sounddevice` |
| **FFT & Spectrograms** | Frequency domain, STFT, mel scale, MFCCs | [DSP Guide Ch 8-9](https://www.dspguide.com/ch8.htm) | Plot spectrogram of your voice |
| **VAD & Wake Word** | Energy-based VAD, neural VAD (Silero), keyword spotting | [Silero VAD Paper](https://arxiv.org/abs/2104.01016) | Implement energy VAD from scratch |
| **Audio I/O** | PortAudio, `sounddevice`, `pyaudio`, callback vs blocking | [sounddevice docs](https://python-sounddevice.readthedocs.io/) | Build a loopback recorder |

**Practice Project**: Build a **voice activity detector** from scratch - mic → energy VAD → "speech detected" LED. Then swap in Silero VAD and compare.

---

## Stage 1: Minimal Voice Assistant (4-6 weeks)
**Goal**: End-to-end: Wake → STT → Echo → TTS. No LLM yet.

### Components to Build (in order)

| # | Component | Input → Output | Key Learning |
|---|-----------|----------------|--------------|
| 1.1 | **Audio Capture** | Mic → PCM chunks (16kHz, 16-bit) | `sounddevice` callbacks, ring buffers |
| 1.2 | **Wake Word** | PCM → "detected"/"not detected" | ONNX Runtime, inference loop, threshold tuning |
| 1.3 | **VAD + Segmenter** | PCM → Speech segments (start/end timestamps) | Silero VAD, adaptive thresholding |
| 1.4 | **STT** | Speech segment → Text | Whisper.cpp Python bindings, model quantization |
| 1.5 | **TTS** | Text → PCM stream | Piper Python API, streaming synthesis |
| 1.6 | **Audio Playback** | PCM stream → Speaker | `sounddevice` OutputStream, underrun handling |
| 1.7 | **Orchestrator** | Wake → Listen → STT → Echo → TTS → Play | State machine, cancellation, error recovery |

### Verification Checklist
- [ ] Wake word triggers < 500ms after "Hey Assistant"
- [ ] STT WER < 15% on your voice in quiet room
- [ ] TTS first audio < 800ms after text received
- [ ] Can interrupt TTS by saying wake word (barge-in v1)
- [ ] Runs 30 min without memory leak or crash
- [ ] You can explain every line of code to a peer

### Resources
- [Whisper.cpp Python](https://github.com/ggerganov/whisper.cpp/tree/master/examples/python)
- [Piper TTS Python](https://github.com/rhasspy/piper/tree/master/python)
- [Silero VAD](https://github.com/snakers4/silero-vad)
- [OpenWakeWord](https://github.com/dscripka/openWakeWord)

---

## Stage 2: Local LLM Integration (4-6 weeks)
**Goal**: Replace echo with local LLM. Understand every token.

### Components to Build

| # | Component | Input → Output | Key Learning |
|---|-----------|----------------|--------------|
| 2.1 | **Ollama Client** | Messages → Stream tokens | HTTP streaming, NDJSON parsing, backpressure |
| 2.2 | **Prompt Engineering** | System + history + tools → Completion | Few-shot, CoT, structured output, tool schemas |
| 2.3 | **Tool Calling** | LLM tool_calls → Execute → Results → Follow-up | JSON Schema validation, execution sandbox, error handling |
| 2.4 | **Context Management** | History + memory → Trimmed context | Sliding window, summarization, token counting |
| 2.5 | **Hybrid Router** | Request → Local/Online decision | Latency/quality tradeoff, fallback logic |
| 2.6 | **Priority Lock** | Foreground/Background → Fair scheduling | `threading.Condition`, priority inversion prevention |

### Verification Checklist
- [ ] Local model (Llama 3.1 8B) responds in < 3s first token
- [ ] Tool calling works: "What time is it?" → calls `get_time()` → speaks answer
- [ ] Online fallback triggers when local fails
- [ ] Memory extraction runs in background without blocking chat
- [ ] You can read the Ollama HTTP logs and explain every field

### Resources
- [Ollama API](https://github.com/ollama/ollama/blob/main/docs/api.md)
- [Llama.cpp](https://github.com/ggerganov/llama.cpp)
- [Function Calling Patterns](https://platform.openai.com/docs/guides/function-calling)
- [JSON Schema](https://json-schema.org/)

---

## Stage 3: Memory That Matters (4-6 weeks)
**Goal**: Assistant remembers, learns, and uses knowledge.

### Components to Build

| # | Component | Input → Output | Key Learning |
|---|-----------|----------------|--------------|
| 3.1 | **Vector Store** | Text → Embedding → Search | ChromaDB/Qdrant, HNSW, cosine similarity |
| 3.2 | **Episodic Memory** | Conversation → Chunks → Vectors → Recall | Chunking strategies, time-weighted decay |
| 3.3 | **Structured Memory** | "I like dark coffee" → Fact(store) → Recall | NER + relation extraction, upsert logic |
| 3.4 | **Knowledge Graph** | Entities + Relations → Graph → Queries | Neo4j, Cypher, graph RAG |
| 3.5 | **RAG Pipeline** | Document → Chunks → Embed → Index → Retrieve | LangChain/LlamaIndex patterns (build your own) |
| 3.6 | **Proactive Recall** | Context → Relevant memories (unprompted) | Salience scoring, memory consolidation |
| 3.7 | **Learning Loop** | Correction → Update memory → Verify | Conversational correction, confidence tracking |

### Verification Checklist
- [ ] "Remember I hate cilantro" → recalled 1 week later
- [ ] "What did we discuss about the project Tuesday?" → accurate summary
- [ ] Upload PDF → ask questions → answers grounded in doc
- [ ] "Actually I meant X" → corrects previous fact
- [ ] Memory size grows but recall precision stays > 80%

### Resources
- [ChromaDB](https://docs.trychroma.com/)
- [MemGPT Paper](https://arxiv.org/abs/2310.08560)
- [GraphRAG](https://github.com/microsoft/graphrag)
- [Sentence Transformers](https://www.sbert.net/)

---

## Stage 4: Agency & Planning (6-8 weeks)
**Goal**: Multi-step tasks with recovery. Not just chat.

### Components to Build

| # | Component | Input → Output | Key Learning |
|---|-----------|----------------|--------------|
| 4.1 | **Planner** | Goal → Step list (with dependencies) | CoT prompting, JSON output, validation |
| 4.2 | **Executor** | Step → Tool calls → Result | Sandbox (Docker), timeout, resource limits |
| 4.3 | **Verifier** | Step + Result → Pass/Fail + Fix hint | Self-critique prompting, automated checks |
| 4.4 | **Task Manager** | Plan → Execute → Monitor → Replan | State machine, checkpointing, resume |
| 4.5 | **Skill Registry** | Intent → Plugin → Result | Plugin interface, hot-reload, permissions |
| 4.6 | **MCP Client** | Tool name → MCP call → Result | JSON-RPC 2.0, stdio transport, capability neg |

### Verification Checklist
- [ ] "Research X, summarize, email me" → completes end-to-end
- [ ] Tool fails → verifier catches → replans → succeeds
- [ ] Task pauses → resume next day → continues
- [ ] New plugin added without restart
- [ ] MCP server (filesystem) works: "Read my TODO.md"

### Resources
- [ReAct Paper](https://arxiv.org/abs/2210.03629)
- [Reflexion](https://arxiv.org/abs/2303.11366)
- [MCP Spec](https://modelcontextprotocol.io/)
- [Docker Python SDK](https://docker-py.readthedocs.io/)

---

## Stage 5: Proactivity & Social Intelligence (6-8 weeks)
**Goal**: Acts before asked. Knows when to speak (and when not to).

### Components to Build

| # | Component | Input → Output | Key Learning |
|---|-----------|----------------|--------------|
| 5.1 | **Event Bus** | Sources → Events → Handlers | Redis Streams / MQTT / asyncio queues |
| 5.2 | **Trigger Engine** | Event + Condition → Action | Rule engine, cron, state machines |
| 5.3 | **Context Sensors** | OS APIs → Context (calendar, screen, apps) | `psutil`, `pywin32`, accessibility APIs |
| 5.4 | **Prediction Model** | History + Context → Next need | Simple ML (sklearn) or LLM few-shot |
| 5.5 | **Interruption Manager** | Urgency + Context → Speak/Wait/Queue | Politeness theory, cost-benefit scoring |
| 5.6 | **Routine Engine** | YAML → Scheduled actions | Parser, scheduler, dry-run mode |

### Verification Checklist
- [ ] "Meeting in 5 min" → auto-opens notes
- [ ] Build fails → "I see the error, want me to help?"
- [ ] Learns "I check email at 9" → proactive at 8:55
- [ ] Doesn't interrupt when you're on a call
- [ ] Routine: "Every morning, brief me on calendar + weather"

### Resources
- [APScheduler](https://apscheduler.readthedocs.io/)
- [Home Assistant Architecture](https://developers.home-assistant.io/docs/architecture/)
- [Politeness Theory](https://en.wikipedia.org/wiki/Politeness_theory)
- [Redis Streams](https://redis.io/docs/latest/develop/data-types/streams/)

---

## Stage 6: Multimodal & Advanced (Ongoing)
**Goal**: See, hear, understand context beyond voice.

| Component | Key Learning |
|-----------|--------------|
| **Screen Understanding** | OCR (Tesseract/PaddleOCR) + VL model (LLaVA/Qwen-VL) |
| **Camera Pipeline** | Face detection, gaze, gesture (MediaPipe) |
| **Expressive TTS** | StyleTTS2, prosody transfer, emotion control |
| **Speaker Diarization** | pyannote.audio, NeMo, real-time clustering |
| **Federated Learning** | Local training, secure aggregation, privacy |

---

## Debugging Methodology (Use at Every Stage)

### When Something Breaks:
1. **Reproduce minimally** - smallest input that fails
2. **Add observability** - logs, metrics, traces at each boundary
3. **Isolate the layer** - audio? STT? LLM? Tool? Memory? TTS?
4. **Write a failing test** - captures the bug
5. **Fix the root cause** - not the symptom
6. **Add regression test** - prevents recurrence

### Tools to Master:
- `pdb`/`ipdb` - interactive debugging
- `pytest --pdb` - drop into debugger on test failure
- `wireshark` - inspect HTTP/WebSocket traffic
- `htop`/`btop` - CPU/memory/threads
- `strace`/`ltrace` - syscalls/library calls
- `perf`/`py-spy` - profiling
- `mypy`/`pyright` - static analysis
- `ruff` - fast linting

---

## Learning Resources by Category

### Free Courses (Priority Order)
1. **CS231N** (Stanford) - Deep Learning for Computer Vision → understand embeddings
2. **CS224N** (Stanford) - NLP with Deep Learning → transformers, attention
3. **Fast.ai Practical Deep Learning** - hands-on PyTorch
4. **MIT 6.S094** - Deep Learning for Self-Driving Cars → multimodal
5. **DeepLearning.AI Short Courses** (Andrew Ng) - LLM apps, RAG, agents

### Books (Own These)
- "Designing Machine Learning Systems" (Chip Huyen) - MLOps, systems
- "Building LLM Applications" (various) - practical patterns
- "Software Engineering at Google" - testing, review, culture
- "Designing Data-Intensive Applications" (Kleppmann) - systems

### Papers to Read (One per week, implement something)
1. Attention Is All You Need
2. LLM as Agent surveys
3. MemGPT
4. ReAct / Reflexion / Voyager
5. Toolformer
6. Chain-of-Thought / Tree-of-Thought
7. RAG variants (Self-RAG, Corrective-RAG, GraphRAG)
8. Continual Learning for LLMs

### YouTube Channels (Watch while coding)
- **Andrej Karpathy** - "Zero to Hero", LLM training
- **Yannic Kilcher** - Paper explanations
- **Sebastian Raschka** - ML engineering
- **PyData / PyCon talks** - production ML
- **Hugging Face** - model tutorials

---

## Your VESPER-Specific Learning Path

Since you have VESPER codebase, learn *through* it:

| Week | Focus | VESPER Files to Study | Exercise |
|------|-------|----------------------|----------|
| 1-2 | Audio Pipeline | `app/voice_v2/engine.py`, `app/voice/tts.py` | Add noise injection, measure WER change |
| 3-4 | LLM Client | `app/llm/client.py`, `llm/online_client.py` | Add new model provider (local LM Studio) |
| 5-6 | Memory | `app/memory/service.py`, `app/memory/workers/` | Add memory decay, measure recall |
| 7-8 | Tools | `app/tools/orchestrator.py`, `app/tools/registry.py` | Add sandboxed Python execution tool |
| 9-10 | Architecture | `app/main.py`, `app/core/lifecycle.py` | Convert to async, add cancellation |
| 11-12 | Proactivity | (new files) | Build event bus + calendar trigger |

---

## Milestone Projects (Build These to Prove Mastery)

| Milestone | Description | Success Criteria |
|-----------|-------------|------------------|
| **M1: Echo Bot** | Wake → STT → Echo → TTS | <2s latency, 99% uptime for 1hr |
| **M2: Local Chat** | Wake → STT → Ollama → TTS | Tool use works, fallback works |
| **M3: Memory Bot** | Remembers facts across sessions | "What's my dog's name?" works after reboot |
| **M4: Agent** | "Plan my weekend" → multi-step | Completes 3+ step task with recovery |
| **M5: Proactive** | Unprompted useful action | "Your build failed" without asking |
| **M6: Jarvis-lite** | All above + expressive + multimodal | Feels like a colleague, not a tool |

---

## How to Use This Roadmap

1. **Print this** - keep it visible
2. **One stage at a time** - don't read Stage 3 while on Stage 1
3. **Build, don't just read** - every concept needs code
4. **Debug manually first** - understand before using libraries
5. **Teach it** - explain to a peer (or rubber duck) weekly
6. **Document decisions** - why this model? why this chunk size? why this threshold?
7. **Measure everything** - latency, WER, recall, token cost, user satisfaction

---

## Red Flags (Stop and Relearn If...)

- You copy-paste code you don't understand
- You fix bugs by changing random things until it works
- You can't explain the data flow from mic to speaker
- You haven't written a test in a week
- You're adding features but the foundation is flaky
- You're using a library but couldn't reimplement its core in 100 lines

---

## Remember

> **The best engineers don't know everything. They know how to learn anything, debug anything, and build things that work.**

You're building something genuinely hard. The fact that you're thinking about architecture, learning path, and step-by-step progression puts you ahead of 90% of people who just want "Jarvis in a weekend."

Take it one stage at a time. Build the foundation so solid that the next stage is *easy*, not *possible*. That's how you get to Jarvis-level - not by jumping, but by never having to go back and fix the foundation.

**You've got this. Start with Stage 1.1 - Audio Capture. Make it perfect. Then 1.2.**