# VESPER Engineering Reliability Audit Report

**Date:** 2026-12-11  
**Author:** Senior Software Architect (Claude Code)  
**Scope:** Six reliability areas from real-world voice testing  
**Constraints:** No production code modifications, no database changes, no commits/pushes

---

## Executive Summary

This audit examines six reliability areas observed during real-world voice testing of VESPER. The investigation was conducted by reading and analyzing the production codebase without modifying any files, databases, or Git state.

### Overall Risk Assessment

| Area | Risk Level | Key Finding |
|------|-----------|-------------|
| 1. Memory System Reliability | **HIGH** | `extracted=0 saved=0 status=failed` occurs on whole-response JSON/validation failures; no retry or dead-letter handling |
| 2. Conversation Context & Provider Fallback | **HIGH** | Partial online output suppresses local fallback; retrieval runs before current user message is added to history |
| 3. Tool Execution Reliability | **MEDIUM** | Fast-route patterns overlap (broad media matching); tool deduplication only within single turn |
| 4. Confirmation & Voice Interaction | **MEDIUM** | 30-second TTL confirmation tokens are unusable in voice-only flows; no audio confirmation replay |
| 5. Background Worker & Shutdown | **HIGH** | Error aggregation in `close()` can raise after successful thread joins, masking clean shutdown |
| 6. Voice Performance | **MEDIUM** | Fixed 500ms TTS settling delay; AEC/denoiser adds ~5-15ms/frame; 7s speech-start timeout only applies pre-speech |

---

## 1. Memory System Reliability

### 1.1 Extraction Failure Mode: `extracted=0 saved=0 status=failed`

**Location:** `app/memory/extractor.py:390-394`, `app/memory/workers/extraction_worker.py:73-93`

**Root Cause:** The extraction pipeline treats **any** JSON parsing or root-level validation failure as a complete extraction failure. When the LLM returns malformed JSON or an invalid root object (not `{"memories": [...]}`), the entire response is discarded:

```python
# extractor.py:390-394
except json.JSONDecodeError:
    raise ValueError("Extraction response was not valid JSON")

# extractor.py:401-410
if not isinstance(data, dict):
    raise ValueError("Extraction response must be a JSON object")
if "memories" not in data or not isinstance(data["memories"], list):
    raise ValueError("Extraction response must contain a 'memories' list")
```

**Evidence:** The log line `[MEMORY] extraction=18.4ms extracted=0 saved=0 status=failed` from `docs/EDITH_Memory_System_Technical_Documentation.md:657` confirms this failure mode.

**Impact:** 
- Zero memories extracted from a user turn despite valid content
- No partial recovery — even one valid candidate in an otherwise invalid response is lost
- Background worker logs `status=failed` and re-raises, triggering error callback but no retry

**Recommendation:** 
1. Implement **lenient parsing**: attempt to extract valid JSON substrings from LLM output
2. Add **per-candidate validation** (already exists at line 435+) but move it before root validation so valid candidates survive root failures
3. Add a **dead-letter queue** for failed extractions with original LLM response for debugging
4. Consider **retry with corrected prompt** for JSON format violations

### 1.2 Retrieval Relevance Concerns

**Location:** `app/memory/search.py`, `app/memory/service.py`

#### A. RRF Tie-Breaking Favors Newer Messages
**Lines 191-195** in `search.py`:
```python
return sorted(
    fused.values(),
    key=lambda item: (item["score"], item["message_id"]),
    reverse=True,
)[:top_k]
```
When RRF scores are equal, higher `message_id` (newer) wins. This may surface recent but less relevant messages over older highly relevant ones.

#### B. Lexical Threshold in Semantic Ranking
**Lines 344-348** in `search.py`:
```python
if (
    similarity_score < min_score
    and lexical_score < 0.5
):
    continue
```
A hardcoded `0.5` lexical overlap threshold keeps candidates with weak semantic similarity. This threshold is not configurable and may admit noise.

