"""Stereo placement and mid/side utilities."""

from __future__ import annotations

import numpy as np

from ..core import AudioBuffer
from ._util import ensure_buffer, make_buffer, validate_finite


def _stereo_buffer(buffer: AudioBuffer) -> AudioBuffer:
    if buffer.channels not in (1, 2):
        raise ValueError("expected mono or stereo audio")
    return buffer


def pan(buffer: AudioBuffer, pan: float = 0.0) -> AudioBuffer:
    """Pan mono audio or balance stereo audio; ``pan`` is -1 (left) to 1 (right).

    Mono input uses equal-power panning (center is -3 dB per channel); stereo
    input uses balance so center leaves both channels untouched.
    """
    buf = _stereo_buffer(ensure_buffer(buffer))
    position = validate_finite(pan, "pan")
    if not -1.0 <= position <= 1.0:
        raise ValueError("pan must be between -1 and 1")
    if buf.frames == 0:
        return AudioBuffer(np.zeros((2, 0), dtype=np.float32), buf.sample_rate)
    if buf.channels == 1:
        angle = (position + 1.0) * np.pi / 4.0
        mono = buf.data[0]
        data = np.vstack([mono * np.cos(angle), mono * np.sin(angle)])
        return make_buffer(data, buf.sample_rate)
    if position == 0.0:
        return buf.copy()
    left_gain = min(1.0, 1.0 - position)
    right_gain = min(1.0, 1.0 + position)
    data = buf.data.copy()
    data[0] *= left_gain
    data[1] *= right_gain
    return make_buffer(data, buf.sample_rate)


def mid_side(buffer: AudioBuffer) -> tuple[AudioBuffer, AudioBuffer]:
    """Return ``(mid, side)`` mono AudioBuffers from L/R (mono -> mid only)."""
    buf = _stereo_buffer(ensure_buffer(buffer))
    if buf.channels == 1:
        mid = buf.copy()
        side = AudioBuffer(np.zeros_like(buf.data), buf.sample_rate)
        return mid, side
    left = buf.data[0]
    right = buf.data[1]
    mid = (0.5 * (left + right))[np.newaxis, :]
    side = (0.5 * (left - right))[np.newaxis, :]
    return (
        make_buffer(mid, buf.sample_rate),
        make_buffer(side, buf.sample_rate),
    )


def stereo_width(buffer: AudioBuffer, width: float = 1.0) -> AudioBuffer:
    """Scale stereo side content: 0 = mono, 1 = unchanged, >1 = wider."""
    buf = _stereo_buffer(ensure_buffer(buffer))
    factor = validate_finite(width, "width")
    if factor < 0.0:
        raise ValueError("width must be non-negative")
    if buf.channels == 1 or factor == 1.0 or buf.frames == 0:
        return buf.copy()
    left = buf.data[0]
    right = buf.data[1]
    mid = 0.5 * (left + right)
    side = 0.5 * (left - right) * factor
    data = np.vstack([mid + side, mid - side])
    return make_buffer(data, buf.sample_rate)
