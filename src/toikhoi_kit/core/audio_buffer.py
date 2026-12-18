"""Unified audio buffer used by every toikhoi-kit module.

Canonical layout: ``data`` is a float32 NumPy array with shape
``(channels, frames)`` and values nominally in ``[-1, 1]``. Conversion to
soundfile's ``(frames, channels)`` layout happens only at file I/O.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import numpy as np

from .timebase import SAMPLE_RATE


def _db(value: float) -> float:
    """Linear amplitude to dB, clamped to a finite floor for silence."""
    if value <= 0.0:
        return -120.0
    return float(20.0 * np.log10(value))


class AudioBuffer:
    """An immutable-by-convention audio buffer with sample-rate metadata.

    Processing methods return new buffers and never modify the receiver.
    """

    __slots__ = ("data", "sample_rate")

    def __init__(self, data: np.ndarray, sample_rate: int = SAMPLE_RATE):
        arr = np.asarray(data, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr[np.newaxis, :]
        if arr.ndim != 2:
            raise ValueError("audio data must be 1D (frames,) or 2D (channels, frames)")
        if sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        self.data = np.ascontiguousarray(arr)
        self.sample_rate = int(sample_rate)

    # ---- constructors -------------------------------------------------
    @classmethod
    def load(cls, path: str | Path, sr: int | None = None) -> AudioBuffer:
        """Load an audio file as float32. Optionally resample to ``sr``."""
        import soundfile as sf

        data, file_sr = sf.read(str(path), dtype="float32", always_2d=True)
        buf = cls(data.T, file_sr)
        return buf.resample(sr) if sr is not None and sr != file_sr else buf

    @classmethod
    def silence(cls, seconds: float, sr: int = SAMPLE_RATE, channels: int = 2) -> AudioBuffer:
        frames = max(1, round(seconds * sr))
        return cls(np.zeros((channels, frames), dtype=np.float32), sr)

    @classmethod
    def noise(
        cls, seconds: float, sr: int = SAMPLE_RATE, channels: int = 1, seed: int = 0
    ) -> AudioBuffer:
        frames = max(1, round(seconds * sr))
        rng = np.random.default_rng(seed)
        return cls(rng.standard_normal((channels, frames)).astype(np.float32) * 0.1, sr)

    # ---- properties ---------------------------------------------------
    @property
    def channels(self) -> int:
        return int(self.data.shape[0])

    @property
    def frames(self) -> int:
        return int(self.data.shape[1])

    @property
    def num_samples(self) -> int:
        return self.frames

    @property
    def duration(self) -> float:
        return self.frames / self.sample_rate

    @property
    def peak(self) -> float:
        return float(np.max(np.abs(self.data))) if self.data.size else 0.0

    @property
    def peak_db(self) -> float:
        return _db(self.peak)

    @property
    def rms(self) -> float:
        return (
            float(np.sqrt(np.mean(np.square(self.data, dtype=np.float64))))
            if self.data.size
            else 0.0
        )

    @property
    def rms_db(self) -> float:
        return _db(self.rms)

    @property
    def lufs(self) -> float:
        """Integrated loudness (LUFS). Falls back to RMS dB for clips < 0.4 s."""
        if self.duration < 0.4:
            return self.rms_db
        try:
            import pyloudnorm

            meter = pyloudnorm.Meter(self.sample_rate)
            value = float(meter.integrated_loudness(self.data.T.astype(np.float64)))
            return value if np.isfinite(value) else self.rms_db
        except (ImportError, ValueError, TypeError, ZeroDivisionError, FloatingPointError):
            return self.rms_db

    @property
    def is_clipping(self) -> bool:
        return self.peak > 1.0

    # ---- processing (all return new buffers) -------------------------
    def _like(self, data: np.ndarray) -> AudioBuffer:
        return AudioBuffer(data, self.sample_rate)

    def copy(self) -> AudioBuffer:
        return self._like(self.data.copy())

    def trim(self, start: float = 0.0, end: float | None = None) -> AudioBuffer:
        """Trim by seconds ``[start, end)``; end defaults to the buffer end."""
        if start < 0 or (end is not None and end < start):
            raise ValueError("invalid trim range")
        s = min(self.frames, round(start * self.sample_rate))
        e = self.frames if end is None else min(self.frames, round(end * self.sample_rate))
        return self._like(self.data[:, s:e].copy())

    def resample(self, target_sr: int) -> AudioBuffer:
        """Resample to ``target_sr`` using soxr (high quality) when available."""
        if target_sr <= 0:
            raise ValueError("target_sr must be positive")
        if target_sr == self.sample_rate:
            return self.copy()
        try:  # soxr is a declared dependency, but keep an import fallback for minimal installs
            import soxr
        except ImportError:  # pragma: no cover
            soxr = None
        if soxr is not None:
            out = soxr.resample(self.data.T, self.sample_rate, target_sr, quality="VHQ").T
        else:  # pragma: no cover
            from math import gcd

            from scipy.signal import resample_poly

            g = gcd(int(target_sr), int(self.sample_rate))
            out = resample_poly(self.data, target_sr // g, self.sample_rate // g, axis=1)
        return AudioBuffer(out, target_sr)

    def normalize(self, target_db: float = -3.0) -> AudioBuffer:
        """Peak-normalize to ``target_db`` dBFS."""
        peak = self.peak
        if peak <= 0.0:
            return self.copy()
        target = float(10.0 ** (target_db / 20.0))
        return self._like(self.data * (target / peak))

    def with_gain(self, db: float) -> AudioBuffer:
        return self._like(self.data * float(10.0 ** (db / 20.0)))

    def fade_in(self, ms: float = 10.0) -> AudioBuffer:
        n = min(self.frames, max(0, round(ms * self.sample_rate / 1000.0)))
        out = self.data.copy()
        if n > 0:
            out[:, :n] *= np.linspace(0.0, 1.0, n, dtype=np.float32)
        return self._like(out)

    def fade_out(self, ms: float = 30.0) -> AudioBuffer:
        n = min(self.frames, max(0, round(ms * self.sample_rate / 1000.0)))
        out = self.data.copy()
        if n > 0:
            out[:, -n:] *= np.linspace(1.0, 0.0, n, dtype=np.float32)
        return self._like(out)

    def edge_fades(self, ms: float = 5.0) -> AudioBuffer:
        return self.fade_in(ms).fade_out(ms)

    def reverse(self) -> AudioBuffer:
        return self._like(self.data[:, ::-1].copy())

    def to_mono(self) -> AudioBuffer:
        if self.channels == 1:
            return self.copy()
        return self._like(
            self.data.mean(axis=0, keepdims=True, dtype=np.float64).astype(np.float32)
        )

    def to_stereo(self) -> AudioBuffer:
        if self.channels == 2:
            return self.copy()
        if self.channels == 1:
            return self._like(np.vstack([self.data[0], self.data[0]]))
        return self._like(self.data[:2].copy())

    def remove_dc_offset(self) -> AudioBuffer:
        if self.frames == 0:
            return self.copy()
        return self._like(self.data - self.data.mean(axis=1, keepdims=True))

    def apply_envelope(self, envelope: np.ndarray) -> AudioBuffer:
        """Multiply audio by a mono envelope (seconds length or frames length)."""
        env = np.asarray(envelope, dtype=np.float32)
        if env.ndim != 1:
            raise ValueError("envelope must be 1D")
        if env.size == 0 or self.frames == 0:
            return self.copy()
        if env.size != self.frames:
            env = np.interp(
                np.linspace(0.0, 1.0, self.frames, dtype=np.float32),
                np.linspace(0.0, 1.0, env.size, dtype=np.float32),
                env,
            ).astype(np.float32)
        return self._like(self.data * env[np.newaxis, :])

    def pad(self, before: float = 0.0, after: float = 0.0) -> AudioBuffer:
        b = max(0, round(before * self.sample_rate))
        a = max(0, round(after * self.sample_rate))
        return self._like(np.pad(self.data, ((0, 0), (b, a))))

    # ---- output -------------------------------------------------------
    def save(self, path: str | Path, subtype: str | None = None) -> Path:
        """Write WAV/FLAC (non-destructive: creates parent directories)."""
        import soundfile as sf

        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        if subtype is None and out.suffix.lower() == ".wav":
            subtype = "PCM_24"
        sf.write(str(out), self.data.T, self.sample_rate, subtype=subtype)
        return out

    def info(self) -> dict:
        return {
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "frames": self.frames,
            "duration": round(self.duration, 6),
            "peak_db": round(self.peak_db, 2),
            "rms_db": round(self.rms_db, 2),
            "lufs": round(self.lufs, 2),
        }

    def __len__(self) -> int:
        return self.frames

    def __repr__(self) -> str:
        return (
            f"AudioBuffer(channels={self.channels}, frames={self.frames}, "
            f"sample_rate={self.sample_rate})"
        )


def mix_buffers(
    buffers: Iterable[AudioBuffer],
    gains_db: Iterable[float] | None = None,
    sample_rate: int | None = None,
) -> AudioBuffer:
    """Sum buffers length-aligned from t=0, optionally with per-buffer gains in dB."""
    items = list(buffers)
    if not items:
        raise ValueError("mix_buffers needs at least one buffer")
    sr = sample_rate or items[0].sample_rate
    gains = list(gains_db) if gains_db is not None else [0.0] * len(items)
    if len(gains) != len(items):
        raise ValueError("gains_db length must match buffers")
    channels = max(b.channels for b in items)
    frames = max(b.frames for b in items)
    out = np.zeros((channels, frames), dtype=np.float32)
    for buf, gain in zip(items, gains):
        processed = buf if buf.sample_rate == sr else buf.resample(sr)
        data = processed.data * float(10.0 ** (gain / 20.0))
        if data.shape[0] < channels:
            data = np.vstack(
                [data, np.zeros((channels - data.shape[0], data.shape[1]), dtype=np.float32)]
            )
        out[:, : data.shape[1]] += data[:channels]
    return AudioBuffer(out, sr)
