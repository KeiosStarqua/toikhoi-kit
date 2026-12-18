"""Beat grid generation and nearest-grid matching."""

from __future__ import annotations

import math

import numpy as np

from .models import BeatGrid

# Note-value subdivisions per beat: quarter=1, eighth=2, sixteenth=4, 32nd=8.
ALLOWED_SUBDIVISIONS = (4, 8, 16, 32)


def validate_bpm(bpm: float) -> float:
    value = float(bpm)
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError("bpm must be a positive finite number")
    return value


def validate_subdivision(subdivision: int) -> int:
    if int(subdivision) not in ALLOWED_SUBDIVISIONS or int(subdivision) != subdivision:
        raise ValueError(
            f"subdivision must be one of {', '.join(str(v) for v in ALLOWED_SUBDIVISIONS)}"
        )
    return int(subdivision)


def subdivisions_per_beat(subdivision: int) -> int:
    """Grid steps per beat for a note-value subdivision (16 -> 4)."""
    return validate_subdivision(subdivision) // 4


def grid_step_seconds(bpm: float, subdivision: int) -> float:
    """Seconds between grid points: 60 / bpm / (subdivision / 4)."""
    return 60.0 / validate_bpm(bpm) / subdivisions_per_beat(subdivision)


def grid_times(bpm: float, subdivision: int, phase_seconds: float, duration: float) -> np.ndarray:
    """Grid times ``phase + n * step`` in ``[0, duration)``."""
    step = grid_step_seconds(bpm, subdivision)
    if duration <= 0.0:
        return np.zeros(0, dtype=np.float64)
    phase = float(phase_seconds) % step
    if phase >= duration:
        return np.zeros(0, dtype=np.float64)
    return np.arange(phase, duration, step, dtype=np.float64)


def nearest_grid_times(
    onsets: np.ndarray | list[float],
    bpm: float,
    subdivision: int,
    phase_seconds: float,
) -> np.ndarray:
    """Nearest grid point for each onset (unrestricted integer grid index)."""
    step = grid_step_seconds(bpm, subdivision)
    arr = np.asarray(onsets, dtype=np.float64).reshape(-1)
    if arr.size == 0:
        return np.zeros(0, dtype=np.float64)
    phase = float(phase_seconds) % step
    indices = np.round((arr - phase) / step)
    return phase + indices * step


def build_grid(bpm: float, subdivision: int, phase_seconds: float, duration: float) -> BeatGrid:
    """Build a :class:`BeatGrid` summary with its grid point times."""
    step = grid_step_seconds(bpm, subdivision)
    phase = float(phase_seconds) % step
    times = grid_times(bpm, subdivision, phase, duration)
    return BeatGrid(
        bpm=validate_bpm(bpm),
        subdivision=validate_subdivision(subdivision),
        step_seconds=step,
        phase_seconds=phase,
        duration=float(duration),
        times=times,
    )