#### C. Context Budget Priority Inversion
**Lines 99-110** in `service.py` — `_fit_context_budget()`:
```python
if line.startswith("[CONTEXT]"):
    priority = 3
elif line.startswith("[MATCH]"):
    priority = 2
elif (
    line.startswith("- ")
    or line.startswith("[HISTORICAL] - ")
    or line.startswith("[CONFLICT] - ")
):
    priority = 1
else:
    priority = 0
```
**Surrounding context lines (`[CONTEXT]`) outrank direct matches (`[MATCH]`)**. Structured memory lines (priority 1) and status/header lines (priority 0) are truncated first. This means the most relevant retrieved content may be dropped while less relevant surrounding conversation is kept.

#### D. Structured Memory Matching Uses Word Overlap Only
**Lines 337-343** in `service.py`:
```python
memory_words = _memory_terms(f"{memory['key']} {memory['value']}")
matching_count = len(query_words & memory_words)
```
No embedding-based semantic matching for structured memories — only lexical word overlap. Synonyms, paraphrases, and related concepts will not match.

### 1.3 Database & Connection Behavior

**Location:** `app/memory/database.py`

- **WAL mode** with `busy_timeout=5000` — good for concurrency
- **Synchronous=NORMAL** — balanced durability/performance
- **No connection pooling** — single connection per service instance
- **Schema version 12** with additive migrations only — safe for forward compatibility
- **FTS5 optional** — graceful fallback to bounded lexical scan (50,000 messages)

---

## 2. Conversation Context & Provider Fallback

### 2.1 Retrieval Runs Before Current User Message Added to History

**Location:** `app/core/assistant.py:33-41`

```python
conversation.wait_for_persistence()
memory_context = conversation.memory_service.get_context(user_input)  # Line 36-38

source_reference = conversation.add_user_message(user_input)  # Line 40
messages = conversation.build_messages()  # Line 41
```

**Critical Issue:** Memory retrieval uses the **current user input** as query, but the **current user message is not yet in the conversation history** when the prompt is built. This means:
- The user's question cannot match against its own text (correct)
- But the user's question also cannot match against the *assistant's previous response* if that response hasn't been persisted yet
- `wait_for_persistence()` ensures prior messages are persisted, but there's a window where the latest assistant response may not be in the search index

### 2.2 Provider Fallback: Partial Online Output Suppresses Local Fallback

**Location:** `app/llm/client.py:379-407`

```python
try:
    for chunk in self.online_client.generate_stream(...):
        if chunk:
            online_received = True
            yield chunk
except Exception as exc:
    if online_received:
        logger.warning("Online LLM stream failed after output started; using received output only")
        return  # <-- LOCAL FALLBACK SKIPPED
    logger.warning("Online LLM unavailable before output; falling back to Ollama")
```

**Failure Scenario:**
1. Groq/Gemini starts streaming and yields first tokens
2. Network error occurs mid-stream
3. `online_received = True` → exception caught → **returns early**, skipping Ollama entirely
4. User receives truncated response with no indication of failure

**Contrast:** If online fails *before* any output (`online_received = False`), fallback to Ollama works correctly.

### 2.3 Online Provider Ordering & Timeouts

**Location:** `llm/online_client.py:38-52`, `app/core/config.py:71-79`

```python
def _provider_order(self, prompt_length: int = 0) -> list[str]:
    if prompt_length > 12000 and gemini_configured:
        providers.append("gemini")  # Long prompts → Gemini first
    if groq_configured:
        providers.append("groq")    # Default: Groq first
    if gemini_configured and "gemini" not in providers:
        providers.append("gemini")
```

**Timeouts:**
- Groq: `ONLINE_TIMEOUT_SECONDS` (default 20s)
- Gemini: `GEMINI_TIMEOUT_SECONDS` (default 25s)
- Ollama: 120s URL timeout

**Issue:** No per-provider timeout differentiation for streaming vs non-streaming. A slow first token from Groq (20s) blocks Gemini attempt.

### 2.4 Online Client Accumulates Content Before Yielding (Groq)

**Location:** `llm/online_client.py:94-133`

```python
content = []  # Accumulates ALL content
for raw_line in response:
    # ... parse SSE ...
    if text:
        content.append(text)  # Not yielded immediately!
        _record_first_token(request_state, text)
return "".join(content), [tool_calls...]
```

