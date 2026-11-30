from __future__ import annotations

import sys
import time
from datetime import datetime
from pathlib import Path

import sounddevice as sd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.voice_v2.core.audio_input import AudioInputConfig, AudioInputService
from app.voice_v2.integration.wake_word_adapter import WakeWordAdapter


def main() -> int:
    print("Loading native OpenWakeWord model...", flush=True)
    input_device = sd.query_devices(kind="input")
    print(f"Microphone: {input_device['name']}", flush=True)
    audio_service = AudioInputService(
        AudioInputConfig(
            sample_rate=16000,
            channels=1,
            block_duration_ms=20,
            dtype="float32",
            subscriber_queue_blocks=100,
            start=False,
        )
    )
    detector = WakeWordAdapter()
    subscription = None
    trigger_count = 0
    last_status = 0.0

    try:
        subscription = audio_service.subscribe(max_blocks=100)
        audio_service.start()
        detector.reset(start_cooldown=False)
        print(
            "Native OpenWakeWord live test | microphone active | Ctrl+C to stop",
            flush=True,
        )

        while True:
            chunk = subscription.get(timeout=0.5)
            triggered = (
                detector.process(chunk.samples)
                if chunk is not None
                else False
            )
            now = time.monotonic()
            if triggered:
                trigger_count += 1
                timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
                print(
                    f"\n[{timestamp}] [TRIGGERED] "
                    f"score={detector.last_score:.3f} "
                    f"triggers={trigger_count}"
                )

            if now - last_status >= 0.3:
                status = (
                    f"Peak: {detector.last_peak:05d} | "
                    f"Score: {detector.last_score:.3f} | "
                    f"Hits: {detector.consecutive_hits}/"
                    f"{detector.required_consecutive_hits} | "
                    f"Triggers: {trigger_count}"
                )
                sys.stdout.write(f"\r{status}")
                sys.stdout.flush()
                last_status = now
    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        if subscription is not None:
            subscription.close()
        audio_service.stop()
        print(f"Session summary: {trigger_count} wake trigger(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
