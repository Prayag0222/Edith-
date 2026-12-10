# EDITH Voice v2 Architecture

This manual documents the code in `app/voice_v2/` as it exists now, including
the wake-word boundary. It distinguishes active pipeline behavior from optional
or legacy modules. It does not claim that optional devices, models, or packages
are installed merely because the code has a fallback for them.

## 1. Plain-English overview and audio contract

### How the pipeline is arranged

The microphone service opens one persistent mono input stream and distributes
small chunks to subscribers. During wake mode, raw microphone chunks go to the
wake-word adapter. During a conversation turn, `VoiceEngine.listen()` processes
each chunk through the available 16 kHz stages, accumulates a speech segment,
and hands the completed segment to the STT engine.

A separate optional WASAPI loopback stream listens to the computer's speaker
output. When it works, WebRTC AEC receives that reference and the microphone
frame. AEC can reduce sound that is present in the reference, including movie
or EDITH playback. If loopback is unavailable, microphone capture continues
without echo cancellation. The speaker gate uses gentle AGC and an utterance-
level RMS/SNR check; when an enrollment vector is configured, it also compares
a local spectral voiceprint. This lightweight signature is a heuristic, not a
biometric-grade speaker model.

### Standard contract

The swappable processing-stage contract is one-dimensional (mono), contiguous
`numpy.ndarray` PCM at **16,000 samples/second**, `float32`, normalized to
`[-1.0, 1.0]`. `AudioStage` in `core/interfaces.py` describes the common
`process(audio) -> audio` shape. `audio_buffer()` checks shape, non-emptiness,
finite values, and normalized range; `sane_stage_output()` checks output shape,
length, finite values, and normalized range. Both permit valid silence.

This standard applies to the connected conversation stages when the engine
sample rate is 16 kHz. `VoiceEngineConfig.sample_rate` is configurable, but
AEC, loopback, denoising, AGC, and speaker filtering are wired only at 16 kHz.
Silero VAD and the endpoint detector support 8 kHz or 16 kHz. Other values accepted by
`STTConfig` do not make the complete `VoiceEngine` pipeline support those rates.

```text
Wake mode:
Microphone device
    |
    v
AudioInputService (mono float32 chunks)
    |
    +--> WakeWordAdapter (16 kHz -> int16, exact 1280-sample frames)

Conversation mode (when VoiceEngine sample_rate is 16 kHz):
Microphone device                         Default Windows speaker output
    |                                                 |
    v                                                 v
AudioInputService                         LoopbackInput / WASAPI
    |                                      mono, resampled to 16 kHz
    |                                                 |
    +---------------- microphone + reference --------+
                            |
                            v
                 EchoCanceller (10 ms / 160 samples)
                   optional WebRTC AEC and NS
                            |
                            v
                  NoiseSuppressor (WebRTC NS fallback; configurable mode)
                            |
                            v
                    SpeakerGate (gentle AGC,
                     utterance RMS/SNR + voiceprint)
                            |
                            v
                 SileroVAD + AdaptiveEndpointDetector
                            |
                            v
                   SpeechToTextEngine
              Indic-Transcribe-Flex, CPU / INT8
                            |
                            v
                    VoiceEngine result dict
```

In the current implementation, loopback availability and optional model/library
failures bypass those stages and leave microphone capture running. The
microphone itself is not optional: `AudioInputService.start()` raises if
PortAudio cannot open the selected microphone at its configured rate.

## 2. Exact file and folder map

The runtime Python files found in the package include the speaker-enrollment
helper. Files under `tests/` are test/manual-test code and are not runtime
pipeline stages. Several audio integrations are optional or supplied by the
active Python environment.

