import sys
from types import SimpleNamespace

import numpy as np

from app.core.config import settings
from app.voice_v2.core.loopback_input import LoopbackInput
from app.voice_v2.processing.aec_processor import EchoCanceller
from app.voice_v2.processing.denoiser import NoiseSuppressor
from app.voice_v2.processing.speaker_gate import (
    SpeakerGate,
    extract_speaker_embedding,
    save_voiceprint,
)


def _voice(sample_rate=16000, frequency=180.0, duration=0.8):
    times = np.arange(int(sample_rate * duration), dtype=np.float32) / sample_rate
    return (
        0.06 * np.sin(2.0 * np.pi * frequency * times)
        + 0.02 * np.sin(2.0 * np.pi * (frequency * 2.7) * times)
    ).astype(np.float32)


def test_audio_settings_load_with_supported_modes():
    assert settings.AUDIO_DENOISER_MODE in {
        "deepfilternet",
        "rnnoise",
        "off",
    }
    assert isinstance(settings.AUDIO_AEC_ENABLED, bool)
    assert isinstance(settings.AUDIO_AGC_ENABLED, bool)
    assert isinstance(settings.AUDIO_SPEAKER_FILTER_ENABLED, bool)
    assert settings.AUDIO_VAD_END_SILENCE_MS > 0


def test_denoiser_off_bypasses_16khz_frame():
    frame = _voice(duration=0.02)
    output = NoiseSuppressor(mode="off").process(frame)
    np.testing.assert_array_equal(output, frame)
    assert output.shape == frame.shape
    assert np.all(np.isfinite(output))


def test_selected_denoiser_processes_16khz_frame_without_invalid_output():
    frame = _voice(duration=0.02)
    output = NoiseSuppressor(mode="deepfilternet").process(frame)
    assert output.shape == frame.shape
    assert np.all(np.isfinite(output))
    assert np.max(np.abs(output)) <= 1.0


def test_aec_without_loopback_falls_back_to_microphone_audio():
    frame = _voice(duration=0.02)
    canceller = EchoCanceller(reference_provider=None, enabled=True)
    output = canceller.process(frame)
    np.testing.assert_array_equal(output, frame)


def test_loopback_device_failure_degrades_to_zero_reference(monkeypatch):
    class UnavailablePortAudio:
        def get_default_wasapi_loopback(self):
            raise RuntimeError("no loopback device")

        def terminate(self):
            pass

    monkeypatch.setitem(
        sys.modules,
        "pyaudiowpatch",
        SimpleNamespace(PyAudio=UnavailablePortAudio),
    )
    loopback = LoopbackInput()
    try:
        assert loopback.start()
        assert loopback._thread is not None
        loopback._thread.join(timeout=2.0)
        assert not loopback.is_available
        reference = loopback.get_reference(160)
        assert reference.shape == (160,)
        assert np.all(reference == 0.0)
    finally:
        loopback.close()


def test_voiceprint_accepts_match_and_rejects_mismatch_and_silence(tmp_path):
    enrolled = _voice()
    voiceprint_path = tmp_path / "voiceprint.npy"
    save_voiceprint([enrolled], voiceprint_path)
    gate = SpeakerGate(
        enrollment_path=voiceprint_path,
        similarity_threshold=0.82,
    )

    assert gate.accepts_utterance(enrolled)
    assert not gate.accepts_utterance(_voice(frequency=1400.0))
    assert not gate.accepts_utterance(np.zeros_like(enrolled))


def test_speaker_verification_runs_once_per_utterance(tmp_path):
    enrolled = _voice()
    voiceprint_path = tmp_path / "voiceprint.npy"
    save_voiceprint([enrolled], voiceprint_path)
    calls = []

    def extractor(audio):
        calls.append(audio.size)
        return extract_speaker_embedding(audio)

    gate = SpeakerGate(
        enrollment_path=voiceprint_path,
        embedding_extractor=extractor,
    )
    assert gate.accepts_utterance(enrolled)
    assert calls == [enrolled.size]


def test_agc_boosts_quiet_speech_without_clipping():
    quiet = _voice(duration=0.02) * 0.1
    gate = SpeakerGate(agc_enabled=True, agc_max_gain=3.0)
    output = gate.process(quiet)
    assert output.shape == quiet.shape
    assert np.all(np.isfinite(output))
    assert np.sqrt(np.mean(output ** 2)) > np.sqrt(np.mean(quiet ** 2))
    assert np.max(np.abs(output)) <= 0.95


def test_missing_voiceprint_bypasses_identity_check():
    gate = SpeakerGate(enrollment_path=None)
    assert not gate.is_verification_active
    assert gate.accepts_utterance(_voice())
