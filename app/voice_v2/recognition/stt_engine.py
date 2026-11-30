import logging
import os
from pathlib import Path
import threading
import time

import numpy as np

from .base import STTBackend
from .config import STTConfig
from .indic_model_manager import IndicTranscribeModelManager
from .transcription_result import (
    TranscriptionResult,
    TranscriptionSegment,
)
from app.voice_v2.processing.audio_processor import AudioProcessor


logger = logging.getLogger(__name__)


class SpeechToTextEngine(STTBackend):
    """
    Indic-Transcribe-Flex OpenVINO INT8 speech recognition.

    Receives completed audio from the existing voice pipeline.
    Does not open a microphone, run wake-word detection, or run VAD.
    """

    MODEL_NAME = "indic-transcribe-flex-openvino-int8"

    def __init__(self, config=None, model_manager=None, task_classifier=None):
        self.config = config or STTConfig()

        self.model_manager = model_manager or IndicTranscribeModelManager(
            model_dir=getattr(self.config, "indic_model_dir", None),
            inference_script=getattr(
                self.config,
                "indic_inference_script",
                None,
            ),
            cpu_threads=self.config.cpu_threads,
        )

        self.task_classifier = task_classifier
        self.audio_processor = AudioProcessor()
        self._lock = threading.Lock()

    def _prepare_audio(self, audio):
        audio = np.asarray(audio, dtype=np.float32)

        if audio.ndim == 2:
            if audio.shape[0] <= 8 and audio.shape[1] > audio.shape[0]:
                audio = audio.mean(axis=0)
            else:
                audio = audio.mean(axis=1)

        elif audio.ndim != 1:
            raise ValueError("Audio must be 1-D mono or 2-D multichannel")

        audio = np.ascontiguousarray(audio.reshape(-1), dtype=np.float32)

        if not audio.size:
            raise ValueError("Audio array is empty")

        if not np.all(np.isfinite(audio)):
            raise ValueError("Audio contains NaN or infinite values")

        if float(np.max(np.abs(audio))) > 1.5:
            raise ValueError(
                "Expected normalized float32 waveform approximately in [-1, 1]"
            )

        return audio

    def _load_audio_file(self, audio_path):
        """
        Read audio without requiring FFmpeg.

        SoundFile handles common WAV/FLAC files. Resampling uses the
        existing TorchAudio installation.
        """
        import soundfile as sf

        audio, sample_rate = sf.read(
            str(audio_path),
            dtype="float32",
            always_2d=True,
        )

        audio = audio.mean(axis=1)

        if sample_rate != self.config.sample_rate:
            import torch
            import torchaudio

            waveform = torch.from_numpy(audio)

            waveform = torchaudio.functional.resample(
                waveform,
                orig_freq=sample_rate,
                new_freq=self.config.sample_rate,
            )

            audio = waveform.numpy()

        return self._prepare_audio(audio)

    def _classify(self, text):
        if self.task_classifier is None:
            try:
                from app.voice.task_classifier import VoiceTaskClassifier

                self.task_classifier = VoiceTaskClassifier()

            except Exception:
                return "conversation", 0.5, "Default classification"

        result = self.task_classifier.classify(text)

        return (
            getattr(result, "task_type", "unknown"),
            float(getattr(result, "confidence", 0.0)),
            str(getattr(result, "reason", "")),
        )

    @staticmethod
    def _resolve_language(language):
        """
        Indic-Transcribe-Flex requires an explicit language.

        Hindi and Hinglish use mixed mode. English uses native mode.
        """
        selected = (language or "hi").strip().lower()

        if selected == "en":
            return "en", "native"

        return selected, "mixed"

    def transcribe(
        self,
        audio,
        *,
        language=None,
        beam_size=None,
        mode=None,
    ):
        # beam_size is accepted for compatibility with the previous API.
        del beam_size

        denoise_ms = 0.0

        if isinstance(audio, (str, os.PathLike)):
            path = Path(audio)

            if not path.is_file():
                raise FileNotFoundError(f"Audio file not found: {path}")

            source = self._load_audio_file(path)

        else:
            source = self._prepare_audio(audio)

        denoise_started = time.perf_counter()

        # Preserve the existing audio processing stage.
        source = self.audio_processor.process(
            source,
            sample_rate=self.config.sample_rate,
        )

        source = self._prepare_audio(source)

        denoise_ms = (time.perf_counter() - denoise_started) * 1000

        input_duration = source.size / self.config.sample_rate

        if self.audio_processor.analyze(source).is_silent:
            logger.info(
                "STT skipped silent audio | denoise_ms=%.2f",
                denoise_ms,
            )
            return None

        selected_language, selected_mode = self._resolve_language(language)

        if mode is not None:
            selected_mode = mode

        lock = self._lock if self.config.inference_lock else _NullLock()

        with lock:
            started = time.perf_counter()

            model = self.model_manager.get_model()

            logger.info(
                "STT inference started | language=%s mode=%s device=CPU",
                selected_language,
                selected_mode,
            )

            try:
                output = model.transcribe(
                    source,
                    lang=selected_language,
                    mode=selected_mode,
                )

            except Exception:
                logger.exception("Indic-Transcribe-Flex inference failed")
                raise

            stt_seconds = time.perf_counter() - started

            logger.info(
                "STT timings | denoise_ms=%.2f inference_ms=%.2f",
                denoise_ms,
                stt_seconds * 1000,
            )

        text = (output.get("text") or "").strip()

        if not text or text.upper() in {"REDACTED", "[REDACTED]"}:
            logger.debug(
                "STT skipped invalid transcript | text=%r",
                text,
            )
            return None

        segments = tuple(
            TranscriptionSegment(
                start=float(chunk.get("start", 0.0)),
                end=float(chunk.get("end", 0.0)),
                text=str(chunk.get("text", "")).strip(),
            )
            for chunk in output.get("chunks", [])
            if str(chunk.get("text", "")).strip()
        )

        task_type, confidence, reason = self._classify(text)

        return TranscriptionResult(
            text=text,
            language=output.get("language", selected_language),
            language_probability=None,
            model_size=self.MODEL_NAME,
            device="cpu",
            compute_type="int8",
            selection_reason=(
                "Indic-Transcribe-Flex OpenVINO INT8; CPU explicitly selected"
            ),
            processing_seconds=stt_seconds,
            audio_duration_seconds=input_duration,
            task_type=task_type,
            classification_confidence=confidence,
            classification_reason=reason,
            segments=segments,
        )

    def transcribe_file(
        self,
        audio_path,
        *,
        language=None,
        beam_size=None,
        mode=None,
    ):
        return self.transcribe(
            audio_path,
            language=language,
            beam_size=beam_size,
            mode=mode,
        )

    def close(self):
        self.model_manager.close()


class _NullLock:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False