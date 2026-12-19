"""Analysis layer: tempo, onsets, energy, spectral features, key and report."""

from .features import (
    EnergyCurve,
    SpectralResult,
    energy_curve,
    spectral_centroid,
    spectral_flatness,
)
from .key import estimate_key
from .mic_benchmark import (
    DEFAULT_MIC_TIMELINE,
    MIC_SCORE_WEIGHTS,
    analyze_mic_benchmark,
    write_mic_benchmark_report,
)
from .onset import onset_times
from .report import analyze
from .tempo import TempoResult, tempo
from .waveform_qc import WAVEFORM_LIMITS, scan_waveforms, waveform_report

__all__ = [
    "DEFAULT_MIC_TIMELINE",
    "MIC_SCORE_WEIGHTS",
    "WAVEFORM_LIMITS",
    "EnergyCurve",
    "SpectralResult",
    "TempoResult",
    "analyze",
    "analyze_mic_benchmark",
    "energy_curve",
    "estimate_key",
    "onset_times",
    "scan_waveforms",
    "spectral_centroid",
    "spectral_flatness",
    "tempo",
    "waveform_report",
    "write_mic_benchmark_report",
]
