"""Tests for corrected-audio quality metrics and validation."""

from __future__ import annotations

import numpy as np
import pytest

from toikhoi_kit.core import AudioBuffer
from toikhoi_kit.vocal.alignment.correction import apply_global_stretch
from toikhoi_kit.vocal.alignment.quality import (
    check_clipping,
    check_duration,
    compare_pitch_contours,
    compare_timing_before_after,
    detect_boundary_click,
    detect_boundary_clicks,
    pitch_error_cents,
    validate_corrected_audio,
)

SR = 16000


def _sine(freq: float = 220.0, seconds: float = 0.7, amp: float = 0.4) -> AudioBuffer:
    t = np.arange(round(seconds * SR), dtype=np.float64) / SR
    wave = (amp * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)
    return AudioBuffer(wave[np.newaxis, :], SR)


def test_pitch_error_cents_same_octave_and_invalid():
    assert float(pitch_error_cents(220.0, 220.0)) == pytest.approx(0.0, abs=1e-9)
    assert float(pitch_error_cents(220.0, 440.0)) == pytest.approx(1200.0, abs=1e-6)
    assert float(pitch_error_cents(440.0, 220.0)) == pytest.approx(-1200.0, abs=1e-6)
    errors = pitch_error_cents([220.0, 0.0, np.nan], [220.0, 440.0, 440.0])
    assert errors.shape == (3,)
    assert errors[0] == pytest.approx(0.0)
    assert np.isnan(errors[1]) and np.isnan(errors[2])


def test_compare_pitch_contours_arrays_and_warp_map():
    original = np.full(20, 220.0)
    same = compare_pitch_contours(original, original)
    assert same["voiced_frames"] == 20
    assert same["median_cents"] == pytest.approx(0.0)
    octave = compare_pitch_contours(original, original * 2.0)
    assert octave["median_cents"] == pytest.approx(1200.0, abs=1e-6)
    partial = compare_pitch_contours(original, np.full(20, np.nan))
    assert partial["voiced_frames"] == 0
    assert partial["median_cents"] is None
    masked = compare_pitch_contours(original, np.where(np.arange(20) == 3, np.nan, 220.0))
    assert masked["voiced_frames"] == 19
    warped = compare_pitch_contours(
        original,
        np.full(40, 220.0),
        warp_map=(np.array([0.0, 19.0]), np.array([0.0, 38.0])),
    )
    assert warped["voiced_frames"] == 20
    assert warped["median_cents"] == pytest.approx(0.0)
    # A controlled warp that lands half the original on an octave-up section fails.
    wrong = np.full(40, 220.0)
    wrong[20:] = 440.0
    mapped = np.r_[np.arange(10), np.arange(20, 30)]
    bad = compare_pitch_contours(original, wrong, warp_map=mapped)
    assert bad["median_cents"] > 500.0


def test_boundary_click_detects_step_not_smooth_tone():
    t = np.arange(SR, dtype=np.float64) / SR
    smooth = (0.4 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)
    boundary = 5000
    assert not detect_boundary_click(smooth, boundary)
    step = smooth.copy()
    step[boundary:] += 0.5
    assert detect_boundary_click(step, boundary)
    # Out-of-range boundaries and tiny signals are not clicks.
    assert not detect_boundary_click(step, 0)
    assert not detect_boundary_click(step, step.size)
    assert not detect_boundary_click(np.zeros(100, dtype=np.float32), 50)
    with pytest.raises(ValueError):
        detect_boundary_click(smooth, boundary, window_samples=0)
    with pytest.raises(ValueError):
        detect_boundary_click(smooth, boundary, threshold_ratio=0.0)


def test_detect_boundary_clicks_audio_buffer_and_channels():
    t = np.arange(SR, dtype=np.float64) / SR
    left = (0.3 * np.sin(2.0 * np.pi * 180.0 * t)).astype(np.float32)
    right = left.copy()
    step = 4000
    right[step:] += 0.4
    stereo = AudioBuffer(np.vstack([left, right]), SR)
    assert detect_boundary_clicks(stereo, [100, step, 8000]) == [step]
    assert detect_boundary_clicks(left, [100, 8000]) == []
    # 1D np arrays work too and return the original boundary values.
    mono_step = right.copy()
    assert detect_boundary_clicks(mono_step, [step, 200.0]) == [step]


def test_check_clipping_counts_and_threshold():
    data = np.zeros((2, 100), dtype=np.float32)
    data[0, 10] = 1.0
    data[1, 20] = -1.2
    data[1, 30] = 0.5
    assert check_clipping(AudioBuffer(data, SR)) == 2
    assert check_clipping(data, threshold=1.5) == 0
    assert check_clipping(np.array([0.9995], dtype=np.float32)) == 1
    with pytest.raises(ValueError):
        check_clipping(data, threshold=0.0)


