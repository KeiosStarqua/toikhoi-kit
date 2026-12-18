"""Vocal beat alignment analysis (P1-P4): onsets, grid phase, drift and report."""

from __future__ import annotations

from .drift import estimate_drift, estimate_timing
from .features import ONSET_WEIGHTS, VocalFeatures, extract_features
from .grid import (
    ALLOWED_SUBDIVISIONS,
    build_grid,
    grid_step_seconds,
    grid_times,
    nearest_grid_times,
    subdivisions_per_beat,
)
from .models import (
    AlignmentReport,
    BeatGrid,
    DriftEstimate,
    PhaseEstimate,
    TimingAnalysis,
    TimingMatch,
    VocalOnset,
)
from .onset import detect_onsets_from_features, detect_vocal_onsets
from .phase import estimate_phase
from .report import analyze_alignment, report_human_lines

__all__ = [
    "ALLOWED_SUBDIVISIONS",
    "ONSET_WEIGHTS",
    "AlignmentReport",
    "BeatGrid",
    "DriftEstimate",
    "PhaseEstimate",
    "TimingAnalysis",
    "TimingMatch",
    "VocalFeatures",
    "VocalOnset",
    "analyze_alignment",
    "build_grid",
    "detect_onsets_from_features",
    "detect_vocal_onsets",
    "estimate_drift",
    "estimate_phase",
    "estimate_timing",
    "extract_features",
    "grid_step_seconds",
    "grid_times",
    "nearest_grid_times",
    "report_human_lines",
    "subdivisions_per_beat",
]
