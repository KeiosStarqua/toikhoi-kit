"""Timing-error matching, RANSAC drift regression and diagnosis."""

from __future__ import annotations

import numpy as np

from .grid import grid_step_seconds, nearest_grid_times, validate_bpm, validate_subdivision
from .models import DriftEstimate, TimingAnalysis, TimingMatch


def _normalized_weights(confidence: np.ndarray | list[float] | None, n: int) -> np.ndarray:
    if confidence is None:
        return np.ones(n, dtype=np.float64)
    weights = np.asarray(confidence, dtype=np.float64).reshape(-1)
    if weights.size != n:
        raise ValueError("confidence length must match onsets")
    weights = np.clip(weights, 0.0, 1.0)
    if float(np.sum(weights)) <= 1e-12:
        return np.ones(n, dtype=np.float64)
    return weights


def _weighted_line(t: np.ndarray, e: np.ndarray, w: np.ndarray) -> tuple[float, float]:
    if t.size < 2 or float(np.ptp(t)) <= 1e-9:
        return 0.0, float(np.mean(e))
    t_mean = float(np.sum(w * t) / np.sum(w))
    e_mean = float(np.sum(w * e) / np.sum(w))
    denom = float(np.sum(w * (t - t_mean) ** 2))
    if denom <= 1e-12:
        return 0.0, e_mean
    rate = float(np.sum(w * (t - t_mean) * (e - e_mean)) / denom)
    return rate, e_mean - rate * t_mean


def _ransac_line(
    t: np.ndarray,
    e: np.ndarray,
    w: np.ndarray,
    *,
    seed: int,
    iterations: int,
    tolerance: float,
) -> tuple[float, float, np.ndarray]:
    n = t.size
    if n == 0:
        raise ValueError("No vocal onsets detected")
    if n < 3 or float(np.ptp(t)) <= 1e-9:
        rate, intercept = _weighted_line(t, e, w)
        inliers = np.abs(e - (rate * t + intercept)) <= tolerance
        if not np.any(inliers):
            inliers = np.ones(n, dtype=bool)
        return rate, intercept, inliers

    rng = np.random.default_rng(seed)
    best_score = -1.0
    best_residual = float("inf")
    best: tuple[float, float, np.ndarray] = (0.0, float(np.median(e)), np.ones(n, dtype=bool))

    def consider(rate: float, intercept: float) -> None:
        nonlocal best_score, best_residual, best
        residuals = np.abs(e - (rate * t + intercept))
        inliers = residuals <= tolerance
        score = float(np.sum(w[inliers]))
        loss = float(np.median(residuals[inliers])) if np.any(inliers) else float("inf")
        if score > best_score + 1e-9 or (abs(score - best_score) <= 1e-9 and loss < best_residual):
            best_score, best_residual, best = score, loss, (rate, intercept, inliers)

    # Constant-offset baseline so RANSAC never does worse than a median shift.
    consider(0.0, float(np.median(e)))
    for _ in range(max(1, iterations)):
        i, j = rng.choice(n, size=2, replace=False)
        dt = float(t[j] - t[i])
        if abs(dt) <= 1e-9:
            continue
        rate = float((e[j] - e[i]) / dt)
        intercept = float(e[i] - rate * t[i])
        consider(rate, intercept)

    rate, intercept, inliers = best
    if int(np.sum(inliers)) >= 2:
        rate, intercept = _weighted_line(t[inliers], e[inliers], w[inliers])
        refined = np.abs(e - (rate * t + intercept)) <= tolerance
        if np.any(refined):
            inliers = refined
    return rate, intercept, inliers


def combine_diagnosis(flags: list[str]) -> str:
    """Map timing-error flags to one primary diagnosis."""
    has_drift = "tempo_drift" in flags
    has_global = "global_offset" in flags
    if has_drift and has_global:
        return "mixed"
    if has_drift:
        return "tempo_drift"
    if has_global:
        return "global_offset"
    if "local_timing_error" in flags:
        return "local_timing_error"
    return "on_grid"


