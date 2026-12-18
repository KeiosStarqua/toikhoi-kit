"""Analysis layer tests using short synthetic audio."""

import os

# Keep numba's one-time JIT compile of librosa's beat tracker fast in tests.
os.environ.setdefault("NUMBA_OPT", "0")

import numpy as np
import pytest

from toikhoi_kit import analysis
from toikhoi_kit.core import AudioBuffer


def _clicks(sr=16_000, times=(0.25, 0.75, 1.25, 1.75), seconds=2.0):
    data = np.zeros(round(sr * seconds), dtype=np.float32)
    length = int(0.04 * sr)
    burst_t = np.arange(length, dtype=np.float32) / sr
    burst = 0.7 * np.sin(2 * np.pi * 1000 * burst_t) * np.exp(-burst_t / 0.008)
    for t0 in times:
        start = round(t0 * sr)
        data[start : start + length] += burst.astype(np.float32)
    return AudioBuffer(data, sr)


def _triad(freqs, sr=16_000, seconds=1.0, amp=0.4):
    t = np.arange(round(sr * seconds), dtype=np.float32) / sr
    signal = sum(np.sin(2 * np.pi * f * t) for f in freqs) / len(freqs) * amp
    return AudioBuffer(signal.astype(np.float32), sr)


def test_onset_times():
    clicks = _clicks(times=(0.2, 0.5, 0.8), seconds=1.0)
    times = analysis.onset_times(clicks, sensitivity=0.5)
    assert isinstance(times, np.ndarray)
    assert times.ndim == 1 and times.size >= 3
    for target in (0.2, 0.5, 0.8):
        assert np.min(np.abs(times - target)) < 0.05

    high = analysis.onset_times(clicks, sensitivity=0.9)
    low = analysis.onset_times(clicks, sensitivity=0.1)
    assert high.size >= low.size >= 3
    short = AudioBuffer.silence(0.05, sr=8000)
    assert analysis.onset_times(short).size == 0
    assert analysis.onset_times(AudioBuffer.silence(0.5, sr=8000)).size == 0
    with pytest.raises(ValueError):
        analysis.onset_times(clicks, sensitivity=1.5)
    with pytest.raises(ValueError):
        analysis.onset_times("not audio")


def test_energy_curve_and_spectral_features():
    sr = 16_000
    t = np.arange(sr, dtype=np.float32) / sr
    low = AudioBuffer((0.5 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), sr)
    high = AudioBuffer((0.5 * np.sin(2 * np.pi * 3520 * t)).astype(np.float32), sr)

    curve = analysis.energy_curve(low, hop_length=512)
    assert curve.times.shape == curve.rms_db.shape
    assert curve.times.size > 10
    assert np.all(np.diff(curve.times) > 0)
    assert np.mean(curve.rms_db) == pytest.approx(-9.03, abs=1.0)
    times, rms_db = curve
    assert times.shape == curve.times.shape and rms_db.shape == curve.rms_db.shape
    assert np.mean(analysis.energy_curve(high).rms_db) == pytest.approx(-9.03, abs=1.0)
    assert np.all(analysis.energy_curve(AudioBuffer.silence(0.2, sr=sr)).rms_db <= -120.0)
    assert analysis.energy_curve(AudioBuffer.silence(0.02, sr=8000)).times.size >= 1
    with pytest.raises(ValueError):
        analysis.energy_curve(low, hop_length=0)

    low_centroid = analysis.spectral_centroid(low)
    high_centroid = analysis.spectral_centroid(high)
    assert low_centroid.times.shape == low_centroid.values.shape
    assert low_centroid.values.size > 5
    assert low_centroid.values.mean() == pytest.approx(220.0, abs=30.0)
    assert high_centroid.values.mean() == pytest.approx(3520.0, abs=100.0)
    assert high_centroid.values.mean() > low_centroid.values.mean() * 5
    ctimes, cvals = high_centroid
    assert ctimes.shape == cvals.shape

    tone_flatness = analysis.spectral_flatness(low)
    noise = AudioBuffer.noise(1.0, sr=sr, seed=0)
    noise_flatness = analysis.spectral_flatness(noise)
    assert tone_flatness.values.size == tone_flatness.times.size
    assert noise_flatness.values.mean() > 0.3
    assert tone_flatness.values.mean() < 0.05
    assert noise_flatness.values.mean() > tone_flatness.values.mean() * 10

    short = AudioBuffer.silence(0.05, sr=8000)
    assert analysis.spectral_centroid(short).values.size == 0
    assert analysis.spectral_flatness(short).values.size == 0
    assert analysis.spectral_centroid(AudioBuffer.silence(0.5, sr=8000)).values.size == 0
    with pytest.raises(ValueError):
        analysis.spectral_centroid(low, hop_length=-1)


