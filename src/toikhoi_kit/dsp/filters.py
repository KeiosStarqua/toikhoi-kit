"""IIR filters built on scipy.signal Butterworth/notch designs."""

from __future__ import annotations

import numpy as np
from scipy import signal

from ..core import AudioBuffer
from ._util import ensure_buffer, make_buffer, validate_finite


def _validate_order(order: int) -> int:
    if not isinstance(order, (int, np.integer)) or order < 1:
        raise ValueError("order must be a positive integer")
    return int(order)


def _apply_sos(buffer: AudioBuffer, sos: np.ndarray) -> AudioBuffer:
    if buffer.frames == 0:
        return buffer.copy()
    out = signal.sosfilt(sos, buffer.data.astype(np.float64), axis=-1)
    return make_buffer(out, buffer.sample_rate)


def _validate_cutoff(hz: float, name: str = "hz") -> float:
    freq = validate_finite(hz, name)
    if freq <= 0.0:
        raise ValueError(f"{name} must be positive")
    return freq


def lowpass(buffer: AudioBuffer, hz: float, order: int = 4) -> AudioBuffer:
    """Low-pass filter; cutoffs at/above Nyquist pass through unchanged."""
    buf = ensure_buffer(buffer)
    freq = _validate_cutoff(hz)
    order = _validate_order(order)
    nyq = buf.sample_rate / 2.0
    if freq >= nyq or buf.frames == 0:
        return buf.copy()
    sos = signal.butter(order, freq / nyq, btype="lowpass", output="sos")
    return _apply_sos(buf, sos)


def highpass(buffer: AudioBuffer, hz: float, order: int = 4) -> AudioBuffer:
    """High-pass filter; cutoffs at/above Nyquist pass through unchanged."""
    buf = ensure_buffer(buffer)
    freq = _validate_cutoff(hz)
    order = _validate_order(order)
    nyq = buf.sample_rate / 2.0
    if freq >= nyq or buf.frames == 0:
        return buf.copy()
    sos = signal.butter(order, freq / nyq, btype="highpass", output="sos")
    return _apply_sos(buf, sos)


def bandpass(
    buffer: AudioBuffer, low_hz: float, high_hz: float, order: int = 4
) -> AudioBuffer:
    """Butterworth band-pass between ``low_hz`` and ``high_hz``."""
    buf = ensure_buffer(buffer)
    low = _validate_cutoff(low_hz, "low_hz")
    high = _validate_cutoff(high_hz, "high_hz")
    order = _validate_order(order)
    if low >= high:
        raise ValueError("low_hz must be below high_hz")
    nyq = buf.sample_rate / 2.0
    if low >= nyq or buf.frames == 0:
        return buf.copy()
    high = min(high, nyq * 0.999999)
    sos = signal.butter(order, [low / nyq, high / nyq], btype="bandpass", output="sos")
    return _apply_sos(buf, sos)


def notch(buffer: AudioBuffer, hz: float, q: float = 30.0) -> AudioBuffer:
    """Notch-filter at ``hz`` with quality factor ``q``."""
    buf = ensure_buffer(buffer)
    freq = _validate_cutoff(hz)
    quality = validate_finite(q, "q")
    if quality <= 0.0:
        raise ValueError("q must be positive")
    nyq = buf.sample_rate / 2.0
    if freq >= nyq or buf.frames == 0:
        return buf.copy()
    b, a = signal.iirnotch(freq, quality, fs=buf.sample_rate)
    sos = signal.tf2sos(b, a)
    return _apply_sos(buf, sos)
