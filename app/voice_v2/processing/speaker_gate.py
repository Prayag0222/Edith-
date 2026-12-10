from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Callable

import numpy as np

from app.core.config import settings
from app.voice_v2.core.interfaces import SAMPLE_RATE, audio_buffer


logger = logging.getLogger(__name__)


def extract_speaker_embedding(audio: np.ndarray) -> np.ndarray:
    """Build a compact, dependency-free spectral voiceprint for local matching."""
    samples = audio_buffer(audio)
    frame_size = 400
    hop_size = 160
    if samples.size < frame_size:
        samples = np.pad(samples, (0, frame_size - samples.size))

    frames = []
    window = np.hanning(frame_size).astype(np.float32)
    frame_count = 1 + (samples.size - frame_size) // hop_size
    selected_count = min(frame_count, 300)
    starts = np.linspace(
        0,
        samples.size - frame_size,
        selected_count,
        dtype=np.int64,
    )
    for start in starts:
        frame = samples[start:start + frame_size]
        if float(np.sqrt(np.mean(frame.astype(np.float64) ** 2))) >= 0.0005:
            frames.append(frame * window)
    if not frames:
        raise ValueError("Voiceprint audio does not contain voiced samples")

    power = np.abs(np.fft.rfft(np.stack(frames), n=512)) ** 2
    frequencies = np.fft.rfftfreq(512, 1.0 / SAMPLE_RATE)
    mel_min = 2595.0 * np.log10(1.0 + 80.0 / 700.0)
    mel_max = 2595.0 * np.log10(1.0 + 7600.0 / 700.0)
    mel_points = np.linspace(mel_min, mel_max, 26)
    hz_points = 700.0 * (10.0 ** (mel_points / 2595.0) - 1.0)
    filters = np.zeros((24, frequencies.size), dtype=np.float64)
    for index in range(24):
        left, center, right = hz_points[index:index + 3]
        filters[index] = np.maximum(
            0.0,
            np.minimum(
                (frequencies - left) / max(center - left, 1e-8),
                (right - frequencies) / max(right - center, 1e-8),
            ),
        )
    log_energies = np.log(np.maximum(power @ filters.T, 1e-10))
    coefficient_indices = np.arange(1, 13, dtype=np.float64)
    sample_indices = np.arange(24, dtype=np.float64) + 0.5
    dct = np.cos(
        np.pi * coefficient_indices[:, None] * sample_indices[None, :] / 24.0
    )
    cepstra = log_energies @ dct.T
    embedding = np.concatenate((cepstra.mean(axis=0), cepstra.std(axis=0)))
    norm = float(np.linalg.norm(embedding))
    if not np.isfinite(norm) or norm <= 1e-8:
        raise ValueError("Voiceprint embedding has invalid magnitude")
    return np.asarray(embedding / norm, dtype=np.float32)


def save_voiceprint(audio_samples: list[np.ndarray], path: str | Path) -> None:
    if not audio_samples:
        raise ValueError("At least one enrollment recording is required")
    embeddings = [extract_speaker_embedding(audio) for audio in audio_samples]
    embedding = np.mean(np.stack(embeddings), axis=0)
    norm = float(np.linalg.norm(embedding))
    if not np.isfinite(norm) or norm <= 1e-8:
        raise ValueError("Enrollment recordings produced an invalid voiceprint")
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    np.save(destination, np.asarray(embedding / norm, dtype=np.float32))


