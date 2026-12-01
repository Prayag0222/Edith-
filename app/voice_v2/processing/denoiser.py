from __future__ import annotations

import logging
import os
from pathlib import Path
import threading
from typing import Callable

import numpy as np

from app.voice_v2.core.interfaces import (
    audio_buffer,
    sane_stage_output,
)


logger = logging.getLogger(__name__)


def _environment_enabled(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


DENOISE_ENABLED = _environment_enabled("EDITH_GTCRN_DENOISE")
SAMPLE_RATE = 16000
MODEL_PATH = (
    Path(__file__).resolve().parents[3]
    / "models"
    / "denoiser"
    / "gtcrn_simple.onnx"
)


class _GTCRNDenoiser:
    def __init__(self):
        self._lock = threading.Lock()
        self._load_attempted = False
        self._model = None
        self._warning_logged = False

    def _warn_once(self, message: str, *args) -> None:
        if not self._warning_logged:
            self._warning_logged = True
            logger.warning(message, *args)

    def _load(self):
        if not MODEL_PATH.is_file():
            self._warn_once("GTCRN model not found at %s; using raw audio", MODEL_PATH)
            return

        try:
            import sherpa_onnx

            config = sherpa_onnx.OfflineSpeechDenoiserConfig(
                model=sherpa_onnx.OfflineSpeechDenoiserModelConfig(
                    gtcrn=sherpa_onnx.OfflineSpeechDenoiserGtcrnModelConfig(
                        model=str(MODEL_PATH)
                    ),
                    debug=False,
                    num_threads=2,
                    provider="cpu",
                )
            )
            if not config.validate():
                self._warn_once("Invalid GTCRN configuration; using raw audio")
                return

            self._model = sherpa_onnx.OfflineSpeechDenoiser(config)
            logger.info("GTCRN speech denoiser loaded on CPU")
        except Exception as exc:
            self._warn_once("Could not load GTCRN; using raw audio: %s", exc)

    def process(
        self,
        audio: np.ndarray,
        sample_rate: int,
        enabled: bool | None = None,
    ) -> np.ndarray:
        if sample_rate != SAMPLE_RATE:
            logger.debug("GTCRN bypassed for unsupported sample rate: %s", sample_rate)
            return np.asarray(audio, dtype=np.float32).reshape(-1)
        try:
            samples = audio_buffer(audio)
        except (TypeError, ValueError) as exc:
            self._warn_once("Invalid GTCRN input; returning silence: %s", exc)
            return np.zeros(np.asarray(audio).size, dtype=np.float32)

        if not (DENOISE_ENABLED if enabled is None else enabled):
            return samples

        with self._lock:
            if not self._load_attempted:
                self._load_attempted = True
                self._load()

            if self._model is None:
                return samples

            original_size = samples.size
            padded_size = ((original_size + 159) // 160) * 160
            framed = (
                samples
                if padded_size == original_size
                else np.pad(samples, (0, padded_size - original_size))
            )
            try:
                result = self._model(
                    np.ascontiguousarray(framed, dtype=np.float32),
                    SAMPLE_RATE,
                )
                enhanced = np.asarray(
                    getattr(result, "samples", result),
                    dtype=np.float32,
                )
                if enhanced.ndim == 2 and enhanced.shape[0] == 1:
                    enhanced = enhanced.reshape(-1)
                if enhanced.ndim != 1 or enhanced.size < original_size:
                    raise ValueError("GTCRN returned an invalid audio shape")
                enhanced = np.ascontiguousarray(enhanced[:original_size])
                if not sane_stage_output(enhanced, original_size):
                    raise ValueError("GTCRN returned non-finite or out-of-range audio")
                if getattr(result, "sample_rate", SAMPLE_RATE) != SAMPLE_RATE:
                    raise ValueError("GTCRN returned an unexpected sample rate")

                source64 = samples.astype(np.float64)
                enhanced64 = enhanced.astype(np.float64)
                source_rms = float(
                    np.sqrt(np.dot(source64, source64) / source64.size)
                )
                enhanced_rms = float(
                    np.sqrt(np.dot(enhanced64, enhanced64) / enhanced64.size)
                )
                if source_rms > 0.002 and (
                    enhanced_rms < source_rms * 0.08
                    or enhanced_rms > source_rms * 3.0
                ):
                    self._warn_once(
                        "GTCRN output level was implausible; bypassing the stage"
                    )
                    return samples
                return enhanced
            except Exception as exc:
                self._warn_once("GTCRN inference failed; using raw audio: %s", exc)
                self._model = None
                return samples


_denoiser = _GTCRNDenoiser()


def denoise_audio(audio: np.ndarray, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    return _denoiser.process(audio, sample_rate)


class NoiseSuppressor:
    """Optional GTCRN stage, disabled when WebRTC AEC/NS is active by default."""

    def __init__(
        self,
        *,
        enabled: bool | None = None,
        aec_noise_suppression_active: bool | Callable[[], bool] = False,
    ):
        self._explicit_enabled = enabled
        self.enabled = DENOISE_ENABLED if enabled is None else bool(enabled)
        self.aec_noise_suppression_active = aec_noise_suppression_active
        self._warning_logged = False

    def _aec_ns_active(self) -> bool:
        if callable(self.aec_noise_suppression_active):
            return bool(self.aec_noise_suppression_active())
        return bool(self.aec_noise_suppression_active)

    @property
    def is_active(self) -> bool:
        if self._explicit_enabled is None and self._aec_ns_active():
            return False
        return self.enabled

    def process(self, audio: np.ndarray) -> np.ndarray:
        try:
            samples = audio_buffer(audio)
        except (TypeError, ValueError) as exc:
            if not self._warning_logged:
                self._warning_logged = True
                logger.warning("Invalid noise-suppressor input; returning silence: %s", exc)
            return np.zeros(np.asarray(audio).size, dtype=np.float32)

        if not self.is_active:
            return samples
        result = _denoiser.process(samples, SAMPLE_RATE, enabled=True)
        if not sane_stage_output(result, samples.size):
            if not self._warning_logged:
                self._warning_logged = True
                logger.warning("Noise suppressor produced invalid audio; bypassing the stage")
            return samples
        return result
