"""Configuration and presets for vocal beat alignment."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace
from typing import Any

_ALLOWED_SUBDIVISIONS = (4, 8, 16, 32)

PRESETS: dict[str, dict[str, Any]] = {
    "natural": {
        "strength": 0.35,
        "timing_deadband_ms": 30.0,
        "max_local_shift_ms": 50.0,
    },
    "bedroom-pop": {
        "strength": 0.50,
        "timing_deadband_ms": 25.0,
        "max_local_shift_ms": 65.0,
    },
    "indie-pop": {
        "strength": 0.60,
        "timing_deadband_ms": 20.0,
        "max_local_shift_ms": 80.0,
    },
    "rnb": {
        "strength": 0.45,
        "timing_deadband_ms": 30.0,
        "max_local_shift_ms": 65.0,
    },
    "pop": {
        "strength": 0.75,
        "timing_deadband_ms": 15.0,
        "max_local_shift_ms": 100.0,
    },
    "tight": {
        "strength": 0.90,
        "timing_deadband_ms": 10.0,
        "max_local_shift_ms": 120.0,
    },
}

STRENGTH_PRESETS: dict[str, float] = {
    name: float(values["strength"]) for name, values in PRESETS.items()
}

# Convenience alias for callers that just want the speed table.
STRENGTHS = STRENGTH_PRESETS


@dataclass(frozen=True)
class AlignmentConfig:
    """Tuning for anchor extraction, matching, quantization and strategy selection."""

    subdivision: int = 16
    strength: float = 0.65
    min_confidence: float = 0.70
    min_anchor_count: int = 4
    timing_deadband_ms: float = 20.0
    max_shift_ms: float = 150.0
    max_local_shift_ms: float = 80.0
    min_stretch_ratio: float = 0.90
    max_stretch_ratio: float = 1.10
    min_anchor_distance_ms: float = 100.0
    preserve_pitch: bool = True
    preserve_vibrato: bool = True
    preserve_human_timing: bool = True
    preserve_silence: bool = True
    seed: int = 42

    def __post_init__(self) -> None:
        if int(self.subdivision) not in _ALLOWED_SUBDIVISIONS or int(self.subdivision) != (
            self.subdivision
        ):
            raise ValueError("subdivision must be one of 4, 8, 16, 32")
        if not math.isfinite(self.strength) or not 0.0 <= self.strength <= 1.0:
            raise ValueError("strength must be between 0 and 1")
        if not math.isfinite(self.min_confidence) or not 0.0 <= self.min_confidence <= 1.0:
            raise ValueError("min_confidence must be between 0 and 1")
        if not isinstance(self.min_anchor_count, int) or isinstance(self.min_anchor_count, bool):
            raise TypeError("min_anchor_count must be a positive integer")
        if self.min_anchor_count < 1:
            raise ValueError("min_anchor_count must be a positive integer")
        if not math.isfinite(self.timing_deadband_ms) or self.timing_deadband_ms <= 0.0:
            raise ValueError("timing_deadband_ms must be positive")
        if not math.isfinite(self.max_shift_ms) or self.max_shift_ms <= 0.0:
            raise ValueError("max_shift_ms must be positive")
        if not math.isfinite(self.max_local_shift_ms) or self.max_local_shift_ms <= 0.0:
            raise ValueError("max_local_shift_ms must be positive")
        if not math.isfinite(self.min_stretch_ratio) or self.min_stretch_ratio <= 0.0:
            raise ValueError("min_stretch_ratio must be positive")
        if not math.isfinite(self.max_stretch_ratio) or self.max_stretch_ratio <= 0.0:
            raise ValueError("max_stretch_ratio must be positive")
        if self.min_stretch_ratio > self.max_stretch_ratio:
            raise ValueError("min_stretch_ratio must be <= max_stretch_ratio")
        if not math.isfinite(self.min_anchor_distance_ms) or self.min_anchor_distance_ms <= 0.0:
            raise ValueError("min_anchor_distance_ms must be positive")
        if not isinstance(self.seed, int) or isinstance(self.seed, bool):
            raise TypeError("seed must be an integer")

    @classmethod
    def from_preset(cls, name: str) -> AlignmentConfig:
        key = str(name).strip().lower().replace("_", "-")
        if key not in PRESETS:
            available = ", ".join(sorted(PRESETS))
            raise ValueError(f"unknown preset {name!r}; expected one of {available}")
        return replace(cls(), **PRESETS[key])

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


__all__ = [
    "PRESETS",
    "STRENGTHS",
    "STRENGTH_PRESETS",
    "AlignmentConfig",
]
