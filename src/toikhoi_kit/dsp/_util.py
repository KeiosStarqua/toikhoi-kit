"""Shared validation and conversion helpers for DSP functions."""

from __future__ import annotations

import numpy as np

from ..core import AudioBuffer


def ensure_buffer(buffer: object) -> AudioBuffer:
    """Return ``buffer`` if it is an AudioBuffer, else raise ValueError."""
    if not isinstance(buffer, AudioBuffer):
        raise ValueError("expected a toikhoi_kit.core.AudioBuffer")  # noqa: TRY004
    return buffer


def db_to_linear(db: float, name: str = "db") -> float:
    """Convert dB to linear gain, rejecting non-finite input."""
    value = validate_finite(db, name)
    gain = float(10.0 ** (value / 20.0))
    if not np.isfinite(gain):
        raise ValueError(f"{name} is out of range")
    return gain


def validate_finite(value: float, name: str) -> float:
    """Return ``value`` as float or raise ValueError when non-finite."""
    try:
        out = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not np.isfinite(out):
        raise ValueError(f"{name} must be finite")
    return out


def validate_unit(value: float, name: str) -> float:
    """Validate a value in the inclusive range [0, 1]."""
    out = validate_finite(value, name)
    if not 0.0 <= out <= 1.0:
        raise ValueError(f"{name} must be between 0 and 1")
    return out


def make_buffer(data: np.ndarray, sample_rate: int) -> AudioBuffer:
    """Wrap float data as float32 AudioBuffer without mutating the source."""
    return AudioBuffer(np.asarray(data, dtype=np.float32), sample_rate)
