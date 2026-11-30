import time
import soundfile as sf
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.voice_v2.recognition.stt_engine import SpeechToTextEngine
from app.voice_v2.recognition.config import STTConfig


TESTS_DIR = Path(__file__).resolve().parent
AUDIO_FILES = [
    (TESTS_DIR / "english.wav", "en"),
    (TESTS_DIR / "hindi.wav", "hi"),
    (TESTS_DIR / "hinglish.wav", "hi"),
]


def main():
    engine = SpeechToTextEngine(STTConfig())

    try:
        for audio_path, language in AUDIO_FILES:
            print("\n" + "=" * 60)
            print(f"Audio: {audio_path}")
            print(f"Language: {language}")

            started = time.perf_counter()

            result = engine.transcribe(
                str(audio_path),
                language=language,
            )

            elapsed = time.perf_counter() - started

            if result is None:
                print("No speech detected.")
                continue

            print("Transcript:", result.text)
            print("Detected language:", result.language)
            print("Device:", result.device)
            print("Model:", result.model_size)
            print("Audio duration:", result.audio_duration_seconds)
            print("Processing time:", round(elapsed, 2), "seconds")
            print("Segments:", len(result.segments))

    finally:
        engine.close()


if __name__ == "__main__":
    main()