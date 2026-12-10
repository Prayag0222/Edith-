from __future__ import annotations

from dataclasses import dataclass, replace
import logging
from pathlib import Path
import time
from collections.abc import Callable
from typing import Any

import numpy as np

from app.core.config import settings
from app.voice_v2.core.audio_buffer import AudioRingBuffer, AudioAccumulator
from app.voice_v2.core.interfaces import audio_buffer
from .silero_vad import SileroVAD


logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class EndpointConfig:
    sample_rate: int = 16000

    pre_roll_seconds: float = 0.5

    start_threshold: float = 0.58
    continue_threshold: float = 0.38

    start_confirm_ms: int = 64

    # Short commands should finish relatively quickly.
    end_silence_ms: int = settings.AUDIO_VAD_END_SILENCE_MS

    # Longer speech should tolerate natural thinking/breathing pauses.
    long_speech_end_silence_ms: int = (
        settings.AUDIO_VAD_LONG_SPEECH_END_SILENCE_MS
    )
    adaptive_pause_end_silence_ms: int = (
        settings.AUDIO_VAD_ADAPTIVE_PAUSE_END_SILENCE_MS
    )

    # Switch to long-speech endpointing after this much actual speech.
    adaptive_after_speech_ms: int = settings.AUDIO_VAD_ADAPTIVE_AFTER_SPEECH_MS

    min_utterance_ms: int = 120

    max_utterance_seconds: float = 600.0

    adaptive_endpointing: bool = True

    near_field_rms_floor: float = settings.AUDIO_VAD_NEAR_FIELD_RMS_FLOOR
    tts_active: bool = False
    smart_turn_model_path: str | None = None

    def __post_init__(self):
        if self.sample_rate not in (8000, 16000):
            raise ValueError("Endpoint detector supports 8 kHz or 16 kHz")

        if self.pre_roll_seconds < 0:
            raise ValueError("pre_roll_seconds cannot be negative")

        if not 0 < self.continue_threshold <= self.start_threshold < 1:
            raise ValueError("Invalid VAD thresholds")

        if self.start_confirm_ms < 0:
            raise ValueError("start_confirm_ms cannot be negative")

        if self.end_silence_ms <= 0:
            raise ValueError("end_silence_ms must be positive")

        if self.long_speech_end_silence_ms <= 0:
            raise ValueError("long_speech_end_silence_ms must be positive")

        if self.adaptive_pause_end_silence_ms < self.end_silence_ms:
            raise ValueError("adaptive_pause_end_silence_ms cannot be shorter than end_silence_ms")

        if self.adaptive_after_speech_ms < 0:
            raise ValueError("adaptive_after_speech_ms cannot be negative")

        if self.max_utterance_seconds <= 0:
            raise ValueError("max_utterance_seconds must be positive")


@dataclass(frozen=True, slots=True)
class SpeechSegment:
    audio: np.ndarray
    sample_rate: int
    started_at: float
    ended_at: float
    speech_duration_seconds: float
    ended_by: str

    @property
    def duration_seconds(self) -> float:
        return self.audio.size / self.sample_rate


class _OnnxSmartTurnV3:
    """Lazy ONNX hook; unsupported model layouts fall back to adaptive VAD."""

    def __init__(self, model_path: str | Path):
        self.model_path = Path(model_path)
        self._session: Any = None
        self._attempted = False
        self._input: Any = None
        self._warning_logged = False

    def _warn_once(self, message: str, *args) -> None:
        if not self._warning_logged:
            self._warning_logged = True
            logger.warning(message, *args)

    def _load(self) -> bool:
        if self._attempted:
            return self._session is not None
        self._attempted = True
        if not self.model_path.is_file():
            return False
        try:
            import onnxruntime as ort

            options = ort.SessionOptions()
            options.intra_op_num_threads = 1
            options.inter_op_num_threads = 1
            self._session = ort.InferenceSession(
                str(self.model_path),
                sess_options=options,
                providers=["CPUExecutionProvider"],
            )
            inputs = self._session.get_inputs()
            if len(inputs) != 1:
                raise ValueError("Smart Turn ONNX model must have one audio input")
            self._input = inputs[0]
            logger.info("Smart Turn v3 model loaded lazily on CPU")
            return True
        except Exception as exc:
            self._session = None
            self._warn_once("Smart Turn v3 unavailable; using adaptive VAD: %s", exc)
            return False

    def is_turn_complete(self, audio: np.ndarray) -> bool | None:
        if not self._load() or self._session is None or self._input is None:
            return None
        try:
            session = self._session
            input_node = self._input
            shape = input_node.shape
            target_size = (
                int(shape[-1])
                if shape and isinstance(shape[-1], int) and shape[-1] > 0
                else 128000
            )
            samples = np.asarray(audio, dtype=np.float32).reshape(-1)
            window = np.zeros(target_size, dtype=np.float32)
            count = min(samples.size, target_size)
            if count:
                window[-count:] = samples[-count:]

            rank = len(shape)
            if rank == 1:
                feed = window
            elif rank == 2:
                feed = window[np.newaxis, :]
            elif rank == 3 and (shape[1] == 1 or shape[1] is None):
                feed = window[np.newaxis, np.newaxis, :]
            else:
                raise ValueError("Unsupported Smart Turn audio input shape")

            outputs = session.run(
                None,
                {input_node.name: np.ascontiguousarray(feed, dtype=np.float32)},
            )
            scores = np.asarray(outputs[0], dtype=np.float32).reshape(-1)
            if not scores.size or not np.all(np.isfinite(scores)):
                raise ValueError("Smart Turn returned invalid scores")
            if scores.size == 1:
                value = float(scores[0])
                if value < 0.0 or value > 1.0:
                    value = 1.0 / (1.0 + np.exp(-np.clip(value, -30.0, 30.0)))
                return value >= 0.5
            return int(np.argmax(scores)) == 1
        except Exception as exc:
            self._session = None
            self._warn_once("Smart Turn inference failed; using adaptive VAD: %s", exc)
            return None