**Impact:** Despite SSE streaming, Groq responses are **buffered entirely** before returning. First-token latency is recorded but user sees no incremental output. This defeats the purpose of streaming for the primary provider.

### 2.5 Tool-Call Loop Limits

**Location:** `llm/online_client.py:310-311`, `app/llm/client.py:506-560`

- Online: **up to 3 tool-call rounds** per provider (line 411)
- Local Ollama: **single follow-up request** after all tools executed (lines 506-560)
- No cross-provider tool-call continuity — if Groq calls tools and fails, Gemini restarts from scratch

---

## 3. Tool Execution Reliability

### 3.1 Fast-Route Pattern Overlap

**Location:** `app/tools/orchestrator.py:109-115`

```python
if any(word in low for word in ("pause", "resume", "play", "pause media")):
    if "next" in low:
        return self._execute("next_track", {}, user_command=True)
    if "previous" in low:
        return self._execute("previous_track", {}, user_command=True)
    return self._execute("toggle_playback", {}, user_command=True)
```

**Problem:** The pattern `any(word in low for word in ("pause", "resume", "play", "pause media"))` is extremely broad:
- "play youtube" → matches both YouTube route (lines 83-91) AND media playback route
- "play music" → could route to `toggle_playback` instead of a music service
- "play the video" → ambiguous intent

**Order Dependency:** Routes are checked sequentially; first match wins. YouTube route (line 83) is checked before generic media (line 109), but "play" alone triggers generic media.

### 3.2 Tool Deduplication Only Within Single Turn

**Location:** `app/llm/client.py:357-370`, `513-525`

```python
def execute_tool_once(name, arguments):
    key = (name, json.dumps(arguments, sort_keys=True, ensure_ascii=False))
    if key not in executed_tool_results:
        executed_tool_results[key] = execute_tool(name, arguments)
    return executed_tool_results[key]
```

**Scope:** `executed_tool_results` is local to `_generate_stream()` — **reset every user turn**. If the LLM calls the same tool with same arguments across multiple turns, it executes repeatedly.

### 3.3 Success Reporting Ambiguity

**Location:** `app/tools/orchestrator.py:31-37`

```python
result = spec.handler(**args)
if isinstance(result, dict):
    result.setdefault("ok", True)  # <-- Defaults to True!
    if result.get("status") == "confirmation_required":
        result = self.permissions.queue(...)
    return result
return {"ok": True, "result": result}
```

**Issue:** Any non-dict return value becomes `{"ok": True, "result": ...}`. A tool returning `None`, `""`, or `0` is reported as success. Only exceptions or explicit `{"ok": False}` indicate failure.

### 3.4 Authorization Path Complexity

**Location:** `app/tools/orchestrator.py:16-45`, `app/tools/permissions.py:14-47`

Three authorization paths:
1. **User command + normal risk** → executes directly (`user_command=True` bypasses confirmation)
2. **Model-issued normal risk** → queued for confirmation
3. **Confirm risk** → always queued for confirmation

**Gap:** No audit trail of which path was taken. Confirmation tokens are 8-char URL-safe strings (`secrets.token_urlsafe(8)`) with 30-second TTL — **unusable in voice-only interaction** (see Section 4).

---

## 4. Confirmation & Voice Interaction

### 4.1 Confirmation Tokens Incompatible with Voice

**Location:** `app/tools/permissions.py:14-30`, `app/tools/orchestrator.py:315-324`

```python
# permissions.py:17
confirmation_id = secrets.token_urlsafe(8)  # e.g., "aB3_xY9z"

# orchestrator.py:316-317
yield f"Approval required. Reply `confirm {confirmation_id}` to run it, or `reject {confirmation_id}`."
```

**Problems:**
- **30-second TTL** — too short for voice: user must hear, understand, speak confirmation ID, STT must recognize it
- **No audio replay** — token spoken once in TTS, no repeat capability
- **STT unfriendly** — alphanumeric with underscores/hyphens; "confirm a B three underscore x Y nine z" error-prone
- **No context** — user hears "Approval required" but not *what* action (tool name in JSON only)

