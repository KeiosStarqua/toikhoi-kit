"""Data models for vocal beat alignment analysis."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np


def _json_number(value: float, digits: int = 4) -> float | None:
    value = float(value)
    if not np.isfinite(value):
        return None
    return round(value, digits)


@dataclass(frozen=True)
class VocalOnset:
    """One detected vocal onset with its feature components and confidence."""

    time: float
    confidence: float
    spectral_flux: float
    energy_rise: float
    pitch_change: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "time": _json_number(self.time, 6),
            "confidence": _json_number(self.confidence),
            "spectral_flux": _json_number(self.spectral_flux),
            "energy_rise": _json_number(self.energy_rise),
            "pitch_change": _json_number(self.pitch_change),
        }


@dataclass(frozen=True)
class BeatGrid:
    """Regular grid at ``bpm`` with subdivision (note value) and phase offset."""

    bpm: float
    subdivision: int
    step_seconds: float
    phase_seconds: float
    duration: float
    times: np.ndarray = field(repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bpm": _json_number(self.bpm, 4),
            "subdivision": int(self.subdivision),
            "step_seconds": _json_number(self.step_seconds, 6),
            "phase_seconds": _json_number(self.phase_seconds, 6),
            "grid_points": int(self.times.size),
            "first_grid_seconds": (_json_number(self.times[0], 6) if self.times.size else None),
        }


@dataclass(frozen=True)
class PhaseEstimate:
    """Circular grid-phase estimate within one grid step."""

    offset_seconds: float
    step_seconds: float
    mean_error_ms: float
    median_error_ms: float
    p95_error_ms: float
    inlier_ratio: float
    confidence: float
    errors_seconds: np.ndarray = field(repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "offset_seconds": _json_number(self.offset_seconds, 6),
            "step_seconds": _json_number(self.step_seconds, 6),
            "mean_error_ms": _json_number(self.mean_error_ms, 3),
            "median_error_ms": _json_number(self.median_error_ms, 3),
            "p95_error_ms": _json_number(self.p95_error_ms, 3),
            "inlier_ratio": _json_number(self.inlier_ratio),
            "confidence": _json_number(self.confidence),
        }


@dataclass(frozen=True)
class TimingMatch:
    """An onset paired with its nearest grid target."""

    onset_seconds: float
    target_seconds: float
    error_ms: float
    confidence: float
    inlier: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "onset_seconds": _json_number(self.onset_seconds, 6),
            "target_seconds": _json_number(self.target_seconds, 6),
            "error_ms": _json_number(self.error_ms, 3),
            "confidence": _json_number(self.confidence),
            "inlier": bool(self.inlier),
        }


@dataclass(frozen=True)
class DriftEstimate:
    """Robust linear timing fit: onset error grows with time when drifting."""

    time_scale: float
    grid_offset_seconds: float
    global_offset_seconds: float
    drift_ms_per_min: float
    residual_median_ms: float
    residual_p95_ms: float
    inlier_ratio: float
    diagnosis: str
    flags: list[str] = field(default_factory=list)
    outlier_indices: list[int] = field(default_factory=list)
    outlier_times: list[float] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "time_scale": _json_number(self.time_scale, 6),
            "grid_offset_seconds": _json_number(self.grid_offset_seconds, 6),
            "global_offset_seconds": _json_number(self.global_offset_seconds, 6),
            "drift_ms_per_min": _json_number(self.drift_ms_per_min, 3),
            "residual_median_ms": _json_number(self.residual_median_ms, 3),
            "residual_p95_ms": _json_number(self.residual_p95_ms, 3),
            "inlier_ratio": _json_number(self.inlier_ratio),
            "diagnosis": self.diagnosis,
            "flags": list(self.flags),
            "outlier_indices": list(self.outlier_indices),
            "outlier_times": [_json_number(t, 6) for t in self.outlier_times],
        }


@dataclass(frozen=True)
class TimingAnalysis:
    """Matched onsets plus the drift/timing-error estimate."""

    matches: list[TimingMatch]
    drift: DriftEstimate

    def to_dict(self) -> dict[str, Any]:
        return {
            "matches": [m.to_dict() for m in self.matches],
            "drift": self.drift.to_dict(),
        }


@dataclass(frozen=True)
class AlignmentReport:
    """Full P1-P4 vocal alignment diagnosis report."""

    duration: float
    sample_rate: int
    bpm: float
    subdivision: int
    onsets: list[VocalOnset]
    grid: BeatGrid
    phase: PhaseEstimate | None
    timing: TimingAnalysis | None
    diagnosis: str
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "duration": _json_number(self.duration, 6),
            "sample_rate": int(self.sample_rate),
            "bpm": _json_number(self.bpm, 4),
            "subdivision": int(self.subdivision),
            "diagnosis": self.diagnosis,
            "onsets": [o.to_dict() for o in self.onsets],
            "grid": self.grid.to_dict(),
            "phase": None if self.phase is None else self.phase.to_dict(),
            "timing": None if self.timing is None else self.timing.to_dict(),
            "warnings": list(self.warnings),
        }
