"""Synthesized one-shot drum hits (deterministic, no samples required)."""

from __future__ import annotations

import numpy as np

from ..core import SAMPLE_RATE, AudioBuffer

DRUM_NOTES: dict[str, int] = {
    "kick": 36,
    "snare": 38,
    "clap": 39,
    "hihat": 42,
    "open_hat": 46,
    "crash": 49,
    "ride": 51,
    "tom_low": 45,
    "tom_mid": 47,
    "tom_high": 50,
    "rim": 37,
}

# Common General MIDI aliases that should still resolve to a drum name.
_PITCH_ALIASES: dict[int, str] = {
    35: "kick",
    40: "snare",
    44: "hihat",
    48: "tom_mid",
    43: "tom_low",
    50: "tom_high",
    57: "crash",
    59: "ride",
}

_KIND_ALIASES = {"closed_hat": "hihat", "tom": "tom_mid", "hat": "hihat"}


def drum_name_for_pitch(pitch: int) -> str | None:
    """Map a General MIDI drum pitch to a synthesized hit name, or ``None``."""
    for name, note in DRUM_NOTES.items():
        if note == pitch:
            return name
    return _PITCH_ALIASES.get(int(pitch))


def _decay(frames: int, sr: int, seconds: float) -> np.ndarray:
    t = np.arange(frames, dtype=np.float64) / sr
    return np.exp(-t / max(seconds, 1e-4))


