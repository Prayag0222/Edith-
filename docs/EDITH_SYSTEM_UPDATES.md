# EDITH System Updates

This document explains the recent EDITH updates in plain English. It describes
the complete offline-first system and clearly marks online features that are
currently disabled.

## 1. System Overview and End-to-End Flow

EDITH processes a conversation as a sequence of independent stages:

```text
Microphone
   |
   v
Wake Word Detection
"Hey VESPER" using raw 16 kHz audio
   |
   v
Speech Capture and Endpointing
VAD completes a user utterance
   |
   v
Indic-Transcribe-Flex OpenVINO STT
CPU transcription
   |
   v
3-Tier Memory
Conversation, session, and structured memory context
   |
   v
LLM Router
+-----------------------------+
| Offline Ollama Qwen4 model  |
| or optional online provider |
+-----------------------------+
   |
   v
Native Tool-Calling Loop
LLM asks for a tool -> Python executes it -> tool result returns to the LLM
   |
   v
Final Spoken Response
   |
   v
TTS Router
+-----------------------------+
| Offline Piper / Pocket TTS  |
| or optional Edge TTS online |
+-----------------------------+
   |
   v
Desktop HUD and Speaker Output
```

### Hardware split

The intended hardware usage is:

| Workload | Processor |
|---|---|
| Microphone wake monitoring and VAD | CPU |
| GTCRN audio enhancement | CPU |
| Indic-Transcribe-Flex OpenVINO STT | CPU |
| Memory processing and Windows tools | CPU |
| Piper English/Hindi and Pocket Hindi TTS | CPU |
| Ollama Qwen3-4B model | NVIDIA RTX 3050 Laptop GPU, 4 GB |

The TTS and STT paths are designed to avoid GPU VRAM use. The RTX 3050 is kept
available for the `edith:latest` Ollama model.

## 2. LLM Brain and Personality Updates

### Qwen3-4B-Instruct-2507

The model definition is in `models/llm/Modelfile`.

It now uses:

```text
FROM hf.co/unsloth/Qwen3-4B-Instruct-2507-GGUF:Q4_K_M
```

Q4_K_M means 4-bit quantization. It is a practical balance between:

- keeping enough model quality for correct, natural answers;
- fitting the 4 GB RTX 3050 comfortably;
- leaving some GPU memory available for EDITH's surrounding workload;
- avoiding the heavier memory use of a larger model.

The Modelfile sets:

- temperature `0.7`;
- top-p `0.8`;
- top-k `20`;
- repeat penalty `1.1`;
- context size `2048`.

The Instruct model is intended for normal conversation, tool calling, and
instructions. It does not require a `<think>` phase. It therefore gives
shorter, faster spoken responses while keeping native Ollama tool-call support.

### Personality and system prompt

`app/core/behavior.py` contains `VESPER_BEHAVIOR`. This personality is inserted
as the final part of the system prompt in `llm/client.py`, after identity,
self-description, memory context, and communication rules. That placement makes
the style instructions recent and easy for the model to follow.

The prompt requires EDITH to:

- be calm, loyal, sharp, and mildly witty;
- avoid common chatbot phrases such as "I'm functioning well",
  "How can I assist you", and "As an AI";
- answer in English when the user speaks English;
- answer naturally in Devanagari Hindi or Hinglish when the user speaks Hindi;
- keep spoken replies short unless the user requests detail;
- give the direct answer to math questions without formulas or LaTeX;
- call tools instead of pretending to perform PC actions.

There are no long example dialogues in the active personality prompt. This
avoids the model copying a phrase from an example instead of generating a
fresh answer.

`OllamaClient` adds the persona to `/api/chat` system messages while preserving
the public `is_available()`, `generate_stream()`, and `generate()` methods.
Local generation uses temperature `0.72` and context size `2048`.

## 3. Hybrid Online and Offline Operation

All online features are disabled by default. Without environment switches,
EDITH stays on the local Ollama model and local offline TTS.

### Shared switches

`app/core/config.py` contains these important settings:

