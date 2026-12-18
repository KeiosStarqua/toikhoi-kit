"""Tests for mastering utilities."""

import numpy as np
import pytest

from toikhoi_kit.core import AudioBuffer
from toikhoi_kit.mastering import (
    SILENCE_DB,
    analyze_master,
    limit_peak,
    lufs,
    master,
    normalize_loudness,
    true_peak_db,
)


def _sine(
    amplitude: float, seconds: float = 1.0, sr: int = 16000, freq: float = 440.0
) -> AudioBuffer:
    frames = max(1, round(seconds * sr))
    t = np.arange(frames, dtype=np.float32) / sr
    wave = (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    return AudioBuffer(wave, sr)


def test_lufs_uses_pyloudnorm_and_short_fallback():
    sine = _sine(0.5, 1.0, 16000)
    value = lufs(sine)
    assert np.isfinite(value)
    assert -20.0 < value < -2.0
    assert value == pytest.approx(sine.lufs, abs=0.2)

    short = _sine(0.25, 0.1, 8000)
    assert lufs(short) == pytest.approx(short.rms_db, abs=1e-6)
    assert lufs(AudioBuffer.silence(0.1, sr=8000)) == pytest.approx(SILENCE_DB, abs=0.1)

    # Long digital silence falls back without inf/nan.
    silent_long = AudioBuffer.silence(1.0, sr=8000)
    silent_value = lufs(silent_long)
    assert np.isfinite(silent_value)
    assert silent_value == pytest.approx(silent_long.rms_db, abs=0.1)


def test_true_peak_db():
    sine = _sine(0.5, 0.5, sr=48000, freq=997.0)
    tp = true_peak_db(sine)
    assert tp >= sine.peak_db - 1e-6
    assert tp == pytest.approx(-6.0206, abs=0.3)
    assert true_peak_db(AudioBuffer.silence(0.2, sr=8000)) == pytest.approx(SILENCE_DB, abs=0.1)
    assert true_peak_db(sine, oversample=1) == pytest.approx(sine.peak_db, abs=1e-4)
    with pytest.raises(ValueError):
        true_peak_db(sine, oversample=0)
    with pytest.raises(ValueError):
        true_peak_db(sine, oversample=2.5)  # type: ignore[arg-type]


def test_limit_peak_reduces_gain_without_clipping_shape():
    loud = _sine(1.5, 0.25, sr=8000)
    original = loud.data.copy()
    limited = limit_peak(loud, ceiling_db=-1.0)
    ceiling_lin = 10 ** (-1.0 / 20.0)
    assert limited.peak <= ceiling_lin + 1e-6
    assert limited.peak_db == pytest.approx(-1.0, abs=0.02)
    assert limited.frames == loud.frames and limited.sample_rate == loud.sample_rate
    # Pure broadband scaling preserves waveform shape (no clipping distortion).
    assert np.allclose(limited.data * (loud.peak / ceiling_lin), loud.data, atol=1e-4)
    assert np.array_equal(loud.data, original)

    quiet = _sine(0.25, 0.25, sr=8000)
    untouched = limit_peak(quiet, ceiling_db=-1.0)
    assert untouched is not quiet
    assert np.array_equal(untouched.data, quiet.data)
    assert np.allclose(limit_peak(AudioBuffer.silence(0.1, sr=8000)).data, 0.0)


def test_normalize_loudness_hits_target_and_handles_silence():
    sine = _sine(0.2, 1.0, 16000)
    original = sine.data.copy()
    normalized = normalize_loudness(sine, target_lufs=-14.0)
    assert lufs(normalized) == pytest.approx(-14.0, abs=0.15)
    assert np.array_equal(sine.data, original)

    silent = AudioBuffer.silence(1.0, sr=8000)
    out = normalize_loudness(silent, target_lufs=-14.0)
    assert out is not silent
    assert np.allclose(out.data, 0.0)

    short = _sine(0.3, 0.1, sr=8000)
    short_norm = normalize_loudness(short, target_lufs=-18.0)
    assert lufs(short_norm) == pytest.approx(-18.0, abs=0.1)


def test_master_chain_and_analysis():
    sine = _sine(0.8, 1.0, 16000)
    mastered = master(sine, target_lufs=-14.0, ceiling_db=-1.0)
    assert lufs(mastered) == pytest.approx(-14.0, abs=0.15)
    assert mastered.peak_db <= -1.0 + 1e-3

    # Loud target forces the limiter to act.
    loud_target = master(sine, target_lufs=0.0, ceiling_db=-1.0)
    assert loud_target.peak_db <= -1.0 + 1e-3
    assert loud_target.peak_db == pytest.approx(-1.0, abs=0.02)
    assert lufs(loud_target) < 0.0

    report = analyze_master(mastered)
    assert set(report) == {
        "lufs",
        "peak_db",
        "true_peak_db",
        "rms_db",
        "duration",
        "channels",
        "sample_rate",
        "clipping",
    }
    assert report["lufs"] == pytest.approx(-14.0, abs=0.15)
    assert report["peak_db"] == pytest.approx(mastered.peak_db)
    assert report["true_peak_db"] >= report["peak_db"] - 1e-6
    assert report["duration"] == pytest.approx(1.0)
    assert report["channels"] == 1 and report["sample_rate"] == 16000
    assert report["clipping"] is False

    clipping = AudioBuffer(np.full((1, 800), 1.5, dtype=np.float32), 8000)
    clip_report = analyze_master(clipping)
    assert clip_report["clipping"] is True
    assert clip_report["peak_db"] == pytest.approx(20 * np.log10(1.5), abs=0.01)
    assert clip_report["rms_db"] == pytest.approx(20 * np.log10(1.5), abs=0.01)
    assert np.isfinite(clip_report["lufs"])
