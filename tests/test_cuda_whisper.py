import numpy as np
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.voice_v2.recognition.stt_engine import SpeechToTextEngine

stt = SpeechToTextEngine()

try:
    print("Testing CUDA Whisper inference...")

    # 5 seconds of silence, used only to test model execution.
    audio = np.zeros(16000 * 5, dtype=np.float32)

    result = stt.transcribe(audio)

    print("Result:", result)
    print("Model status:", stt.model_manager.status())

finally:
    stt.close()