| File | Role and input/output | Dependencies and fallback behavior |
|---|---|---|
| [`app/voice_v2/__init__.py`](../app/voice_v2/__init__.py) | Re-exports `AudioInputService`, `AudioInputConfig`, `AudioChunk`, and `AudioSubscription`. | Imports only `core.audio_input`; it does not export `VoiceEngine` or the new processing stages. |
| [`app/voice_v2/engine.py`](../app/voice_v2/engine.py) | Public v2 orchestration: starts capture, handles wake/conversation mode, runs audio stages, returns transcription dictionaries. | Imports all active stages and `WakeWordAdapter`; builds audio stages only for 16 kHz. |
| [`app/voice_v2/enroll_speaker.py`](../app/voice_v2/enroll_speaker.py) | Creates a local `.npy` speaker voiceprint from one or more WAV recordings. | Uses SoundFile and `soxr`; resamples input to 16 kHz before extracting features. |
| [`app/voice_v2/core/__init__.py`](../app/voice_v2/core/__init__.py) | Re-exports the microphone service/config/chunk/subscription API. | Does not re-export loopback or buffer helpers. |
| [`app/voice_v2/core/audio_input.py`](../app/voice_v2/core/audio_input.py) | Captures mono float32 microphone chunks, timestamps them, fans them out through bounded queues. | Requires `sounddevice`; opening/checking an unsupported device raises. Full queues drop old blocks rather than buffering increasing latency. |
| [`app/voice_v2/core/audio_buffer.py`](../app/voice_v2/core/audio_buffer.py) | Rolling pre-roll buffer, bounded utterance accumulator, and generic fixed-duration frame iterator. | Requires NumPy; rejects non-finite samples. |
| [`app/voice_v2/core/audio_device.py`](../app/voice_v2/core/audio_device.py) | Lists devices with input channels. | Calls `sounddevice.query_devices()`; errors are not caught here. |
| [`app/voice_v2/core/interfaces.py`](../app/voice_v2/core/interfaces.py) | Defines the 16 kHz stage protocol and common input/output validators. | Requires NumPy; it does not resample or enforce a runtime sample-rate field on every array. |
| [`app/voice_v2/core/loopback_input.py`](../app/voice_v2/core/loopback_input.py) | Captures Windows default WASAPI speaker reference and publishes 10 ms, mono, 16 kHz float32 frames. | Imports `pyaudiowpatch` lazily in a worker. Missing package/device logs once; microphone stream is independent. Uses `soxr` LQ if importable, otherwise linear interpolation. |
| [`app/voice_v2/processing/__init__.py`](../app/voice_v2/processing/__init__.py) | Re-exports `AudioProcessor` and `AudioMetrics`. | Does not re-export AEC, denoiser, or speaker gate. |
| [`app/voice_v2/processing/aec_processor.py`](../app/voice_v2/processing/aec_processor.py) | Wraps WebRTC AEC/NS at 16 kHz mono in 160-sample frames. | `aec_audio_processing` is imported lazily. Init/runtime failure disables AEC and returns raw mic audio; TTS-active mode returns silence. |
| [`app/voice_v2/processing/audio_processor.py`](../app/voice_v2/processing/audio_processor.py) | Lightweight input normalization and RMS/peak/clipping metrics. | The active audio pipeline denoises before endpointing; STT-side processing only validates and normalizes. |
| [`app/voice_v2/processing/denoiser.py`](../app/voice_v2/processing/denoiser.py) | Configurable low-latency noise-suppression stage. | WebRTC NS is the CPU fallback for non-`off` modes; AEC-integrated NS avoids duplicate suppression when AEC is active. Failures use validated mic audio. |
| [`app/voice_v2/processing/resampler.py`](../app/voice_v2/processing/resampler.py) | Offline and streaming mono resampling through `python-soxr`. | `soxr` is optional at import, but constructing/using a resampler without it raises an explicit `ImportError`. This class is not wired into `VoiceEngine`. |
| [`app/voice_v2/processing/speaker_gate.py`](../app/voice_v2/processing/speaker_gate.py) | Gentle AGC, utterance-level RMS/SNR filtering, TTS mute, and optional local spectral voiceprint matching. | Missing voiceprint bypasses identity matching; low-energy/silent audio is rejected when filtering is enabled. |
| [`app/voice_v2/detection/__init__.py`](../app/voice_v2/detection/__init__.py) | Re-exports Silero VAD, endpoint detector, config, and segment types. | No separate runtime logic. |
| [`app/voice_v2/detection/silero_vad.py`](../app/voice_v2/detection/silero_vad.py) | Buffers arbitrary mono samples into Silero model frames and returns probabilities. | Requires `silero-vad`, `onnxruntime` (when ONNX is selected), and Torch during inference. Missing Silero import raises an install-guidance `ImportError`; inference errors raise `RuntimeError`. |
| [`app/voice_v2/detection/endpoint_detector.py`](../app/voice_v2/detection/endpoint_detector.py) | Uses Silero probabilities, pre-roll, energy floor, adaptive silence, and optional lazy Smart Turn ONNX to form `SpeechSegment`. | Missing/unsupported Smart Turn falls back to adaptive VAD. |
| [`app/voice_v2/recognition/__init__.py`](../app/voice_v2/recognition/__init__.py) | Re-exports STT config/engine and result/segment types. | Does not export the alternate Whisper model manager. |
| [`app/voice_v2/recognition/base.py`](../app/voice_v2/recognition/base.py) | Abstract `STTBackend` contract: `transcribe()` and `close()`. | Uses Python `abc`. |
| [`app/voice_v2/recognition/config.py`](../app/voice_v2/recognition/config.py) | Defines STT options and validates supported values. | Some GPU/Whisper-oriented fields are not used by the active Indic engine. |
| [`app/voice_v2/recognition/indic_model_manager.py`](../app/voice_v2/recognition/indic_model_manager.py) | Loads and warms Indic-Transcribe-Flex OpenVINO model, explicitly on CPU. | Loads `IndicTranscribeOV` by file path; startup preload errors are saved/logged and deferred, not replaced with Whisper. |
| [`app/voice_v2/recognition/model_manager.py`](../app/voice_v2/recognition/model_manager.py) | Separate lazy Faster-Whisper model cache with optional GPU selection. | Not imported by `SpeechToTextEngine`. When used independently, CUDA load failure falls back to CPU; an explicitly forced CUDA decision can still result in a CUDA attempt despite low GPU resources. |
| [`app/voice_v2/recognition/stt_engine.py`](../app/voice_v2/recognition/stt_engine.py) | Prepares completed audio, calls Indic model, classifies result, and returns `TranscriptionResult`. | No microphone, wake-word, or VAD operation. File input uses SoundFile and TorchAudio when resampling is needed. |
| [`app/voice_v2/recognition/transcription_result.py`](../app/voice_v2/recognition/transcription_result.py) | Typed transcription/result segment records and `to_dict()`. | `dataclasses.asdict`. |
| [`app/voice_v2/integration/__init__.py`](../app/voice_v2/integration/__init__.py) | Re-exports `WakeWordAdapter`. | No separate logic. |
| [`app/voice_v2/integration/wake_word_adapter.py`](../app/voice_v2/integration/wake_word_adapter.py) | Adapter boundary from microphone samples to OpenWakeWord's 80 ms int16 frames. | Imports OpenWakeWord at module import. `VoiceEngine` passes raw capture chunks to it only in wake mode; the conversation cleanup/processing chain does not replace or edit it. |

`AudioInputService` is the only microphone capture service constructed by
`VoiceEngine`; `AudioResampler` is a standalone utility. `WhisperModelManager`
and its GPU selector are present code but are not the current v2 STT path.

## 3. Stage-by-stage pipeline flow

### 3.1 Capture and speaker reference

`AudioInputConfig` defaults to 16 kHz, one channel, 20 ms blocks, `float32`,
system-default input device, 100 input queue blocks, 50 subscriber queue
blocks, and `start=True`. It accepts only 10, 20, or 30 ms blocks; only mono
and float32; positive sample rates; and capacities of at least two blocks.
`block_size` is `sample_rate * block_duration_ms // 1000`.

`AudioInputService` uses `sounddevice.InputStream`. The callback copies channel
zero, marks the array read-only, numbers it, and timestamps it with
`time.monotonic()`. The callback enqueues only; a dispatcher thread fans each
chunk out to subscribers. When either the input queue or a subscriber queue is
full, the oldest item is removed before the new chunk is enqueued. Statistics
include sequence, callback overflows, dropped input blocks, queue depth, and
subscriber dropped-block counts.

`AudioInputService.start()` first calls `sounddevice.check_input_settings()`,
then opens and starts the stream. Exceptions during device/stream startup stop
the dispatcher and are re-raised. This is not a “continue without microphone”
fallback.

`LoopbackInput` starts a daemon worker and returns `True` as soon as the worker
is started; that return does not prove that the WASAPI device opened. The worker
imports `pyaudiowpatch`, requests the default WASAPI loopback device, captures
float32 data at the device rate, averages at most two channels to mono, and
resamples to 16 kHz. It stores raw callback data and converted 10 ms blocks in
bounded queues, dropping the oldest block when full. `get_reference()` returns
the newest requested samples and left-pads with zeros if playback data is not
available. The loopback's `is_available` property becomes true only after the
stream starts and the worker is alive.

On a 16 kHz engine start, `VoiceEngine` starts loopback only when both
`AUDIO_AEC_ENABLED` and `AUDIO_AEC_LOOPBACK_ENABLED` are true. It supplies
`get_reference` to `EchoCanceller`; the canceller checks the bound loopback
owner's live `is_available` property before using reference audio. A missing
`pyaudiowpatch` package or unavailable device logs once in the worker; the
microphone remains independent and uses the noise-suppression fallback.