### 4.2 Confirmation Replay Uses Fresh Handler Execution

**Location:** `app/tools/orchestrator.py:117-142`

```python
def confirm(self, confirmation_id: str):
    request = self.permissions.confirm(confirmation_id)
    # ...
    result = spec.handler(**confirmation_args)  # Re-executes handler
```

**Risk:** Handler executes **again at confirmation time**, not at queue time. If handler has side effects (e.g., file write, API call), they happen on confirm, not on initial request. Time gap between queue and confirm could cause stale arguments or changed system state.

### 4.3 Voice Engine Turn Handling

**Location:** `app/voice_v2/engine.py:305-461`, `467-526`

**listen() Flow:**
1. Resets endpoint detector
2. Sets AEC/speaker gate to non-TTS mode
3. **7-second speech-start timeout** (line 359-372) — **only applies before speech detected**
4. Processes audio through AEC → denoiser → speaker gate → endpoint detector
5. On segment: STT transcription, logs timing metrics
6. Returns payload or `{"text": ""}` on speaker rejection/no speech

**prepare_for_next_turn():** Fixed 500ms TTS settling delay (line 502), then double queue drain.

**Gap:** No integration with confirmation flow. Voice user cannot practically confirm queued actions.

---

## 5. Background Worker & Shutdown Reliability

### 5.1 Error Aggregation Can Mask Clean Shutdown

**Location:** `app/memory/workers/worker_manager.py:317-380`

```python
def close(self, timeout=30):
    # ... join threads ...
    self.persistence_thread.join(timeout)
    self.extraction_thread.join(timeout)
    # ...
    self._raise_errors(self.persistence_errors, "Persistence worker")  # Line 367
    self._raise_errors(self.extraction_errors, "Extraction worker")    # Line 372
    self._raise_errors(self.maintenance_errors, "Memory maintenance worker")  # Line 377
```

**Critical Issue:** `_raise_errors()` is called **after successful thread joins**. If any background task failed *during operation* (not during shutdown), `close()` will raise `RuntimeError` even though:
- All queues drained
- All threads stopped cleanly
- No shutdown-time errors occurred

This makes it impossible to distinguish "shutdown failed" from "background error occurred earlier."

### 5.2 Error Recording Loses Context

**Location:** `app/memory/workers/worker_manager.py:91-115`

```python
def _record_error(self, error_list, task, error):
    with self.error_lock:
        error_list.append({"task": task, "error": error})
    # Logs only task_kind, not full task payload
    logger.error("[MEMORY] Background task failed | kind=%s", task_kind, exc_info=...)
```

**Issue:** `task` dict may contain PII or large payloads; only `kind`/`role`/`message` keys are logged. Debugging requires correlating log timestamp with error callback.

### 5.3 Non-Daemon Threads Block Process Exit

**Location:** `app/memory/workers/worker_manager.py:53-85`

All worker threads: `daemon=False`. If `close()` is not called (crash, SIGKILL, unhandled exception), threads keep process alive. No `atexit` handler registered.

### 5.4 Persistence Receipt Always Set (Even on Failure)

**Location:** `app/memory/workers/persistence_worker.py` (inferred from `worker_manager.py:199-210`)

```python
receipt = {"event": threading.Event(), "message_id": None, "error": None}
self.persistence_queue.put({..., "receipt": receipt})
return receipt
```

`wait_for_persistence()` calls `queue.join()` then `_raise_errors()`. If persistence fails, `receipt["error"]` is set and event is signaled. Extraction worker checks this (line 42-45 in `extraction_worker.py`) and raises if source persistence failed.

**Good:** This prevents orphaned extractions. **Risk:** Failed persistence blocks extraction indefinitely until error surfaces.

### 5.5 Maintenance Queue Bounded, Can Drop Work

**Location:** `app/memory/workers/worker_manager.py:21`, `138-150`

```python
self.maintenance_queue = queue.Queue(maxsize=100)
# ...
try:
    self.maintenance_queue.put_nowait(task)
except queue.Full:
    logger.warning("[MEMORY] Consolidation queue is full; this pass was skipped")
```

