"""P1-P4 vocal alignment analysis: onsets -> grid phase -> drift -> report."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np

from ...core import AudioBuffer
from .drift import combine_diagnosis, estimate_timing, half_step_ambiguity_warning
from .features import ONSET_WEIGHTS, extract_features
from .grid import build_grid, grid_step_seconds, validate_bpm, validate_subdivision
from .models import AlignmentReport, PhaseEstimate, VocalOnset
from .onset import detect_onsets_from_features
from .phase import estimate_phase

type Source = str | Path | AudioBuffer


def _load_mono(source: Source, sr: int) -> np.ndarray:
    if sr <= 0:
        raise ValueError("sr must be positive")
    if isinstance(source, AudioBuffer):
        buf = source.to_mono()
        if buf.sample_rate != sr:
            buf = buf.resample(sr)
        y = np.asarray(buf.data[0], dtype=np.float64)
    else:
        import librosa

        y, _ = librosa.load(str(source), sr=sr, mono=True)
        y = np.asarray(y, dtype=np.float64)
    if y.size and not np.all(np.isfinite(y)):
        y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)
    return y


def analyze_alignment(
    source: Source,
    bpm: float,
    *,
    subdivision: int = 16,
    sr: int = 24000,
    hop_length: int = 120,
    seed: int = 0,
    onset_threshold: float = 0.12,
    phase_tolerance_sec: float = 0.02,
    inlier_tolerance_sec: float = 0.035,
    global_offset_threshold_sec: float = 0.02,
    drift_threshold_sec: float = 0.025,
    local_p95_threshold_sec: float = 0.04,
) -> AlignmentReport:
    """Detect vocal onsets, estimate grid phase and diagnose timing errors.

    The grid phase is only estimated within one subdivision; identifying beat 1
    of the bar needs a separate downbeat or reference anchor.
    """
    bpm = validate_bpm(bpm)
    subdivision = validate_subdivision(subdivision)
    if sr <= 0:
        raise ValueError("sr must be positive")
    if hop_length <= 0:
        raise ValueError("hop_length must be positive")
    y = _load_mono(source, sr)
    duration = float(y.size) / sr
    step = grid_step_seconds(bpm, subdivision)
    warnings: list[str] = []

    features = extract_features(y, sr, hop_length=hop_length)
    onsets = detect_onsets_from_features(features, threshold=onset_threshold)
    if not onsets:
        grid = build_grid(bpm, subdivision, 0.0, duration)
        warnings.append("no vocal onsets detected")
        return AlignmentReport(
            duration=duration,
            sample_rate=sr,
            bpm=bpm,
            subdivision=subdivision,
            onsets=[],
            grid=grid,
            phase=None,
            timing=None,
            diagnosis="insufficient_data",
            warnings=warnings,
        )

    times = np.array([o.time for o in onsets], dtype=np.float64)
    confidence = np.array([o.confidence for o in onsets], dtype=np.float64)
    phase: PhaseEstimate = estimate_phase(
        times,
        bpm,
        subdivision,
        confidence=confidence,
        tolerance_sec=phase_tolerance_sec,
    )
    grid = build_grid(bpm, subdivision, phase.offset_seconds, duration)
    timing = estimate_timing(
        times,
        bpm,
        subdivision,
        phase.offset_seconds,
        confidence=confidence,
        seed=seed,
        inlier_tolerance_sec=inlier_tolerance_sec,
        global_offset_threshold_sec=global_offset_threshold_sec,
        drift_threshold_sec=drift_threshold_sec,
        local_p95_threshold_sec=local_p95_threshold_sec,
    )
    # The estimated phase (relative to the unshifted grid at t=0) is itself the
    # global offset; fold it into the diagnosis while keeping residual drift fields.
    signed_phase = ((phase.offset_seconds + step / 2.0) % step) - step / 2.0
    if (
        abs(signed_phase) >= global_offset_threshold_sec
        and "global_offset" not in timing.drift.flags
    ):
        flags = [*timing.drift.flags, "global_offset"]
        timing = replace(
            timing,
            drift=replace(
                timing.drift,
                flags=flags,
                diagnosis=combine_diagnosis(flags),
            ),
        )
    if len(onsets) < 4:
        warnings.append("few onsets detected; drift estimate is low confidence")
    ambiguity = half_step_ambiguity_warning(timing.matches, bpm, subdivision)
    if ambiguity:
        warnings.append(ambiguity)
    return AlignmentReport(
        duration=duration,
        sample_rate=sr,
        bpm=bpm,
        subdivision=subdivision,
        onsets=onsets,
        grid=grid,
        phase=phase,
        timing=timing,
        diagnosis=timing.drift.diagnosis,
        warnings=warnings,
    )


def report_human_lines(report: AlignmentReport) -> list[str]:
    """Short human-readable view of an alignment report."""
    lines = [
        (
            f"duration: {report.duration:.2f}s  bpm: {report.bpm:g}  "
            f"subdivision: 1/{report.subdivision}  "
            f"step: {report.grid.step_seconds * 1000:.2f} ms"
        ),
        f"onsets: {len(report.onsets)}",
    ]
    if report.phase is not None:
        lines.append(
            f"phase: {report.phase.offset_seconds * 1000:.2f} ms  "
            f"median_error: {report.phase.median_error_ms:.2f} ms  "
            f"p95_error: {report.phase.p95_error_ms:.2f} ms  "
            f"confidence: {report.phase.confidence:.2f}"
        )
    if report.timing is not None:
        drift = report.timing.drift
        lines.append(
            f"global_offset: {drift.global_offset_seconds * 1000:.2f} ms  "
            f"drift: {drift.drift_ms_per_min:.1f} ms/min  "
            f"time_scale: {drift.time_scale:.5f}  "
            f"inliers: {drift.inlier_ratio * 100:.0f}%"
        )
    lines.append(f"diagnosis: {report.diagnosis}")
    for warning in report.warnings:
        lines.append(f"warning: {warning}")
    return lines


__all__ = [
    "ONSET_WEIGHTS",
    "AlignmentReport",
    "VocalOnset",
    "analyze_alignment",
    "report_human_lines",
]