### 3.2 Echo cancellation and WebRTC noise suppression

`EchoCanceller` requires a 16 kHz sample rate and 10 ms frame size (160
samples). With AEC enabled, it imports `aec_audio_processing.AudioProcessor`
and configures:

- AEC according to `AUDIO_AEC_ENABLED`.
- WebRTC noise suppression when `AUDIO_DENOISER_MODE` is not `off`.
- AGC and VAD off.
- Forward and reverse formats: 16 kHz, one channel.
- Stream delay: `AUDIO_AEC_STREAM_DELAY_MS` (default 50 ms).

Each incoming chunk is split into 160-sample frames. A final short frame is
zero-padded for the WebRTC call and only the original number of output samples
is copied back. Reference and mic float samples are clipped to `[-1, 1]`,
converted to int16 PCM, passed to `process_reverse_stream()` and
`process_stream()`, and converted back to float32. If the optional package,
processor, reference, frame size, or output validation fails, the processor is
disabled and the current input chunk is returned unchanged. If loopback is
unavailable, AEC returns microphone audio unchanged instead of feeding a
fabricated echo reference; the independent WebRTC NS stage remains available.
Warning messages are limited to one per instance.

`is_active` is false when there is no processor, no reference provider, or a
bound loopback owner is unavailable. `has_noise_suppression` queries the
processor's `ns_enabled()`; the engine only treats it as active when AEC is
also active. If `set_tts_active(True)` is called, `process()` returns zero
samples; it does not run echo subtraction.

This design can cancel correlated sound in the speaker reference, but the
implementation has no independent acoustic-distance measurement or
multi-microphone beamforming.

### 3.3 Configurable noise suppression and AGC

`AUDIO_DENOISER_MODE` accepts `deepfilternet`, `rnnoise`, or `off`, defaulting
to `deepfilternet`. Native streaming adapters for DeepFilterNet and RNNoise
are not integrated; either non-`off` selection currently uses lightweight
WebRTC NS. When the WebRTC dependency is unavailable or fails, validated
microphone audio passes through unchanged. No GTCRN model is loaded.

WebRTC NS operates in 160-sample frames. When AEC and its loopback reference
are active, noise suppression runs in the AEC processor and the separate
`NoiseSuppressor` bypasses duplicate processing. If AEC is disabled or
loopback is unavailable, the standalone NS processor handles denoising before
VAD. `AUDIO_DENOISER_MODE=off` bypasses both NS paths.

`SpeakerGate.process()` applies configurable, smooth AGC without zeroing
low-level frames. Defaults are target RMS `0.04`, maximum gain `3.0`, and peak
ceiling `0.95`. The active `SpeechToTextEngine` audio processor now validates
the completed segment without denoising it a second time.

### 3.4 Utterance-level speaker filter and voiceprint enrollment

`SpeakerGate` accepts only 16 kHz audio. Its defaults are:

- `minimum_rms=0.001`
- `minimum_snr_db=4.0`
- Initial noise RMS `0.0005`
- `similarity_threshold=0.82`

AGC runs on each incoming block but preserves quiet samples rather than gating
them out. `accepts_utterance()` runs once on the completed segment immediately
before STT. It rejects silent/low-SNR audio, then optionally compares a compact
local spectral embedding to the enrolled voiceprint using cosine similarity.
Without an enrollment file, identity matching is bypassed while the RMS/SNR
gate remains active. Extractor errors reject that utterance and log once.

Enroll several clean recordings of the intended speaker locally:

```powershell
python -m app.voice_v2.enroll_speaker voice1.wav voice2.wav --output models\voice\edith_voiceprint.npy
```

Set `AUDIO_SPEAKER_VOICEPRINT_PATH` to the resulting `.npy` file. Enrollment
audio is not uploaded. The NumPy spectral signature is a lightweight filter,
not a validated biometric recognizer; real multi-speaker performance must be
measured with representative room recordings.

The audio settings are read from environment variables or `.env`:

| Setting | Default | Effect |
|---|---:|---|
| `AUDIO_DENOISER_MODE` | `deepfilternet` | `deepfilternet` and `rnnoise` currently use WebRTC NS; `off` bypasses NS. |
| `AUDIO_AEC_ENABLED` | `true` | Enables the WebRTC AEC processor. |
| `AUDIO_AEC_LOOPBACK_ENABLED` | `true` | Captures default WASAPI speaker output when AEC is enabled. |
| `AUDIO_AEC_STREAM_DELAY_MS` | `50` | WebRTC reverse-stream delay estimate. |
| `AUDIO_AGC_ENABLED` | `true` | Enables gentle gain normalization. |
| `AUDIO_AGC_TARGET_RMS` / `AUDIO_AGC_MAX_GAIN` | `0.04` / `3.0` | AGC target and gain ceiling. |
| `AUDIO_SPEAKER_FILTER_ENABLED` | `true` | Enables utterance RMS/SNR and optional voiceprint checks. |
| `AUDIO_SPEAKER_VOICEPRINT_PATH` | empty | Optional local `.npy` or JSON embedding path. |
| `AUDIO_SPEAKER_MINIMUM_RMS` / `AUDIO_SPEAKER_MINIMUM_SNR_DB` | `0.001` / `4.0` | Utterance-level energy/SNR thresholds. |
| `AUDIO_SPEAKER_SIMILARITY_THRESHOLD` | `0.82` | Cosine threshold for the optional voiceprint. |
| `AUDIO_VAD_END_SILENCE_MS` | `700` | Quick endpoint for short commands. |
| `AUDIO_VAD_LONG_SPEECH_END_SILENCE_MS` | `1800` | Pause tolerance after longer speech. |
| `AUDIO_VAD_ADAPTIVE_PAUSE_END_SILENCE_MS` | `2000` | Cadence-pause/unfinished-turn extension. |
| `AUDIO_VAD_ADAPTIVE_AFTER_SPEECH_MS` | `1200` | Speech length that selects the long-speech silence limit. |
| `AUDIO_VAD_NEAR_FIELD_RMS_FLOOR` | `0.001` | Energy floor before Silero VAD. |

### 3.5 Silero VAD and pause-friendly turn detection

At 16 kHz, `SileroVAD` consumes 512-sample frames (32 ms); at 8 kHz it consumes
256-sample frames. It buffers arbitrary chunks until a full frame is present
and returns one probability per complete frame. It imports Torch lazily for
inference. The Silero package itself is imported when the VAD is constructed.

`EndpointConfig` defaults:

