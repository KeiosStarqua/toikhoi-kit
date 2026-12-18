"""Tempo and beat tracking with librosa."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..core import AudioBuffer
from ._util import ensure_buffer, n_fft_for, validate_finite


@dataclass(frozen=True)
class TempoResult:
    """Estimated tempo in BPM and beat locations in seconds."""

    bpm: float
    beat_times: np.ndarray


def tempo(buffer: AudioBuffer, start_bpm: float = 120.0) -> TempoResult:
    """Track tempo and beats on mono audio using librosa.

    Silent or very short (<0.1 s) buffers return ``bpm=0.0`` and no beats.
    """
    buf = ensure_buffer(buffer)
    prior = validate_finite(start_bpm, "start_bpm")
    if prior <= 0.0:
        raise ValueError("start_bpm must be positive")
    empty = np.zeros(0, dtype=np.float64)
    if buf.frames == 0 or buf.duration < 0.1 or buf.peak == 0.0:
        return TempoResult(0.0, empty)
    import librosa

    mono = buf.to_mono().data[0].astype(np.float32)
    hop = 256 if buf.sample_rate <= 24000 else 512
    n_fft = n_fft_for(buf.frames)
    envelope = librosa.onset.onset_strength(
        y=mono, sr=buf.sample_rate, hop_length=hop, n_fft=n_fft
    )
    bpm_value, beats = librosa.beat.beat_track(
        onset_envelope=envelope,
        sr=buf.sample_rate,
        hop_length=hop,
        start_bpm=prior,
        units="time",
    )
    bpm_arr = np.asarray(bpm_value, dtype=np.float64).reshape(-1)
    estimated = float(bpm_arr[0]) if bpm_arr.size else 0.0
    if not np.isfinite(estimated) or estimated <= 0.0:
        estimated = 0.0
    beat_times = np.asarray(beats, dtype=np.float64).reshape(-1)
    return TempoResult(estimated, beat_times)