class AdaptiveEndpointDetector:

    def __init__(
        self,
        vad: SileroVAD,
        config: EndpointConfig | None = None,
        smart_turn: object | Callable[[np.ndarray], bool | None] | None = None,
    ):
        self.vad = vad
        self.config = config or EndpointConfig()

        if vad.config.sample_rate != self.config.sample_rate:
            raise ValueError("VAD and endpoint sample rates must match")

        self.pre_roll = AudioRingBuffer(
            capacity_seconds=max(self.config.pre_roll_seconds, 0.032),
            sample_rate=self.config.sample_rate,
        )

        self._pending_audio = np.empty(0, dtype=np.float32)

        self._active = False
        self._utterance: AudioAccumulator | None = None

        self._start_confirm_samples = 0
        self._silence_samples = 0
        self._speech_samples = 0

        self._started_at = 0.0
        self._active_started_monotonic = 0.0
        self._active_started_monotonic = 0.0

        self._noise_floor = 0.001
        self._noise_floor_samples = 0
        self._low_rms_silence_reset = False
        self._cadence_pause = False
        self._smart_turn_checked = False
        self._endpoint_silence_limit_samples: int | None = None
        model_path = self.config.smart_turn_model_path or (
            Path(__file__).resolve().parents[3]
            / "models"
            / "voice"
            / "smart_turn_v3.onnx"
        )
        if smart_turn is None:
            self.smart_turn: Callable[[np.ndarray], object] = (
                _OnnxSmartTurnV3(model_path).is_turn_complete
            )
        else:
            hook = getattr(smart_turn, "is_turn_complete", None)
            if hook is None:
                if not callable(smart_turn):
                    raise TypeError("smart_turn must be callable or implement is_turn_complete")
                self.smart_turn = smart_turn
            elif callable(hook):
                self.smart_turn = hook
            else:
                raise TypeError("smart_turn.is_turn_complete must be callable")

    def set_tts_active(self, active: bool) -> None:
        self.config = replace(self.config, tts_active=bool(active))
        if active:
            self.reset()

    @property
    def is_speaking(self) -> bool:
        return self._active

    def reset(self):
        self.pre_roll.clear()

        self._pending_audio = np.empty(0, dtype=np.float32)

        self._active = False
        self._utterance = None

        self._start_confirm_samples = 0
        self._silence_samples = 0
        self._speech_samples = 0

        self._started_at = 0.0
        self._active_started_monotonic = 0.0
        self._cadence_pause = False
        self._smart_turn_checked = False
        self._endpoint_silence_limit_samples = None

        self.vad.reset()

    def _effective_end_silence_samples(self) -> int:
        duration_ms = self.config.end_silence_ms

        if (
            self.config.adaptive_endpointing
            and (
                self._speech_samples
                >= self.config.sample_rate * self.config.adaptive_after_speech_ms / 1000
                or self._cadence_pause
            )
        ):
            duration_ms = (
                self.config.adaptive_pause_end_silence_ms
                if self._cadence_pause
                else self.config.long_speech_end_silence_ms
            )

        return int(self.config.sample_rate * duration_ms / 1000)

    def _maybe_finish(self, combined: np.ndarray, next_sample: int) -> SpeechSegment | None:
        quick_limit = int(
            self.config.sample_rate * self.config.end_silence_ms / 1000
        )
        if self._silence_samples < quick_limit:
            return None

        if not self._smart_turn_checked:
            self._smart_turn_checked = True
            audio = (
                self._utterance.get_audio()
                if self._utterance is not None
                else np.empty(0, dtype=np.float32)
            )
            try:
                decision_value = self.smart_turn(audio)
                decision = (
                    None if decision_value is None else bool(decision_value)
                )
            except Exception as exc:
                logger.warning("Smart Turn hook failed; using adaptive VAD: %s", exc)
                decision = None

            if decision is True:
                self._endpoint_silence_limit_samples = quick_limit
            elif decision is False:
                self._endpoint_silence_limit_samples = int(
                    self.config.sample_rate
                    * self.config.adaptive_pause_end_silence_ms
                    / 1000
                )
            else:
                self._endpoint_silence_limit_samples = (
                    self._effective_end_silence_samples()
                )

        silence_limit = (
            self._endpoint_silence_limit_samples
            or self._effective_end_silence_samples()
        )
        if self._silence_samples < silence_limit:
            return None

        self._pending_audio = combined[next_sample:].copy()
        if (
            self._utterance is not None
            and self._utterance.duration_seconds * 1000 >= self.config.min_utterance_ms
        ):
            return self._finish("silence")
        self._reset_after_short_noise()
        return None

    def process(self, audio: np.ndarray) -> SpeechSegment | None:

        samples = audio_buffer(audio)

        if samples.size == 0:
            return None

        if self._pending_audio.size:
            combined = np.concatenate(
                (self._pending_audio, samples)
            )
        else:
            combined = samples

        frame_size = self.vad.frame_size

        complete_samples = (
            combined.size // frame_size
        ) * frame_size

        if complete_samples == 0:
            self._pending_audio = combined.copy()
            return None

        frames = combined[:complete_samples].reshape(
            -1,
            frame_size,
        )

        # Preserve unprocessed audio instead of discarding it.
        self._pending_audio = combined[complete_samples:].copy()

        for index, frame in enumerate(frames):
            if getattr(self.config, "tts_active", False):
                self._pending_audio = combined[(index + 1) * frame_size:].copy()
                continue

            rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
            if rms < self.config.near_field_rms_floor:
                self._start_confirm_samples = 0
                self._noise_floor_samples += frame.size
                if not self._active:
                    continue
                if self._utterance is not None:
                    self._utterance.append(frame)
                self._silence_samples += frame.size
                segment = self._maybe_finish(
                    combined,
                    (index + 1) * frame_size,
                )
                if segment is not None:
                    return segment
                continue
            probabilities = self.vad.process(frame)

            if not probabilities:
                continue

            probability = probabilities[0]

            frame = frame.copy()
            frame_samples = frame.size

            self.pre_roll.append(frame)

            is_speech_start = (
                probability >= self.config.start_threshold
            )

            is_speech_continue = (
                probability >= self.config.continue_threshold
            )

            # WAITING FOR SPEECH
            if not self._active:

                if is_speech_start:
                    self._start_confirm_samples += frame_samples
                else:
                    self._start_confirm_samples = 0

                required_samples = int(
                    self.config.sample_rate
                    * self.config.start_confirm_ms
                    / 1000
                )

                if self._start_confirm_samples >= required_samples:

                    self._begin_utterance()

                    if self._utterance is not None:
                        self._utterance.append(
                            self.pre_roll.get_audio()
                        )

                    self._speech_samples = frame_samples

                continue

            # ACTIVE SPEECH
            if self._utterance is not None:
                self._utterance.append(frame)

            if is_speech_continue:
                if self._silence_samples >= self.config.sample_rate * 0.25:
                    self._cadence_pause = True
                self._silence_samples = 0
                self._speech_samples += frame_samples
                self._smart_turn_checked = False
                self._endpoint_silence_limit_samples = None

            else:
                self._silence_samples += frame_samples

            # Maximum recording duration
            if self._utterance and self._utterance.is_full:

                self._pending_audio = combined[
                    (index + 1) * frame_size:
                ].copy()

                return self._finish("max_duration")

            segment = self._maybe_finish(
                combined,
                (index + 1) * frame_size,
            )
            if segment is not None:
                return segment

        return None

    def _begin_utterance(self):

        self._active = True

        self._started_at = time.monotonic()
        self._active_started_monotonic = self._started_at

        self._utterance = AudioAccumulator(
            sample_rate=self.config.sample_rate,
            max_duration_seconds=self.config.max_utterance_seconds,
        )

        self._silence_samples = 0
        self._speech_samples = 0
        self._cadence_pause = False
        self._smart_turn_checked = False
        self._endpoint_silence_limit_samples = None

    def _finish(self, reason: str) -> SpeechSegment:

        assert self._utterance is not None

        audio = self._utterance.get_audio()

        ended_at = time.monotonic()

        segment = SpeechSegment(
            audio=audio,
            sample_rate=self.config.sample_rate,
            started_at=self._started_at,
            ended_at=ended_at,
            speech_duration_seconds=(
                self._speech_samples / self.config.sample_rate
            ),
            ended_by=reason,
        )

        self._active = False
        self._utterance = None

        self._start_confirm_samples = 0
        self._silence_samples = 0
        self._speech_samples = 0

        self._started_at = 0.0

        self.vad.reset()
        self.pre_roll.clear()
        self._cadence_pause = False
        self._smart_turn_checked = False
        self._endpoint_silence_limit_samples = None

        return segment

    def _reset_after_short_noise(self):

        self._active = False
        self._utterance = None

        self._start_confirm_samples = 0
        self._silence_samples = 0
        self._speech_samples = 0

        self._started_at = 0.0
        self._active_started_monotonic = 0.0
        self._cadence_pause = False
        self._smart_turn_checked = False
        self._endpoint_silence_limit_samples = None

        self.vad.reset()
        self.pre_roll.clear()