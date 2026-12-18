"""Tests for the vocal analyzer using short synthetic audio."""

import json

import numpy as np
import pytest

from toikhoi_kit.core import AudioBuffer
from toikhoi_kit.vocal import SuggestedSection, TimeRegion, VocalAnalyzer, VocalReport


def _tone(freq: float, seconds: float, amplitude: float, sr: int = 16000) -> np.ndarray:
    t = np.arange(round(seconds * sr), dtype=np.float32) / sr
    return (amplitude * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)


def _vocal_like_signal(sr: int = 16000) -> np.ndarray:
    quiet = _tone(440.0, 0.25, 0.15, sr)
    gap = np.zeros(round(0.35 * sr), dtype=np.float32)
    loud = _tone(523.25, 0.6, 0.75, sr)
    return np.concatenate([quiet, gap, loud])


def test_vocal_analyze_synthetic_segments(tmp_path):
    sr = 16000
    signal = _vocal_like_signal(sr)
    path = tmp_path / "vocal_like.wav"
    AudioBuffer(signal[np.newaxis, :], sr).save(path)

    report = VocalAnalyzer.analyze(path, bpm=120, key="C major")
    assert isinstance(report, VocalReport)
    assert report.duration == pytest.approx(1.2, abs=0.03)
    assert report.sample_rate == 22050
    assert report.bpm == 120
    assert report.key == "C major"

    contour = report.pitch_contour
    assert len(contour.time) == len(contour.hz) == len(contour.midi) == len(contour.voiced)
    assert int(np.sum(contour.voiced)) > 5
    voiced_hz = contour.hz[contour.voiced]
    assert np.all((voiced_hz > 350) & (voiced_hz < 650))
    assert np.all(np.isfinite(contour.midi[contour.voiced]))

    curve = report.energy_curve
    assert len(curve.time) == len(curve.rms_db) == len(contour.time)
    assert float(np.max(curve.rms_db)) > -12.0

    assert len(report.phrases) >= 2
    assert all(isinstance(r, TimeRegion) for r in report.phrases)
    assert any(
        r.start <= 0.35 and r.end >= 0.5 for r in report.silence_regions
    )
    assert report.high_intensity_regions
    loud_region = max(report.high_intensity_regions, key=lambda r: r.end - r.start)
    assert loud_region.start >= 0.45  # the loud second note, not the quiet one
    assert report.suggested_sections
    assert all(isinstance(s, SuggestedSection) for s in report.suggested_sections)
    assert report.suggested_sections[0].suggestion

    data = report.to_dict()
    encoded = json.dumps(data, allow_nan=False)
    assert encoded
    assert {"duration", "pitch_contour", "energy_curve", "phrases"} <= set(data)
    assert len(data["energy_curve"]["time"]) == len(curve.time)


def test_vocal_analyze_accepts_audiobuffer():
    sr = 8000
    signal = _tone(300.0, 0.5, 0.5, sr)
    report = VocalAnalyzer.analyze(AudioBuffer(signal[np.newaxis, :], sr), sr=8000)
    assert report.duration == pytest.approx(0.5, abs=0.02)
    assert report.sample_rate == 8000
    assert len(report.phrases) >= 1
    assert report.bpm is None and report.key is None


def test_vocal_analyze_silence_and_short_buffers():
    silent = AudioBuffer.silence(0.5, sr=16000, channels=1)
    report = VocalAnalyzer.analyze(silent)
    assert report.duration == pytest.approx(0.5, abs=0.02)
    assert report.phrases == []
    assert report.breath_regions == []
    assert report.silence_regions == []
    assert report.high_intensity_regions == []
    assert report.suggested_sections == []
    assert len(report.pitch_contour.time) == 0
    assert len(report.energy_curve.time) == 0
    json.dumps(report.to_dict(), allow_nan=False)

    short = AudioBuffer(_tone(440.0, 0.05, 0.5, 16000)[np.newaxis, :], 16000)
    short_report = VocalAnalyzer.analyze(short)
    assert short_report.phrases == []
    assert short_report.suggested_sections == []


def test_vocal_analyze_noise_breath_and_non_tonal():
    noise = AudioBuffer.noise(0.6, sr=8000, channels=1, seed=3)
    report = VocalAnalyzer.analyze(noise)
    assert report.duration == pytest.approx(0.6, abs=0.03)
    assert report.phrases
    assert report.breath_regions, "white noise should register as breath-like flatness"
    assert report.high_intensity_regions == []  # no voiced pitch in noise
    assert report.suggested_sections  # falls back to the loudest active phrase
    json.dumps(report.to_dict(), allow_nan=False)
