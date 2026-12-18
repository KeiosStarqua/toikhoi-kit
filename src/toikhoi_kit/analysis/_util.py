"""Small shared validation helpers for the analysis layer."""

from __future__ import annotations

import numpy as np

from ..core import AudioBuffer


def ensure_buffer(buffer: object) -> AudioBuffer:
    if not isinstance(buffer, AudioBuffer):
        raise ValueError("expected a toikhoi_kit.core.AudioBuffer")  # noqa: TRY004
    return buffer


def validate_finite(value: float, name: str) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not np.isfinite(out):
        raise ValueError(f"{name} must be finite")
    return out


def validate_unit(value: float, name: str) -> float:
    out = validate_finite(value, name)
    if not 0.0 <= out <= 1.0:
        raise ValueError(f"{name} must be between 0 and 1")
    return out


def validate_hop(hop_length: int) -> int:
    if not isinstance(hop_length, (int, np.integer)) or hop_length <= 0:
        raise ValueError("hop_length must be a positive integer")
    return int(hop_length)


def n_fft_for(frames: int) -> int:
    """Choose a power-of-two FFT size in [256, 2048] suited to ``frames``."""
    size = 256
    limit = max(256, min(2048, frames))
    while size * 2 <= limit:
        size *= 2
    return size


def frame_times(count: int, sample_rate: int, hop_length: int) -> np.ndarray:
    return np.arange(count, dtype=np.float64) * hop_length / sample_rate
