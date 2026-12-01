import os
from pathlib import Path

from dotenv import load_dotenv


load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings:
    EDITH_DB_PATH: str = (
        os.getenv("EDITH_DB_PATH", "").strip()
        or "D:/Edith_Data/edith_memory.db"
    )
    EDITH_CLOUD_BACKUP_ENABLED: bool = os.getenv(
        "EDITH_CLOUD_BACKUP_ENABLED",
        "false",
    ).strip().lower() in {"1", "true", "yes", "on"}
    EDITH_CLOUD_BACKUP_DIR: str = os.getenv(
        "EDITH_CLOUD_BACKUP_DIR",
        "",
    ).strip()
    EDITH_CLOUD_BACKUP_KEEP: int = max(
        1,
        int(os.getenv("EDITH_CLOUD_BACKUP_KEEP", "10")),
    )

    APP_NAME = os.getenv("EDITH_APP_NAME", "EDITH")
    OLLAMA_BASE_URL = os.getenv(
        "OLLAMA_BASE_URL",
        "http://localhost:11434",
    )
    OLLAMA_MODEL = os.getenv(
        "OLLAMA_MODEL",
        "edith:latest",
    )
    OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "45s")
    HIBERNATE_AFTER_SECONDS = float(
        os.getenv("EDITH_HIBERNATE_AFTER_SECONDS", "300")
    )
    TRAY_ICON_PATH = Path(
        os.getenv(
            "EDITH_TRAY_ICON_PATH",
            str(PROJECT_ROOT / "app" / "ui" / "assets" / "edith_placeholder.ico"),
        )
    )
    STARTUP_GREETING = os.getenv(
        "EDITH_STARTUP_GREETING",
        "Hii Prayag I am Edith, your personal AI assistant.",
    )

    OLLAMA_THINK = os.getenv(
        "OLLAMA_THINK","FALSE"
    )

    HYBRID_ONLINE_ENABLED: bool = os.getenv(
        "HYBRID_ONLINE_ENABLED",
        "false",
    ).strip().lower() in {"1", "true", "yes", "on"}
    ONLINE_API_BASE_URL: str = os.getenv("ONLINE_API_BASE_URL", "")
    ONLINE_API_KEY: str = os.getenv("ONLINE_API_KEY", "")
    ONLINE_MODEL: str = os.getenv("ONLINE_MODEL", "")
    ONLINE_TIMEOUT_SECONDS: int = int(
        os.getenv("ONLINE_TIMEOUT_SECONDS", "20")
    )
    HYBRID_TTS_ONLINE_ENABLED: bool = os.getenv(
        "HYBRID_TTS_ONLINE_ENABLED",
        "false",
    ).strip().lower() in {"1", "true", "yes", "on"}
    ONLINE_TTS_ENGLISH_VOICE: str = os.getenv(
        "ONLINE_TTS_ENGLISH_VOICE",
        "en-US-AriaNeural",
    )
    ONLINE_TTS_HINDI_VOICE: str = os.getenv(
        "ONLINE_TTS_HINDI_VOICE",
        "hi-IN-SwaraNeural",
    )
    ONLINE_TTS_TIMEOUT_SECONDS: int = int(
        os.getenv("ONLINE_TTS_TIMEOUT_SECONDS", "8")
    )
    POCKET_HINDI_TTS_DIR: str = r"D:\Edith\models\tts\pocket_hindi"
    WAKE_WORD_MODEL_PATH: str = os.getenv(
        "WAKE_WORD_MODEL_PATH",
        r"D:\Edith\models\wakeword\hey_edith.onnx",
    )
    WAKE_WORD_THRESHOLD: float = float(
        os.getenv("WAKE_WORD_THRESHOLD", "0.50")
    )
    WAKE_WORD_VAD_THRESHOLD: float = float(
        os.getenv("WAKE_WORD_VAD_THRESHOLD", "0.0")
    )
    WAKE_WORD_PATIENCE_FRAMES: int = int(
        os.getenv("WAKE_WORD_PATIENCE_FRAMES", "2")
    )
    WAKE_WORD_COOLDOWN_SECONDS: float = float(
        os.getenv("WAKE_WORD_COOLDOWN_SECONDS", "1.5")
    )
    WAKE_WORD_VERIFIER_PATH: str | None = os.getenv(
        "WAKE_WORD_VERIFIER_PATH"
    )
    WAKE_WORD_VERIFIER_THRESHOLD: float = float(
        os.getenv("WAKE_WORD_VERIFIER_THRESHOLD", "0.30")
    )


settings = Settings()