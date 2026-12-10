# EDITH Native OpenWakeWord System

This guide explains how the current EDITH wake-word pipeline works, what each
part of the code does, how the audio reaches the model, and how to tune it
without guessing. It is intended for developers who are new to audio software
as well as people maintaining EDITH.

## 1. What this system does

The wake-word detector listens for one trained phrase: **"Hey VESPER."** It
does not transcribe arbitrary speech, understand commands, or talk to an LLM.
Its job is to continuously score microphone audio and tell the voice engine
when the phrase is likely present.

The system uses the native OpenWakeWord `Model` API with EDITH's local
`hey_edith.onnx` model. It does not use Resemblyzer, owner voiceprints, a
separate RMS gate, or a separately applied Silero VAD gate in the wake
decision. OpenWakeWord's own VAD threshold is configured to `0.0`, avoiding
the score clamping that was suppressing quiet microphone input.

```text
Microphone
   |
   | sounddevice: mono float32 blocks, 16,000 samples/second
   v
AudioInputService
   |
   | normally 320 samples per 20 ms block
   v
WakeWordAdapter
   |
   | convert safely to int16; accumulate without dropping input
   | split into exact 1,280-sample (80 ms) frames
   v
OpenWakeWord Model.predict(frame)
   |
   | read the model score; require consecutive passing frames
   v
Accepted wake -> VoiceEngine.wait_for_wake_word() returns True
```

The tester and main application use the same `WakeWordAdapter`; the tester
does not contain a second copy of the detection algorithm.

## 2. Important audio terms

- **Sample rate**: 16 kHz means 16,000 individual audio measurements each
  second.
- **Mono**: one audio channel. The wake model receives one stream, not separate
  left and right channels.
- **float32 audio**: the microphone service provides floating-point samples,
  normally between `-1.0` and `1.0`.
- **int16 audio**: OpenWakeWord is given signed 16-bit samples from `-32768`
  to `32767`.
- **Frame**: the fixed-size piece of audio submitted to the model. At 16 kHz,
  1,280 samples represent 80 ms.
- **Score**: the model's confidence-like value for its loaded wake-word model.
  It is useful for tuning, but is not a calibrated probability that can be
  interpreted identically on every microphone.
- **Patience**: how many consecutive frames must meet the score threshold
  before EDITH activates.
- **Peak**: the largest absolute sample value in the last frame. It shows
  whether the microphone is capturing a signal; it is not the wake score.

## 3. Startup and live audio flow

### 3.1 Microphone capture

`AudioInputService` uses `sounddevice` to open a persistent mono microphone
stream. The voice engine requests 16 kHz, float32 audio in 20 ms blocks. At
16 kHz, a 20 ms block normally contains:

```text
16,000 samples/second * 0.020 seconds = 320 samples
```

The service sends those blocks to a subscriber queue. During wake listening,
`VoiceEngine.wait_for_wake_word()` reads the queued blocks and passes each
block's samples to `WakeWordAdapter.process()`.

The wake path receives raw microphone samples. GTCRN denoising and
speech-to-text are not run before wake detection.

### 3.2 Safe conversion and exact model frames

`WakeWordAdapter` first flattens each input block into one dimension. It then
converts it to int16:

- Floating-point input is clipped to `[-1.0, 1.0]`, multiplied by `32767`, and
  converted to int16.
- Existing int16 input is passed through unchanged. It is **not** scaled a
  second time.
- Other numeric input types are cast to int16.

This distinction prevents two common audio bugs: multiplying int16 samples a
second time, and accidentally making valid float32 audio almost silent.

The adapter appends each converted sample to an accumulator. It calls
`oww_model.predict()` for every complete 1,280-sample frame and keeps any
incomplete tail for the next microphone block. Four ordinary 320-sample
blocks therefore make one 1,280-sample model frame. No complete input frame is
skipped during normal wake listening.

When an accepted trigger or an explicit reset occurs, the model and accumulator
are reset intentionally. During cooldown, frames continue to be passed to
`predict()` so the model's internal audio state advances, but scores are
ignored for triggering.

### 3.3 Native OpenWakeWord model and score

At startup the adapter constructs OpenWakeWord approximately as follows:

```python
Model(
    wakeword_models=[settings.WAKE_WORD_MODEL_PATH],
    inference_framework="onnx",
    vad_threshold=settings.WAKE_WORD_VAD_THRESHOLD,
)
```

The default model path is a local ONNX file:

```text
D:\Edith\models\wakeword\hey_edith.onnx
```

For each frame, `predict()` returns a mapping of model names to scores. The
adapter reads the first available value rather than assuming a particular
mapping key:

```python
score = float(next(iter(scores.values()), 0.0))
```

The model is loaded once when the adapter is constructed, not once per frame.
The ONNX framework uses the local model file. The successful project
verification loaded this model locally and found no CUDA execution provider
in that Python environment; the tested runtime therefore used no GPU VRAM.
No LLM, online service, or cloud speech API is part of the wake test.

### 3.4 Patience, reset, and cooldown

