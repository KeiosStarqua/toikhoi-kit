"""Vocal beat alignment engine: analysis, matching, planning, correction and QC."""

from __future__ import annotations

from .anchors import (
    ANCHOR_IMPORTANCES,
    VocalAnchor,
    calculate_confidence,
    classify_anchor,
    detect_protected_regions,
    extract_vocal_anchors,
    filter_protected_anchors,
    merge_duplicate_anchors,
)
from .backends import BackendUnavailableError, RubberBandBackend, TimeStretchBackend
from .config import PRESETS, STRENGTH_PRESETS, AlignmentConfig
from .correction import (
    apply_affine_correction,
    apply_correction_plan,
    apply_local_correction,
    calculate_global_shift,
    calculate_stretch_ratio,
)
from .downbeat import estimate_downbeat_candidates, estimate_tempo_candidates, fit_grid_to_vocal
from .drift import (
    estimate_drift,
    estimate_timing,
    estimate_timing_from_targets,
)
from .features import ONSET_WEIGHTS, VocalFeatures, extract_features
from .grid import (
    ALLOWED_SUBDIVISIONS,
    build_grid,
    grid_step_seconds,
    grid_times,
    nearest_grid_times,
    subdivisions_per_beat,
)
from .groove import adaptive_quantize, quantize_matches
from .matching import (
    AlignmentMatch,
    GridPoint,
    evaluate_timing,
    match_anchors_to_grid,
    matching_cost,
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
from .planner import (
    PLAN_SCHEMA_VERSION,
    analyze_wav_alignment,
    apply_plan_to_audio,
    config_from_options,
    create_alignment_plan,
    load_plan,
    save_plan,
    validate_plan,
)
from .quality import (
    check_clipping,
    check_duration,
    compare_pitch_contours,
    compare_timing_before_after,
    detect_boundary_click,
    detect_boundary_clicks,
    extract_pitch_contour,
    pitch_error_cents,
    validate_corrected_audio,
)
from .report import analyze_alignment, report_human_lines
from .strategy import calculate_timing_metrics, select_strategy
from .warp import (
    WarpPoint,
    apply_global_stretch,
    apply_warp,
    build_time_map,
    local_stretch_ratios,
    map_source_to_target,
    optimize_warp_targets,
    validate_warp_points,
)

__all__ = [
    "ALLOWED_SUBDIVISIONS",
    "ANCHOR_IMPORTANCES",
    "ONSET_WEIGHTS",
    "PLAN_SCHEMA_VERSION",
    "PRESETS",
    "STRENGTH_PRESETS",
    "AlignmentConfig",
    "AlignmentMatch",
    "AlignmentReport",
    "BackendUnavailableError",
    "BeatGrid",
    "DriftEstimate",
    "GridPoint",
    "PhaseEstimate",
    "RubberBandBackend",
    "TimeStretchBackend",
    "TimingAnalysis",
    "TimingMatch",
    "VocalAnchor",
    "VocalFeatures",
    "VocalOnset",
    "WarpPoint",
    "adaptive_quantize",
    "analyze_alignment",
    "analyze_wav_alignment",
    "apply_affine_correction",
    "apply_correction_plan",
    "apply_global_stretch",
    "apply_local_correction",
    "apply_plan_to_audio",
    "apply_warp",
    "build_grid",
    "build_time_map",
    "calculate_confidence",
    "calculate_global_shift",
    "calculate_stretch_ratio",
    "calculate_timing_metrics",
    "check_clipping",
    "check_duration",
    "classify_anchor",
    "compare_pitch_contours",
    "compare_timing_before_after",
    "config_from_options",
    "create_alignment_plan",
    "detect_boundary_click",
    "detect_boundary_clicks",
    "detect_onsets_from_features",
    "detect_protected_regions",
    "detect_vocal_onsets",
    "estimate_downbeat_candidates",
    "estimate_drift",
    "estimate_phase",
    "estimate_tempo_candidates",
    "estimate_timing",
    "estimate_timing_from_targets",
    "evaluate_timing",
    "extract_features",
    "extract_pitch_contour",
    "extract_vocal_anchors",
    "filter_protected_anchors",
    "fit_grid_to_vocal",
    "grid_step_seconds",
    "grid_times",
    "load_plan",
    "local_stretch_ratios",
    "map_source_to_target",
    "match_anchors_to_grid",
    "matching_cost",
    "merge_duplicate_anchors",
    "nearest_grid_times",
    "optimize_warp_targets",
    "pitch_error_cents",
    "quantize_matches",
    "report_human_lines",
    "save_plan",
    "select_strategy",
    "subdivisions_per_beat",
    "validate_corrected_audio",
    "validate_plan",
    "validate_warp_points",
]