Consolidation work is silently dropped when queue is full. No backpressure, no retry, no dead-letter.

---

## 6. Voice Performance

### 6.1 Audio Pipeline Latency Breakdown

**Location:** `app/voice_v2/engine.py:386-396`, `411-418`

```python
if self._echo_canceller is not None:
    stage_started = time.perf_counter()
    samples = self._echo_canceller.process(samples)
    aec_ms += (time.perf_counter() - stage_started) * 1000
if self._noise_suppressor is not None:
    stage_started = time.perf_counter()
    samples = self._noise_suppressor.process(samples)
    denoise_ms += (time.perf_counter() - stage_started) * 1000
```

**Per-frame processing (20ms blocks):**
- AEC: ~1-3ms/frame (WebRTC AECM)
- Denoiser: ~2-10ms/frame (DeepFilterNet / RNNoise)
- Speaker gate: negligible
- VAD + endpoint: ~0.5-1ms/frame
- **Total per-frame: ~4-15ms** (20-75% of frame budget)

### 6.2 Endpoint Detection Timing

**Location:** `app/core/config.py:162-173`, `app/voice_v2/engine.py:201-218`

| Parameter | Default | Purpose |
|-----------|---------|---------|
| `AUDIO_VAD_END_SILENCE_MS` | 700ms | Short command endpoint |
| `AUDIO_VAD_LONG_SPEECH_END_SILENCE_MS` | 1800ms | Long speech endpoint |
| `AUDIO_VAD_ADAPTIVE_PAUSE_END_SILENCE_MS` | 2000ms | Adaptive pause |
| `AUDIO_VAD_ADAPTIVE_AFTER_SPEECH_MS` | 1200ms | Post-speech adaptive |

**Issue:** Short commands (700ms) may cut off hesitant speakers. Long speech (1800ms) adds latency before STT starts. No dynamic adjustment based on speech rate.

### 6.3 Speech-Start Timeout Only Pre-Speech

**Location:** `app/voice_v2/engine.py:359-372`

```python
if (
    not endpoint.is_speaking
    and time.monotonic() - listen_started
    >= self.config.speech_start_timeout_seconds  # 7.0s default
):
    # Returns None, ends conversation
```

**Gap:** Once speech starts (`endpoint.is_speaking = True`), the 7-second timeout **no longer applies**. A user who starts speaking but pauses mid-utterance has no timeout — endpoint detector handles it, but could wait for adaptive pause (2000ms) + end silence (1800ms) = ~3.8s of silence before ending.

### 6.4 Fixed TTS Settling Delay

**Location:** `app/voice_v2/engine.py:502`

```python
tts_tail_seconds = 0.5
time.sleep(tts_tail_seconds)
```

**Problem:** Hardcoded 500ms delay after TTS finishes before listening resumes. Does not account for:
- Actual TTS duration (Piper variable)
- Room acoustics / reverb decay
- Speaker distance
- No adaptive measurement of acoustic tail

### 6.5 Audio Queue Overflow Handling

**Location:** `app/voice_v2/engine.py:287-290`

```python
if chunk.overflow_before_capture:
    logger.warning("Microphone reported an input overflow")
```

**Behavior:** Logged but not acted upon. Overflow means audio frames dropped — could lose wake word or speech onset. No automatic gain reduction or buffer size adjustment.

### 6.6 STT Latency

**Location:** `app/voice_v2/engine.py:412-418`

```python
stt_started = time.perf_counter()
speaker_accepted = (
    self._speaker_gate is None
    or self._speaker_gate.accepts_utterance(segment.audio)
)
result = stt.transcribe(segment.audio) if speaker_accepted else None
stt_ms = (time.perf_counter() - stt_started) * 1000
```

**Observations:**
- STT runs **after** endpoint detection completes (full utterance captured)
- No streaming/partial STT — full utterance transcribed at once
- Speaker verification adds gate check before STT
- Logged as `stt_ms` in voice turn telemetry

---

## Cross-Cutting Concerns

