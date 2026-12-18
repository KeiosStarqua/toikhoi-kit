"""Dynamics processing (compression, limiting, gating)."""

from __future__ import annotations

import numpy as np
from pedalboard import Compressor as _PedalboardCompressor
from pedalboard import NoiseGate as _PedalboardNoiseGate

from ..core import AudioBuffer
from ._util import db_to_linear, ensure_buffer, make_buffer, validate_finite


def compress(
    buffer: AudioBuffer,
    threshold_db: float = -18.0,
    ratio: float = 3.0,
    attack_ms: float = 15.0,
    release_ms: float = 120.0,
    makeup_db: float = 0.0,
) -> AudioBuffer:
    """Dynamic range compression via pedalboard's vectorized compressor."""
    buf = ensure_buffer(buffer)
    threshold = validate_finite(threshold_db, "threshold_db")
    ratio = validate_finite(ratio, "ratio")
    attack = validate_finite(attack_ms, "attack_ms")
    release = validate_finite(release_ms, "release_ms")
    makeup = validate_finite(makeup_db, "makeup_db")
    if ratio < 1.0:
        raise ValueError("ratio must be >= 1")
    if attack < 0.0 or release < 0.0:
        raise ValueError("attack_ms and release_ms must be non-negative")
    if buf.frames == 0 or buf.peak == 0.0:
        return buf.copy()
    proc = _PedalboardCompressor(
        threshold_db=threshold, ratio=ratio, attack_ms=attack, release_ms=release
    )
    data = proc(buf.data, buf.sample_rate)
    data = np.asarray(data, dtype=np.float32) * db_to_linear(makeup, "makeup_db")
    return make_buffer(data, buf.sample_rate)


def limit(buffer: AudioBuffer, ceiling_db: float = -1.0) -> AudioBuffer:
    """Hard peak limiter that clamps samples to ``ceiling_db`` dBFS."""
    buf = ensure_buffer(buffer)
    ceiling = db_to_linear(ceiling_db, "ceiling_db")
    if buf.frames == 0 or buf.peak <= ceiling:
        return buf.copy()
    out = np.clip(buf.data, -ceiling, ceiling)
    return make_buffer(out, buf.sample_rate)


def gate(buffer: AudioBuffer, threshold_db: float = -45.0, ratio: float = 4.0) -> AudioBuffer:
    """Noise gate / downward expander for signals below ``threshold_db``."""
    buf = ensure_buffer(buffer)
    threshold = validate_finite(threshold_db, "threshold_db")
    ratio = validate_finite(ratio, "ratio")
    if ratio < 1.0:
        raise ValueError("ratio must be >= 1")
    if buf.frames == 0 or buf.peak == 0.0:
        return buf.copy()
    proc = _PedalboardNoiseGate(threshold_db=threshold, ratio=ratio)
    data = proc(buf.data, buf.sample_rate)
    return make_buffer(data, buf.sample_rate)