| Setting | Default | Meaning in endpoint code |
|---|---:|---|
| `sample_rate` | 16000 | Must be 8 kHz or 16 kHz and match the VAD. |
| `pre_roll_seconds` | 0.5 | Capacity of the rolling pre-speech buffer. |
| `start_threshold` | 0.58 | Silero probability required to count a start frame. |
| `continue_threshold` | 0.38 | Probability required to count speech continuing. |
| `start_confirm_ms` | 64 | Required accumulated start-frame samples. |
| `end_silence_ms` | 700 | Quick endpoint and short-command silence interval. |
| `long_speech_end_silence_ms` | 1800 | Silence interval after at least `adaptive_after_speech_ms` of speech. |
| `adaptive_pause_end_silence_ms` | 2000 | Cadence-pause or Smart Turn “not complete” extension. |
| `adaptive_after_speech_ms` | 1200 | Speech duration at which long-speech silence applies. |
| `min_utterance_ms` | 120 | Shorter captures are reset instead of returned. |
| `max_utterance_seconds` | 600.0 | Maximum accumulated utterance duration. |
| `adaptive_endpointing` | true | Enables 1.8 s / 2.0 s adaptive intervals. |
| `near_field_rms_floor` | 0.001 | Frames below this RMS bypass Silero and count as silence during an active utterance. |
| `tts_active` | false | If true, frames are not processed as speech. |
| `smart_turn_model_path` | `None` | Optional path override; default path is resolved lazily from the repository root. |

`SileroVADConfig` defaults to threshold `0.55`, minimum speech duration 80 ms,
minimum silence duration 120 ms, and ONNX enabled. Those threshold/duration
fields are validated and retained, but `SileroVAD.process()` returns raw
probabilities; the endpoint uses its own `0.58`/`0.38` thresholds and silence
timers.

The endpoint first requires 64 ms of start probability, retaining 0.5 seconds
of pre-roll. Once speech is active:

- A short command can finish after 700 ms of silence.
- If at least 1.2 seconds of speech has accumulated, the adaptive interval is
  1.8 seconds.
- If a continuing speech frame follows at least 250 ms of silence, the
  detector marks a cadence pause and uses 2.0 seconds.
- The minimum returned utterance is 120 ms; the maximum is 600 seconds.

The optional `_OnnxSmartTurnV3` wrapper is instantiated lazily; it does not
load the model during `VoiceEngine.start()`. The default path is
`models/voice/smart_turn_v3.onnx`, unless `smart_turn_model_path` overrides it.
It requires one ONNX input and runs on `CPUExecutionProvider` with one intra-op
and one inter-op thread. The input is padded/truncated to a positive fixed
last dimension from the ONNX shape, or 128000 samples if dynamic. Rank 1, rank
2, and rank 3 with a single/unknown channel dimension are accepted. It uses
`session.run(None, {input_name: input_array})`; a one-value output is treated
as a score (sigmoid applied if outside 0–1) and compared with 0.5, while
multiple values use `argmax == 1`.

The hook is first queried once the quick 700 ms silence has elapsed:

- `True`: completes at the quick 700 ms limit.
- `False`: extends the silence limit to 2.0 seconds.
- `None` (no model, unsupported layout, or inference failure): uses adaptive
  VAD's 700 ms / 1.8 s / 2.0 s decision.

The detector accepts a callable hook or an object exposing callable
`is_turn_complete(audio)`. Model load absence falls back without startup
blocking. Model/layout/inference warnings are limited to one per wrapper.

### 3.6 STT handoff and VoiceEngine orchestration

`VoiceEngine.start()`:

1. Creates `AudioInputService` with the configured sample rate, mono,
   `float32`, block duration, and subscriber queue size unless injected.
2. Creates `SileroVAD` unless injected.
3. If sample rate is 16 kHz, starts loopback, creates `EchoCanceller`,
   `NoiseSuppressor`, and `SpeakerGate`.
4. Creates `WakeWordAdapter` unless injected.
5. Creates `AdaptiveEndpointDetector`.
6. Creates `SpeechToTextEngine(STTConfig(sample_rate=...))` unless injected.
7. Subscribes and starts the microphone service if it is not already running.

The active chain in `listen()` is exactly:

```text
AudioChunk.samples
  -> EchoCanceller.process()          (if engine rate == 16 kHz)
  -> NoiseSuppressor.process()        (if engine rate == 16 kHz)
  -> SpeakerGate.process()            (if engine rate == 16 kHz)
  -> AdaptiveEndpointDetector.process()
  -> SpeakerGate.accepts_utterance()  (completed segment verification hook)
  -> SpeechToTextEngine.transcribe()
```

`SpeechToTextEngine` uses `IndicTranscribeModelManager`, not
`WhisperModelManager`. Its default model directory and inference-script paths
are respectively `D:\Edith\indic-ov\flex` and
`D:\Edith\indic-ov\inference_openvino.py`. The manager explicitly constructs
`IndicTranscribeOV(device="CPU", num_threads=cpu_threads, cache_dir=...)`.
There is no GPU fallback in this active manager. The default cache path is
`D:\Edith\models\stt\ov_cache`. Since that constructor has a non-empty default
`cache_dir`, `EDITH_INDIC_CACHE_DIR` is only used if an empty cache path is
explicitly passed.

The manager attempts preload/warm-up during construction. It catches and logs
preload failures, stores `last_load_error`, and retries model loading on a
later `get_model()` call. It does not silently substitute another STT model.
`SpeechToTextEngine.transcribe()` accepts a NumPy array or audio-file path,
validates finite normalized mono input, optionally averages a 2-D array, runs
its `AudioProcessor`, skips audio whose RMS is below `0.002`, then calls the
Indic model with explicit language and mode. Default language is Hindi
(`hi`, `mixed`); exact `en` selects native mode, and any other selected
language uses mixed mode. `beam_size` is accepted for API compatibility but
ignored. A supplied `mode` overrides the language-derived mode.

The result is a `TranscriptionResult`; `to_dict()` uses `dataclasses.asdict`.
The result includes text, language, CPU device, INT8 compute type, model name,
processing/audio duration, classification fields, and transcript segments.
When the engine gets no STT result or rejects the speaker, `listen()` returns
`{"text": ""}`. If there is no speech before the 7-second speech-start timeout,
it returns `None`.

Wake-word integration boundary:

- `wait_for_wake_word()` starts the engine if necessary, discards pending
  microphone blocks, resets the adapter, then sends raw `chunk.samples` to
  `WakeWordAdapter.process()`.
- The adapter converts input to int16 and buffers exact 1280-sample (80 ms)
  frames for OpenWakeWord. Its thresholds, patience, cooldown, model path,
  VAD threshold, and optional verifier path come from `app.core.config.settings`.
- The adapter is imported at module scope by `engine.py`; therefore its
  OpenWakeWord dependency is not a lazy dependency of `VoiceEngine` import.