If a frame's score is at least `WAKE_WORD_THRESHOLD`, the adapter increments
its consecutive-hit counter. A lower score resets that counter to zero. A
wake event happens only after `WAKE_WORD_PATIENCE_FRAMES` consecutive
qualifying frames.

With the default patience of 2, a single noisy frame cannot trigger EDITH.
Two consecutive 80 ms frames provide at least 160 ms of passing evidence.
This adds a small delay but helps reject isolated score spikes.

When the counter reaches the required number, the adapter logs the score and
hit count, calls `oww_model.reset()`, clears the frame accumulator, resets the
hit count, and starts the cooldown timer. The cooldown prevents repeated
activation from one phrase or its echo. When the engine returns to sleeping
wake mode, it also resets the model and starts a fresh cooldown.

## 4. OpenWakeWord VAD setting

`WAKE_WORD_VAD_THRESHOLD` is passed to OpenWakeWord's built-in VAD handling.
The default is `0.0`, which prevents the internal VAD threshold from clamping
away low-level wake scores on a quiet or distant laptop microphone.

This does not make the microphone more sensitive in a physical sense, and it
does not remove room noise. It allows low-level audio to reach the wake-score
decision instead of being suppressed by a separate VAD cutoff. If noisy
background audio later produces false activations, the VAD threshold can be
tested at a small positive value, but changing it upward can again suppress
quiet speech.

The voice engine may still use its own Silero VAD for conversation
endpointing—deciding when a spoken utterance has ended—after the wake event.
That is separate from the wake decision. The standalone wake tester does not
start that endpointing VAD.

## 5. Optional custom verifier

OpenWakeWord can optionally load a custom verifier model. Configuration has
these future-ready settings:

- `WAKE_WORD_VERIFIER_PATH`: path to a local verifier `.pkl` file; default is
  `None`.
- `WAKE_WORD_VERIFIER_THRESHOLD`: verifier threshold; default is `0.30`.

If a verifier path is configured and the file exists, the adapter supplies it
to OpenWakeWord for the configured wake model. If the path is unset or the file
does not exist, the adapter does not pass verifier arguments. This optional
hook is not a Resemblyzer owner voiceprint and does not create owner
authentication by itself.

## 6. Files and responsibilities

| File | Responsibility |
|---|---|
| `app/core/config.py` | Defines the model path, score/VAD thresholds, patience, cooldown, and optional verifier settings. Values may be overridden with environment variables of the same names. |
| `app/voice_v2/core/audio_input.py` | Captures mono microphone audio using `sounddevice` and distributes audio chunks. |
| `app/voice_v2/integration/wake_word_adapter.py` | Initializes native OpenWakeWord, converts samples, forms exact 80 ms frames, predicts scores, tracks hits, and enforces reset/cooldown behavior. |
| `app/voice_v2/engine.py` | Sends raw microphone blocks to the adapter while sleeping and returns control when the adapter reports a trigger. It retains separate endpoint VAD for conversation audio. |
| `scripts/test_wake_word.py` | Runs the same adapter against the microphone without launching EDITH's UI, LLM, STT, memory, or TTS. Displays microphone, peak, score, patience, and trigger count. |
| `models/wakeword/hey_edith.onnx` | Local custom wake-word classifier configured by default. |

If model initialization reports a missing file, check that the configured path
exists and points to the intended EDITH ONNX model.

## 7. Packages and technology

| Package/technology | Use in this system |
|---|---|
| `sounddevice` | Reads microphone samples through the host audio system. |
| `numpy` | Flattens and converts audio arrays and computes the displayed peak. |
| `openwakeword` | Provides the native `Model` interface, frame prediction, and optional custom-verifier support. |
| `onnxruntime` | Executes the local ONNX wake model using the ONNX inference framework. |
| `python-dotenv` | Supports environment loading in EDITH's configuration module. |
| `silero-vad` / `torch` | Used by the main voice engine's separate conversation endpointing path, not by the standalone wake test's manual gates. |

Install the packages needed for the standalone tester in the Python
environment used to run EDITH:

```powershell
python -m pip install numpy sounddevice openwakeword onnxruntime python-dotenv
```

The full voice engine may additionally require its Silero VAD and PyTorch
dependencies for conversation endpointing. The wake-word tester itself does
not initialize that endpointing path.

## 8. Settings and tuning

All settings are defined in `app/core/config.py`. Environment variables with
matching names override the defaults when a Python process starts.

