"""One-call audio summary combining core metrics with analysis features."""

from __future__ import annotations

import numpy as np

from ..core import AudioBuffer
from ._util import ensure_buffer
from .features import spectral_centroid
from .key import estimate_key
from .onset import onset_times
from .tempo import tempo


def analyze(buffer: AudioBuffer) -> dict:
    """Return a JSON-friendly summary dict of level, tempo, onsets, key and centroid."""
    buf = ensure_buffer(buffer)
    tempo_result = tempo(buf)
    onsets = onset_times(buf)
    key = estimate_key(buf)
    centroid = spectral_centroid(buf)
    centroid_mean = float(np.mean(centroid.values)) if centroid.values.size else 0.0
    return {
        "duration": float(buf.duration),
        "sample_rate": int(buf.sample_rate),
        "channels": int(buf.channels),
        "peak_db": float(buf.peak_db),
        "rms_db": float(buf.rms_db),
        "lufs": float(buf.lufs),
        "tempo": float(tempo_result.bpm),
        "beat_times": [float(t) for t in tempo_result.beat_times],
        "onsets": [float(t) for t in onsets],
        "key": key,
        "centroid_mean": centroid_mean,
    }