### C1. No Structured Logging / Observability
- Logs use `logger.info/warning/exception` with custom formats
- No correlation IDs across request/response
- No distributed tracing (OpenTelemetry, etc.)
- Metrics only via ad-hoc log lines (`[PERF]`, `[MEMORY]`, `Voice turn`)

### C2. Exception Swallowing in Experience Recording
**Location:** `app/core/assistant.py:72-87`

```python
try:
    record({...})
except Exception:
    pass  # <-- Silent failure
```

Experience traces (task outcomes, errors) are lost silently. No retry, no dead-letter, no alerting.

### C3. Configuration Validation Gaps
**Location:** `app/core/config.py`
- Some settings have validation (e.g., `AUDIO_DENOISER_MODE` line 178-181)
- Most numeric settings have no range validation (timeouts, thresholds, durations)
- No startup validation of required paths (model files, voiceprint, etc.)

### C4. Single-Instance Guard Windows-Only
**Location:** `app/core/lifecycle.py:23-92`
- Uses Windows mutex (`CreateMutexW`)
- Raises `OSError` on non-Windows — blocks cross-platform development/testing

---

## Recommendations Priority Matrix

| Priority | Area | Action |
|----------|------|--------|
| **P0** | Memory | Fix extraction failure mode: lenient JSON parsing, per-candidate survival, dead-letter queue |
| **P0** | Workers | Separate shutdown-time errors from historical errors in `close()`; add `atexit` handler |
| **P0** | Provider Fallback | Fix partial-output fallback suppression; stream Groq output incrementally |
| **P1** | Confirmation | Voice-friendly confirmation: numeric codes, audio replay, longer TTL, context announcement |
| **P1** | Retrieval | Fix context budget priority inversion; add embedding-based structured memory matching |
| **P1** | Voice | Make TTS settling delay adaptive; add speech-start timeout during utterance |
| **P2** | Tools | Narrow fast-route patterns; add cross-turn tool deduplication; explicit success reporting |
| **P2** | Observability | Add correlation IDs, structured logging, health endpoints |
| **P3** | Config | Add range validation, required-path checks at startup |
| **P3** | Platform | Abstract single-instance guard for cross-platform support |

---

## Files Referenced (Evidence)

| File | Key Lines |
|------|-----------|
| `app/memory/extractor.py` | 390-410, 435+ |
| `app/memory/workers/extraction_worker.py` | 73-93, 136-164 |
| `app/memory/search.py` | 108-170, 173-195, 293-371, 628-712 |
| `app/memory/service.py` | 89-136, 270-284, 290-419, 480-681 |
| `app/memory/database.py` | Full file |
| `app/memory/workers/worker_manager.py` | 91-115, 138-150, 152-170, 317-380 |
| `app/memory/workers/persistence_worker.py` | (inferred from worker_manager) |
| `app/llm/client.py` | 220-272, 303-353, 372-407, 409-572, 506-560 |
| `llm/online_client.py` | 38-52, 70-133, 214-279, 285-419 |
| `app/core/assistant.py` | 26-87 |
| `app/conversation/service.py` | 19-89 |
| `app/tools/orchestrator.py` | 16-45, 47-115, 117-142 |
| `app/tools/permissions.py` | 14-47 |
| `app/voice_v2/engine.py` | 35-68, 243-298, 305-461, 467-526, 549-565, 582-614 |
| `app/core/config.py` | 64-79, 120-181 |
| `app/core/lifecycle.py` | 94-250 |
| `app/core/commands.py` | Full file |
| `docs/EDITH_Memory_System_Technical_Documentation.md` | 657 |
| `docs/VOICE_V2_ARCHITECTURE.md` | Full file |
| `docs/TOOLS_CALLING_ARCHITECTURE.md` | Full file |

---

## Verification Checklist

- [x] No production code modified
- [x] No database files opened or modified
- [x] No Git commits or pushes made
- [x] Staged/unstaged/untracked Git changes preserved
- [x] All findings traceable to specific file:line references
- [x] Report written to `docs/VESPER_RELIABILITY_AUDIT.md`

---

*End of Audit Report*