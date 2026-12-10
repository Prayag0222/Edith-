from __future__ import annotations

import logging
import time
from pathlib import Path

import numpy as np
from openwakeword.model import Model

from app.core.config import settings


logger = logging.getLogger(__name__)


class WakeWordAdapter:
    """Adapt microphone chunks to native OpenWakeWord's 80 ms input frames."""

    sample_rate = 16000
    frame_samples = 1280

    def __init__(self, oww_model=None):
        self.wake_threshold = settings.WAKE_WORD_THRESHOLD
        self.required_consecutive_hits = settings.WAKE_WORD_PATIENCE_FRAMES
        self.cooldown_seconds = settings.WAKE_WORD_COOLDOWN_SECONDS
        self._frame_buffer = np.empty(0, dtype=np.int16)
        self._consecutive_hits = 0
        self._cooldown_until = 0.0
        self.last_peak = 0
        self.last_score = 0.0
        self.last_event = None

        model_path = Path(settings.WAKE_WORD_MODEL_PATH)
        if oww_model is None:
            model_kwargs = {
                "wakeword_models": [str(model_path)],
                "inference_framework": "onnx",
                "vad_threshold": settings.WAKE_WORD_VAD_THRESHOLD,
            }
            verifier_path = settings.WAKE_WORD_VERIFIER_PATH
            if verifier_path and Path(verifier_path).is_file():
                model_kwargs["custom_verifier_models"] = {
                    model_path.stem: str(verifier_path)
                }
                model_kwargs["custom_verifier_threshold"] = (
                    settings.WAKE_WORD_VERIFIER_THRESHOLD
                )
            self.oww_model = Model(**model_kwargs)
        else:
            self.oww_model = oww_model

    @property
    def consecutive_hits(self) -> int:
        return self._consecutive_hits

    def _to_int16(self, audio: np.ndarray) -> np.ndarray:
        audio = np.asarray(audio).reshape(-1)
        if audio.size == 0:
            return np.empty(0, dtype=np.int16)
        if not np.all(np.isfinite(audio)):
            raise ValueError("Audio contains NaN or infinite values")
        if audio.dtype.kind == "f":
            audio = (
                np.clip(audio, -1.0, 1.0) * 32767.0
            ).astype(np.int16)
        elif audio.dtype != np.int16:
            audio = audio.astype(np.int16)
        return np.ascontiguousarray(audio)

    def _reset_after_event(self) -> None:
        self.oww_model.reset()
        self._frame_buffer = np.empty(0, dtype=np.int16)
        self._consecutive_hits = 0
        self._cooldown_until = time.monotonic() + self.cooldown_seconds

    def process(self, audio: np.ndarray) -> bool:
        """Buffer every input sample and predict on exact 1280-sample frames."""
        self.last_event = None
        samples = self._to_int16(audio)
        if samples.size == 0:
            return False

        self._frame_buffer = np.concatenate((self._frame_buffer, samples))
        triggered = False

        while self._frame_buffer.size >= self.frame_samples:
            frame = np.ascontiguousarray(self._frame_buffer[:self.frame_samples])
            self._frame_buffer = self._frame_buffer[self.frame_samples:]
            self.last_peak = int(
                np.max(np.abs(frame.astype(np.int32, copy=False)))
            )

            # Always advance the native model state, including during cooldown.
            raw_scores = self.oww_model.predict(frame)

            if isinstance(raw_scores, (tuple, list)):
                first_item = raw_scores[0] if raw_scores else {}
                scores: dict[str, float] = first_item if isinstance(first_item, dict) else {"default": float(first_item)}
            elif isinstance(raw_scores, dict):
                scores = raw_scores
            else:
                scores = {"default": float(raw_scores)}

            score = float(next(iter(scores.values()), 0.0))
            self.last_score = float(next(iter(scores.values()), 0.0))
            now = time.monotonic()

            if now < self._cooldown_until:
                self._consecutive_hits = 0
                continue

            if self.last_score >= self.wake_threshold:
                self._consecutive_hits += 1
            else:
                self._consecutive_hits = 0

            if self._consecutive_hits >= self.required_consecutive_hits:
                hits = self._consecutive_hits
                logger.info(
                    "[WAKE] Hey VESPER detected | score=%.3f hits=%d",
                    self.last_score,
                    hits,
                )
                self.last_event = "triggered"
                triggered = True
                self._reset_after_event()

        return triggered

    def reset(self, *, start_cooldown: bool = True) -> None:
        """Clear model/frame state when entering or returning to sleep."""
        self.oww_model.reset()
        self._frame_buffer = np.empty(0, dtype=np.int16)
        self._consecutive_hits = 0
        self.last_peak = 0
        self.last_score = 0.0
        self.last_event = None
        self._cooldown_until = (
            time.monotonic() + self.cooldown_seconds
            if start_cooldown
            else 0.0
        )
