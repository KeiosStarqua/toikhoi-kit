"""Data models for vocal analysis."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np


def _json_number(value: float, digits: int = 4) -> float | None:
    value = float(value)
    if not np.isfinite(value):
        return None
    return round(value, digits)


def _json_array(values: np.ndarray, digits: int = 4) -> list[float | None]:
    return [_json_number(v, digits) for v in np.asarray(values).ravel()]


@dataclass
class PitchContour:
    """Frame-wise pitch contour; ``hz``/``midi`` are NaN on unvoiced frames."""

    time: np.ndarray
    hz: np.ndarray
    midi: np.ndarray
    voiced: np.ndarray

    def to_dict(self) -> dict[str, Any]:
        return {
            "time": _json_array(self.time),
            "hz": _json_array(self.hz, 3),
            "midi": _json_array(self.midi, 3),
            "voiced": [bool(v) for v in np.asarray(self.voiced, dtype=bool).ravel()],
        }


@dataclass
class EnergyCurve:
    """Frame-wise RMS energy in dBFS."""

    time: np.ndarray
    rms_db: np.ndarray

    def to_dict(self) -> dict[str, Any]:
        return {
            "time": _json_array(self.time),
            "rms_db": _json_array(self.rms_db, 3),
        }


@dataclass
class TimeRegion:
    """A time interval in seconds with an optional heuristic score."""

    start: float
    end: float
    score: float | None = None

    @property
    def duration(self) -> float:
        return self.end - self.start

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": _json_number(self.start),
            "end": _json_number(self.end),
            "score": None if self.score is None else _json_number(self.score, 4),
        }


@dataclass
class SuggestedSection:
    """A mix suggestion covering a time range."""

    start: float
    end: float
    suggestion: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": _json_number(self.start),
            "end": _json_number(self.end),
            "suggestion": self.suggestion,
            "reason": self.reason,
        }


@dataclass
class VocalReport:
    """Result of analyzing a vocal or vocal-forward audio buffer."""

    duration: float
    sample_rate: int
    bpm: float | None
    key: str | None
    pitch_contour: PitchContour
    energy_curve: EnergyCurve
    phrases: list[TimeRegion] = field(default_factory=list)
    breath_regions: list[TimeRegion] = field(default_factory=list)
    silence_regions: list[TimeRegion] = field(default_factory=list)
    high_intensity_regions: list[TimeRegion] = field(default_factory=list)
    suggested_sections: list[SuggestedSection] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return a rounded, JSON-serializable dictionary (NaN becomes ``None``)."""
        return {
            "duration": _json_number(self.duration, 6),
            "sample_rate": int(self.sample_rate),
            "bpm": None if self.bpm is None else _json_number(self.bpm, 4),
            "key": self.key,
            "pitch_contour": self.pitch_contour.to_dict(),
            "energy_curve": self.energy_curve.to_dict(),
            "phrases": [r.to_dict() for r in self.phrases],
            "breath_regions": [r.to_dict() for r in self.breath_regions],
            "silence_regions": [r.to_dict() for r in self.silence_regions],
            "high_intensity_regions": [r.to_dict() for r in self.high_intensity_regions],
            "suggested_sections": [s.to_dict() for s in self.suggested_sections],
        }
