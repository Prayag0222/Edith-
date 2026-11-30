from __future__ import annotations

import sys
from pathlib import Path

# Add EDITH project root to Python's module search path.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import time
from pathlib import Path

import numpy as np
import soxr
from scipy.io import wavfile
from faster_whisper import WhisperModel



# Save this script directly in D:\Edith, beside english.wav/hindi.wav/hinglish.wav.
PROJECT_ROOT = Path(__file__).resolve().parent
AUDIO_FILES = ("english.wav", "hindi.wav", "hinglish.wav")

# Same active settings as EDITH's current STT configuration.
MODEL_SIZE = "small"
CPU_THREADS = 6
BEAM_SIZE = 2
TEMPERATURE = 0.0
INITIAL_PROMPT = "EDITH, Prayag, Python, Ollama, VS Code."
NO_SPEECH_THRESHOLD = 0.6

USE_GTCRN = True


def load_as_16khz_mono(path: Path) -> np.ndarray:
    """Decode WAV PCM/float, downmix stereo, and resample to EDITH's 16 kHz."""
    sample_rate, raw = wavfile.read(str(path))

    if np.issubdtype(raw.dtype, np.integer):
        info = np.iinfo(raw.dtype)
        if raw.dtype == np.uint8:
            audio = (raw.astype(np.float32) - 128.0) / 128.0
        else:
            scale = float(max(abs(info.min), info.max + 1))
            audio = raw.astype(np.float32) / scale
    elif np.issubdtype(raw.dtype, np.floating):
        audio = raw.astype(np.float32)
    else:
        raise TypeError(f"Unsupported WAV dtype: {raw.dtype}")

    if audio.ndim == 2:
        audio = audio.mean(axis=1)
    elif audio.ndim != 1:
        raise ValueError(f"Unexpected audio shape: {audio.shape}")

    audio = np.ascontiguousarray(audio, dtype=np.float32)
    if not np.all(np.isfinite(audio)):
        raise ValueError(f"Audio contains NaN/Inf: {path.name}")

    if sample_rate != 16000:
        audio = soxr.resample(audio, sample_rate, 16000, quality="HQ")
        audio = np.ascontiguousarray(audio, dtype=np.float32)

    if not audio.size:
        raise ValueError(f"Audio is empty: {path.name}")
    return audio


def transcribe(model: WhisperModel, audio: np.ndarray):
    segments, info = model.transcribe(
        audio,
        beam_size=BEAM_SIZE,
        language=None,
        task="transcribe",
        temperature=TEMPERATURE,
        initial_prompt=INITIAL_PROMPT,
        no_speech_threshold=NO_SPEECH_THRESHOLD,
        vad_filter=False,
        condition_on_previous_text=False,
    )

    # Match EDITH's explicit post-decode no-speech segment filtering.
    accepted = []
    for segment in segments:  # Consume the lazy generator exactly once.
        if getattr(segment, "no_speech_prob", 0.0) >= NO_SPEECH_THRESHOLD:
            continue
        text = segment.text.strip()
        if text:
            accepted.append(text)

    return (
        " ".join(accepted),
        getattr(info, "language", None),
        getattr(info, "language_probability", None),
    )


def main() -> None:
    mode = "GTCRN DENOISED AUDIO" if USE_GTCRN else "ORIGINAL AUDIO (GTCRN OFF)"
    print(f"\\n=== EDITH STT TEST: {mode} ===")
    print("Whisper: small | CPU/int8 | 6 threads | beam_size=2")
    print("Audio prep: WAV -> mono -> 16 kHz using soxr HQ")

    # Import only in the denoised test. This calls EDITH's existing GTCRN
    # implementation; it does not change its model, settings, or source files.
    denoise_audio = None
    if USE_GTCRN:
        from app.voice_v2.processing.denoiser import denoise_audio

    model = WhisperModel(
        MODEL_SIZE,
        device="cpu",
        compute_type="int8",
        cpu_threads=CPU_THREADS,
        local_files_only=True,
    )

    output_lines = []
    for filename in AUDIO_FILES:
        path = PROJECT_ROOT / filename
        if not path.is_file():
            print(f"\\n[SKIP] Missing recording: {path}")
            continue

        try:
            audio = load_as_16khz_mono(path)
            duration = len(audio) / 16000
            denoise_seconds = 0.0

            if USE_GTCRN:
                started = time.perf_counter()
                audio = denoise_audio(audio, 16000)
                denoise_seconds = time.perf_counter() - started

            started = time.perf_counter()
            text, language, probability = transcribe(model, audio)
            stt_seconds = time.perf_counter() - started

            print(f"\\n--- {filename} ---")
            print(f"Detected language: {language} (probability={probability})")
            print(
                f"Duration: {duration:.2f}s | "
                f"GTCRN: {denoise_seconds:.2f}s | STT: {stt_seconds:.2f}s"
            )
            print(f"Transcript: {text or '[NO SPEECH TRANSCRIBED]'}")

            output_lines.append(
                f"{filename}\\nDetected language: {language} "
                f"(probability={probability})\\n{text}\\n"
            )
        except Exception as exc:
            print(f"\\n[ERROR] {filename}: {type(exc).__name__}: {exc}")

    output_name = "stt_gtcrn_results.txt" if USE_GTCRN else "stt_original_results.txt"
    output_path = PROJECT_ROOT / output_name
    output_path.write_text("\\n\\n".join(output_lines), encoding="utf-8")
    print(f"\\nSaved results: {output_path}")


if __name__ == "__main__":
    main()
