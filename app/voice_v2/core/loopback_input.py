from __future__ import annotations

import logging
import queue
import threading
import time

import numpy as np

from .interfaces import SAMPLE_RATE


logger = logging.getLogger(__name__)


class LoopbackInput:
    """Optional WASAPI speaker capture, emitted as 16 kHz mono float32 frames."""

    def __init__(
        self,
        sample_rate: int = SAMPLE_RATE,
        frame_duration_ms: int = 10,
        queue_frames: int = 100,
    ):
        if sample_rate != SAMPLE_RATE:
            raise ValueError("Loopback input must produce 16 kHz audio")
        if frame_duration_ms != 10:
            raise ValueError("Loopback frames must be 10 ms")
        if queue_frames < 2:
            raise ValueError("queue_frames must be at least 2")

        self.sample_rate = sample_rate
        self.frame_size = sample_rate * frame_duration_ms // 1000
        self._frames: queue.Queue[np.ndarray] = queue.Queue(maxsize=queue_frames)
        self._raw_frames: queue.Queue[tuple[bytes, int]] = queue.Queue(
            maxsize=queue_frames
        )
        self._pending = np.empty(0, dtype=np.float32)
        self._pending_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._pa = None
        self._stream = None
        self._available = False
        self._warning_logged = False
        self._continue_status = 0

    @property
    def is_available(self) -> bool:
        return self._available and self._thread is not None and self._thread.is_alive()

    def _warn_once(self, message: str, *args) -> None:
        if not self._warning_logged:
            self._warning_logged = True
            logger.warning(message, *args)

    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return True

        self._stop.clear()
        self._thread = threading.Thread(
            target=self._capture_loop,
            name="edith-speaker-loopback",
            daemon=True,
        )
        self._thread.start()
        return True

    def _resample(self, samples: np.ndarray) -> np.ndarray:
        if self._input_rate == self.sample_rate:
            return samples.astype(np.float32, copy=False)

        try:
            import soxr

            return np.asarray(
                soxr.resample(
                    samples,
                    self._input_rate,
                    self.sample_rate,
                    quality="LQ",
                ),
                dtype=np.float32,
            )
        except ImportError:
            output_size = max(
                1,
                int(round(samples.size * self.sample_rate / self._input_rate)),
            )
            old_axis = np.arange(samples.size, dtype=np.float64)
            new_axis = np.arange(output_size, dtype=np.float64)
            new_axis *= self._input_rate / self.sample_rate
            return np.interp(new_axis, old_axis, samples).astype(np.float32)

    def _publish(self, samples: np.ndarray) -> None:
        samples = np.asarray(samples, dtype=np.float32).reshape(-1)
        for offset in range(0, samples.size, self.frame_size):
            frame = samples[offset:offset + self.frame_size]
            if frame.size != self.frame_size or not np.all(np.isfinite(frame)):
                continue
            frame = np.ascontiguousarray(np.clip(frame, -1.0, 1.0))
            try:
                self._frames.put_nowait(frame)
            except queue.Full:
                try:
                    self._frames.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self._frames.put_nowait(frame)
                except queue.Full:
                    pass

    def _capture_loop(self) -> None:
        try:
            import pyaudiowpatch as pyaudio

            self._pa = pyaudio.PyAudio()
            device = self._pa.get_default_wasapi_loopback()
            if not device:
                raise RuntimeError("No default WASAPI loopback device")

            device_index = int(device["index"])
            self._channels = max(
                1,
                min(2, int(device.get("maxInputChannels", 2))),
            )
            self._input_rate = int(device.get("defaultSampleRate", 48000))
            self._frame_count = max(1, self._input_rate // 100)
            self._continue_status = pyaudio.paContinue
            self._stream = self._pa.open(
                format=pyaudio.paFloat32,
                channels=self._channels,
                rate=self._input_rate,
                input=True,
                input_device_index=device_index,
                frames_per_buffer=self._frame_count,
                stream_callback=self._audio_callback,
                start=False,
            )
            self._stream.start_stream()
            if self._stop.is_set():
                return
            self._available = True
            logger.info("WASAPI speaker loopback started | rate=%d", self._input_rate)
            while not self._stop.is_set():
                try:
                    raw, _ = self._raw_frames.get(timeout=0.05)
                except queue.Empty:
                    continue
                samples = np.frombuffer(raw, dtype=np.float32)
                usable = samples.size - (samples.size % self._channels)
                if usable == 0:
                    continue
                mono = samples[:usable].reshape(-1, self._channels).mean(axis=1)
                self._publish(self._resample(mono))
        except Exception as exc:
            if not self._stop.is_set():
                self._available = False
                self._warn_once("Speaker loopback stopped; microphone capture continues: %s", exc)
        finally:
            self._available = False
            self._release_resources()

    def _audio_callback(self, in_data, frame_count, time_info, status):
        if in_data and not self._stop.is_set():
                item = (in_data, frame_count)
                try:
                    self._raw_frames.put_nowait(item)
                except queue.Full:
                    try:
                        self._raw_frames.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        self._raw_frames.put_nowait(item)
                    except queue.Full:
                        pass
        return None, self._continue_status

    def get_reference(self, sample_count: int, timeout: float = 0.0) -> np.ndarray:
        """Return the newest reference samples, zero-padding if no playback exists."""
        if sample_count <= 0:
            return np.empty(0, dtype=np.float32)

        deadline = time.monotonic() + max(timeout, 0.0)
        with self._pending_lock:
            while self._pending.size < sample_count:
                wait = max(0.0, deadline - time.monotonic())
                try:
                    frame = self._frames.get(timeout=wait)
                except queue.Empty:
                    break
                self._pending = np.concatenate((self._pending, frame))

            if self._pending.size < sample_count:
                missing = sample_count - self._pending.size
                result = np.pad(self._pending, (missing, 0))
                self._pending = np.empty(0, dtype=np.float32)
                return result.astype(np.float32, copy=False)

            offset = self._pending.size - sample_count
            result = self._pending[offset:].copy()
            self._pending = np.empty(0, dtype=np.float32)
            return result

    def close(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
            if thread.is_alive():
                logger.warning(
                    "Speaker loopback reader did not stop; deferring device release"
                )
                return

        self._thread = None
        self._release_resources()
        self._available = False

    def _release_resources(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop_stream()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

        pa, self._pa = self._pa, None
        if pa is not None:
            try:
                pa.terminate()
            except Exception:
                pass

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.close()
