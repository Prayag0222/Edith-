import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.voice_v2.engine import VoiceEngine
from app.voice_v2.recognition.stt_engine import SpeechToTextEngine
from app.voice_v2.recognition.config import STTConfig


def main():
    stt = SpeechToTextEngine(STTConfig())

    # Verify VoiceEngine accepts the new STT implementation.
    voice = VoiceEngine(stt=stt)

    try:
        assert voice._stt is stt
        print("[PASS] VoiceEngine accepts Indic STT backend")

        # Simulate the exact STT call made inside VoiceEngine.listen().
        audio_path = Path(__file__).resolve().parent / "hinglish.wav"
        result = voice._stt.transcribe(str(audio_path))

        assert result is not None
        print("[PASS] Transcription returned a result")

        # Verify the exact serialization operation used by listen().
        payload = result.to_dict()

        assert isinstance(payload, dict)
        assert "text" in payload
        assert "processing_seconds" in payload
        assert "device" in payload

        print("[PASS] TranscriptionResult.to_dict() works")
        print("[PASS] VoiceEngine payload compatibility")
        print("\nTranscript:", payload["text"])

    finally:
        voice.close()


if __name__ == "__main__":
    main()