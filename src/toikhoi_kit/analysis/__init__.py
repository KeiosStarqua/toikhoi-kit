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
from .waveform_qc import WAVEFORM_LIMITS, scan_waveforms, waveform_report

__all__ = [
    "WAVEFORM_LIMITS",
    "EnergyCurve",
    "SpectralResult",
    "TempoResult",
    "analyze",
    "energy_curve",
    "estimate_key",
    "onset_times",
    "scan_waveforms",
    "spectral_centroid",
    "spectral_flatness",
    "tempo",
    "waveform_report",
]
