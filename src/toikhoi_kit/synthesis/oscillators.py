"""Envelope and oscillator helpers."""

from __future__ import annotations

import numpy as np

from ..core import SAMPLE_RATE, AudioBuffer


def adsr(
    num_samples: int,
    attack_ms: float = 5.0,
    decay_ms: float = 100.0,
    sustain: float = 0.7,
    release_ms: float = 50.0,
    sample_rate: int = SAMPLE_RATE,
) -> np.ndarray:
    """Return a float32 ADSR envelope with ``num_samples`` frames.

    Negative times/rates raise ``ValueError``; sustain is clamped to [0, 1].
    The release ramp occupies the final ``release_ms`` (or the whole note if it
    is shorter), multiplied over the attack/decay/sustain shape.
    """
    if num_samples < 0:
        raise ValueError("num_samples must be >= 0")
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    if min(attack_ms, decay_ms, release_ms) < 0:
        raise ValueError("envelope times must be non-negative")
    sustain = float(np.clip(sustain, 0.0, 1.0))

    n = int(num_samples)
    env = np.full(n, sustain, dtype=np.float32)
    if n == 0:
        return env

    a = min(n, max(0, round(attack_ms * sample_rate / 1000.0)))
    d = max(0, round(decay_ms * sample_rate / 1000.0))
    r = min(n, max(0, round(release_ms * sample_rate / 1000.0)))

    if a > 0:
        env[:a] = np.linspace(0.0, 1.0, a, endpoint=False, dtype=np.float32)
    if a < n:
        d_end = min(n, a + d)
        if d_end > a:
            env[a:d_end] = np.linspace(1.0, sustain, d_end - a, endpoint=False, dtype=np.float32)
    if r > 0:
        env[-r:] *= np.linspace(1.0, 0.0, r, dtype=np.float32)
    return env.astype(np.float32, copy=False)


def _osc_seconds(seconds: float, sample_rate: int) -> int:
    if seconds < 0:
        raise ValueError("seconds must be >= 0")
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    return max(0, round(seconds * sample_rate))


def _phase(freq: float, frames: int, sample_rate: int) -> np.ndarray:
    if freq < 0:
        raise ValueError("freq must be >= 0")
    t = np.arange(frames, dtype=np.float64) / float(sample_rate)
    return (freq * t) % 1.0


def sine(freq: float, seconds: float, sample_rate: int = SAMPLE_RATE) -> AudioBuffer:
    """Mono sine oscillator starting at phase 0."""
    frames = _osc_seconds(seconds, sample_rate)
    ph = _phase(freq, frames, sample_rate)
    return AudioBuffer(np.sin(2.0 * np.pi * ph).astype(np.float32), sample_rate)


def saw(freq: float, seconds: float, sample_rate: int = SAMPLE_RATE) -> AudioBuffer:
    """Mono naive sawtooth oscillator in [-1, 1]."""
    frames = _osc_seconds(seconds, sample_rate)
    ph = _phase(freq, frames, sample_rate)
    return AudioBuffer((2.0 * ph - 1.0).astype(np.float32), sample_rate)


def square(freq: float, seconds: float, sample_rate: int = SAMPLE_RATE) -> AudioBuffer:
    """Mono square oscillator in [-1, 1]."""
    frames = _osc_seconds(seconds, sample_rate)
    ph = _phase(freq, frames, sample_rate)
    return AudioBuffer(np.where(ph < 0.5, 1.0, -1.0).astype(np.float32), sample_rate)


def noise(seconds: float, sample_rate: int = SAMPLE_RATE, seed: int = 0) -> AudioBuffer:
    """Deterministic mono white noise, peak-safe and centered."""
    frames = _osc_seconds(seconds, sample_rate)
    rng = np.random.default_rng(seed)
    data = np.clip(rng.standard_normal(frames) * 0.25, -1.0, 1.0).astype(np.float32)
    return AudioBuffer(data, sample_rate)


def synth_note(
    freq: float,
    duration_s: float,
    waveform: str = "sine",
    sample_rate: int = SAMPLE_RATE,
    *,
    attack_ms: float = 5.0,
    decay_ms: float = 100.0,
    sustain: float = 0.7,
    release_ms: float = 50.0,
    velocity: int = 100,
) -> AudioBuffer:
    """Render one enveloped mono note. Unknown waveforms raise ``ValueError``."""
    if duration_s <= 0:
        raise ValueError("duration_s must be positive")
    if not 0 <= velocity <= 127:
        raise ValueError("velocity must be 0..127")
    makers = {"sine": sine, "saw": saw, "square": square}
    if waveform == "noise":
        frames = round(duration_s * sample_rate)
        raw = np.clip(
            np.random.default_rng(0).standard_normal(frames) * 0.25, -1.0, 1.0
        ).astype(np.float32)[np.newaxis, :]
        buf = AudioBuffer(raw, sample_rate)
    elif waveform in makers:
        buf = makers[waveform](freq, duration_s, sample_rate)
    else:
        raise ValueError(f"unknown waveform {waveform!r}; expected sine, saw, square or noise")
    env = adsr(
        buf.frames,
        attack_ms=attack_ms,
        decay_ms=decay_ms,
        sustain=sustain,
        release_ms=release_ms,
        sample_rate=sample_rate,
    )
    if velocity == 0:
        return AudioBuffer(np.zeros_like(buf.data), sample_rate)
    gain_db = 20.0 * float(np.log10(float(velocity) / 127.0))
    return buf.apply_envelope(env).with_gain(gain_db)


__all__ = ["adsr", "noise", "saw", "sine", "square", "synth_note"]