class SpeakerGate:
    """Utterance-level speaker/SNR filter with gentle frame-wise AGC."""

    def __init__(
        self,
        *,
        sample_rate: int = SAMPLE_RATE,
        minimum_rms: float | None = None,
        minimum_snr_db: float | None = None,
        enrollment_path: str | Path | None = None,
        similarity_threshold: float | None = None,
        embedding_extractor: Callable[[np.ndarray], np.ndarray] | None = None,
        enabled: bool | None = None,
        agc_enabled: bool | None = None,
        agc_target_rms: float | None = None,
        agc_max_gain: float | None = None,
    ):
        if sample_rate != SAMPLE_RATE:
            raise ValueError("SpeakerGate requires 16 kHz audio")
        self.minimum_rms = (
            settings.AUDIO_SPEAKER_MINIMUM_RMS
            if minimum_rms is None
            else minimum_rms
        )
        self.minimum_snr_db = (
            settings.AUDIO_SPEAKER_MINIMUM_SNR_DB
            if minimum_snr_db is None
            else minimum_snr_db
        )
        self.similarity_threshold = (
            settings.AUDIO_SPEAKER_SIMILARITY_THRESHOLD
            if similarity_threshold is None
            else similarity_threshold
        )
        self.enabled = (
            settings.AUDIO_SPEAKER_FILTER_ENABLED
            if enabled is None
            else bool(enabled)
        )
        self.agc_enabled = (
            settings.AUDIO_AGC_ENABLED
            if agc_enabled is None
            else bool(agc_enabled)
        )
        self.agc_target_rms = (
            settings.AUDIO_AGC_TARGET_RMS
            if agc_target_rms is None
            else agc_target_rms
        )
        self.agc_max_gain = (
            settings.AUDIO_AGC_MAX_GAIN
            if agc_max_gain is None
            else agc_max_gain
        )
        if self.minimum_rms < 0 or self.minimum_snr_db < 0:
            raise ValueError("RMS and SNR thresholds must be non-negative")
        if not -1.0 <= self.similarity_threshold <= 1.0:
            raise ValueError("similarity_threshold must be in [-1, 1]")
        if self.agc_target_rms <= 0 or self.agc_max_gain < 1:
            raise ValueError("AGC target RMS must be positive and max gain at least 1")

        self.sample_rate = sample_rate
        self.embedding_extractor = embedding_extractor
        self._noise_rms = 0.0005
        self._gain = 1.0
        self._tts_active = False
        self._warning_logged = False
        selected_path = enrollment_path or settings.AUDIO_SPEAKER_VOICEPRINT_PATH
        self._voiceprint = self._load_voiceprint(selected_path)
        if self._voiceprint is not None and self.embedding_extractor is None:
            self.embedding_extractor = extract_speaker_embedding
        self._verification_active = (
            self.enabled
            and self._voiceprint is not None
            and self.embedding_extractor is not None
        )
        if self._voiceprint is not None and not self.enabled:
            logger.info("Speaker verification disabled by configuration")
        elif self._voiceprint is None and selected_path:
            logger.info("Speaker verification bypassed; no voiceprint is enrolled")

    @property
    def is_verification_active(self) -> bool:
        return self._verification_active

    def _load_voiceprint(self, path: str | Path | None) -> np.ndarray | None:
        if not path:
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
            self._warn_once(
                "Could not load speaker voiceprint; verification bypassed: %s",
                exc,
            )
            return None

    def _warn_once(self, message: str, *args) -> None:
        if not self._warning_logged:
            self._warning_logged = True
            logger.warning(message, *args)

    def set_tts_active(self, active: bool) -> None:
        self._tts_active = bool(active)

    def reset_noise_floor(self) -> None:
        self._noise_rms = 0.0005
        self._gain = 1.0

    def _matches_enrolled_speaker(self, samples: np.ndarray) -> bool:
        if not self._verification_active:
            return True
        try:
            extractor = self.embedding_extractor
            if extractor is None or self._voiceprint is None:
                return True
            embedding = np.asarray(extractor(samples), dtype=np.float32).reshape(-1)
            if embedding.size != self._voiceprint.size or not np.all(
                np.isfinite(embedding)
            ):
                raise ValueError("Speaker embedding has invalid shape or values")
            norm = float(np.linalg.norm(embedding))
            if norm <= 1e-8:
                return False
            similarity = float(np.dot(embedding / norm, self._voiceprint))
            return similarity >= self.similarity_threshold
        except Exception as exc:
            self._warn_once("Speaker verification failed; rejecting utterance: %s", exc)
            return False

    def accepts_utterance(self, audio: np.ndarray) -> bool:
        """Run SNR and optional voiceprint checks once for a complete utterance."""
        if not self.enabled:
            return True
        try:
            samples = audio_buffer(audio)
        except (TypeError, ValueError) as exc:
            self._warn_once("Invalid speaker-verification audio: %s", exc)
            return False

        rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
        if rms < self.minimum_rms:
            return False
        noise_rms = max(self._noise_rms, 1e-7)
        snr_db = 20.0 * np.log10(max(rms, 1e-7) / noise_rms)
        if snr_db < self.minimum_snr_db:
            return False
        return self._matches_enrolled_speaker(samples)

    def process(self, audio: np.ndarray) -> np.ndarray:
        """Apply smooth AGC without frame-level speech gating."""
        try:
            samples = audio_buffer(audio)
        except (TypeError, ValueError) as exc:
            self._warn_once("Invalid AGC input; returning silence: %s", exc)
            return np.zeros(np.asarray(audio).size, dtype=np.float32)

        if self._tts_active or not self.agc_enabled:
            return np.zeros_like(samples) if self._tts_active else samples

        rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
        if rms <= 1e-8:
            self._noise_rms = max(0.0001, self._noise_rms * 0.98)
            self._gain += 0.05 * (1.0 - self._gain)
            return samples

        if rms < max(self.minimum_rms * 2.0, self._noise_rms * 2.0):
            self._noise_rms = min(
                0.03,
                max(0.0001, self._noise_rms * 0.95 + rms * 0.05),
            )

        peak = float(np.max(np.abs(samples)))
        target_gain = min(
            self.agc_max_gain,
            max(1.0, self.agc_target_rms / rms),
            0.95 / peak,
        )
        smoothing = 0.16 if target_gain > self._gain else 0.06
        self._gain += smoothing * (target_gain - self._gain)
        self._gain = min(self._gain, 0.95 / peak)
        return np.ascontiguousarray(
            np.clip(samples * self._gain, -0.95, 0.95),
            dtype=np.float32,
        )
