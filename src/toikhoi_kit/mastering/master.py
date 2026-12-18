"""Mastering: loudness metering, true peak, limiting and mastering chain."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.signal import resample_poly

from toikhoi_kit.core import AudioBuffer

try:
    import pyloudnorm as pyln
except ImportError:  # pragma: no cover
    pyln = None

SILENCE_DB = -120.0
#: Clips shorter than this fall back to RMS dB because BS.1770 gating needs 0.4 s.
MIN_LUFS_DURATION = 0.4


def _amplitude_db(amplitude: float) -> float:
    if amplitude <= 0.0:
        return SILENCE_DB
    return float(20.0 * np.log10(amplitude))


def lufs(buffer: AudioBuffer) -> float:
    """Integrated loudness (LUFS), falling back to RMS dB for clips < 0.4 s.

    Silent or degenerate buffers fall back to RMS dB (never ``-inf``/``nan``).
    """
    if buffer.frames == 0 or buffer.duration < MIN_LUFS_DURATION or pyln is None:
        return float(buffer.rms_db)
    meter = pyln.Meter(buffer.sample_rate)
    try:
        value = float(meter.integrated_loudness(buffer.data.T.astype(np.float64)))
    except (ValueError, TypeError, IndexError):
        return float(buffer.rms_db)
    if not np.isfinite(value):
        return float(buffer.rms_db)
    return value


def true_peak_db(buffer: AudioBuffer, oversample: int = 4) -> float:
    """Estimate inter-sample true peak (dBFS) via polyphase oversampling."""
    if not isinstance(oversample, int) or isinstance(oversample, bool) or oversample < 1:
        raise ValueError("oversample must be a positive integer")
    if buffer.frames == 0 or buffer.data.size == 0:
        return SILENCE_DB
    data = buffer.data.astype(np.float64)
    peak = float(np.max(np.abs(data)))
    if oversample > 1:
        try:
            upsampled = resample_poly(data, oversample, 1, axis=1)
        except ValueError:  # pragma: no cover - very short buffers
            upsampled = data
        if upsampled.size:
            peak = max(peak, float(np.max(np.abs(upsampled))))
    return _amplitude_db(peak)


def limit_peak(buffer: AudioBuffer, ceiling_db: float = -1.0) -> AudioBuffer:
    """Apply broadband gain so the sample peak stays below ``ceiling_db``."""
    ceiling = float(10.0 ** (ceiling_db / 20.0))
    if buffer.frames == 0:
        return buffer.copy()
    peak = buffer.peak
    if peak <= ceiling or peak <= 0.0:
        return buffer.copy()
    out = buffer.with_gain(20.0 * np.log10(ceiling / peak))
    if out.peak > ceiling:
        out = out.with_gain(20.0 * np.log10(ceiling / out.peak))
    return out


def normalize_loudness(buffer: AudioBuffer, target_lufs: float = -14.0) -> AudioBuffer:
    """Apply gain to reach ``target_lufs`` integrated loudness.

    Silent or empty buffers are returned unchanged.
    """
    if buffer.frames == 0 or buffer.rms <= 0.0:
        return buffer.copy()
    current = lufs(buffer)
    if not np.isfinite(current) or current <= -100.0:
        return buffer.copy()
    return buffer.with_gain(float(target_lufs - current))


def master(
    buffer: AudioBuffer, target_lufs: float = -14.0, ceiling_db: float = -1.0
) -> AudioBuffer:
    """Normalize to ``target_lufs``, then limit sample peak to ``ceiling_db``."""
    return limit_peak(normalize_loudness(buffer, target_lufs=target_lufs), ceiling_db=ceiling_db)


def analyze_master(buffer: AudioBuffer) -> dict[str, Any]:
    """Return loudness, peak, true-peak and clipping summary for a buffer."""
    return {
        "lufs": lufs(buffer),
        "peak_db": buffer.peak_db,
        "true_peak_db": true_peak_db(buffer),
        "rms_db": buffer.rms_db,
        "duration": buffer.duration,
        "channels": buffer.channels,
        "sample_rate": buffer.sample_rate,
        "clipping": bool(buffer.is_clipping),
    }
