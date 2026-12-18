"""Tests for the vocal beat alignment analysis engine (P1-P4)."""

from __future__ import annotations

import json

import numpy as np
import pytest
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.core import AudioBuffer
from toikhoi_kit.vocal.alignment import (
    analyze_alignment,
    estimate_drift,
    estimate_phase,
    grid_step_seconds,
    grid_times,
    nearest_grid_times,
)

runner = CliRunner()

SR = 24000
BPM = 108


def _note(freq: float, seconds: float = 0.2, sr: int = SR) -> np.ndarray:
    n = np.arange(round(seconds * sr), dtype=np.float64) / sr
    env = np.minimum(1.0, n / 0.008) * np.minimum(1.0, (seconds - n) / 0.02) * np.exp(-n * 8.0)
    wave = (
        0.5 * np.sin(2 * np.pi * freq * n)
        + 0.25 * np.sin(2 * np.pi * 2 * freq * n)
        + 0.15 * np.sin(2 * np.pi * 3 * freq * n)
    )
    return (wave * env).astype(np.float32)


def _vocal_buffer(onset_times: list[float], duration: float, sr: int = SR) -> AudioBuffer:
    y = np.zeros(round(duration * sr), dtype=np.float32)
    for k, t in enumerate(onset_times):
        note = _note(220.0 * (1.0 + 0.2 * (k % 4)), sr=sr)
        i = round(t * sr)
        end = min(y.size, i + note.size)
        if end > i:
            y[i:end] += note[: end - i]
    return AudioBuffer(y[None, :], sr)


def _grid_onsets(count: int = 30, start: float = 0.2, stride: int = 2) -> np.ndarray:
    step = grid_step_seconds(BPM, 16)
    return np.arange(count, dtype=np.float64) * stride * step + start


def test_beat_grid_math_for_108_bpm():
    step = grid_step_seconds(BPM, 16)
    assert step == pytest.approx(60.0 / 108.0 / 4.0)
    assert 4 * step == pytest.approx(60.0 / 108.0)
    assert 16 * step == pytest.approx(4 * 60.0 / 108.0)  # one 4/4 bar
    assert grid_step_seconds(BPM, 8) == pytest.approx(60.0 / 108.0 / 2.0)
    times = grid_times(BPM, 16, 0.05, 1.0)
    assert times[0] == pytest.approx(0.05)
    assert np.allclose(np.diff(times), step)
    assert times[-1] < 1.0
    assert np.allclose(
        nearest_grid_times(np.array([0.05 + 3 * step + 0.01]), BPM, 16, 0.05), [0.05 + 3 * step]
    )
    with pytest.raises(ValueError):
        grid_step_seconds(0, 16)
    with pytest.raises(ValueError):
        grid_step_seconds(BPM, 12)


def test_phase_estimation_recovers_offset_and_downweights_outlier():
    step = grid_step_seconds(BPM, 16)
    true_offset = 0.04
    onsets = _grid_onsets(20) + true_offset
    onsets[7] += 0.05  # one locally late syllable, still within half a step
    confidence = np.ones(20)
    confidence[7] = 0.01
    estimate = estimate_phase(onsets, BPM, 16, confidence=confidence)
    expected = (0.2 + true_offset) % step
    circular_diff = ((estimate.offset_seconds - expected + step / 2) % step) - step / 2
    assert abs(circular_diff) < 0.004
    assert estimate.median_error_ms < 10.0
    assert estimate.inlier_ratio > 0.8
    assert 0.0 < estimate.confidence <= 1.0
    with pytest.raises(ValueError):
        estimate_phase([], BPM, 16)


def test_drift_classification_global_drift_local_and_on_grid():
    step = grid_step_seconds(BPM, 16)
    grid = _grid_onsets(45, start=0.2)
    phase = 0.2 % step

    on_grid = estimate_drift(grid + 0.003, BPM, 16, phase)
    assert on_grid.diagnosis == "on_grid"
    assert on_grid.flags == []

    global_offset = estimate_drift(grid + 0.05, BPM, 16, phase)
    assert global_offset.diagnosis == "global_offset"
    assert global_offset.global_offset_seconds == pytest.approx(0.05, abs=0.003)
    assert global_offset.drift_ms_per_min == pytest.approx(0.0, abs=5.0)

    rate = 0.006  # vocal drifts later: 0.006 s per second = 360 ms/min
    drifting = estimate_drift(grid + rate * grid, BPM, 16, phase)
    assert drifting.diagnosis == "tempo_drift"
    assert drifting.drift_ms_per_min == pytest.approx(rate * 60000.0, rel=0.15)
    assert drifting.time_scale == pytest.approx(1.0 - rate, abs=0.002)

    local = grid + 0.002
    local[10] += 0.05
    local_result = estimate_drift(local, BPM, 16, phase)
    assert local_result.diagnosis == "local_timing_error"
    assert local_result.outlier_indices == [10]
    assert local_result.outlier_times == pytest.approx([local[10]])

    with pytest.raises(ValueError):
        estimate_drift([], BPM, 16, phase)


