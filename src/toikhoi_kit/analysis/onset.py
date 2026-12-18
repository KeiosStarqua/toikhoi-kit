"""Onset/transient timing."""

from __future__ import annotations

import numpy as np

from ..core import AudioBuffer
from ._util import ensure_buffer, n_fft_for, validate_unit


def onset_times(buffer: AudioBuffer, sensitivity: float = 0.5) -> np.ndarray:
    """Return onset times in seconds using librosa spectral-flux peak picking.

    ``sensitivity`` in [0, 1]; higher values detect more (weaker) onsets.
    Silent or short (<0.1 s) buffers return an empty float array.
    """
    buf = ensure_buffer(buffer)
    sens = validate_unit(sensitivity, "sensitivity")
    empty = np.zeros(0, dtype=np.float64)
    if buf.frames == 0 or buf.duration < 0.1 or buf.peak == 0.0:
        return empty
    import librosa

    mono = buf.to_mono().data[0].astype(np.float32)
    n_fft = n_fft_for(buf.frames)
    hop = 256
    envelope = librosa.onset.onset_strength(
        y=mono, sr=buf.sample_rate, hop_length=hop, n_fft=n_fft
    )
    if envelope.size == 0 or not np.any(envelope > 0.0):
        return empty
    delta = 0.02 + 0.5 * (1.0 - sens)
    times = librosa.onset.onset_detect(
        onset_envelope=envelope,
        sr=buf.sample_rate,
        hop_length=hop,
        units="time",
        backtrack=False,
        delta=delta,
    )
    return np.asarray(times, dtype=np.float64).reshape(-1)
