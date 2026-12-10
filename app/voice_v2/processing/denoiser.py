from __future__ import annotations

import logging
import threading
from typing import Callable

import numpy as np

from app.core.config import settings
from app.voice_v2.core.interfaces import (
    SAMPLE_RATE,
    audio_buffer,
    sane_stage_output,
)


logger = logging.getLogger(__name__)

SUPPORTED_DENOISER_MODES = {"deepfilternet", "rnnoise", "off"}
DENOISE_ENABLED = settings.AUDIO_DENOISER_MODE != "off"


class NoiseSuppressor:
    """Low-latency WebRTC noise suppression with configurable backend intent."""

    def __init__(
        self,
        *,
        mode: str | None = None,
        enabled: bool | None = None,
        aec_noise_suppression_active: bool | Callable[[], bool] = False,
    ):
        selected_mode = (mode or settings.AUDIO_DENOISER_MODE).strip().lower()
        if enabled is not None:
            selected_mode = selected_mode if enabled else "off"
        if selected_mode not in SUPPORTED_DENOISER_MODES:
            raise ValueError(
                "AUDIO_DENOISER_MODE must be deepfilternet, rnnoise, or off"
            )

        self.mode = selected_mode
        self.aec_noise_suppression_active = aec_noise_suppression_active
        self._processor = None
        self._frame_size = SAMPLE_RATE // 100
        self._lock = threading.Lock()
        self._warning_logged = False

    def _warn_once(self, message: str, *args) -> None:
        if not self._warning_logged:
            self._warning_logged = True
            logger.warning(message, *args)

    def _aec_ns_active(self) -> bool:
        active = self.aec_noise_suppression_active
        return bool(active() if callable(active) else active)

    @property
    def is_active(self) -> bool:
        return (
            self.mode != "off"
            and not self._aec_ns_active()
            and self._processor is not None
        )

    def _initialize(self) -> bool:
        if self._processor is not None:
            return True
        try:
            from aec_audio_processing import AudioProcessor

            processor = AudioProcessor(
                enable_aec=False,
                enable_ns=True,
                enable_agc=False,
                enable_vad=False,
            )
            processor.set_stream_format(SAMPLE_RATE, 1, SAMPLE_RATE, 1)
            if int(processor.get_frame_size()) != self._frame_size:
                raise RuntimeError("WebRTC returned an unexpected NS frame size")
            self._processor = processor
            self._warn_once(
                "%s is unavailable for streaming 16 kHz audio; using WebRTC NS",
                self.mode,
            )
            return True
        except Exception as exc:
            self._warn_once(
                "WebRTC noise suppression unavailable; using raw microphone audio: %s",
                exc,
            )
            return False

    def process(
        self,
        audio: np.ndarray,
        sample_rate: int = SAMPLE_RATE,
    ) -> np.ndarray:
        if sample_rate != SAMPLE_RATE:
            return np.asarray(audio, dtype=np.float32).reshape(-1).copy()

        try:
            samples = audio_buffer(audio)
        except (TypeError, ValueError) as exc:
            self._warn_once("Invalid denoiser input; returning silence: %s", exc)
            return np.zeros(np.asarray(audio).size, dtype=np.float32)

        if self.mode == "off":
            return samples
        if self._aec_ns_active():
            return samples

        with self._lock:
            if not self._initialize():
                return samples

            processor = self._processor
            if processor is None:
                return samples

            output = np.empty_like(samples)
            try:
                for start in range(0, samples.size, self._frame_size):
                    end = min(start + self._frame_size, samples.size)
                    frame = samples[start:end]
                    if frame.size < self._frame_size:
                        frame = np.pad(
                            frame,
                            (0, self._frame_size - frame.size),
                        )
                    pcm = np.rint(
                        np.clip(frame, -1.0, 1.0) * 32767.0
                    ).astype(np.int16).tobytes()
                    result = processor.process_stream(pcm)
                    enhanced = np.frombuffer(result, dtype=np.int16).astype(
                        np.float32
                    )
                    if enhanced.size != self._frame_size:
                        raise ValueError("WebRTC NS returned an invalid frame size")
                    output[start:end] = enhanced[:end - start] / 32768.0
            except Exception as exc:
                self._processor = None
                self._warn_once(
                    "WebRTC noise suppression failed; using raw microphone audio: %s",
                    exc,
                )
                return samples

        if not sane_stage_output(output, samples.size):
            self._warn_once("WebRTC NS produced invalid audio; bypassing the stage")
            return samples
        return output


_denoiser = NoiseSuppressor()


def denoise_audio(audio: np.ndarray, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    return _denoiser.process(audio, sample_rate)