def test_estimate_key_uses_flat_names_and_handles_silence():
    # C major: C4 E4 G4
    cmaj = _triad([261.63, 329.63, 392.0])
    # A minor: A3 C4 E4
    amin = _triad([220.0, 261.63, 329.63])
    # Db major: Db4 F4 Ab4
    dbmaj = _triad([277.18, 349.23, 415.30])
    assert analysis.estimate_key(cmaj) == "C major"
    assert analysis.estimate_key(amin) == "A minor"
    assert analysis.estimate_key(dbmaj) == "Db major"

    assert analysis.estimate_key(AudioBuffer.silence(0.5, sr=16_000)) == "C major"
    assert analysis.estimate_key(AudioBuffer.silence(0.05, sr=16_000)) == "C major"
    with pytest.raises(ValueError):
        analysis.estimate_key(123)


def test_tempo_tracks_click_track_and_short_defaults():
    clicks = _clicks()
    result = analysis.tempo(clicks, start_bpm=120.0)
    assert isinstance(result, analysis.TempoResult)
    assert result.bpm == pytest.approx(120.0, abs=5.0)
    assert result.beat_times.ndim == 1
    assert result.beat_times.size >= 2
    intervals = np.diff(np.sort(result.beat_times))
    assert np.median(intervals) == pytest.approx(0.5, abs=0.08)

    silent = analysis.tempo(AudioBuffer.silence(0.05, sr=8000))
    assert silent.bpm == 0.0 and silent.beat_times.size == 0
    zero = analysis.tempo(AudioBuffer.silence(0.5, sr=8000))
    assert zero.bpm == 0.0 and zero.beat_times.size == 0
    with pytest.raises(ValueError):
        analysis.tempo(clicks, start_bpm=0.0)
    with pytest.raises(ValueError):
        analysis.tempo("not audio")


def test_analyze_report():
    clicks = _clicks(seconds=2.0)
    original = clicks.data.copy()
    report = analysis.analyze(clicks)
    expected_keys = {
        "duration",
        "sample_rate",
        "channels",
        "peak_db",
        "rms_db",
        "lufs",
        "tempo",
        "beat_times",
        "onsets",
        "key",
        "centroid_mean",
    }
    assert set(report) == expected_keys
    assert report["duration"] == pytest.approx(2.0)
    assert report["sample_rate"] == 16_000
    assert report["channels"] == 1
    assert isinstance(report["peak_db"], float)
    assert isinstance(report["rms_db"], float)
    assert isinstance(report["lufs"], float)
    assert isinstance(report["tempo"], float) and report["tempo"] > 0
    assert isinstance(report["beat_times"], list) and report["beat_times"]
    assert isinstance(report["onsets"], list) and len(report["onsets"]) >= 4
    assert isinstance(report["key"], str) and " " in report["key"]
    assert isinstance(report["centroid_mean"], float) and report["centroid_mean"] > 0
    assert np.array_equal(clicks.data, original)

    silent = analysis.analyze(AudioBuffer.silence(0.05, sr=8000, channels=2))
    assert silent["duration"] == pytest.approx(0.05)
    assert silent["channels"] == 2
    assert silent["tempo"] == 0.0
    assert silent["beat_times"] == [] and silent["onsets"] == []
    assert silent["key"] == "C major"
    assert silent["centroid_mean"] == 0.0
    with pytest.raises(ValueError):
        analysis.analyze("not audio")


def test_waveform_boundary_qc_flags_clicks_and_clipping():
    sr = 16_000
    t = np.arange(sr, dtype=np.float32) / sr
    clean = AudioBuffer((0.4 * np.sin(2 * np.pi * 220 * t))[None, :], sr).edge_fades(10)
    ok = analysis.waveform_report(clean)
    assert ok["boundary_ok"] is True and ok["flags"] == []

    abrupt = AudioBuffer((0.4 * np.sin(2 * np.pi * 220 * t))[None, :], sr)
    report = analysis.waveform_report(abrupt)
    assert report["boundary_ok"] is False
    assert "start_boundary_click_risk" in report["flags"]
    assert "end_boundary_click_risk" in report["flags"]

    clipped = AudioBuffer(np.full((1, 100), 1.2, dtype=np.float32), sr)
    clip_report = analysis.waveform_report(clipped)
    assert "clipping" in clip_report["flags"]

    with pytest.raises(ValueError):
        analysis.waveform_report("not audio")


def test_scan_waveforms_directory(tmp_path):
    sr = 8000
    t = np.arange(4000, dtype=np.float32) / sr
    AudioBuffer((0.3 * np.sin(2 * np.pi * 220 * t))[None, :], sr).edge_fades(20).save(
        tmp_path / "good.wav"
    )
    AudioBuffer((0.3 * np.sin(2 * np.pi * 220 * t))[None, :], sr).save(tmp_path / "bad.wav")
    report = analysis.scan_waveforms([tmp_path])
    assert report["summary"]["files"] == 2
    assert report["summary"]["flagged"] == 1
    assert report["ok"] is False
    good = next(f for f in report["files"] if f["path"].endswith("good.wav"))
    bad = next(f for f in report["files"] if f["path"].endswith("bad.wav"))
    assert good["boundary_ok"] is True
    assert bad["boundary_ok"] is False
