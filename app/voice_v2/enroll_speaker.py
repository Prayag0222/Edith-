from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

from app.voice_v2.core.interfaces import SAMPLE_RATE
from app.voice_v2.processing.speaker_gate import save_voiceprint


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create a local EDITH speaker voiceprint from WAV recordings."
    )
    parser.add_argument("recordings", nargs="+", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    recordings = []
    for path in args.recordings:
        audio, sample_rate = sf.read(
            str(path),
            dtype="float32",
            always_2d=True,
        )
        mono = np.asarray(audio.mean(axis=1), dtype=np.float32)
        if sample_rate != SAMPLE_RATE:
            mono = np.asarray(
                soxr.resample(mono, sample_rate, SAMPLE_RATE, quality="LQ"),
                dtype=np.float32,
            )
        recordings.append(mono)

    save_voiceprint(recordings, args.output)
    print(f"Saved local voiceprint: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