| Setting | Default | Purpose |
|---|---|---|
| `HYBRID_ONLINE_ENABLED` | `False` | Allows an online OpenAI-compatible LLM |
| `HYBRID_TTS_ONLINE_ENABLED` | `False` | Allows Microsoft Edge online TTS |
| `ONLINE_API_BASE_URL` | empty | Online LLM endpoint |
| `ONLINE_API_KEY` | empty | Online LLM API key |
| `ONLINE_MODEL` | empty | Online model name |
| `ONLINE_TIMEOUT_SECONDS` | `20` | Online LLM timeout |
| `ONLINE_TTS_ENGLISH_VOICE` | `en-US-AriaNeural` | Edge English voice |
| `ONLINE_TTS_HINDI_VOICE` | `hi-IN-SwaraNeural` | Edge Hindi voice |
| `ONLINE_TTS_TIMEOUT_SECONDS` | `8` | Edge TTS timeout |
| `POCKET_HINDI_TTS_DIR` | `D:\Edith\models\tts\pocket_hindi` | Offline Pocket Hindi model |

### Online LLM flow

`llm/online_client.py` sends messages to the OpenAI-compatible
`/chat/completions` endpoint. It asks for Server-Sent Events, or SSE, with
`stream: true`.

The response uses lines like:

```text
data: {"choices":[{"delta":{"content":"Hello"}}]}
data: [DONE]
```

`OllamaClient._generate_stream()` works in this order:

1. If `HYBRID_ONLINE_ENABLED` is false, it does not inspect the online client.
2. If it is true, the online client is used only when it has an endpoint, key,
   and model name.
3. Text starts arriving and streaming continues when the online response works.
4. If online access fails before any text is produced, a warning is logged and
   Ollama takes over.
5. If the online stream fails after content has begun, EDITH keeps the content
   already received rather than mixing it with a second response.

Network failures, HTTP errors, JSON errors, and timeouts raise clean exceptions,
allowing the local Ollama fallback to run.

### To enable online LLM mode

Set these three environment lines in the same environment used by EDITH:

```powershell
$env:HYBRID_ONLINE_ENABLED="true"
$env:ONLINE_API_BASE_URL="https://your-openai-compatible-endpoint"
$env:ONLINE_API_KEY="your-api-key"
```

Also set `ONLINE_MODEL` to the provider's model name. These values can remain
empty while the switch is false.

## 4. Native LLM Tool Calling

Tool calling lets the language model request a real Windows operation instead
of describing a fake one. It is implemented in:

- `llm/client.py`;
- `app/tools/registry.py`;
- `app/tools/system_tools.py`.

### The four-step loop

1. **Send available tools**

   `llm/client.py` sends `TOOL_SCHEMAS` with the local Ollama `/api/chat`
   request. The schemas describe the four supported Windows operations.

2. **Receive structured tool calls**

   Ollama may return `tool_calls` JSON. The request can originate from an
   English, Hindi, or Hinglish sentence. The model chooses a function name and
   arguments such as `app_name: "notepad"` or `action: "mute"`.

3. **Execute the real Python function**

   `execute_tool()` checks the function name, validates the arguments, dispatches
   to `app/tools/system_tools.py`, and catches exceptions. It always returns a
   JSON string so the model receives predictable information.

4. **Ask the LLM to speak the result**

   The assistant tool-call message and a `role: "tool"` message are appended to
   `chat_messages`. EDITH makes one follow-up streamed Ollama request with no
   tools attached. The model speaks the real result naturally in the user's
   language.

### Implemented tools

| Tool | Parameters | Real action |
|---|---|---|
| `get_system_status` | None | Reads local date, time, battery, charging state, CPU use, and RAM use |
| `open_application` | `app_name` | Opens VS Code, Chrome, Edge, Notepad, Calculator, Explorer, Terminal, or Spotify |
| `control_volume` | `action`, optional `steps` | Raises, lowers, or mutes Windows system volume |
| `open_website` | `query_or_url` | Opens a complete URL or Google-searches a plain query |

The application allowlist blocks unapproved programs. Volume actions remain
limited to safe Win32 volume keys.

### Adding a new tool

