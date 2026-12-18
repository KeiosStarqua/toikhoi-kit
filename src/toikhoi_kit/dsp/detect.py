"""Detection helpers: clipping, silence regions and transient onsets."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..core import AudioBuffer
from ._util import db_to_linear, ensure_buffer, validate_finite, validate_unit


@dataclass(frozen=True)
class ClippingInfo:
    """Result of :func:`detect_clipping`; truthy when clipping is present."""

    clipped: bool
    count: int
    threshold_db: float
    peak_db: float
    max_over_db: float

    def __bool__(self) -> bool:
        return self.clipped


def detect_clipping(buffer: AudioBuffer, threshold_db: float = -0.1) -> ClippingInfo:
    """Count samples above ``threshold_db`` dBFS (relative to full scale 1.0)."""
    buf = ensure_buffer(buffer)
    threshold = validate_finite(threshold_db, "threshold_db")
    limit = db_to_linear(threshold, "threshold_db")
    if buf.frames == 0:
        return ClippingInfo(False, 0, threshold, buf.peak_db, 0.0)
    count = int(np.count_nonzero(np.abs(buf.data) > limit))
    peak_db = buf.peak_db
    return ClippingInfo(
        clipped=count > 0,
        count=count,
        threshold_db=threshold,
        peak_db=peak_db,
        max_over_db=max(0.0, peak_db - threshold),
    )


def detect_silence(
    buffer: AudioBuffer,
    threshold_db: float = -40.0,
    min_duration: float = 0.05,
) -> list[tuple[float, float]]:
    """Return ``(start_s, end_s)`` spans below ``threshold_db`` at least ``min_duration`` long."""
    buf = ensure_buffer(buffer)
    threshold = validate_finite(threshold_db, "threshold_db")
    minimum = validate_finite(min_duration, "min_duration")
    if minimum < 0.0:
        raise ValueError("min_duration must be non-negative")
    if buf.frames == 0:
        return []
    limit = db_to_linear(threshold, "threshold_db")
    quiet = np.max(np.abs(buf.data), axis=0) < limit
    padded = np.concatenate(([0], quiet.astype(np.int8), [0]))
    changes = np.diff(padded)
    starts = np.flatnonzero(changes == 1)
    ends = np.flatnonzero(changes == -1)
    min_frames = max(1, round(minimum * buf.sample_rate))
    sr = buf.sample_rate
    return [
        (float(s / sr), float(e / sr))
        for s, e in zip(starts, ends)
        if e - s >= min_frames
    ]


def detect_transients(buffer: AudioBuffer, sensitivity: float = 0.5) -> list[float]:
    """Detect transient onset times (seconds) with librosa's spectral flux."""
    buf = ensure_buffer(buffer)
    sens = validate_unit(sensitivity, "sensitivity")
    if buf.frames == 0 or buf.duration < 0.1 or buf.peak == 0.0:
        return []
    import librosa

    mono = buf.to_mono().data[0].astype(np.float32)
    n_fft = 256
    while n_fft * 2 <= min(2048, buf.frames):
        n_fft *= 2
    hop = 256
    envelope = librosa.onset.onset_strength(
        y=mono, sr=buf.sample_rate, hop_length=hop, n_fft=n_fft
    )
    if envelope.size == 0 or not np.any(envelope > 0.0):
        return []
    # Higher sensitivity lowers the peak-picking delta threshold.
    delta = 0.02 + 0.5 * (1.0 - sens)
    times = librosa.onset.onset_detect(
        onset_envelope=envelope,
        sr=buf.sample_rate,
        hop_length=hop,
        units="time",
        backtrack=False,
        delta=delta,
    )
    return [float(t) for t in times]
