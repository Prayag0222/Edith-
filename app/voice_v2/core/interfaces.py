from __future__ import annotations

from typing import Protocol

import numpy as np


SAMPLE_RATE = 16000


class AudioStage(Protocol):
    """A swappable stage in the 16 kHz mono float32 voice pipeline."""

    def process(self, audio: np.ndarray) -> np.ndarray:
        ...


def audio_buffer(audio: np.ndarray) -> np.ndarray:
    """Validate and return contiguous normalized mono float32 PCM."""
    samples = np.asarray(audio, dtype=np.float32)
    if samples.ndim != 1:
        raise ValueError("Audio stages require 1-D mono PCM")
    if samples.size == 0:
        raise ValueError("Audio buffer is empty")
    if not np.all(np.isfinite(samples)):
        raise ValueError("Audio contains NaN or infinite values")
    if float(np.max(np.abs(samples))) > 1.0:
        raise ValueError("Audio is outside normalized [-1, 1] range")
    return np.ascontiguousarray(samples)


def sane_stage_output(audio: np.ndarray, expected_size: int) -> bool:
    """Check output shape and numerical range without rejecting valid silence."""
    return (
        audio.ndim == 1
        and audio.size == expected_size
        and bool(np.all(np.isfinite(audio)))
        and float(np.max(np.abs(audio))) <= 1.0
    )
