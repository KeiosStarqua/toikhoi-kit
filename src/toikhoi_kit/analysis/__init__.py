"""Analysis layer: tempo, onsets, energy, spectral features, key and report."""

from .features import (
    EnergyCurve,
    SpectralResult,
    energy_curve,
    spectral_centroid,
    spectral_flatness,
)
from .key import estimate_key
from .onset import onset_times
from .report import analyze
from .tempo import TempoResult, tempo

__all__ = [
    "EnergyCurve",
    "SpectralResult",
    "TempoResult",
    "analyze",
    "energy_curve",
    "estimate_key",
    "onset_times",
    "spectral_centroid",
    "spectral_flatness",
    "tempo",
]
