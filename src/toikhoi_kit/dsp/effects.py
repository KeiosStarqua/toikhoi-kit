"""Time-domain effects: deterministic reverb, delay, chorus and saturation."""

from __future__ import annotations

import numpy as np
from scipy import signal

from ..core import AudioBuffer
from ._util import (
    db_to_linear,
    ensure_buffer,
    make_buffer,
    validate_finite,
    validate_unit,
)


def reverb(
    buffer: AudioBuffer,
    wet: float = 0.2,
    room: float = 0.5,
    damping: float = 0.5,
    seed: int = 0,
) -> AudioBuffer:
    """Convolution reverb with a deterministic, seeded synthetic IR.

    ``room`` scales the decay length, ``damping`` attenuates highs in the IR,
    and ``wet`` is the wet mix amount. Stereo channels use decorrelated IRs.
    """
    buf = ensure_buffer(buffer)
    wet_amount = validate_unit(wet, "wet")
    room_amount = validate_unit(room, "room")
    damp = validate_unit(damping, "damping")
    if not isinstance(seed, (int, np.integer)) or isinstance(seed, bool) or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    if buf.frames == 0 or wet_amount == 0.0 or buf.peak == 0.0:
        return buf.copy()

    sr = buf.sample_rate
    rt60 = 0.15 + 1.8 * room_amount
    ir_len = max(16, min(3 * sr, round(rt60 * sr)))
    t = np.arange(ir_len, dtype=np.float64) / sr
    decay = np.exp(-6.907755 * t / rt60)
    cutoff = (sr / 2.0) * max(0.05, 1.0 - 0.95 * damp)
    alpha = float(np.exp(-2.0 * np.pi * cutoff / sr))

    rng = np.random.default_rng(int(seed))
    wet_data = np.zeros_like(buf.data, dtype=np.float64)
    for ch in range(buf.channels):
        noise = rng.standard_normal(ir_len)
        ir = noise * decay
        ir = signal.lfilter([1.0 - alpha], [1.0, -alpha], ir)
        norm = float(np.sqrt(np.sum(ir**2)))
        if norm > 0.0:
            ir /= norm
        wet_data[ch] = signal.fftconvolve(buf.data[ch], ir, mode="full")[: buf.frames]
    data = (1.0 - wet_amount) * buf.data + wet_amount * wet_data
    return make_buffer(data, sr)


def delay(
    buffer: AudioBuffer,
    time_s: float = 0.25,
    feedback: float = 0.3,
    mix: float = 0.25,
) -> AudioBuffer:
    """Feedback delay; ``mix`` blends dry with echo taps only."""
    buf = ensure_buffer(buffer)
    time_s = validate_finite(time_s, "time_s")
    if time_s <= 0.0:
        raise ValueError("time_s must be positive")
    feedback = validate_finite(feedback, "feedback")
    if not 0.0 <= feedback < 1.0:
        raise ValueError("feedback must be in [0, 1)")
    mix_amount = validate_unit(mix, "mix")
    if buf.frames == 0 or mix_amount == 0.0:
        return buf.copy()

    delay_samples = max(1, round(time_s * buf.sample_rate))
    wet = np.zeros_like(buf.data, dtype=np.float64)
    gain = 1.0
    shift = delay_samples
    for _ in range(2048):
        if shift >= buf.frames or abs(gain) * buf.peak < 1e-5:
            break
        wet[:, shift:] += gain * buf.data[:, : buf.frames - shift]
        gain *= feedback
        if gain == 0.0:
            break
        shift += delay_samples
    data = (1.0 - mix_amount) * buf.data + mix_amount * wet
    return make_buffer(data, buf.sample_rate)


def chorus(
    buffer: AudioBuffer,
    depth: float = 0.5,
    rate_hz: float = 0.5,
    mix: float = 0.3,
) -> AudioBuffer:
    """Modulated-delay chorus with per-channel LFO phase offset."""
    buf = ensure_buffer(buffer)
    depth_amount = validate_unit(depth, "depth")
    rate = validate_finite(rate_hz, "rate_hz")
    if rate < 0.0:
        raise ValueError("rate_hz must be non-negative")
    mix_amount = validate_unit(mix, "mix")
    if buf.frames == 0 or mix_amount == 0.0:
        return buf.copy()

    sr = buf.sample_rate
    n = buf.frames
    t = np.arange(n, dtype=np.float64) / sr
    xp = np.arange(n, dtype=np.float64)
    wet = np.empty_like(buf.data, dtype=np.float64)
    sweep_ms = 8.0 * depth_amount
    for ch in range(buf.channels):
        phase = np.pi * ch
        delay_ms = 10.0 + sweep_ms * np.sin(2.0 * np.pi * rate * t + phase)
        delay_samples = delay_ms * sr / 1000.0
        wet[ch] = np.interp(xp - delay_samples, xp, buf.data[ch], left=0.0, right=0.0)
    data = (1.0 - mix_amount) * buf.data + mix_amount * wet
    return make_buffer(data, sr)


def saturate(buffer: AudioBuffer, drive_db: float = 6.0) -> AudioBuffer:
    """Soft-clip audio with tanh waveshaping at ``drive_db`` of gain."""
    buf = ensure_buffer(buffer)
    drive = validate_finite(drive_db, "drive_db")
    if buf.frames == 0:
        return buf.copy()
    gain = db_to_linear(drive, "drive_db")
    data = np.tanh(buf.data.astype(np.float64) * gain)
    return make_buffer(data, buf.sample_rate)
