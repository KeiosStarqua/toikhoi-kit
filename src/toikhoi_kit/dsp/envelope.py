"""Envelope generation, following and application."""

from __future__ import annotations

import numpy as np
from scipy import signal

from ..core import SAMPLE_RATE, AudioBuffer
from ._util import ensure_buffer, make_buffer, validate_finite, validate_unit


def _pick_seconds(
    seconds: float | None, milliseconds: float | None, default: float, name: str
) -> float:
    if seconds is not None and milliseconds is not None:
        raise ValueError(f"provide only one of {name}_s and {name}_ms")
    if milliseconds is not None:
        value = validate_finite(milliseconds, f"{name}_ms") / 1000.0
    elif seconds is not None:
        value = validate_finite(seconds, f"{name}_s")
    else:
        value = default
    if value < 0.0:
        raise ValueError(f"{name} must be non-negative")
    return value


def adsr(
    num_samples: int,
    attack_s: float | None = None,
    decay_s: float | None = None,
    sustain: float = 0.7,
    release_s: float | None = None,
    *,
    sample_rate: int = SAMPLE_RATE,
    attack_ms: float | None = None,
    decay_ms: float | None = None,
    release_ms: float | None = None,
) -> np.ndarray:
    """Linear ADSR envelope of ``num_samples``.

    Times default to seconds (``attack_s``, ``decay_s``, ``release_s``); the
    ``*_ms`` keyword aliases accept milliseconds instead. Returns a 1D float32
    array in [0, 1].
    """
    if not isinstance(num_samples, (int, np.integer)) or num_samples < 0:
        raise ValueError("num_samples must be a non-negative integer")
    if not isinstance(sample_rate, (int, np.integer)) or sample_rate <= 0:
        raise ValueError("sample_rate must be a positive integer")
    attack = _pick_seconds(attack_s, attack_ms, 0.01, "attack")
    decay = _pick_seconds(decay_s, decay_ms, 0.05, "decay")
    release = _pick_seconds(release_s, release_ms, 0.1, "release")
    level = validate_unit(sustain, "sustain")

    n = int(num_samples)
    if n == 0:
        return np.zeros(0, dtype=np.float32)
    sr = int(sample_rate)
    a = min(n, round(attack * sr))
    d = min(n - a, round(decay * sr))
    r = min(n - a - d, round(release * sr))
    s = n - a - d - r

    parts: list[np.ndarray] = []
    if a:
        parts.append(np.linspace(0.0, 1.0, a, endpoint=False))
    if d:
        parts.append(np.linspace(1.0, level, d, endpoint=False))
    if s:
        parts.append(np.full(s, level))
    if r:
        parts.append(np.linspace(level, 0.0, r))
    return np.concatenate(parts).astype(np.float32)


def envelope_follow(
    buffer: AudioBuffer, attack_ms: float = 5.0, release_ms: float = 80.0
) -> np.ndarray:
    """Return a mono **linear** amplitude envelope (1D float32, values >= 0)."""
    buf = ensure_buffer(buffer)
    attack = validate_finite(attack_ms, "attack_ms")
    release = validate_finite(release_ms, "release_ms")
    if attack < 0.0 or release < 0.0:
        raise ValueError("attack_ms and release_ms must be non-negative")
    if buf.frames == 0:
        return np.zeros(0, dtype=np.float32)
    rectified = np.max(np.abs(buf.data), axis=0).astype(np.float64)
    if not np.any(rectified > 0.0):
        return np.zeros(buf.frames, dtype=np.float32)

    def one_pole(x: np.ndarray, ms: float) -> np.ndarray:
        if ms <= 0.0:
            return x.copy()
        alpha = float(np.exp(-1.0 / (ms * buf.sample_rate / 1000.0)))
        return signal.lfilter([1.0 - alpha], [1.0, -alpha], x)

    env = one_pole(rectified, attack)
    env = one_pole(env, release)
    return np.asarray(np.maximum(env, 0.0), dtype=np.float32)


def apply_envelope(
    buffer: AudioBuffer, envelope: np.ndarray, amount: float = 1.0
) -> AudioBuffer:
    """Multiply audio by a mono envelope; ``amount`` blends dry (0) to wet (1)."""
    buf = ensure_buffer(buffer)
    mix = validate_unit(amount, "amount")
    env = np.asarray(envelope, dtype=np.float64)
    if env.ndim != 1:
        raise ValueError("envelope must be 1D")
    if not np.all(np.isfinite(env)):
        raise ValueError("envelope must contain finite values")
    if buf.frames == 0 or env.size == 0:
        return buf.copy()
    if env.size != buf.frames:
        env = np.interp(
            np.linspace(0.0, 1.0, buf.frames),
            np.linspace(0.0, 1.0, env.size),
            env,
        )
    gain = (1.0 - mix) + mix * env
    return make_buffer(buf.data * gain[np.newaxis, :], buf.sample_rate)
