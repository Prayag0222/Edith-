from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Callable

import numpy as np

from app.voice_v2.core.interfaces import (
    SAMPLE_RATE,
    audio_buffer,
)


logger = logging.getLogger(__name__)


class SpeakerGate:
    """Low-cost near-field energy/SNR gate with optional local voiceprint checking."""

    def __init__(
        self,
        *,
        sample_rate: int = SAMPLE_RATE,
        minimum_rms: float = 0.001,
        minimum_snr_db: float = 4.0,
        enrollment_path: str | Path | None = None,
        similarity_threshold: float = 0.82,
        embedding_extractor: Callable[[np.ndarray], np.ndarray] | None = None,
    ):
        if sample_rate != SAMPLE_RATE:
            raise ValueError("SpeakerGate requires 16 kHz audio")
        if minimum_rms < 0 or minimum_snr_db < 0:
            raise ValueError("RMS and SNR thresholds must be non-negative")
        if not -1.0 <= similarity_threshold <= 1.0:
            raise ValueError("similarity_threshold must be in [-1, 1]")

        self.sample_rate = sample_rate
        self.minimum_rms = minimum_rms
        self.minimum_snr_db = minimum_snr_db
        self.similarity_threshold = similarity_threshold
        self.embedding_extractor = embedding_extractor
        self._noise_rms = 0.001
        self._gain = 1.0
        self._tts_active = False
        self._warning_logged = False
        self._voiceprint = self._load_voiceprint(enrollment_path)
        self._verification_active = (
            self._voiceprint is not None and embedding_extractor is not None
        )
        if self._voiceprint is not None and embedding_extractor is None:
            logger.info(
                "Speaker verification bypassed; no embedding extractor is configured"
            )
        elif self._voiceprint is None and enrollment_path is not None:
            logger.info("Speaker verification bypassed; no voiceprint is enrolled")

    @property
    def is_verification_active(self) -> bool:
        return self._verification_active

    def _load_voiceprint(self, path: str | Path | None) -> np.ndarray | None:
        if path is None:
            return None
        enrollment_path = Path(path)
        if not enrollment_path.is_file():
            return None
        try:
            if enrollment_path.suffix.lower() == ".npy":
                embedding = np.load(enrollment_path, allow_pickle=False)
            else:
                embedding = np.asarray(
                    json.loads(enrollment_path.read_text(encoding="utf-8")),
                    dtype=np.float32,
                )
            embedding = np.asarray(embedding, dtype=np.float32).reshape(-1)
            if not embedding.size or not np.all(np.isfinite(embedding)):
                raise ValueError("Voiceprint must be a non-empty finite vector")
            norm = float(np.linalg.norm(embedding))
            if norm <= 1e-8:
                raise ValueError("Voiceprint must have non-zero magnitude")
            return embedding / norm
        except Exception as exc:
            self._warn_once("Could not load speaker voiceprint; verification bypassed: %s", exc)
            return None

    def _warn_once(self, message: str, *args) -> None:
        if not self._warning_logged:
            self._warning_logged = True
            logger.warning(message, *args)

    def set_tts_active(self, active: bool) -> None:
        self._tts_active = bool(active)

    def reset_noise_floor(self) -> None:
        self._noise_rms = 0.001
        self._gain = 1.0

    def _matches_enrolled_speaker(self, samples: np.ndarray) -> bool:
        voiceprint = self._voiceprint
        extractor = self.embedding_extractor
        if not self._verification_active or voiceprint is None or extractor is None:
            return True
        try:
            embedding = np.asarray(
                extractor(samples),
                dtype=np.float32,
            ).reshape(-1)
            if (
                embedding.size != voiceprint.size
                or not np.all(np.isfinite(embedding))
            ):
                raise ValueError("Speaker embedding has an invalid shape or values")
            norm = float(np.linalg.norm(embedding))
            if norm <= 1e-8:
                return False
            similarity = float(np.dot(embedding / norm, voiceprint))
            return similarity >= self.similarity_threshold
        except Exception as exc:
            self._verification_active = False
            self._warn_once("Speaker verification failed; bypassing verification: %s", exc)
            return True

    def accepts_utterance(self, audio: np.ndarray) -> bool:
        """Verify a complete utterance; short capture frames remain energy-only."""
        try:
            samples = audio_buffer(audio)
        except (TypeError, ValueError) as exc:
            self._warn_once("Invalid speaker-verification audio; bypassing verification: %s", exc)
            return True
        return self._matches_enrolled_speaker(samples)

    def process(self, audio: np.ndarray) -> np.ndarray:
        try:
            samples = audio_buffer(audio)
        except (TypeError, ValueError) as exc:
            self._warn_once("Invalid speaker-gate input; returning silence: %s", exc)
            return np.zeros(np.asarray(audio).size, dtype=np.float32)

        if self._tts_active:
            return np.zeros_like(samples)

        rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
        if rms < max(self.minimum_rms * 2.0, self._noise_rms * 3.0):
            self._noise_rms = min(
                0.03,
                max(0.0002, self._noise_rms * 0.95 + rms * 0.05),
            )
        snr_threshold = self._noise_rms * (10.0 ** (self.minimum_snr_db / 20.0))
        if rms < max(self.minimum_rms, snr_threshold):
            return np.zeros_like(samples)

        peak = float(np.max(np.abs(samples)))
        target_gain = min(4.0, max(1.0, 0.06 / rms), 0.95 / peak)
        if target_gain > self._gain:
            self._gain += 0.65 * (target_gain - self._gain)
        else:
            self._gain += 0.2 * (target_gain - self._gain)
        self._gain = min(self._gain, 0.95 / peak)
        return np.ascontiguousarray(samples * self._gain, dtype=np.float32)
