"""Timing correction estimates and audio correction application."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from ...core import AudioBuffer
from .warp import (
    WarpPoint,
    _round_targets_to_integers,
    apply_global_stretch,
    apply_warp,
    local_stretch_ratios,
    optimize_warp_targets,
    validate_warp_points,
)


def _finite_float(value: Any, name: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def calculate_global_shift(
    matches: Sequence[Any],
    strength: float = 1.0,
    max_shift_ms: float = 150.0,
) -> float:
    """Return robust global shift in seconds from target/original time pairs."""
    items = list(matches)
    if not items:
        raise ValueError("matches must not be empty")
    strength = _finite_float(strength, "strength")
    max_shift_ms = _finite_float(max_shift_ms, "max_shift_ms")
    if max_shift_ms < 0.0:
        raise ValueError("max_shift_ms must be non-negative")
    errors: list[float] = []
    for match in items:
        if isinstance(match, Mapping):
            target = float(match["target_time_sec"])
            original = float(match["original_time_sec"])
        else:
            target = float(match.target_time_sec)
            original = float(match.original_time_sec)
        if not (math.isfinite(target) and math.isfinite(original)):
            raise ValueError("match times must be finite")
        errors.append(target - original)
    shift = float(np.median(errors)) * strength
    limit = max_shift_ms / 1000.0
    return float(np.clip(shift, -limit, limit))


def calculate_stretch_ratio(
    source_times: np.ndarray | Sequence[float],
    target_times: np.ndarray | Sequence[float],
) -> tuple[float, float]:
    """Fit ``target = slope * source + intercept`` and return ``(slope, intercept)``."""
    src = np.asarray(source_times, dtype=np.float64).reshape(-1)
    tgt = np.asarray(target_times, dtype=np.float64).reshape(-1)
    if src.size != tgt.size:
        raise ValueError("source_times and target_times must have the same length")
    if src.size < 2:
        raise ValueError("at least 2 timing pairs are required")
    if not (np.all(np.isfinite(src)) and np.all(np.isfinite(tgt))):
        raise ValueError("timing values must be finite")
    if float(np.ptp(src)) <= 1e-12:
        raise ValueError("source_times must span a non-zero range")
    slope, intercept = np.polyfit(src, tgt, 1)
    return float(slope), float(intercept)


def apply_affine_correction(
    audio: AudioBuffer,
    time_scale: float = 1.0,
    shift_sec: float = 0.0,
    strength: float = 0.65,
    preserve_pitch: bool = True,
    max_stretch_ratio: float = 1.10,
    min_stretch_ratio: float = 0.90,
) -> tuple[AudioBuffer, dict[str, Any]]:
    """Apply a damped global stretch; the shift is reported for region placement."""
    time_scale = _finite_float(time_scale, "time_scale")
    shift_sec = _finite_float(shift_sec, "shift_sec")
    strength = _finite_float(strength, "strength")
    min_ratio = float(min_stretch_ratio)
    max_ratio = float(max_stretch_ratio)
    if not (math.isfinite(min_ratio) and math.isfinite(max_ratio)):
        raise ValueError("stretch ratio bounds must be finite")
    if min_ratio <= 0.0 or max_ratio < min_ratio:
        raise ValueError("stretch ratio bounds must satisfy 0 < min <= max")
    requested_scale = 1.0 + strength * (time_scale - 1.0)
    if not math.isfinite(requested_scale) or requested_scale <= 0.0:
        raise ValueError("effective time scale must be positive")
    applied_scale = float(np.clip(requested_scale, min_ratio, max_ratio))
    applied_shift = strength * shift_sec
    corrected = apply_global_stretch(audio, applied_scale, preserve_pitch=preserve_pitch)
    meta: dict[str, Any] = {
        "kind": "GLOBAL_STRETCH",
        "requested_scale": requested_scale,
        "applied_scale": applied_scale,
        "clamped_scale": bool(applied_scale != requested_scale),
        "requested_shift_sec": shift_sec,
        "applied_shift_sec": applied_shift,
        "shift_applied": False,
        "strength": strength,
        "preserve_pitch": bool(preserve_pitch),
        "min_stretch_ratio": min_ratio,
        "max_stretch_ratio": max_ratio,
        "input_frames": audio.frames,
        "output_frames": corrected.frames,
    }
    return corrected, meta


def apply_local_correction(
    audio: AudioBuffer,
    original_times: np.ndarray | Sequence[float],
    target_times: np.ndarray | Sequence[float],
    strength: float = 0.65,
    confidence: np.ndarray | Sequence[float] | None = None,
    min_distance_sec: float = 0.1,
    deadband_ms: float = 20.0,
    max_local_shift_ms: float = 80.0,
    min_ratio: float = 0.90,
    max_ratio: float = 1.10,
    *,
    preserve_pitch: bool = True,
    smoothness: float = 0.1,
    crossfade_ms: float = 5.0,
) -> tuple[AudioBuffer, dict[str, Any]]:
    """Build damped local warp anchors and apply a constrained piecewise warp."""
    orig_t = np.asarray(original_times, dtype=np.float64).reshape(-1)
    tgt_t = np.asarray(target_times, dtype=np.float64).reshape(-1)
    if orig_t.size != tgt_t.size:
        raise ValueError("original_times and target_times must have the same length")
    if not (np.all(np.isfinite(orig_t)) and np.all(np.isfinite(tgt_t))):
        raise ValueError("timing values must be finite")
    strength = _finite_float(strength, "strength")
    deadband_ms = _finite_float(deadband_ms, "deadband_ms")
    max_local_shift_ms = _finite_float(max_local_shift_ms, "max_local_shift_ms")
    min_distance_sec = _finite_float(min_distance_sec, "min_distance_sec")
    if deadband_ms < 0.0 or max_local_shift_ms < 0.0 or min_distance_sec < 0.0:
        raise ValueError("deadband, max_local_shift_ms and min_distance_sec must be >= 0")
    if confidence is None:
        conf = np.ones(orig_t.size, dtype=np.float64)
    else:
        conf = np.asarray(confidence, dtype=np.float64).reshape(-1)
        if conf.size == 1 and orig_t.size > 1:
            conf = np.full(orig_t.size, float(conf[0]), dtype=np.float64)
        if conf.size != orig_t.size:
            raise ValueError("confidence length must match timing pairs")
        if not np.all(np.isfinite(conf)):
            raise ValueError("confidence must be finite")
    conf = np.clip(conf, 0.0, 1.0)

    frames = audio.frames
    sr = audio.sample_rate
    meta_base: dict[str, Any] = {
        "kind": "LOCAL_WARP",
        "strength": strength,
        "deadband_ms": deadband_ms,
        "max_local_shift_ms": max_local_shift_ms,
        "min_stretch_ratio": float(min_ratio),
        "max_stretch_ratio": float(max_ratio),
        "preserve_pitch": bool(preserve_pitch),
        "input_frames": frames,
    }
    if frames == 0 or orig_t.size == 0:
        if frames > 0:
            points_empty = [WarpPoint(0, 0, 1.0), WarpPoint(frames, frames, 1.0)]
            meta = {
                **meta_base,
                "anchors": 2,
                "warp_points": [p.to_dict() for p in points_empty],
                "local_ratios": [1.0],
                "warnings": [],
                "output_frames": frames,
            }
            return audio.copy(), meta
        meta = {
            **meta_base,
            "anchors": 0,
            "warp_points": [],
            "local_ratios": [],
            "warnings": [],
            "output_frames": frames,
        }
        return audio.copy(), meta

    duration = frames / float(sr)
    min_distance_samples = max(1, round(min_distance_sec * sr))
    deadband_sec = deadband_ms / 1000.0
    max_shift_sec = max_local_shift_ms / 1000.0

    source_samples: list[int] = [0]
    desired_targets: list[float] = [0.0]
    weights: list[float] = [1.0]
    point_confidences: list[float] = [1.0]

    order = np.argsort(orig_t, kind="mergesort")
    for idx in order:
        original_sec = float(orig_t[idx])
        if original_sec <= 0.0 or original_sec >= duration:
            continue
        source_sample = round(original_sec * sr)
        if source_sample <= 0 or source_sample >= frames:
            continue
        if source_sample - source_samples[-1] < min_distance_samples:
            continue
        if frames - source_sample < min_distance_samples:
            continue
        error = float(tgt_t[idx]) - original_sec
        if abs(error) <= deadband_sec:
            shift = 0.0
        else:
            shift = float(np.clip(error, -max_shift_sec, max_shift_sec))
            shift *= strength * float(conf[idx])
        source_samples.append(source_sample)
        desired_targets.append(float(source_sample) + shift * sr)
        weights.append(float(conf[idx]))
        point_confidences.append(float(conf[idx]))

    source_samples.append(frames)
    desired_targets.append(float(frames))
    weights.append(1.0)
    point_confidences.append(1.0)

    if len(source_samples) == 2:
        meta = {
            **meta_base,
            "anchors": 2,
            "warp_points": [
                WarpPoint(0, 0, 1.0).to_dict(),
                WarpPoint(frames, frames, 1.0).to_dict(),
            ],
            "local_ratios": [1.0],
            "warnings": [],
            "output_frames": frames,
        }
        return audio.copy(), meta

    source_int = np.asarray(source_samples, dtype=np.int64)
    source_float = source_int.astype(np.float64)
    desired_arr = np.asarray(desired_targets, dtype=np.float64)
    weight_arr = np.asarray(weights, dtype=np.float64)
    optimized = optimize_warp_targets(
        source_float,
        desired_arr,
        weight_arr,
        min_ratio=min_ratio,
        max_ratio=max_ratio,
        smoothness=smoothness,
        pinned_endpoints=True,
    )
    target_int = _round_targets_to_integers(
        source_int, optimized, min_ratio, max_ratio, pinned_endpoints=True
    )
    points = [
        WarpPoint(
            int(source_int[i]),
            int(target_int[i]),
            float(point_confidences[i]),
        )
        for i in range(source_int.size)
    ]
    validate_warp_points(points, min_ratio=min_ratio, max_ratio=max_ratio)
    ratios = local_stretch_ratios(points, min_ratio=min_ratio, max_ratio=max_ratio)
    corrected = apply_warp(
        audio,
        points,
        preserve_pitch=preserve_pitch,
        crossfade_ms=crossfade_ms,
        min_ratio=min_ratio,
        max_ratio=max_ratio,
    )
    meta = {
        **meta_base,
        "anchors": len(points),
        "warp_points": [p.to_dict() for p in points],
        "local_ratios": [float(r) for r in ratios],
        "warnings": [],
        "output_frames": corrected.frames,
    }
    return corrected, meta


def apply_correction_plan(
    audio: AudioBuffer,
    operation: Mapping[str, Any],
    preserve_pitch: bool = True,
) -> tuple[AudioBuffer, dict[str, Any]]:
    """Apply a correction plan dict for SHIFT_REGION, GLOBAL_STRETCH or LOCAL_WARP."""
    if not isinstance(operation, Mapping):
        raise TypeError("operation must be a mapping")
    kind = str(operation.get("kind") or operation.get("type") or "").strip().lower()
    if kind == "shift_region":
        shift = _finite_float(
            operation.get("shift_sec", operation.get("applied_shift_sec", 0.0)),
            "shift_sec",
        )
        meta = {
            "kind": "SHIFT_REGION",
            "applied_scale": 1.0,
            "applied_shift_sec": shift,
            "shift_applied": False,
            "preserve_pitch": bool(preserve_pitch),
            "input_frames": audio.frames,
            "output_frames": audio.frames,
        }
        return audio.copy(), meta
    if kind == "global_stretch":
        if "stretch_ratio" in operation or "time_scale" in operation:
            stretch_ratio = float(operation.get("stretch_ratio", operation.get("time_scale", 1.0)))
            strength = float(operation.get("strength", 1.0))
        elif "applied_scale" in operation:
            stretch_ratio = float(operation["applied_scale"])
            strength = 1.0
        else:
            stretch_ratio = 1.0
            strength = float(operation.get("strength", 1.0))
        shift_sec = float(operation.get("shift_sec", operation.get("applied_shift_sec", 0.0)))
        min_ratio = float(operation.get("min_stretch_ratio", operation.get("min_ratio", 0.90)))
        max_ratio = float(operation.get("max_stretch_ratio", operation.get("max_ratio", 1.10)))
        corrected, meta = apply_affine_correction(
            audio,
            time_scale=stretch_ratio,
            shift_sec=shift_sec,
            strength=strength,
            preserve_pitch=preserve_pitch,
            min_stretch_ratio=min_ratio,
            max_stretch_ratio=max_ratio,
        )
        meta["kind"] = "GLOBAL_STRETCH"
        return corrected, meta
    if kind == "local_warp":
        if "warp_points" in operation and operation["warp_points"] is not None:
            raw_points = list(operation["warp_points"])
            points = [
                p
                if isinstance(p, WarpPoint)
                else WarpPoint(
                    round(float(p["source_sample"])),
                    round(float(p["target_sample"])),
                    float(p.get("confidence", 1.0)),
                )
                for p in raw_points
            ]
            validated = validate_warp_points(points)
            corrected = apply_warp(
                audio,
                validated,
                preserve_pitch=preserve_pitch,
                crossfade_ms=float(operation.get("crossfade_ms", 5.0)),
            )
            meta = {
                "kind": "LOCAL_WARP",
                "anchors": len(validated),
                "warp_points": [p.to_dict() for p in validated],
                "local_ratios": [float(r) for r in local_stretch_ratios(validated)],
                "preserve_pitch": bool(preserve_pitch),
                "input_frames": audio.frames,
                "output_frames": corrected.frames,
            }
            return corrected, meta
        if "original_times" not in operation or "target_times" not in operation:
            raise ValueError("LOCAL_WARP requires 'warp_points' or 'original_times'/'target_times'")
        corrected, meta = apply_local_correction(
            audio,
            operation["original_times"],
            operation["target_times"],
            strength=float(operation.get("strength", 0.65)),
            confidence=operation.get("confidence"),
            min_distance_sec=float(operation.get("min_distance_sec", 0.1)),
            deadband_ms=float(operation.get("deadband_ms", 20.0)),
            max_local_shift_ms=float(operation.get("max_local_shift_ms", 80.0)),
            min_ratio=float(operation.get("min_ratio", 0.90)),
            max_ratio=float(operation.get("max_ratio", 1.10)),
            preserve_pitch=preserve_pitch,
            crossfade_ms=float(operation.get("crossfade_ms", 5.0)),
        )
        return corrected, meta
    raise ValueError(f"unknown correction operation kind: {operation.get('kind')!r}")


__all__ = [
    "apply_affine_correction",
    "apply_correction_plan",
    "apply_local_correction",
    "calculate_global_shift",
    "calculate_stretch_ratio",
]
