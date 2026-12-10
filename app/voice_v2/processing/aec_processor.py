from __future__ import annotations

import logging
import threading
from typing import Callable

import numpy as np

from app.voice_v2.core.interfaces import (
    SAMPLE_RATE,
    audio_buffer,
    sane_stage_output,
)


logger = logging.getLogger(__name__)


class EchoCanceller:
    """Optional WebRTC AEC/NS adapter using 10 ms 16 kHz mono PCM frames."""

    def __init__(
        self,
        reference_provider: Callable[[int, float], np.ndarray] | None = None,
        *,
        enabled: bool = True,
        sample_rate: int = SAMPLE_RATE,
        frame_duration_ms: int = 10,
        enable_noise_suppression: bool = True,
        stream_delay_ms: int = 50,
        echo_cancellation_enabled: bool = True,
    ):
        if sample_rate != SAMPLE_RATE or frame_duration_ms != 10:
            raise ValueError("WebRTC AEC requires 10 ms frames at 16 kHz")
        if stream_delay_ms < 0:
            raise ValueError("stream_delay_ms cannot be negative")

        self.reference_provider = reference_provider
        self.sample_rate = sample_rate
        self.frame_size = sample_rate * frame_duration_ms // 1000
        self._processor = None
        self._enabled = enabled
        self._echo_cancellation_enabled = echo_cancellation_enabled
        self._stream_delay_ms = stream_delay_ms
        self._warning_logged = False
        self._tts_active = False
        self._lock = threading.Lock()

        if enabled:
            self._initialize(enable_noise_suppression)

    @property
    def is_active(self) -> bool:
        if (
            not self._echo_cancellation_enabled
            or self._processor is None
            or self.reference_provider is None
        ):
            return False
        owner = getattr(self.reference_provider, "__self__", None)
        if owner is not None and hasattr(owner, "is_available"):
            return bool(owner.is_available)
        return True

    @property
    def has_noise_suppression(self) -> bool:
        processor = self._processor
        if processor is None:
            return False
        try:
            return bool(processor.ns_enabled())
        except Exception:
            return False

    def _warn_once(self, message: str, *args) -> None:
        if not self._warning_logged:
            self._warning_logged = True
            logger.warning(message, *args)

    def _initialize(self, enable_noise_suppression: bool) -> None:
        try:
            from aec_audio_processing import AudioProcessor

            processor = AudioProcessor(
                enable_aec=self._echo_cancellation_enabled,
                enable_ns=enable_noise_suppression,
                enable_agc=False,
                enable_vad=False,
            )
            processor.set_stream_format(SAMPLE_RATE, 1, SAMPLE_RATE, 1)
            processor.set_reverse_stream_format(SAMPLE_RATE, 1)
            processor.set_stream_delay(self._stream_delay_ms)
            if int(processor.get_frame_size()) != self.frame_size:
                raise RuntimeError("WebRTC returned an unexpected AEC frame size")
            self._processor = processor
            logger.info(
                "WebRTC AEC initialized on CPU | ns=%s",
                bool(enable_noise_suppression),
            )
        except Exception as exc:
            self._processor = None
            self._warn_once("WebRTC AEC unavailable; using raw microphone audio: %s", exc)

    def set_tts_active(self, active: bool) -> None:
        self._tts_active = bool(active)

    def _disable(self, exc: Exception) -> None:
        self._processor = None
        self._warn_once("WebRTC AEC failed; using raw microphone audio: %s", exc)

    def process(self, audio: np.ndarray) -> np.ndarray:
        try:
            samples = audio_buffer(audio)
        except (TypeError, ValueError) as exc:
            self._warn_once("Invalid AEC input; returning silence: %s", exc)
            return np.zeros(np.asarray(audio).size, dtype=np.float32)

        if self._tts_active:
            return np.zeros_like(samples)
        if not self.is_active:
            return samples

        output = np.empty_like(samples)
        with self._lock:
            processor = self._processor
            reference_provider = self.reference_provider
            if processor is None or reference_provider is None:
                return samples

            for start in range(0, samples.size, self.frame_size):
                end = min(start + self.frame_size, samples.size)
                frame = samples[start:end]
                if frame.size < self.frame_size:
                    frame = np.pad(frame, (0, self.frame_size - frame.size))
                try:
                    reference = reference_provider(self.frame_size, 0.0)
                    reference = audio_buffer(reference)
                    if reference.size != self.frame_size:
                        raise ValueError("AEC reference frame must contain 160 samples")
                    reverse_pcm = np.rint(
                        np.clip(reference, -1.0, 1.0) * 32767.0
                    ).astype(np.int16).tobytes()
                    microphone_pcm = np.rint(
                        np.clip(frame, -1.0, 1.0) * 32767.0
                    ).astype(np.int16).tobytes()
                    processor.process_reverse_stream(reverse_pcm)
                    result = processor.process_stream(microphone_pcm)
                    processed = np.frombuffer(result, dtype=np.int16).astype(np.float32)
                    processed /= 32768.0
                    if processed.size != self.frame_size:
                        raise ValueError("WebRTC AEC returned an invalid frame size")
                    output[start:end] = processed[:end - start]
                except Exception as exc:
                    self._disable(exc)
                    return samples

        if not sane_stage_output(output, samples.size):
            self._warn_once("WebRTC AEC produced invalid audio; bypassing the stage")
            return samples
        return output