def _classify(
    rate: float,
    intercept: float,
    inliers: np.ndarray,
    span: float,
    *,
    global_offset_threshold_sec: float,
    drift_threshold_sec: float,
    local_p95_threshold_sec: float,
    residual_abs: np.ndarray,
) -> tuple[str, list[str]]:
    flags: list[str] = []
    drift_shift = abs(rate) * max(span, 1.0)
    has_drift = drift_shift >= drift_threshold_sec
    has_global = abs(intercept) >= global_offset_threshold_sec
    outlier_count = int(np.sum(~inliers))
    residual_p95 = float(np.percentile(residual_abs, 95)) if residual_abs.size else 0.0
    has_local = (outlier_count > 0) or (residual_p95 >= local_p95_threshold_sec)
    if has_global:
        flags.append("global_offset")
    if has_drift:
        flags.append("tempo_drift")
    if has_local:
        flags.append("local_timing_error")
    return combine_diagnosis(flags), flags


def estimate_timing(
    onsets: np.ndarray | list[float],
    bpm: float,
    subdivision: int,
    phase_seconds: float,
    *,
    confidence: np.ndarray | list[float] | None = None,
    seed: int = 0,
    iterations: int = 200,
    inlier_tolerance_sec: float = 0.035,
    global_offset_threshold_sec: float = 0.02,
    drift_threshold_sec: float = 0.025,
    local_p95_threshold_sec: float = 0.04,
) -> TimingAnalysis:
    """Match onsets to the grid and robustly fit global offset / tempo drift."""
    bpm = validate_bpm(bpm)
    subdivision = validate_subdivision(subdivision)
    arr = np.asarray(onsets, dtype=np.float64).reshape(-1)
    if arr.size == 0:
        raise ValueError("No vocal onsets detected")
    if not np.all(np.isfinite(arr)):
        raise ValueError("onsets must be finite")
    if inlier_tolerance_sec <= 0.0:
        raise ValueError("inlier_tolerance_sec must be positive")
    weights = _normalized_weights(confidence, arr.size)
    targets = nearest_grid_times(arr, bpm, subdivision, phase_seconds)
    return _fit_timing(
        arr,
        targets,
        weights,
        seed=seed,
        iterations=iterations,
        inlier_tolerance_sec=inlier_tolerance_sec,
        global_offset_threshold_sec=global_offset_threshold_sec,
        drift_threshold_sec=drift_threshold_sec,
        local_p95_threshold_sec=local_p95_threshold_sec,
    )


def estimate_timing_from_targets(
    onsets: np.ndarray | list[float],
    targets: np.ndarray | list[float],
    *,
    confidence: np.ndarray | list[float] | None = None,
    seed: int = 0,
    iterations: int = 200,
    inlier_tolerance_sec: float = 0.035,
    global_offset_threshold_sec: float = 0.02,
    drift_threshold_sec: float = 0.025,
    local_p95_threshold_sec: float = 0.04,
) -> TimingAnalysis:
    """Robustly fit global offset / drift for onsets already paired with grid targets."""
    arr = np.asarray(onsets, dtype=np.float64).reshape(-1)
    target_arr = np.asarray(targets, dtype=np.float64).reshape(-1)
    if arr.size == 0:
        raise ValueError("No vocal onsets detected")
    if not np.all(np.isfinite(arr)) or not np.all(np.isfinite(target_arr)):
        raise ValueError("onsets and targets must be finite")
    if arr.size != target_arr.size:
        raise ValueError("onsets and targets length must match")
    if inlier_tolerance_sec <= 0.0:
        raise ValueError("inlier_tolerance_sec must be positive")
    weights = _normalized_weights(confidence, arr.size)
    return _fit_timing(
        arr,
        target_arr,
        weights,
        seed=seed,
        iterations=iterations,
        inlier_tolerance_sec=inlier_tolerance_sec,
        global_offset_threshold_sec=global_offset_threshold_sec,
        drift_threshold_sec=drift_threshold_sec,
        local_p95_threshold_sec=local_p95_threshold_sec,
    )