1. Add a safe Python function to `app/tools/system_tools.py`.
2. Add its JSON schema to `TOOL_SCHEMAS` in `app/tools/registry.py`.
3. Add a named dispatch entry to `execute_tool()` and test it with a real
   function call.

## 5. Voice and TTS Pipeline Updates

### Text safety and TTS routing

Before synthesis, `app/voice/tts.py` sanitizes every text chunk:

- Unicode emoji ranges are removed;
- `**`, `*`, `#`, `\frac`, `\times`, `\(`, and `\)` are stripped;
- `normalize_for_speech()` is then applied.

This reduces spoken markdown symbols, LaTeX noise, and emoji names.

Each complete sentence or speech chunk uses one voice:

- text containing Devanagari routes to the Hindi voice;
- other text routes to the English Lessac voice.

The earlier word-by-word voice switching is removed, so one sentence does not
jump between an American and Indian voice in the middle.

### Offline TTS

When `HYBRID_TTS_ONLINE_ENABLED` is false:

- English uses Piper `en_US-lessac-medium`;
- Hindi checks Pocket Hindi at
  `D:\Edith\models\tts\pocket_hindi`;
- if Pocket Hindi is unavailable or fails, Piper Hindi is used automatically;
- all TTS execution stays on CPU.

### Online TTS

When `HYBRID_TTS_ONLINE_ENABLED` is true, `TextToSpeech` tries
`edge_tts.Communicate`:

- Hindi voice: `hi-IN-SwaraNeural`;
- English voice: `en-US-AriaNeural`;
- timeout: 8 seconds.

Network, package, timeout, decoding, or playback setup failures fall back
silently to the offline voices. Online TTS should therefore never become a
critical dependency.

Both online and offline paths retain the existing `SpeechChunk` progress
tracking and `speak_stream()` callback behavior.

### Voice V2 updates

The Voice V2 pipeline has several stabilizing improvements:

- wake detection receives raw 16 kHz mono float32 20 ms blocks;
- GTCRN does not change the wake-word audio path;
- OpenVINO Indic-Transcribe-Flex uses CPU and a compiled model cache;
- startup warm-up uses a 1-second silent float32 sample;
- the model remains available during normal idle periods;
- empty, `REDACTED`, and `[REDACTED]` output is rejected instead of reaching
  the conversation LLM;
- GTCRN, when used, validates size, finite values, and realistic audio energy
  before accepting enhanced output.

## 6. Frozen Snapshot and Next Steps

### Working today

- [x] 4-bit Qwen3-4B-Instruct-2507 Modelfile;
- [x] JARVIS-style JARVIS persona without active example-dialogue copying;
- [x] online/offline LLM switch present and disabled by default;
- [x] OpenAI-compatible SSE streaming with Ollama fallback;
- [x] native Ollama tool schemas and one follow-up tool result loop;
- [x] four safe Windows tool functions;
- [x] single-voice-per-sentence TTS routing;
- [x] markdown, LaTeX, and emoji stripping;
- [x] offline Piper voices and optional Pocket Hindi fallback;
- [x] online Edge TTS switch present and disabled by default;
- [x] CPU-only TTS and STT design.

### Frozen by this update

The following areas are intentionally unchanged:

- `app/voice_v2/`;
- `edith-ui/`;
- `desktop_window.py`;
- three-tier memory architecture;
- `llm/online_client.py`;
- the existing wake-word ONNX model.

Only the documented tools, model/personality, LLM routing, TTS routing, and
this documentation file are in the current update.

### Planned next steps

1. **Enable online hybrid mode** only after setting the endpoint, key, model,
   and timeout in the local environment.
2. **Tune tool reliability** by testing VS Code, Chrome, Edge, Notepad,
   Calculator, Explorer, Terminal, Spotify, volume, and website commands.
3. **Debug memory retrieval** by comparing recalled context with exact user
   intent and reducing irrelevant memory additions.
4. **Verify live wake-word accuracy** across quiet, noisy, and long-conversation
   scenarios.
5. **Benchmark the complete response** from speech end to first audible TTS
   audio across STT, memory, Ollama, tools, and TTS.