| Setting | Default | What it changes | Manual tuning guidance |
|---|---:|---|---|
| `WAKE_WORD_MODEL_PATH` | `D:\Edith\models\wakeword\hey_edith.onnx` | Local wake model loaded at startup. | Use the correct trained EDITH model. Changing thresholds cannot compensate for a wrong or missing model. |
| `WAKE_WORD_THRESHOLD` | `0.50` | Minimum OpenWakeWord score for a passing frame. | If the correct phrase scores below this, test a lower value in small steps (for example `0.45`). If unrelated audio triggers, raise it in small steps. |
| `WAKE_WORD_VAD_THRESHOLD` | `0.0` | OpenWakeWord's built-in VAD score cutoff. | Keep at `0.0` for quiet/distant speech. If noise causes false triggers, test a small positive value cautiously; raising it can miss quiet calls. |
| `WAKE_WORD_PATIENCE_FRAMES` | `2` | Consecutive passing 80 ms frames required. | Set to `1` for the fastest, most sensitive response, with more false-trigger risk. Try `3` to reject brief spikes, with more delay and missed-call risk. |
| `WAKE_WORD_COOLDOWN_SECONDS` | `1.5` | Time after a trigger/reset during which scores do not trigger. | Increase if one phrase or speaker echo causes repeats. Decrease only if you need to wake again sooner. |
| `WAKE_WORD_VERIFIER_PATH` | `None` | Optional local custom verifier `.pkl` path. | Leave unset unless you have an OpenWakeWord-compatible verifier. |
| `WAKE_WORD_VERIFIER_THRESHOLD` | `0.30` | Threshold passed when the optional verifier file exists. | Tune only with a verifier-specific evaluation set; this is not the wake-score threshold. |

### A careful tuning procedure

1. **Start from the defaults.** Run the live tester from the repository root:

   ```powershell
   python scripts\test_wake_word.py
   ```

2. **Check the microphone name.** The tester prints the selected default input
   device. If it is not the microphone you are speaking into, select the
   correct default input in Windows sound settings and restart the test.

3. **Observe `Peak` while speaking normally.** Peak is the largest absolute
   value in the most recently processed 80 ms frame, from 0 to 32768. A peak
   near 16,000 corresponds approximately to a float sample amplitude of 0.49.
   At a greater distance the peak usually falls. If peak stays near zero,
   check the selected device, Windows input level, mute state, and microphone
   connection before changing model thresholds.

4. **Say the exact phrase naturally several times.** Watch `Score` and `Hits`.
   The score may update only when a full 80 ms frame has been processed. `Hits`
   should rise on consecutive passing frames and return to zero when a frame
   misses the threshold.

5. **If the phrase scores near but below 0.50**, temporarily lower
   `WAKE_WORD_THRESHOLD` by a small amount and repeat both owner and
   background-noise tests. Example PowerShell override:

   ```powershell
   $env:WAKE_WORD_THRESHOLD = "0.45"
   python scripts\test_wake_word.py
   ```

   The override applies only to processes started from that PowerShell
   session. To return to the configured default in that session:

   ```powershell
   Remove-Item Env:WAKE_WORD_THRESHOLD
   ```

6. **If one-off sounds trigger**, first check that the score is genuinely high
   on those sounds. Raise the score threshold gradually or increase patience
   from 2 to 3. Test the owner's phrase after every change so the fix does not
   make the system miss normal calls.

7. **Change one setting at a time.** Keep notes of the microphone, distance,
   room noise, threshold, and observed scores. A threshold that works for one
   microphone or room may not work for another.

### Making it work from farther away

The current settings are more tolerant of quiet speech because the built-in
VAD threshold is `0.0` and the wake-score threshold is `0.50`. For more
reliable distance pickup:

- Set the correct microphone as the Windows default input.
- Increase that microphone's input level modestly in Windows if its signal is
  consistently weak; avoid clipping.
- Place the microphone closer or use a better directional/USB microphone if
  room noise is comparable to the voice.
- Reduce competing sound from fans, speakers, and other people.
- Lower the wake threshold only after observing that genuine phrase scores
  fall just below the current threshold; retest false-trigger sounds.

Software cannot recover a clean phrase if the microphone captures mostly
background noise. A lower threshold trades false-trigger resistance for
sensitivity, so no threshold can promise zero false triggers in every room.

## 9. Running and understanding the standalone tester

Run:

```powershell
python scripts\test_wake_word.py
```

The script loads the native adapter, queries and prints the default input
microphone name, starts audio capture, and updates one line approximately every
0.3 seconds:

```text
Peak: 16000 | Score: 0.532 | Hits: 1/2 | Triggers: 0
```

- `Peak`: signal level of the latest complete model frame.
- `Score`: latest score returned by OpenWakeWord.
- `Hits`: consecutive frames meeting `WAKE_WORD_THRESHOLD`, out of the
  configured patience requirement.
- `Triggers`: number of accepted wake events in this test session.

Each trigger also prints a timestamped `[TRIGGERED]` line. Press Ctrl+C to stop
and see the session summary. If the model does not initialize, check the
configured model file and Python packages. If the meter appears but score
stays low, use the tuning steps above; if the meter does not appear, first
confirm that the script reports the intended microphone as active.

## 10. Limits and practical expectations

Two consecutive frames, a local ONNX model, and a cooldown make the system
simple and responsive, but they do not mathematically guarantee zero false
triggers or perfect recognition. Performance depends on the trained model,
microphone frequency response, room noise, distance, and speaking style.

The `.venv` verification for this implementation confirmed that the local
`hey_edith.onnx` model initializes with ONNX inference and VAD threshold
`0.0`; float32 amplitude `0.5` and int16 amplitude `16000` both remain
non-zero after conversion; and ten silent int16 1,280-sample frames produced
no wake triggers.