def _fit_timing(
    arr: np.ndarray,
    targets: np.ndarray,
    weights: np.ndarray,
    *,
    seed: int,
    iterations: int,
    inlier_tolerance_sec: float,
    global_offset_threshold_sec: float,
    drift_threshold_sec: float,
    local_p95_threshold_sec: float,
) -> TimingAnalysis:
    errors = arr - targets
    # error(t) = onset - target = rate * t + intercept
    rate, intercept, inliers = _ransac_line(
        arr,
        errors,
        weights,
        seed=seed,
        iterations=iterations,
        tolerance=inlier_tolerance_sec,
    )
    residual = errors - (rate * arr + intercept)
    residual_abs = np.abs(residual)
    inlier_residual_abs = residual_abs[inliers] if np.any(inliers) else residual_abs
    outlier_idx = np.flatnonzero(~inliers)
    span = float(np.ptp(arr)) if arr.size > 1 else 0.0
    diagnosis, flags = _classify(
        rate,
        intercept,
        inliers,
        span,
        global_offset_threshold_sec=global_offset_threshold_sec,
        drift_threshold_sec=drift_threshold_sec,
        local_p95_threshold_sec=local_p95_threshold_sec,
        residual_abs=residual_abs,
    )
    scale = 1.0 - rate  # t_grid = scale * t_vocal + grid_offset
    grid_offset = -intercept
    drift = DriftEstimate(
        time_scale=float(scale),
        grid_offset_seconds=float(grid_offset),
        global_offset_seconds=float(intercept),
        drift_ms_per_min=float(rate * 60000.0),
        residual_median_ms=float(np.median(inlier_residual_abs) * 1000.0),
        residual_p95_ms=float(np.percentile(inlier_residual_abs, 95) * 1000.0),
        inlier_ratio=float(np.mean(inliers)),
        diagnosis=diagnosis,
        flags=flags,
        outlier_indices=[int(i) for i in outlier_idx],
        outlier_times=[float(arr[i]) for i in outlier_idx],
    )
    matches = [
        TimingMatch(
            onset_seconds=float(arr[i]),
            target_seconds=float(targets[i]),
            error_ms=float(errors[i] * 1000.0),
            confidence=float(weights[i]),
            inlier=bool(inliers[i]),
        )
        for i in range(arr.size)
    ]
    return TimingAnalysis(matches=matches, drift=drift)


def estimate_drift(
    onsets: np.ndarray | list[float],
    bpm: float,
    subdivision: int,
    phase_seconds: float,
    *,
    confidence: np.ndarray | list[float] | None = None,
    seed: int = 0,
    iterations: int = 200,
    inlier_tolerance_sec: float = 0.035,
    global_offset_threshold_sec: float = 0.02,
    drift_threshold_sec: float = 0.025,
    local_p95_threshold_sec: float = 0.04,
) -> DriftEstimate:
    """Return only the robust drift/timing-error estimate."""
    return estimate_timing(
        onsets,
        bpm,
        subdivision,
        phase_seconds,
        confidence=confidence,
        seed=seed,
        iterations=iterations,
        inlier_tolerance_sec=inlier_tolerance_sec,
        global_offset_threshold_sec=global_offset_threshold_sec,
        drift_threshold_sec=drift_threshold_sec,
        local_p95_threshold_sec=local_p95_threshold_sec,
    ).drift


def half_step_ambiguity_warning(
    matches: list[TimingMatch], bpm: float, subdivision: int
) -> str | None:
    """Warn when many matched errors sit near +/- half a grid step (aliasing risk)."""
    if not matches:
        return None
    step = grid_step_seconds(bpm, subdivision)
    if step <= 0.0:
        return None
    near_edge = [m for m in matches if abs(abs(m.error_ms) / 1000.0 - step / 2.0) <= step * 0.1]
    if len(matches) >= 3 and len(near_edge) / len(matches) >= 0.35:
        return (
            "many onsets sit near half a grid step; grid subdivision may be too coarse "
            "or tempo drift may be aliasing the match"
        )
    return None