def _noise(frames: int, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal(frames)


def _filter(data: np.ndarray, sr: int, kind: str, cutoff: float, order: int = 2) -> np.ndarray:
    from scipy.signal import butter, sosfilt

    nyq = sr / 2.0
    if nyq <= 0:
        return data
    if kind in ("bandpass", "bandstop"):
        if isinstance(cutoff, (tuple, list)):
            low, high = float(cutoff[0]), float(cutoff[1])
        else:
            low, high = float(cutoff) * 0.5, float(cutoff) * 1.5
        if low >= nyq:
            return data
        low_n = max(1e-5, min(0.98, low / nyq))
        high_n = max(low_n + 1e-4, min(0.999, high / nyq))
        sos = butter(order, [low_n, high_n], btype=kind, output="sos")
        return sosfilt(sos, data)
    if cutoff <= 0 or cutoff >= nyq:
        return data
    normal = max(1e-5, min(0.999, cutoff / nyq))
    sos = butter(order, normal, btype=kind, output="sos")
    return sosfilt(sos, data)


def _sweep_tone(
    frames: int, sr: int, start_hz: float, end_hz: float, sweep_s: float, decay_s: float
) -> np.ndarray:
    t = np.arange(frames, dtype=np.float64) / sr
    f = end_hz + (start_hz - end_hz) * np.exp(-t / max(sweep_s, 1e-4))
    phase = 2.0 * np.pi * np.cumsum(f) / sr
    return np.sin(phase) * _decay(frames, sr, decay_s)


def _normalize(data: np.ndarray, peak: float = 0.9) -> np.ndarray:
    p = float(np.max(np.abs(data))) if data.size else 0.0
    if p > 0:
        data = data * (peak / p)
    return np.clip(data, -1.0, 1.0).astype(np.float32)


def _render_hit(kind: str, sr: int, seed: int) -> np.ndarray:
    if kind == "kick":
        n = round(0.38 * sr)
        body = _sweep_tone(n, sr, 150.0, 45.0, 0.045, 0.12)
        click = _noise(round(0.01 * sr), seed) * _decay(round(0.01 * sr), sr, 0.002)
        out = body.copy()
        out[: click.size] += click * 0.25
        out = _filter(out, sr, "lowpass", 8000.0)
    elif kind == "snare":
        n = round(0.25 * sr)
        noise = _filter(_noise(n, seed), sr, "highpass", 1200.0) * _decay(n, sr, 0.07)
        tone = _sweep_tone(n, sr, 190.0, 140.0, 0.08, 0.06) * 0.45
        out = noise * 0.8 + tone
    elif kind == "clap":
        n = round(0.28 * sr)
        out = np.zeros(n, dtype=np.float64)
        base = _filter(_noise(n, seed), sr, "bandpass", 1600.0, order=2)
        for delay_s, amp in ((0.0, 0.6), (0.012, 0.85), (0.025, 0.75), (0.04, 0.5)):
            start = round(delay_s * sr)
            seg_n = n - start
            if seg_n <= 0:
                continue
            burst = base[:seg_n] * _decay(seg_n, sr, 0.018)
            out[start:] += burst * amp
        out *= _decay(n, sr, 0.16)
    elif kind == "hihat":
        n = round(0.06 * sr)
        out = _filter(_noise(n, seed), sr, "highpass", 6500.0) * _decay(n, sr, 0.012)
        out += _filter(_noise(n, seed + 1), sr, "bandpass", 9000.0) * _decay(n, sr, 0.009) * 0.4
    elif kind == "open_hat":
        n = round(0.34 * sr)
        out = _filter(_noise(n, seed), sr, "highpass", 5500.0) * _decay(n, sr, 0.1)
        out += _filter(_noise(n, seed + 1), sr, "bandpass", 8500.0) * _decay(n, sr, 0.08) * 0.35
    elif kind == "crash":
        n = round(1.1 * sr)
        t = np.arange(n, dtype=np.float64) / sr
        out = _filter(_noise(n, seed), sr, "highpass", 3000.0) * _decay(n, sr, 0.32)
        for hz in (3170.0, 4210.0, 5330.0, 6890.0):
            out += 0.08 * np.sin(2.0 * np.pi * hz * t + hz * 0.001) * _decay(n, sr, 0.28)
    elif kind == "ride":
        n = round(0.75 * sr)
        t = np.arange(n, dtype=np.float64) / sr
        out = _filter(_noise(n, seed), sr, "highpass", 6000.0) * _decay(n, sr, 0.09) * 0.4
        for hz, amp in ((2450.0, 0.35), (3310.0, 0.3), (4870.0, 0.2), (7120.0, 0.12)):
            out += amp * np.sin(2.0 * np.pi * hz * t) * _decay(n, sr, 0.22)
    elif kind in ("tom_low", "tom_mid", "tom_high"):
        pitches = {"tom_low": (130.0, 58.0), "tom_mid": (185.0, 80.0), "tom_high": (250.0, 110.0)}
        start_hz, end_hz = pitches[kind]
        n = round(0.34 * sr)
        out = _sweep_tone(n, sr, start_hz, end_hz, 0.06, 0.12)
        click = _noise(round(0.008 * sr), seed) * _decay(round(0.008 * sr), sr, 0.002)
        out[: click.size] += click * 0.15
        out = _filter(out, sr, "lowpass", 6000.0)
    elif kind == "rim":
        n = round(0.08 * sr)
        t = np.arange(n, dtype=np.float64) / sr
        out = _filter(_noise(n, seed), sr, "bandpass", 2200.0) * _decay(n, sr, 0.012)
        out += 0.5 * np.sin(2.0 * np.pi * 1700.0 * t) * _decay(n, sr, 0.008)
    else:  # pragma: no cover - validated by caller
        raise ValueError(f"unknown drum kind {kind!r}")
    return _normalize(out)


def drum_hit(
    kind: str,
    sample_rate: int = SAMPLE_RATE,
    velocity: int = 100,
    seed: int = 0,
) -> AudioBuffer:
    """Render a deterministic mono one-shot drum hit.

    ``kind`` accepts all names in :data:`DRUM_NOTES` plus ``"tom"`` (mid tom).
    Velocity scales amplitude (0..127); peak stays at or below 0.9.
    """
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    if not 0 <= velocity <= 127:
        raise ValueError("velocity must be 0..127")
    if seed < 0:
        raise ValueError("seed must be >= 0")
    key = _KIND_ALIASES.get(kind, kind)
    if key not in DRUM_NOTES and key not in {"tom_low", "tom_mid", "tom_high"}:
        known = ", ".join(sorted(set(DRUM_NOTES) | {"tom"}))
        raise ValueError(f"unknown drum kind {kind!r}; expected one of: {known}")
    data = _render_hit(key, sample_rate, int(seed))
    data = data * (float(velocity) / 127.0)
    return AudioBuffer(data[np.newaxis, :], sample_rate)


__all__ = ["DRUM_NOTES", "drum_hit", "drum_name_for_pitch"]