- Conversation audio processing is separate. Wake-word behavior and its
  adapter interface are not changed by the processing-stage chain.

## 4. Class, method, and configuration reference

### Capture and buffers

| Class / method | Exact behavior |
|---|---|
| `AudioInputConfig` | Frozen/slotted dataclass. Fields: `sample_rate=16000`, `channels=1`, `block_duration_ms=20`, `dtype="float32"`, `device=None`, `input_queue_blocks=100`, `subscriber_queue_blocks=50`, `start=True`. |
| `AudioChunk` | Frozen/slotted record: `samples`, `sample_rate`, `sequence`, `captured_at`, `overflow_before_capture=False`; `duration_seconds` is samples divided by rate. |
| `AudioSubscription.get(timeout=None)` | Returns the next `AudioChunk` or `None` on timeout/closed empty queue. |
| `AudioSubscription.discard_pending()` | Drains its queue and returns the count, including any queued sentinel. |
| `AudioInputService.subscribe(max_blocks=None)` | Creates a bounded subscription, defaulting to config capacity. |
| `AudioInputService.get_stats()` | Returns running/sequence/overflow/drop/queue/subscriber stats. |
| `AudioRingBuffer(capacity_seconds, sample_rate=16000)` | Fixed-duration thread-safe rolling buffer; `get_audio()` returns chronological samples. |
| `AudioAccumulator(sample_rate=16000, max_duration_seconds=600)` | Keeps up to its configured maximum without dropping old samples; `append()` returns accepted sample count. |
| `iter_audio_frames(audio, sample_rate=16000, frame_duration_ms=20, include_partial=False)` | Yields `AudioFrame(samples, sample_rate, start_sample, end_sample)`; final partial frame is omitted by default. |
| `list_input_devices()` | Returns device dictionaries with index, name, input-channel count, and default sample rate. |
| `AudioStage.process(audio)` | Protocol method returning an audio array; it is a typing contract, not an automatic pipeline runner. |

`AudioInputConfig` supports 8 kHz and other positive rates at capture
configuration level, but the active endpoint supports only 8/16 kHz. A
sample-rate mismatch is not automatically resampled in the mic capture path.

### Processing

| Class / method | Defaults and behavior |
|---|---|
| `EchoCanceller(reference_provider=None, *, enabled=True, sample_rate=16000, frame_duration_ms=10, enable_noise_suppression=True, stream_delay_ms=50, echo_cancellation_enabled=True)` | Rejects any rate/frame size except 16 kHz/10 ms. Optional provider accepts `(sample_count, timeout)` and returns float samples. |
| `EchoCanceller.is_active` / `.has_noise_suppression` | `is_active` reflects live AEC reference availability; `has_noise_suppression` reports the processor's WebRTC NS state. |
| `EchoCanceller.set_tts_active(active)` | Enables zero-output mute while TTS is active. |
| `NoiseSuppressor(*, mode=None, enabled=None, aec_noise_suppression_active=False)` | Uses WebRTC NS for active `deepfilternet`/`rnnoise` selections, bypasses duplicate NS while active AEC NS is present, and passes audio through for `off`. |
| `SpeakerGate(*, sample_rate=16000, minimum_rms=0.001, minimum_snr_db=4.0, enrollment_path=None, similarity_threshold=0.82, embedding_extractor=None, enabled=True, agc_enabled=True, agc_target_rms=0.04, agc_max_gain=3.0)` | AGC preserves low-level frames; `accepts_utterance()` performs the RMS/SNR and optional cosine voiceprint checks once per utterance. |
| `AudioProcessor(silence_rms_threshold=0.002, clipping_threshold=0.999)` | `normalize_input()` flattens finite audio; `analyze()` returns `AudioMetrics(rms, peak, clipping_ratio, is_silent)`. `process()` validates only; denoising happens before VAD. |
| `AudioResampler(quality="HQ")` | Requires `soxr`. `resample(audio,input_rate,output_rate)` returns flat float32; `create_stream(input_rate,output_rate)` returns `soxr.ResampleStream` or `None` for equal rates. |

The common validator does not perform resampling, RMS-based clipping, or
sample-rate inference from an array. A stage must receive the agreed sample
rate from its caller.

### Detection

| Class / method | Defaults and behavior |
|---|---|
| `SileroVADConfig(sample_rate=16000, threshold=0.55, min_speech_duration_ms=80, min_silence_duration_ms=120, use_onnx=True)` | Rate must be 8/16 kHz; probability threshold must be strictly between 0 and 1; durations cannot be negative. |
| `SileroVAD(config=None)` | Loads Silero on construction. `process(audio)` preserves partial frame samples and returns probability floats. `reset()` clears pending samples and calls model `reset_states()` if callable. |
| `EndpointConfig(...)` | Full defaults and endpoint effects are listed in section 3.5. `__post_init__` validates rate, positive silence, compatible thresholds, and duration bounds. |
| `SpeechSegment` | Frozen/slotted fields: audio, sample rate, start/end monotonic times, speech duration, and `ended_by`; `duration_seconds` uses full captured audio length. |
| `AdaptiveEndpointDetector(vad, config=None, smart_turn=None)` | Verifies VAD/config rate equality, owns pre-roll and utterance accumulators, and accepts a callable or an object with callable `is_turn_complete`. |
| `AdaptiveEndpointDetector.set_tts_active(active)` | Replaces the frozen config with updated `tts_active`; resets detector when set true. |
| `AdaptiveEndpointDetector.process(audio)` | Processes complete Silero frames, retaining partial samples; returns a `SpeechSegment` or `None`. Maximum-duration completion uses `ended_by="max_duration"`; silence completion uses `"silence"`. |

### Recognition

`STTConfig` is a frozen/slotted dataclass with these fields and defaults:

| Field | Default |
|---|---|
| `model_size` | `"small"` |
| `sample_rate` | `16000` |
| `device_preference` | `"cpu"` |
| `cpu_compute_type` | `"int8"` |
| `cpu_threads` | `6` |
| `language` | `None` |
| `task` | `"transcribe"` |
| `beam_size` | `2` |
| `temperature` | `0.0` |
| `initial_prompt` | `"EDITH, Prayag, Python, Ollama, VS Code."` |
| `no_speech_threshold` | `0.6` |
| `vad_filter` | `False` |
| `condition_on_previous_text` | `False` |
| `local_files_only` | `True` |
| `download_root` | `None` |
| `gpu_min_free_vram_mb` | `1200.0` |
| `gpu_max_utilization` | `75.0` |
| `inference_lock` | `True` |

