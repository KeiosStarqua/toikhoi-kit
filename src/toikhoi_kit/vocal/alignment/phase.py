"""Circular grid-phase estimation with weighted robust loss."""

from __future__ import annotations

import numpy as np

from .grid import grid_step_seconds, validate_bpm, validate_subdivision
from .models import PhaseEstimate


def _huber(values: np.ndarray, delta: float) -> np.ndarray:
    abs_v = np.abs(values)
    quadratic = 0.5 * abs_v**2
    linear = delta * (abs_v - 0.5 * delta)
    return np.where(abs_v <= delta, quadratic, linear)


def estimate_phase(
    onsets: np.ndarray | list[float],
    bpm: float,
    subdivision: int,
    *,
    confidence: np.ndarray | list[float] | None = None,
    candidates: int = 512,
    tolerance_sec: float = 0.02,
    huber_fraction: float = 0.25,
) -> PhaseEstimate:
    """Find the grid phase in ``[0, step)`` minimizing weighted robust onset error.

    ``rho`` is Huber loss so a few off-grid syllables do not pull the phase.
    Positive residuals mean the onset is late relative to the grid.
    """
    bpm = validate_bpm(bpm)
    subdivision = validate_subdivision(subdivision)
    if candidates <= 0:
        raise ValueError("candidates must be positive")
    arr = np.asarray(onsets, dtype=np.float64).reshape(-1)
    if arr.size == 0:
        raise ValueError("No vocal onsets detected")
    if not np.all(np.isfinite(arr)):
        raise ValueError("onsets must be finite")
    if tolerance_sec <= 0.0:
        raise ValueError("tolerance_sec must be positive")
    step = grid_step_seconds(bpm, subdivision)
    if confidence is None:
        weights = np.ones(arr.size, dtype=np.float64)
    else:
        weights = np.clip(np.asarray(confidence, dtype=np.float64).reshape(-1), 0.0, 1.0)
        if weights.size != arr.size:
            raise ValueError("confidence length must match onsets")
        if float(np.sum(weights)) <= 1e-12:
            weights = np.ones(arr.size, dtype=np.float64)
    weights = weights / float(np.sum(weights))

    phase_grid = np.linspace(0.0, step, candidates, endpoint=False)
    signed = ((arr[:, None] - phase_grid[None, :] + step / 2.0) % step) - step / 2.0
    delta = max(1e-4, step * huber_fraction)
    losses = np.sum(weights[:, None] * _huber(signed, delta), axis=0) / np.sum(weights)
    best = int(np.argmin(losses))
    offset = float(phase_grid[best])

    errors = ((arr - offset + step / 2.0) % step) - step / 2.0
    abs_errors = np.abs(errors)
    inlier_mask = abs_errors <= tolerance_sec
    inlier_ratio = float(np.sum(weights[inlier_mask]))
    mean_ms = float(np.mean(abs_errors) * 1000.0)
    median_ms = float(np.median(abs_errors) * 1000.0)
    p95_ms = float(np.percentile(abs_errors, 95) * 1000.0)
    confidence_score = float(np.clip(inlier_ratio * np.exp(-mean_ms / 100.0), 0.0, 1.0))
    return PhaseEstimate(
        offset_seconds=offset,
        step_seconds=step,
        mean_error_ms=mean_ms,
        median_error_ms=median_ms,
        p95_error_ms=p95_ms,
        inlier_ratio=inlier_ratio,
        confidence=confidence_score,
        errors_seconds=errors,
    )
