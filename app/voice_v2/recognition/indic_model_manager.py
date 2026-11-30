import gc
import importlib.util
import logging
import os
from pathlib import Path
import threading

import numpy as np


logger = logging.getLogger(__name__)

DEFAULT_MODEL_DIR = Path(r"D:\Edith\indic-ov\flex")
DEFAULT_INFERENCE_SCRIPT = Path(r"D:\Edith\indic-ov\inference_openvino.py")


class IndicTranscribeModelManager:
    """
    Lazy, thread-safe loader for Indic-Transcribe-Flex OpenVINO.

    The model is explicitly compiled for CPU. The LLM can continue using
    the NVIDIA GPU independently.
    """

    def __init__(
        self,
        model_dir=None,
        inference_script=None,
        cpu_threads=6,
        cache_dir=r"D:\Edith\models\stt\ov_cache",
    ):
        self.model_dir = Path(
            model_dir
            or os.getenv("EDITH_INDIC_MODEL_DIR", str(DEFAULT_MODEL_DIR))
        )

        self.inference_script = Path(
            inference_script
            or os.getenv(
                "EDITH_INDIC_INFERENCE_SCRIPT",
                str(DEFAULT_INFERENCE_SCRIPT),
            )
        )

        self.cpu_threads = int(cpu_threads)
        self.cache_dir = Path(
            cache_dir
            or os.getenv("EDITH_INDIC_CACHE_DIR", r"D:\Edith\models\stt\ov_cache")
        )
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        if self.cpu_threads < 1:
            raise ValueError("cpu_threads must be >= 1")

        self._model = None
        self._lock = threading.RLock()
        self.last_load_error = None
        self.preload()

    def _load_class(self):
        if not self.inference_script.is_file():
            raise FileNotFoundError(
                f"Indic inference script not found: {self.inference_script}"
            )

        spec = importlib.util.spec_from_file_location(
            "edith_indic_transcribe_openvino",
            self.inference_script,
        )

        if spec is None or spec.loader is None:
            raise ImportError(
                f"Could not load inference module: {self.inference_script}"
            )

        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        return module.IndicTranscribeOV

    def get_model(self):
        with self._lock:
            if self._model is not None:
                return self._model

            if not self.model_dir.is_dir():
                raise FileNotFoundError(
                    f"Indic model directory not found: {self.model_dir}"
                )

            try:
                model_class = self._load_class()

                # Explicit CPU selection. No GPU fallback is permitted.
                self._model = model_class(
                    model_dir=self.model_dir,
                    device="CPU",
                    num_threads=self.cpu_threads,
                    cache_dir=str(self.cache_dir),
                )

                self.last_load_error = None

                logger.info(
                    "Indic-Transcribe-Flex loaded | device=CPU threads=%d",
                    self.cpu_threads,
                )

                return self._model

            except Exception as exc:
                self.last_load_error = f"{type(exc).__name__}: {exc}"
                logger.exception("Failed to load Indic-Transcribe-Flex")
                raise

    def preload(self):
        """Load and warm the CPU model once during Voice V2 startup."""
        try:
            model = self.get_model()
            model.transcribe(
                np.zeros(16000, dtype=np.float32),
                lang="hi",
                mode="mixed",
            )
            logger.info(
                "Indic-Transcribe-Flex warm-up complete | cache=%s",
                self.cache_dir,
            )
        except Exception as exc:
            self.last_load_error = f"{type(exc).__name__}: {exc}"
            logger.warning(
                "Indic-Transcribe-Flex preload/warm-up deferred: %s",
                exc,
            )

    def status(self):
        with self._lock:
            return {
                "loaded": self._model is not None,
                "model": "indic-transcribe-flex-openvino-int8",
                "device": "CPU",
                "cpu_threads": self.cpu_threads,
                "model_dir": str(self.model_dir),
                "inference_script": str(self.inference_script),
                "cache_dir": str(self.cache_dir),
                "last_load_error": self.last_load_error,
            }

    def close(self):
        with self._lock:
            self._model = None
            gc.collect()