Validation allows sample rates 8000, 16000, 22050, 44100, or 48000; device
preferences `auto`, `cuda`, `cpu`; tasks `transcribe`, `translate`; positive
beam/thread counts; non-negative temperature/VRAM; and GPU utilization from 0
to 100. The active Indic manager uses `cpu_threads` but explicitly selects CPU;
the GPU-related fields are used by the separate `WhisperModelManager`, not by
`SpeechToTextEngine`.

| Class / method | Behavior |
|---|---|
| `STTBackend.transcribe(audio, **kwargs)` / `.close()` | Abstract backend contract. |
| `IndicTranscribeModelManager(model_dir=None, inference_script=None, cpu_threads=6, cache_dir=...)` | Uses `EDITH_INDIC_MODEL_DIR` and `EDITH_INDIC_INFERENCE_SCRIPT` when arguments are empty; defaults to the paths in section 3.6. `get_model()` loads CPU only; `preload()` warms with one second of zeros at 16 kHz; `status()` exposes load/error/path fields; `close()` clears model and collects garbage. |
| `SpeechToTextEngine(config=None, model_manager=None, task_classifier=None)` | Defaults to `STTConfig`, `IndicTranscribeModelManager`, `AudioProcessor`, and a lock. |
| `SpeechToTextEngine.transcribe(audio, *, language=None, beam_size=None, mode=None)` | Accepts array or path; validates/prepares audio; ignores `beam_size`; skips silent/invalid output by returning `None`; inference exceptions are logged and re-raised. |
| `SpeechToTextEngine.transcribe_file(audio_path, *, language=None, beam_size=None, mode=None)` | Calls `transcribe()` with the file path. |
| `SpeechToTextEngine.close()` | Closes its model manager. |
| `TranscriptionSegment(start, end, text)` | Frozen/slotted output segment. |
| `TranscriptionResult(...)` | Frozen/slotted result; `to_dict()` recursively produces a dataclass dictionary. |

`SpeechToTextEngine._classify()` attempts a dynamic import of
`app.voice.task_classifier.VoiceTaskClassifier`; if that import fails, it
returns `("conversation", 0.5, "Default classification")`. This classifier is
post-transcription metadata, not a gate on audio or model loading.

`GPUResourceSelector` and `WhisperModelManager` are separate alternatives.
Their selector defaults to 1800 MB free VRAM and 75% maximum utilization, reads
`nvidia-smi`, and may select CUDA/float16 or CPU/int8. If CUDA model loading
fails, the manager retries CPU. Nothing in `VoiceEngine` constructs this
manager; it should not be confused with the active CPU-only Indic path.

### Public VoiceEngine configuration and methods

`VoiceEngineConfig` is frozen/slotted:

| Field | Default |
|---|---:|
| `sample_rate` | 16000 |
| `block_duration_ms` | 20 |
| `subscriber_queue_blocks` | 100 |
| `wake_queue_timeout` | 0.5 |
| `speech_start_timeout_seconds` | 7.0 |
| `max_utterance_seconds` | 600.0 |
| `enable_aec` | true |
| `enable_loopback` | true |
| `denoiser_mode` | `"deepfilternet"` |
| `enable_agc` | true |
| `enable_speaker_filter` | true |
| `enable_gtcrn` | `None` (legacy mode override) |
| `speaker_enrollment_path` | `AUDIO_SPEAKER_VOICEPRINT_PATH` or `None` |
| `speaker_similarity_threshold` | 0.82 |
| `speaker_minimum_rms` / `speaker_minimum_snr_db` | 0.001 / 4.0 |
| `agc_target_rms` / `agc_max_gain` | 0.04 / 3.0 |
| `smart_turn_model_path` | `None` |

| Signature | Behavior |
|---|---|
| `VoiceEngine(config=None, *, audio_service=None, wake_adapter=None, vad=None, stt=None)` | Supports injected services/stages for callers/tests. |
| `start() -> None` | Idempotent setup. Raises if closed or a required capture/VAD/model construction step raises. |
| `wait_for_wake_word() -> bool` | Blocks until wake event or engine closure; starts the engine first. |
| `listen() -> dict \| None` | Requires a wake event for the first turn. Returns a result dictionary, `{"text": ""}` for no transcript/rejected speaker, or `None` after idle timeout/closure. |
| `prepare_for_next_turn() -> None` | During an active conversation, mutes audio stages, discards pending audio, waits 0.5 seconds, resets stages, and discards settling audio. |
| `return_to_wake_word_mode() -> None` | Ends conversation and prepares wake-word operation. |
| `hibernate() -> None` | Releases STT model resources; capture/close behavior is defined in `engine.py`. |
| `get_stats() -> dict` | Returns microphone service statistics when available. It is not the per-turn latency record. |
| `close() -> None` | Closes subscriptions, loopback, owned microphone service, and STT according to ownership. |

`VoiceEngine` preserves the externally used wake/listen/preparation lifecycle;
the per-stage implementation is internal to that lifecycle.

## 5. Terminal logs and latency telemetry

After a non-empty endpoint segment is processed, `VoiceEngine.listen()` emits
one `logger.info` line in this format:

```text
Voice turn | aec_ms=... denoise_ms=... wait_ms=... stt_ms=... active_stages=...
```

| Metric | What the timer actually includes | How to interpret it |
|---|---|---|
| `aec_ms` | Wall time spent in `EchoCanceller.process()` across microphone chunks in that listen attempt. It is measured even when the AEC stage is bypassing raw audio. | Compare with the loopback/AEC active-stage names. No code threshold logs an AEC performance warning. |
| `denoise_ms` | Wall time spent in `NoiseSuppressor.process()` across chunks. It includes WebRTC NS when the fallback stage is active. | There is no separate STT-side denoising call. |
| `wait_ms` | Elapsed monotonic time from listen start until a segment is delivered. It includes waiting for speech and the utterance/endpoint interval, not just queue wait. | Includes the 700 ms or adaptive endpoint silence. It is not pure CPU processing. |
| `stt_ms` | Time from before speaker verification until after optional `stt.transcribe()`. | Includes voiceprint extraction when active. If speaker verification rejects, the timer still measures that check but no STT inference runs. |
| `active_stages` | State snapshot after the segment: `aec`, `webrtc_ns`, `speaker_gate`, optional `speaker_verify`, then `turn_detector`, `stt`. | AEC/NS entries require active processing; `speaker_gate` is listed when the object exists. |

The same line is not emitted for idle timeout, an empty segment, or a path that
does not reach segment transcription. The code defines no healthy numeric ranges
for these metrics and does not enforce a 100 ms cutoff. The requested
`<100 ms` pre-STT processing budget can be used as an external acceptance
target; compare `aec_ms + denoise_ms` for that purpose, remembering that
speaker-gate and endpoint CPU time are not included in either timer.

Other useful output:

- `[READY] Waiting for wake word...` is printed by wake mode.
- `[LISTEN] Listening...` marks a conversation listening attempt.
- `[STT] Transcribing ...s utterance (...)...` marks completed segment handoff.
- `[STT] ... | ...s` prints result device and model processing seconds.
- `[SLEEP] No speech detected ...` marks the 7-second pre-speech idle timeout.
- Loopback/AEC/denoiser/speaker-verification fallback warnings are limited to one
  per relevant stage instance; mic overflow warnings may recur when capture
  status reports a problem.

## 6. Manual debugging and tuning playbook

| Symptom | Exact file / setting | Code-grounded effect and check |
|---|---|---|
| EDITH cuts off while the speaker pauses | `detection/endpoint_detector.py`: `end_silence_ms`, `long_speech_end_silence_ms`, `adaptive_pause_end_silence_ms`, `adaptive_after_speech_ms`, `adaptive_endpointing` | Increase the relevant 700/1800/2000 ms value or lower the 1200 ms speech threshold only after checking endpoint behavior. A pause of at least 250 ms followed by continuing speech selects the adaptive-pause interval. Smart Turn `False` also selects 2000 ms. |
| Turn ends too slowly after a short command | `EndpointConfig.end_silence_ms`; Smart Turn hook/model | Lowering the 700 ms quick limit affects the short-command path. A Smart Turn `False` decision deliberately extends to 2000 ms; missing/unsupported model uses adaptive fallback. Remember VAD frames are 32 ms at 16 kHz. |
| Movie/TV sound leaks into transcript | `core/loopback_input.py`, `processing/aec_processor.py`, `VoiceEngineConfig.enable_aec`, `enable_loopback` | Check `loopback.is_available`, the one-time “loopback stopped” warning, and `active_stages` for `aec`/`webrtc_ns`. Either AEC or loopback can be disabled. Unavailable loopback falls back to microphone-only capture; no separate movie classifier exists. |
| EDITH hears its own TTS | `VoiceEngine.prepare_for_next_turn()` | Ensure the caller invokes this after playback. It mutes stages, drains the subscription twice, and waits a fixed 0.5-second tail. It does not monitor a TTS playback signal directly. |
| Normal/quiet speech is gated | `processing/speaker_gate.py`: `minimum_rms`, `minimum_snr_db`; `EndpointConfig.near_field_rms_floor` | Low-level frames are retained and AGC is capped at 3x/0.95 peak. The utterance-level gate defaults to 0.001 RMS/4 dB SNR; the endpoint floor is 0.001. |
| Multiple speakers are not filtered | `processing/speaker_gate.py`, `AUDIO_SPEAKER_VOICEPRINT_PATH` | Enroll several clean WAVs and configure the resulting vector path. The spectral signature is a lightweight heuristic, not spatial source separation or a biometric-grade model. |
| Speech sounds muffled or consonants are lost | `processing/denoiser.py`, `AUDIO_DENOISER_MODE` | Set mode to `off` to bypass suppression; active non-off modes use WebRTC NS. AGC no longer zeros quiet blocks. |
| Invalid audio / denoiser warning | `core/interfaces.py`, `processing/denoiser.py` | Input must be non-empty 1-D finite float32 within [-1,1]. WebRTC NS output frame shape, finite values, and normalized range are checked; on failure the stage returns the original audio. |
| High CPU time | `engine.py` telemetry; WebRTC NS, Smart Turn, STT configuration | AEC and WebRTC NS run on CPU, Smart Turn uses one ONNX intra/inter-op thread, and Indic STT uses `cpu_threads` (default 6). Smart Turn loads only at endpoint time. STT inference is reported separately in `stt_ms`. |
| Silent/dropped mic frames | `core/audio_input.py`: `AudioInputConfig`, `get_stats()` | Check `callback_overflows`, `dropped_input_blocks`, `subscriber_dropped_blocks`, input queue depth, device selection, and requested sample rate. A full bounded queue intentionally drops oldest audio. `sounddevice.check_input_settings()` failures raise on startup. |
| Loopback appears inactive | `core/loopback_input.py` | `start()` only means the worker thread began. Check the asynchronous warning and `is_available`; missing PyAudioWPatch/device returns the reference fallback without blocking mic capture. |
| Smart Turn errors or startup delay | `detection/endpoint_detector.py`: `smart_turn_model_path` | Model load is lazy and CPU-only, so startup is not delayed. Missing file returns `None` (adaptive fallback); unsupported input/output layout or inference failure logs once and falls back. |
| STT is silent despite a captured segment | `recognition/stt_engine.py`: `AudioProcessor.analyze`, model-manager `status()` | RMS below 0.002 returns `None`. Check finite/range constraints, language/mode, `IndicTranscribeModelManager.last_load_error`, and the active CPU model paths. There is no automatic switch to the separate Whisper manager. |
| Engine rejects a requested sample rate | `detection/silero_vad.py`, `detection/endpoint_detector.py`, `engine.py` | The endpoint/VAD accept only 8 kHz or 16 kHz. `STTConfig` accepting 22050/44100/48000 does not make those rates valid for `VoiceEngine.start()`. |

### Standalone PowerShell checks

Run from the repository root. These commands do not start the full EDITH
application. The device-list command queries installed audio devices but does
not open the microphone.

```powershell
# Import the principal pipeline modules and print the contract rate
.\.venv\Scripts\python.exe -c "from app.voice_v2.core.interfaces import SAMPLE_RATE; from app.voice_v2.core.loopback_input import LoopbackInput; from app.voice_v2.processing.aec_processor import EchoCanceller; from app.voice_v2.processing.denoiser import NoiseSuppressor; from app.voice_v2.processing.speaker_gate import SpeakerGate; from app.voice_v2.detection.endpoint_detector import EndpointConfig; from app.voice_v2.recognition.stt_engine import SpeechToTextEngine; print(SAMPLE_RATE, EndpointConfig())"

# Query microphone input devices without opening a stream
.\.venv\Scripts\python.exe -c "from app.voice_v2.core.audio_device import list_input_devices; print(list_input_devices())"

# Run audio pipeline tests
.\.venv\Scripts\python.exe -m pytest app\voice_v2\tests\test_audio_buffer.py app\voice_v2\tests\test_audio_config.py app\voice_v2\tests\test_audio_processor.py app\voice_v2\tests\test_endpoint_config.py app\voice_v2\tests\test_voice_pipeline_enhancements.py -q
```

The following optional synthetic pipeline benchmark exercises AEC (or its
automatic raw-audio fallback), denoiser bypass, speaker gating, and endpoint
processing without opening a microphone. Its fake VAD makes the endpoint
deterministic; it does not measure recognition accuracy or assert echo
attenuation. A 100 ms assertion is included as a local performance acceptance
check; a slow host can fail it even though the audio is valid.