def test_check_duration_metrics_and_tolerance():
    audio = _sine(seconds=0.25)
    exact = check_duration(audio, audio.frames)
    assert exact["passed"] is True
    assert exact["difference_samples"] == 0
    short = check_duration(audio, audio.frames + 5, tolerance_samples=10)
    assert short["passed"] is True
    assert short["difference_samples"] == -5
    failed = check_duration(audio, audio.frames + 5)
    assert failed["passed"] is False
    assert check_duration(np.zeros((2, 50)), 50)["passed"] is True
    assert check_duration(np.zeros(30), 30)["passed"] is True
    assert check_duration(40, 40)["passed"] is True


def test_compare_timing_before_after_reports_and_errors():
    better = compare_timing_before_after(
        {"median_absolute_ms": 40.0, "p95_absolute_ms": 80.0},
        {"median_absolute_ms": 10.0, "p95_absolute_ms": 25.0},
    )
    assert better["before"] == pytest.approx(40.0)
    assert better["after"] == pytest.approx(10.0)
    assert better["improvement"] == pytest.approx(0.75)
    assert better["improvement_p95"] == pytest.approx(1.0 - 25.0 / 80.0)
    assert better["passed"] is True
    worse = compare_timing_before_after([10.0, 12.0, 14.0], [20.0, 22.0, 24.0])
    assert worse["improvement"] < 0.0
    assert worse["passed"] is False
    same_zero = compare_timing_before_after([0.0, 0.0], {"median_absolute_ms": 0.0})
    assert same_zero["passed"] is True
    zero_to_bad = compare_timing_before_after([0.0], [15.0])
    assert zero_to_bad["passed"] is False
    with pytest.raises(ValueError):
        compare_timing_before_after({"median_absolute_ms": 10.0}, {})
    with pytest.raises(ValueError):
        compare_timing_before_after([10.0], {"median_absolute_ms": 10.0}, min_improvement=-0.5)


def test_validate_corrected_audio_passes_preserved_pitch_and_timing():
    original = _sine(220.0, seconds=0.7)
    corrected = apply_global_stretch(original, 1.05, preserve_pitch=True)
    result = validate_corrected_audio(
        original,
        corrected,
        boundaries=[1000, 5000],
        expected_samples=round(original.frames * 1.05),
        max_pitch_cents=10.0,
        min_stretch_ratio=0.9,
        max_stretch_ratio=1.1,
        timing_before={"median_absolute_ms": 35.0, "p95_absolute_ms": 70.0},
        timing_after={"median_absolute_ms": 8.0, "p95_absolute_ms": 20.0},
    )
    assert result["passed"] is True, result
    metrics = result["metrics"]
    assert metrics["clipping_samples"] == 0
    assert metrics["boundary_clicks"] == []
    assert metrics["duration_passed"] is True
    assert metrics["stretch_passed"] is True
    assert metrics["pitch_checked"] is True
    assert metrics["pitch_voiced_frames"] > 5
    assert metrics["pitch_median_cents"] is not None
    assert metrics["pitch_median_cents"] < 10.0
    assert metrics["timing_passed"] is True
    assert result["passed"] is True


def test_validate_corrected_audio_fails_clicks_clipping_duration_and_pitch():
    original = _sine(220.0, seconds=0.6)
    smooth = original.copy()
    clean = validate_corrected_audio(original, smooth)
    assert clean["passed"] is True

    clipping_data = original.data.copy()
    clipping_data[0, 100] = 1.5
    clipped = AudioBuffer(clipping_data, SR)
    assert validate_corrected_audio(original, clipped)["passed"] is False

    step_data = original.data.copy()
    step_data[:, 4000:] += 0.4
    clicked = AudioBuffer(step_data, SR)
    click_result = validate_corrected_audio(original, clicked, boundaries=[4000])
    assert click_result["passed"] is False
    assert click_result["metrics"]["boundary_clicks"] == [4000]

    duration_result = validate_corrected_audio(
        original, apply_global_stretch(original, 1.05), expected_samples=original.frames
    )
    assert duration_result["passed"] is False
    assert duration_result["metrics"]["duration_passed"] is False

    octave_up = apply_global_stretch(original, 1.06, preserve_pitch=False)
    pitch_result = validate_corrected_audio(
        original,
        octave_up,
        expected_samples=round(original.frames * 1.06),
        min_stretch_ratio=0.9,
        max_stretch_ratio=1.1,
        max_pitch_cents=10.0,
    )
    assert pitch_result["passed"] is False
    assert pitch_result["metrics"]["pitch_passed"] is False

    out_of_bounds = validate_corrected_audio(
        original,
        apply_global_stretch(original, 1.05),
        expected_samples=round(original.frames * 1.05),
        min_stretch_ratio=0.9,
        max_stretch_ratio=1.02,
    )
    assert out_of_bounds["passed"] is False
    assert out_of_bounds["metrics"]["stretch_passed"] is False


def test_validate_silence_passes_without_pitch_frames():
    original = AudioBuffer.silence(0.2, sr=SR, channels=1)
    corrected = AudioBuffer.silence(0.2, sr=SR, channels=1)
    result = validate_corrected_audio(original, corrected)
    assert result["metrics"]["pitch_voiced_frames"] == 0
    assert result["passed"] is True
