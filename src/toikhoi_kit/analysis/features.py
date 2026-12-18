"""Frame-based energy and spectral features."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..core import AudioBuffer
from ._util import ensure_buffer, frame_times, n_fft_for, validate_hop


@dataclass(frozen=True)
class EnergyCurve:
    """Frame times (seconds) and RMS energy per frame in dBFS."""

    times: np.ndarray
    rms_db: np.ndarray

    def __iter__(self):
        yield self.times
        yield self.rms_db


@dataclass(frozen=True)
class SpectralResult:
    """Frame times (seconds) and per-frame feature values."""

    times: np.ndarray
    values: np.ndarray

    def __iter__(self):
        yield self.times
        yield self.values


def energy_curve(buffer: AudioBuffer, hop_length: int = 512) -> EnergyCurve:
    """RMS energy curve in dBFS (floored at -120 dB) over hops of ``hop_length``."""
    buf = ensure_buffer(buffer)
    hop = validate_hop(hop_length)
    if buf.frames == 0:
        return EnergyCurve(np.zeros(0), np.zeros(0))
    import librosa

    mono = buf.to_mono().data[0].astype(np.float32)
    frame_length = max(2, hop * 2)
    rms = librosa.feature.rms(
        y=mono, frame_length=frame_length, hop_length=hop, center=True
    )[0]
    rms_db = np.maximum(20.0 * np.log10(np.maximum(rms.astype(np.float64), 1e-6)), -120.0)
    times = frame_times(rms_db.size, buf.sample_rate, hop)
    return EnergyCurve(times, rms_db)


def spectral_centroid(buffer: AudioBuffer, hop_length: int = 512) -> SpectralResult:
    """Spectral centroid (Hz) per frame, returned as ``SpectralResult``."""
    buf = ensure_buffer(buffer)
    hop = validate_hop(hop_length)
    if buf.frames == 0 or buf.duration < 0.1 or buf.peak == 0.0:
        return SpectralResult(np.zeros(0), np.zeros(0))
    import librosa

    mono = buf.to_mono().data[0].astype(np.float32)
    n_fft = n_fft_for(buf.frames)
    values = librosa.feature.spectral_centroid(
        y=mono, sr=buf.sample_rate, n_fft=n_fft, hop_length=hop
    )[0]
    values = np.asarray(values, dtype=np.float64)
    return SpectralResult(frame_times(values.size, buf.sample_rate, hop), values)


def spectral_flatness(buffer: AudioBuffer, hop_length: int = 512) -> SpectralResult:
    """Spectral flatness in [0, 1] per frame (noise ~1, tone ~0)."""
    buf = ensure_buffer(buffer)
    hop = validate_hop(hop_length)
    if buf.frames == 0 or buf.duration < 0.1 or buf.peak == 0.0:
        return SpectralResult(np.zeros(0), np.zeros(0))
    import librosa

    mono = buf.to_mono().data[0].astype(np.float32)
    n_fft = n_fft_for(buf.frames)
    values = librosa.feature.spectral_flatness(
        y=mono, n_fft=n_fft, hop_length=hop
    )[0]
    values = np.asarray(values, dtype=np.float64)
    return SpectralResult(frame_times(values.size, buf.sample_rate, hop), values)