```powershell
@'
import time
from types import SimpleNamespace

import numpy as np

from app.voice_v2.processing.aec_processor import EchoCanceller
from app.voice_v2.processing.denoiser import NoiseSuppressor
from app.voice_v2.processing.speaker_gate import SpeakerGate
from app.voice_v2.detection.endpoint_detector import (
    AdaptiveEndpointDetector,
    EndpointConfig,
)

rate = 16000
duration = 3.0
t = np.arange(int(rate * duration), dtype=np.float32) / rate
reference = (0.012 * np.sin(2 * np.pi * 880 * t)).astype(np.float32)
voice = np.where(
    t < 2.0,
    0.009 * np.sin(2 * np.pi * 220 * t),
    0.0,
).astype(np.float32)
mic = np.clip(voice + reference, -1.0, 1.0).astype(np.float32)
ref_offset = 0

def get_reference(count, timeout):
    global ref_offset
    start = ref_offset
    ref_offset += count
    return np.pad(reference[start:start + count], (0, max(0, start + count - reference.size)))

class FakeVAD:
    config = SimpleNamespace(sample_rate=rate)
    frame_size = 512
    def reset(self):
        pass
    def process(self, frame):
        rms = float(np.sqrt(np.mean(frame.astype(np.float64) ** 2)))
        return [0.8 if rms >= 0.003 else 0.0]

aec = EchoCanceller(get_reference, enabled=True)
denoiser = NoiseSuppressor(enabled=False)
gate = SpeakerGate()
endpoint = AdaptiveEndpointDetector(
    FakeVAD(),
    EndpointConfig(sample_rate=rate),
    smart_turn=lambda audio: True,
)

started = time.perf_counter()
frames = 0
segments = 0
for start in range(0, mic.size, 320):
    frame = mic[start:start + 320]
    processed = gate.process(denoiser.process(aec.process(frame)))
    assert processed.dtype == np.float32
    assert processed.ndim == 1 and processed.size == frame.size
    assert np.all(np.isfinite(processed))
    segment = endpoint.process(processed)
    segments += segment is not None
    frames += 1

elapsed_ms = (time.perf_counter() - started) * 1000
print(f"frames={frames} segments={segments} elapsed_ms={elapsed_ms:.2f} aec_active={aec.is_active}")
assert elapsed_ms < 100.0, "Pipeline exceeded the 100 ms local target"
'@ | .\.venv\Scripts\python.exe -
```

The synthetic command's AEC can be inactive if the optional AEC package is
unavailable; in that case the stage is verified only as a clean microphone
fallback. To verify a real loopback device, start and close `LoopbackInput`
separately; this accesses the system audio device:

```powershell
.\.venv\Scripts\python.exe -c "from app.voice_v2.core.loopback_input import LoopbackInput; x=LoopbackInput(); print('started=',x.start()); import time; time.sleep(0.5); print('available=',x.is_available); x.close()"
```

## 7. Manual 5–10 year upgrade guide

### Swap one processing stage

1. Preserve the mono 16 kHz float32 normalized audio contract. Use
   `audio_buffer()` at the stage boundary and return the same sample count.
2. Give the stage a small constructor for its own optional configuration and a
   `process(audio: np.ndarray) -> np.ndarray` method matching `AudioStage`.
3. Keep model/device setup lazy where possible. If an optional dependency or
   device fails, log once and return the unchanged valid input; do not make
   microphone initialization depend on a speaker loopback device.
4. Check every output for one-dimensional shape, expected size, finite values,
   and normalized range. Use `sane_stage_output()` or equivalent behavior.
5. Wire it in `VoiceEngine.start()` and process it in `VoiceEngine.listen()`
   at one explicit place. Do not edit the wake-word adapter for a conversation
   stage.
6. Preserve `VoiceEngine` constructor and lifecycle methods used by callers.
   The supported interface in this module is `wait_for_wake_word()`,
   `listen()`, `prepare_for_next_turn()`, `hibernate()`, and `close()`.
7. Add targeted synthetic tests for clean speech, silence, invalid values,
   stage exception fallback, exact output length, and processing-time budget.
   Verify that an absent optional package still permits microphone capture.

### Change STT or enable Smart Turn

1. To replace STT, implement `STTBackend.transcribe()` and `.close()`, then
   inject it through `VoiceEngine(stt=...)` or replace the construction in
   `VoiceEngine.start()` while preserving the returned result's `to_dict()`
   shape. Keep `SpeechToTextEngine`'s active CPU-only Indic model loading intact
   unless changing the STT backend is intentional.
2. To use Smart Turn, set `VoiceEngineConfig.smart_turn_model_path` to the
   local ONNX file. The endpoint loads it lazily on CPU and calls `.run()` with
   the model's single audio input. A missing or incompatible model falls back
   to adaptive VAD; no startup-time model download occurs.
3. Tune the endpoint's 700/1800/2000 ms limits with actual voice samples,
   including short commands and long sentences with pauses. Do not use only a
   synthetic silence test to claim turn-detection accuracy.

### Enroll a speaker (hook only)

1. Create a local voiceprint vector in `.npy` or JSON-list format using a
   separately selected embedding model. This repository does not implement an
   enrollment capture flow or choose an embedding model.
2. Supply a callable `embedding_extractor(samples) -> vector` and the
   enrollment path to `SpeakerGate`; ensure output dimensions match and values
   are finite.
3. Configure `similarity_threshold` (default 0.82) using representative
   matching and non-matching speech. The gate fails open if extraction errors,
   so surface its one-time warning and test this path.
4. The current `VoiceEngine` supplies the path and threshold but not an
   extractor. Enabling verification through engine wiring requires explicitly
   adding that dependency while preserving the public VoiceEngine interface.

### Preserve integration boundaries

- Keep microphone capture and conversation stages separate from wake-word
  framing. Wake mode currently passes original `AudioChunk.samples` to
  `WakeWordAdapter.process()`.
- Keep `VoiceEngine.listen()`'s return of a transcription dictionary or
  `None`, and keep `prepare_for_next_turn()` available to the existing
  conversation/TTS caller.
- Keep stage-specific logs concise and fallback warnings one-time; preserve
  the per-turn telemetry keys so latency comparisons remain possible.
- Avoid importing GPU libraries into capture, AEC, denoising, or endpoint
  modules. The active STT model manager explicitly selects CPU; the separate
  Whisper GPU selector is not part of this active pipeline.
- Update only the voice-v2 stage/config/tests and directly related voice-v2
  documentation when changing this pipeline. UI, tools, memory, LLM
  orchestration, and wake-word policy are outside the audio-stage boundary.
