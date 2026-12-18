"""Tests for timing metrics and alignment strategy selection."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from toikhoi_kit.vocal.alignment.config import AlignmentConfig
from toikhoi_kit.vocal.alignment.matching import AlignmentMatch
from toikhoi_kit.vocal.alignment.models import (
    AlignmentReport,
    BeatGrid,
    PhaseEstimate,
    TimingMatch,
    VocalOnset,
)
from toikhoi_kit.vocal.alignment.strategy import (
    calculate_timing_metrics,
    select_strategy,
)


def _dict_report(
    errors: list[float],
    *,
    diagnosis: str = "global_offset",
    confidence: float = 0.9,
    anchor_count: int = 8,
    phase_ambiguous: bool = False,
) -> dict[str, object]:
    return {
        "confidence": confidence,
        "anchor_count": anchor_count,
        "phase_ambiguous": phase_ambiguous,
        "diagnosis": diagnosis,
        "errors_ms": errors,
    }


def test_calculate_timing_metrics():
    errors = [-10.0, 5.0, 15.0, 20.0]
    metrics = calculate_timing_metrics(errors)
    arr = np.asarray(errors)
    median_signed = float(np.median(arr))
    assert metrics["median_signed_ms"] == pytest.approx(median_signed)
    assert metrics["median_absolute_ms"] == pytest.approx(float(np.median(np.abs(arr))))
    assert metrics["p95_absolute_ms"] == pytest.approx(float(np.percentile(np.abs(arr), 95)))
    assert metrics["mad_ms"] == pytest.approx(float(np.median(np.abs(arr - median_signed))))
    with pytest.raises(ValueError):
        calculate_timing_metrics([])
    with pytest.raises(ValueError):
        calculate_timing_metrics(np.array([], dtype=float))


def test_select_strategy_manual_review_gates():
    cfg = AlignmentConfig()
    assert select_strategy(_dict_report([0.0] * 8, confidence=0.5), cfg) == "MANUAL_REVIEW"
    assert select_strategy(_dict_report([0.0] * 8, anchor_count=2), cfg) == "MANUAL_REVIEW"
    assert select_strategy(_dict_report([0.0] * 8, phase_ambiguous=True), cfg) == "MANUAL_REVIEW"
    assert (
        select_strategy({"confidence": 0.9, "anchor_count": 0, "errors_ms": []}, cfg)
        == "MANUAL_REVIEW"
    )


def test_select_strategy_noop_and_diagnosis_mapping():
    cfg = AlignmentConfig()
    assert (
        select_strategy(_dict_report([10.0, -5.0, 15.0, -10.0], diagnosis="on_grid"), cfg) == "NOOP"
    )
    # Median within deadband but p95 over 50 ms must not be NOOP.
    assert (
        select_strategy(
            _dict_report([0.0, 0.0, 0.0, 0.0, 0.0, 80.0], diagnosis="local_timing_error"),
            cfg,
        )
        == "LOCAL_WARP"
    )
    assert (
        select_strategy(_dict_report([60.0, 62.0, 58.0, 61.0], diagnosis="global_offset"), cfg)
        == "SHIFT_REGION"
    )
    assert (
        select_strategy(_dict_report([30.0, 40.0, 50.0, 60.0, 70.0], diagnosis="tempo_drift"), cfg)
        == "GLOBAL_STRETCH"
    )
    assert (
        select_strategy(
            _dict_report([10.0, 80.0, -30.0, 60.0], diagnosis="local_timing_error"), cfg
        )
        == "LOCAL_WARP"
    )
    assert (
        select_strategy(_dict_report([60.0, 30.0, 70.0, 20.0], diagnosis="mixed"), cfg)
        == "COMPOSITE"
    )
    assert (
        select_strategy(_dict_report([60.0, 65.0, 62.0], diagnosis="on_grid"), cfg)
        == "MANUAL_REVIEW"
    )
    assert select_strategy(_dict_report([], diagnosis="on_grid"), cfg) == "NOOP"


def test_select_strategy_accepts_report_objects_and_match_lists():
    onsets = [
        VocalOnset(
            time=i * 0.5, confidence=0.9, spectral_flux=0.5, energy_rise=0.5, pitch_change=0.2
        )
        for i in range(4)
    ]
    errors = np.array([0.06, 0.062, 0.058, 0.061])
    phase = PhaseEstimate(
        offset_seconds=0.06,
        step_seconds=0.125,
        mean_error_ms=60.25,
        median_error_ms=60.0,
        p95_error_ms=62.0,
        inlier_ratio=1.0,
        confidence=0.9,
        errors_seconds=errors,
    )
    grid = BeatGrid(
        bpm=120.0,
        subdivision=16,
        step_seconds=0.125,
        phase_seconds=0.06,
        duration=2.0,
        times=np.array([0.06, 0.185, 0.31]),
    )
    report = AlignmentReport(
        duration=2.0,
        sample_rate=24000,
        bpm=120.0,
        subdivision=16,
        onsets=onsets,
        grid=grid,
        phase=phase,
        timing=None,
        diagnosis="global_offset",
        warnings=[],
    )
    assert select_strategy(report) == "SHIFT_REGION"

    matches = [
        AlignmentMatch(
            anchor_id="a",
            grid_index=0,
            original_time_sec=0.56,
            target_time_sec=0.5,
            error_ms=60.0,
            confidence=0.9,
            cost=1.0,
        )
        for _ in range(4)
    ]
    from_matches = select_strategy(
        {
            "confidence": 0.9,
            "onsets": [object()] * 4,
            "diagnosis": "global_offset",
            "matches": matches,
            "phase_ambiguous": False,
        }
    )
    assert from_matches == "SHIFT_REGION"

    timing_like = SimpleNamespace(
        matches=[
            TimingMatch(
                onset_seconds=0.56,
                target_seconds=0.5,
                error_ms=60.0,
                confidence=0.9,
                inlier=True,
            )
            for _ in range(4)
        ]
    )
    nested = SimpleNamespace(
        phase=SimpleNamespace(confidence=0.9),
        onsets=onsets,
        diagnosis=None,
        timing=SimpleNamespace(
            drift=SimpleNamespace(diagnosis="global_offset"), matches=timing_like.matches
        ),
    )
    assert select_strategy(nested) == "SHIFT_REGION"