def test_audio_analysis_reports_phase_and_json():
    step = grid_step_seconds(BPM, 16)
    true_offset = 0.045
    onsets = _grid_onsets(14, start=0.3) + true_offset
    buf = _vocal_buffer(onsets.tolist(), duration=4.5)
    report = analyze_alignment(buf, BPM, subdivision=16)
    assert len(report.onsets) == len(onsets)
    assert report.phase is not None
    expected = (0.3 + true_offset) % step
    circular_diff = ((report.phase.offset_seconds - expected + step / 2) % step) - step / 2
    assert abs(circular_diff) < 0.015
    assert report.phase.median_error_ms < 15.0
    assert report.timing is not None
    assert report.timing.drift.inlier_ratio >= 0.9
    assert report.diagnosis == "global_offset"
    assert report.warnings == []
    data = report.to_dict()
    json.dumps(data, allow_nan=False)
    assert data["grid"]["subdivision"] == 16
    assert len(data["onsets"]) == len(onsets)
    assert len(data["timing"]["matches"]) == len(onsets)


def test_audio_analysis_silence_has_no_onsets():
    report = analyze_alignment(AudioBuffer.silence(1.0, sr=SR, channels=1), BPM)
    assert report.onsets == []
    assert report.phase is None
    assert report.timing is None
    assert report.diagnosis == "insufficient_data"
    assert report.warnings == ["no vocal onsets detected"]
    json.dumps(report.to_dict(), allow_nan=False)


def test_cli_vocal_alignment_commands(tmp_path):
    step = grid_step_seconds(BPM, 16)
    onsets = _grid_onsets(12, start=0.3) + 0.04
    wav = tmp_path / "vocal.wav"
    _vocal_buffer(onsets.tolist(), duration=4.0).save(wav)

    result = runner.invoke(
        app, ["vocal", "alignment", "analyze", str(wav), "--bpm", "108", "--json"]
    )
    assert result.exit_code == 0, result.stdout + result.stderr
    envelope = json.loads(result.stdout)
    assert envelope["command"] == "vocal alignment analyze"
    assert envelope["status"] == "ok"
    expected_phase = (0.3 + 0.04) % step
    assert envelope["data"]["phase"]["offset_seconds"] == pytest.approx(expected_phase, abs=0.015)
    assert len(envelope["data"]["onsets"]) == 12

    result = runner.invoke(
        app, ["vocal", "alignment", "offset", str(wav), "--bpm", "108", "--json"]
    )
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert data["grid_step_seconds"] == pytest.approx(step)
    assert data["offset_seconds"] == pytest.approx(expected_phase, abs=0.015)

    result = runner.invoke(
        app,
        ["vocal", "alignment", "drift", str(wav), "--bpm", "108", "--subdivision", "16", "--json"],
    )
    assert result.exit_code == 0
    data = json.loads(result.stdout)["data"]
    assert data["diagnosis"] in {"on_grid", "global_offset"}
    assert "drift_ms_per_min" in data

    silent = tmp_path / "silent.wav"
    AudioBuffer.silence(0.5, sr=SR, channels=1).save(silent)
    result = runner.invoke(
        app, ["vocal", "alignment", "analyze", str(silent), "--bpm", "108", "--json"]
    )
    assert result.exit_code == 0
    assert json.loads(result.stdout)["data"]["diagnosis"] == "insufficient_data"
    result = runner.invoke(
        app, ["vocal", "alignment", "offset", str(silent), "--bpm", "108", "--json"]
    )
    assert result.exit_code == 1
    result = runner.invoke(
        app, ["vocal", "alignment", "analyze", str(wav), "--bpm", "108", "--subdivision", "12"]
    )
    assert result.exit_code == 2
