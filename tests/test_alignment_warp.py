"""Tests for warp targets, audio warping, backends and correction plans."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from toikhoi_kit.core import AudioBuffer
from toikhoi_kit.vocal.alignment.backends import (
    BackendUnavailableError,
    RubberBandBackend,
    TimeStretchBackend,
)
from toikhoi_kit.vocal.alignment.correction import (
    apply_affine_correction,
    apply_correction_plan,
    apply_local_correction,
    calculate_global_shift,
    calculate_stretch_ratio,
)
from toikhoi_kit.vocal.alignment.quality import compare_pitch_contours
from toikhoi_kit.vocal.alignment.warp import (
    WarpPoint,
    apply_global_stretch,
    apply_warp,
    build_time_map,
    local_stretch_ratios,
    optimize_warp_targets,
    validate_warp_points,
)

SR = 16000


def _sine(freq: float = 220.0, seconds: float = 0.6, channels: int = 1) -> AudioBuffer:
    t = np.arange(round(seconds * SR), dtype=np.float64) / SR
    wave = (0.4 * np.sin(2.0 * np.pi * freq * t)).astype(np.float32)
    if channels == 2:
        data = np.vstack([wave, 0.8 * wave])
    else:
        data = wave[np.newaxis, :]
    return AudioBuffer(data, SR)


def test_warp_point_validation_and_local_ratios():
    point = WarpPoint(0, 10)
    assert point.to_dict() == {"source_sample": 0, "target_sample": 10, "confidence": 1.0}
    points = [WarpPoint(0, 0), WarpPoint(100, 90), WarpPoint(200, 200)]
    assert validate_warp_points(points) == points
    assert local_stretch_ratios(points) == pytest.approx([0.9, 1.1])
    assert local_stretch_ratios([WarpPoint(0, 0), WarpPoint(100, 150)]) == pytest.approx([1.5])
    with pytest.raises(ValueError):
        validate_warp_points([WarpPoint(0, 0)])
    with pytest.raises(ValueError):
        validate_warp_points([WarpPoint(10, 0), WarpPoint(0, 10)])
    with pytest.raises(ValueError):
        validate_warp_points([WarpPoint(0, 0), WarpPoint(10, 10), WarpPoint(20, 15)])
    with pytest.raises(ValueError):
        validate_warp_points([WarpPoint(0, 0), WarpPoint(100, 115)])
    with pytest.raises(ValueError):
        local_stretch_ratios([WarpPoint(0, 0)], min_ratio=1.1, max_ratio=1.0)


def test_time_map_interpolates_and_extrapolates():
    points = [WarpPoint(0, 0), WarpPoint(100, 110), WarpPoint(200, 220)]
    mapped = build_time_map(points, np.array([-10.0, 0.0, 50.0, 200.0, 250.0]))
    assert mapped == pytest.approx([-11.0, 0.0, 55.0, 220.0, 275.0])


def test_optimize_warp_targets_constraints_and_determinism():
    source = np.array([0.0, 100.0, 200.0, 300.0])
    desired = np.array([0.0, 130.0, 140.0, 300.0])
    weights = np.ones_like(source)
    first = optimize_warp_targets(source, desired, weights, pinned_endpoints=True)
    second = optimize_warp_targets(source, desired, weights, pinned_endpoints=True)
    assert np.allclose(first, second)
    assert first[0] == pytest.approx(0.0)
    assert first[-1] == pytest.approx(300.0)
    ratios = np.diff(first) / np.diff(source)
    assert np.all(ratios >= 0.9 - 1e-6)
    assert np.all(ratios <= 1.1 + 1e-6)
    assert np.all(np.diff(first) > 0)
    # Desired endpoints outside the allowed span are rejected.
    with pytest.raises(ValueError):
        optimize_warp_targets(source, [0.0, 100.0, 200.0, 400.0], weights, pinned_endpoints=True)
    with pytest.raises(ValueError):
        optimize_warp_targets([0.0], [0.0], [1.0])
    with pytest.raises(ValueError):
        optimize_warp_targets([0.0, 0.0], [0.0, 1.0], [1.0, 1.0])
    with pytest.raises(ValueError):
        optimize_warp_targets(source, desired, [-1.0, 1.0, 1.0, 1.0])


def test_global_stretch_noop_silence_and_stereo_shape():
    audio = _sine(channels=2)
    noop = apply_global_stretch(audio, 1.00001)
    assert np.array_equal(noop.data, audio.data)
    stretched = apply_global_stretch(audio, 1.05, preserve_pitch=True)
    assert stretched.frames == round(audio.frames * 1.05)
    assert stretched.channels == 2
    assert stretched.sample_rate == SR
    assert stretched.data.dtype == np.float32
    silent = AudioBuffer.silence(0.4, sr=SR, channels=2)
    silent_out = apply_global_stretch(silent, 1.2)
    assert silent_out.frames == round(silent.frames * 1.2)
    assert float(np.max(np.abs(silent_out.data))) == 0.0
    tiny = AudioBuffer(np.zeros((1, 8), dtype=np.float32), SR)
    assert apply_global_stretch(tiny, 1.5).frames == 12
    with pytest.raises(ValueError):
        apply_global_stretch(audio, 0.0)


def test_global_stretch_preserves_pitch_and_non_preserve_changes_it():
    audio = _sine(220.0, seconds=0.6)
    preserved = apply_global_stretch(audio, 1.08, preserve_pitch=True)
    pitch = compare_pitch_contours(audio, preserved)
    assert pitch["voiced_frames"] > 5
    assert pitch["median_cents"] is not None
    assert pitch["median_cents"] < 10.0
    shifted = apply_global_stretch(audio, 1.08, preserve_pitch=False)
    shifted_pitch = compare_pitch_contours(audio, shifted)
    assert shifted_pitch["median_cents"] is not None
    assert shifted_pitch["median_cents"] > 80.0


def test_apply_warp_piecewise_and_identity():
    audio = _sine(220.0, seconds=0.6)
    identity = [WarpPoint(0, 0), WarpPoint(audio.frames, audio.frames)]
    assert np.array_equal(apply_warp(audio, identity).data, audio.data)
    frames = audio.frames
    mid = frames // 2
    points = [
        WarpPoint(0, 0),
        WarpPoint(mid, round(mid * 1.04)),
        WarpPoint(frames, frames),
    ]
    warped = apply_warp(audio, points, preserve_pitch=True)
    assert warped.frames == frames
    assert warped.channels == 1
    assert np.all(np.isfinite(warped.data))
    assert warped.peak > 0.1
    # Boundary crossfade avoids a hard discontinuity in the middle.
    boundary = round(mid * 1.04)
    assert not np.any(np.isnan(warped.data))
    jump = abs(float(warped.data[0, boundary] - warped.data[0, boundary - 1]))
    local = np.abs(np.diff(warped.data[0, max(0, boundary - 240) : boundary + 240]))
    assert jump < 8.0 * max(float(np.percentile(local, 95)), 1e-5)


def test_rubberband_backend_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr("shutil.which", lambda name: None)
    backend = RubberBandBackend()
    assert not backend.available()
    with pytest.raises(BackendUnavailableError, match="not installed"):
        backend.stretch(tmp_path / "in.wav", tmp_path / "out.wav", 1.1)
    with pytest.raises(BackendUnavailableError, match="not installed"):
        backend.warp(
            tmp_path / "in.wav",
            tmp_path / "out.wav",
            [WarpPoint(0, 0), WarpPoint(100, 110)],
        )
    assert isinstance(backend, TimeStretchBackend)


def test_rubberband_backend_commands_are_mockable(monkeypatch, tmp_path):
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/rubberband")
    calls: list[list[str]] = []
    map_contents: list[str] = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if "--time-map" in args:
            map_path = args[args.index("--time-map") + 1]
            map_contents.append(Path(map_path).read_text(encoding="utf-8"))
        assert kwargs["check"] is True
        assert kwargs["capture_output"] is True
        assert kwargs["timeout"] == 30.0
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr("subprocess.run", fake_run)
    backend = RubberBandBackend(timeout=30.0)
    assert backend.available()
    src = tmp_path / "in.wav"
    dst = tmp_path / "out.wav"
    assert backend.stretch(src, dst, 1.25) == dst
    assert calls[0] == ["/usr/bin/rubberband", "--time", "1.25", str(src), str(dst)]
    points = [WarpPoint(0, 0), WarpPoint(100, 110), WarpPoint(200, 220)]
    assert backend.warp(src, dst, points) == dst
    assert calls[1][0:2] == ["/usr/bin/rubberband", "--time-map"]
    assert calls[1][-2:] == [str(src), str(dst)]
    assert map_contents[0] == "0 0\n100 110\n200 220\n"
    with pytest.raises(ValueError):
        backend.stretch(src, dst, 0.0)
    with pytest.raises(ValueError):
        backend.warp(src, dst, [WarpPoint(0, 0)])


def test_global_shift_and_stretch_ratio_estimates():
    matches = [
        {"target_time_sec": 1.05, "original_time_sec": 1.0},
        SimpleNamespace(target_time_sec=2.06, original_time_sec=2.0),
        {"target_time_sec": 3.04, "original_time_sec": 3.0},
    ]
    assert calculate_global_shift(matches) == pytest.approx(0.05, abs=1e-9)
    assert calculate_global_shift(matches, strength=0.5) == pytest.approx(0.025, abs=1e-9)
    assert calculate_global_shift(matches, max_shift_ms=10.0) == pytest.approx(0.01)
    with pytest.raises(ValueError):
        calculate_global_shift([])
    slope, intercept = calculate_stretch_ratio([1.0, 2.0, 3.0], [1.05, 2.05, 3.05])
    assert slope == pytest.approx(1.0)
    assert intercept == pytest.approx(0.05)
    with pytest.raises(ValueError):
        calculate_stretch_ratio([1.0], [1.0])
    with pytest.raises(ValueError):
        calculate_stretch_ratio([1.0, 2.0], [1.0])


def test_affine_correction_meta_and_clamping():
    audio = _sine(220.0, seconds=0.5)
    corrected, meta = apply_affine_correction(audio, time_scale=1.4, shift_sec=0.04, strength=0.5)
    assert meta["requested_scale"] == pytest.approx(1.2)
    assert meta["applied_scale"] == pytest.approx(1.1)
    assert meta["clamped_scale"] is True
    assert meta["applied_shift_sec"] == pytest.approx(0.02)
    assert meta["shift_applied"] is False
    assert corrected.frames == round(audio.frames * 1.1)
    pitch = compare_pitch_contours(audio, corrected)
    assert pitch["median_cents"] is not None
    assert pitch["median_cents"] < 10.0
    no_shift, meta_no_shift = apply_affine_correction(audio, time_scale=1.0, strength=0.65)
    assert meta_no_shift["applied_scale"] == pytest.approx(1.0)
    assert no_shift.frames == audio.frames


def test_local_correction_pinned_duration_deadband_and_confidence():
    audio = _sine(220.0, seconds=0.8)
    times = np.array([0.2, 0.4, 0.6])
    targets = times + np.array([0.005, 0.05, 0.03])
    corrected, meta = apply_local_correction(
        audio,
        times,
        targets,
        strength=0.65,
        confidence=[1.0, 1.0, 0.5],
        deadband_ms=20.0,
        max_local_shift_ms=80.0,
        smoothness=0.0,
    )
    assert corrected.frames == audio.frames
    points = [WarpPoint(**p) for p in meta["warp_points"]]
    validate_warp_points(points, min_ratio=0.9, max_ratio=1.1)
    assert points[0] == WarpPoint(0, 0, 1.0)
    assert points[-1].source_sample == audio.frames
    assert points[-1].target_sample == audio.frames
    assert all(0.9 - 1e-9 <= r <= 1.1 + 1e-9 for r in meta["local_ratios"])
    # All errors inside the deadband leave the audio unchanged.
    identity, identity_meta = apply_local_correction(
        audio,
        times,
        times + 0.005,
        strength=0.65,
        deadband_ms=20.0,
    )
    assert np.array_equal(identity.data, audio.data)
    assert identity_meta["anchors"] == 5
    assert all(p["source_sample"] == p["target_sample"] for p in identity_meta["warp_points"])
    # Clipping is respected.
    clipped, clipped_meta = apply_local_correction(
        audio,
        [0.4],
        [0.6],
        strength=1.0,
        deadband_ms=0.0,
        max_local_shift_ms=40.0,
        min_distance_sec=0.05,
    )
    assert clipped.frames == audio.frames
    assert clipped_meta["anchors"] == 3
    shifted_point = WarpPoint(**clipped_meta["warp_points"][1])
    shift_samples = shifted_point.target_sample - shifted_point.source_sample
    assert shift_samples <= round(0.04 * SR) + 2
    empty, empty_meta = apply_local_correction(audio, [], [])
    assert np.array_equal(empty.data, audio.data)
    assert empty_meta["anchors"] == 2


def test_correction_plan_modes():
    audio = _sine(220.0, seconds=0.5)
    same, shift_meta = apply_correction_plan(audio, {"kind": "SHIFT_REGION", "shift_sec": 0.03})
    assert np.array_equal(same.data, audio.data)
    assert shift_meta["applied_shift_sec"] == pytest.approx(0.03)
    stretched, stretch_meta = apply_correction_plan(
        audio, {"kind": "GLOBAL_STRETCH", "stretch_ratio": 1.05}
    )
    assert stretch_meta["applied_scale"] == pytest.approx(1.05)
    assert stretched.frames == round(audio.frames * 1.05)
    local, local_meta = apply_correction_plan(
        audio,
        {
            "kind": "LOCAL_WARP",
            "original_times": [0.25],
            "target_times": [0.3],
            "deadband_ms": 0.0,
        },
    )
    assert local.frames == audio.frames
    assert local_meta["anchors"] == 3
    explicit, explicit_meta = apply_correction_plan(
        audio,
        {
            "kind": "LOCAL_WARP",
            "warp_points": [
                {"source_sample": 0, "target_sample": 0},
                {"source_sample": audio.frames, "target_sample": audio.frames},
            ],
        },
    )
    assert np.array_equal(explicit.data, audio.data)
    assert explicit_meta["anchors"] == 2
    with pytest.raises(ValueError):
        apply_correction_plan(audio, {"kind": "unknown"})
