"""Tests for alignment config, anchors, matching, groove and downbeat candidates."""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from toikhoi_kit.core import AudioBuffer
from toikhoi_kit.vocal.alignment.anchors import (
    ANCHOR_IMPORTANCES,
    LYRIC_WORD_CONFIDENCE_CAP,
    VocalAnchor,
    calculate_confidence,
    classify_anchor,
    detect_protected_regions,
    extract_vocal_anchors,
    filter_protected_anchors,
    merge_duplicate_anchors,
)
from toikhoi_kit.vocal.alignment.config import (
    PRESETS,
    STRENGTH_PRESETS,
    AlignmentConfig,
)
from toikhoi_kit.vocal.alignment.downbeat import (
    estimate_downbeat_candidates,
    estimate_tempo_candidates,
    fit_grid_to_vocal,
)
from toikhoi_kit.vocal.alignment.features import VocalFeatures
from toikhoi_kit.vocal.alignment.groove import PRESETS as GROOVE_PRESETS
from toikhoi_kit.vocal.alignment.groove import adaptive_quantize, quantize_matches
from toikhoi_kit.vocal.alignment.matching import (
    AlignmentMatch,
    GridPoint,
    evaluate_timing,
    match_anchors_to_grid,
    matching_cost,
)
from toikhoi_kit.vocal.alignment.models import VocalOnset

SR = 24000
HOP = 120


def _anchor(
    anchor_id: str,
    time: float,
    *,
    confidence: float = 0.8,
    importance: float = 0.8,
    kind: str = "weak_syllable",
    protected: bool = False,
) -> VocalAnchor:
    return VocalAnchor(
        id=anchor_id,
        source_time_sec=time,
        timeline_time_sec=time,
        confidence=confidence,
        importance=importance,
        kind=kind,
        protected=protected,
    )


def _grid_features(
    onset_times: list[float],
    duration: float = 3.8,
    *,
    active_from: float = 0.1,
) -> VocalFeatures:
    dt = HOP / SR
    n = round(duration / dt) + 1
    times = np.arange(n, dtype=np.float64) * dt
    onset_score = np.zeros(n, dtype=np.float64)
    spectral_flux = np.zeros(n, dtype=np.float64)
    pitch_change = np.zeros(n, dtype=np.float64)
    for t in onset_times:
        idx = round(t / dt)
        if 0 <= idx < n:
            onset_score[idx] = 0.9
            spectral_flux[idx] = 0.8
            pitch_change[idx] = 0.4
    rms = np.where(times >= active_from, 0.5, 0.0)
    return VocalFeatures(
        times=times,
        spectral_flux=spectral_flux,
        energy_rise=np.zeros(n, dtype=np.float64),
        pitch_change=pitch_change,
        onset_score=onset_score,
        rms=rms,
        flatness=np.zeros(n, dtype=np.float64),
        voiced=np.ones(n, dtype=bool),
        hop_seconds=dt,
    )


def test_config_defaults_presets_and_validation():
    cfg = AlignmentConfig()
    assert cfg.subdivision == 16
    assert cfg.strength == pytest.approx(0.65)
    assert cfg.min_confidence == pytest.approx(0.70)
    assert cfg.min_anchor_count == 4
    assert cfg.timing_deadband_ms == pytest.approx(20.0)
    assert cfg.max_shift_ms == pytest.approx(150.0)
    assert cfg.max_local_shift_ms == pytest.approx(80.0)
    assert cfg.min_stretch_ratio == pytest.approx(0.90)
    assert cfg.max_stretch_ratio == pytest.approx(1.10)
    assert cfg.min_anchor_distance_ms == pytest.approx(100.0)
    assert cfg.preserve_pitch and cfg.preserve_vibrato
    assert cfg.preserve_human_timing and cfg.preserve_silence
    assert cfg.seed == 42
    assert cfg.to_dict()["seed"] == 42

    expected = {
        "natural": (0.35, 30.0, 50.0),
        "bedroom-pop": (0.50, 25.0, 65.0),
        "indie-pop": (0.60, 20.0, 80.0),
        "rnb": (0.45, 30.0, 65.0),
        "pop": (0.75, 15.0, 100.0),
        "tight": (0.90, 10.0, 120.0),
    }
    assert set(PRESETS) == set(expected)
    for name, (strength, deadband, max_local) in expected.items():
        preset = AlignmentConfig.from_preset(name)
        assert preset.strength == pytest.approx(strength)
        assert preset.timing_deadband_ms == pytest.approx(deadband)
        assert preset.max_local_shift_ms == pytest.approx(max_local)
        assert STRENGTH_PRESETS[name] == pytest.approx(strength)
        assert AlignmentConfig.from_preset(name.replace("-", "_")) == preset

    with pytest.raises(ValueError):
        AlignmentConfig(subdivision=12)
    with pytest.raises(ValueError):
        AlignmentConfig(strength=1.2)
    with pytest.raises(ValueError):
        AlignmentConfig(min_confidence=-0.1)
    with pytest.raises(ValueError):
        AlignmentConfig(min_anchor_count=0)
    with pytest.raises(ValueError):
        AlignmentConfig(timing_deadband_ms=-5.0)
    with pytest.raises(ValueError):
        AlignmentConfig(max_shift_ms=0.0)
    with pytest.raises(ValueError):
        AlignmentConfig(min_stretch_ratio=1.2, max_stretch_ratio=1.1)
    with pytest.raises(ValueError):
        AlignmentConfig.from_preset("unknown")


def test_anchor_confidence_classification_merge_and_filter():
    assert calculate_confidence(1.0, 1.0, 1.0, 1.0) == pytest.approx(1.0)
    expected = (0.35 * 0.8 + 0.25 * 0.6 + 0.25 * 0.4 + 0.15 * 0.9) * (1.0 - 0.8 * 0.2)
    assert calculate_confidence(0.8, 0.6, 0.4, 0.9, 0.2) == pytest.approx(expected)

    assert ANCHOR_IMPORTANCES["phrase_start"] == 1.0
    assert ANCHOR_IMPORTANCES["stressed_syllable"] == 0.95
    assert ANCHOR_IMPORTANCES["note_attack"] == 0.85
    assert ANCHOR_IMPORTANCES["word_start"] == 0.75
    assert ANCHOR_IMPORTANCES["weak_syllable"] == 0.4
    assert ANCHOR_IMPORTANCES["breath"] == 0.0
    assert ANCHOR_IMPORTANCES["vibrato_peak"] == 0.0

    onset = VocalOnset(
        time=0.2, confidence=0.8, spectral_flux=0.7, energy_rise=0.5, pitch_change=0.2
    )
    assert classify_anchor(onset, phrases=[(0.15, 0.5)]) == "phrase_start"
    assert classify_anchor(onset, word_times=[0.21]) == "word_start"
    assert classify_anchor(onset) == "stressed_syllable"
    weak = VocalOnset(
        time=0.4, confidence=0.2, spectral_flux=0.1, energy_rise=0.1, pitch_change=0.0
    )
    assert classify_anchor(weak) == "weak_syllable"
    attack = VocalOnset(
        time=0.4, confidence=0.55, spectral_flux=0.2, energy_rise=0.1, pitch_change=0.8
    )
    assert classify_anchor(attack) == "note_attack"
    assert classify_anchor(onset, breath_probability=0.8) == "breath"

    a = _anchor("a", 0.0, confidence=0.6, importance=1.0, kind="phrase_start")
    b = _anchor("b", 0.02, confidence=0.9, importance=0.95, kind="stressed_syllable")
    c = _anchor("c", 0.2, confidence=0.5, importance=0.4)
    merged = merge_duplicate_anchors([c, b, a], 50.0)
    assert len(merged) == 2
    assert merged[0].id == "a"
    assert merged[1].id == "c"
    low = _anchor("low", 0.205, confidence=0.4, importance=0.4)
    high = _anchor("high", 0.21, confidence=0.9, importance=0.4)
    assert merge_duplicate_anchors([low, high], 50.0)[0].id == "high"
    assert merge_duplicate_anchors([], 50.0) == []

    filtered = filter_protected_anchors(merged, [(0.18, 0.22, "silence")])
    assert filtered[0].protected is False
    assert filtered[1].protected is True
    assert merged[1].protected is False


def test_detect_protected_regions_and_extract_vocal_anchors():
    times = np.arange(0.0, 3.0, 0.01)
    hz = np.full(times.size, np.nan)
    sustain = (times >= 0.2) & (times < 0.8)
    hz[sustain] = 220.0
    vibrato = (times >= 1.0) & (times < 1.6)
    hz[vibrato] = 220.0 * 2.0 ** (0.6 * np.sin(2.0 * np.pi * 6.0 * (times[vibrato] - 1.0)) / 12.0)
    voiced = np.isfinite(hz)
    db = np.full(times.size, -10.0)
    db[(times >= 2.6) & (times < 3.0)] = -80.0
    regions = detect_protected_regions(
        {"time": times, "hz": hz, "voiced": voiced},
        {"time": times, "rms_db": db},
        phrases=[(0.0, 2.5)],
    )
    reasons = {reason for _start, _end, reason in regions}
    assert {"sustained_note", "vibrato", "silence", "low_confidence"} <= reasons
    assert all(len(region) == 3 for region in regions)

    features = _grid_features([0.1 + 0.5 * i for i in range(8)])
    anchors = extract_vocal_anchors(features)
    assert len(anchors) == 8
    assert anchors[0].kind == "phrase_start"
    assert all(not anchor.protected for anchor in anchors)
    assert [anchor.source_time_sec for anchor in anchors] == pytest.approx(
        [0.1 + 0.5 * i for i in range(8)], abs=0.01
    )

    lyrics = [
        {"word": "la", "start": 0.1, "end": 0.4},
        {"word": "lo", "start": 1.03, "end": 1.2, "confidence": 0.99},
    ]
    shifted = extract_vocal_anchors(features, lyrics=lyrics, timeline_offset_sec=0.5)
    assert [a.source_time_sec for a in shifted] == sorted(a.source_time_sec for a in shifted)
    words = [a for a in shifted if a.kind == "word_start"]
    assert len(words) == 2
    assert all(word.confidence <= LYRIC_WORD_CONFIDENCE_CAP for word in words)
    assert all(
        anchor.timeline_time_sec == pytest.approx(anchor.source_time_sec + 0.5)
        for anchor in shifted
    )
    shift_again = extract_vocal_anchors(features, lyrics=lyrics, timeline_offset_sec=0.5)
    assert [a.to_dict() for a in shift_again] == [a.to_dict() for a in shifted]
    assert len(shift_again) == len(shifted)

    mapping = {
        "times": features.times,
        "spectral_flux": features.spectral_flux,
        "energy_rise": features.energy_rise,
        "pitch_change": features.pitch_change,
        "onset_score": features.onset_score,
        "rms": features.rms,
        "flatness": features.flatness,
        "voiced": features.voiced,
        "hop_seconds": features.hop_seconds,
    }
    mapped = extract_vocal_anchors(mapping)
    assert [a.to_dict() for a in mapped] == [a.to_dict() for a in anchors]
    assert extract_vocal_anchors(AudioBuffer.silence(0.2, sr=8000, channels=1)) == []


def test_matching_cost_and_monotonic_dp_with_protected_anchors():
    anchors = [
        _anchor("a0", 0.01, confidence=0.9, importance=1.0, kind="phrase_start"),
        _anchor("a1", 0.52, confidence=0.8, importance=0.95, kind="stressed_syllable"),
        _anchor("a2", 0.98, confidence=0.9, importance=0.95, kind="stressed_syllable"),
        _anchor(
            "a3",
            1.02,
            confidence=0.9,
            importance=0.95,
            kind="stressed_syllable",
            protected=True,
        ),
        _anchor("a4", 1.51, confidence=0.7, importance=0.4),
    ]
    grid = [
        GridPoint(
            index=i,
            time_sec=i * 0.5,
            sample=int(i * 0.5 * 48000),
            bar=i // 4,
            beat=i % 4,
            subdivision=16,
            strength=1.0,
            is_downbeat=i % 4 == 0,
        )
        for i in range(4)
    ]
    expected_cost = (0.01 / 0.05) ** 2 + 0.5 * (1.0 - 0.9) + 0.3 * abs(1.0 - 1.0)
    assert matching_cost(anchors[0], grid[0], sigma_sec=0.05) == pytest.approx(expected_cost)

    matches = match_anchors_to_grid(anchors, grid, max_shift_sec=0.15)
    assert [m.anchor_id for m in matches] == ["a0", "a1", "a2", "a4"]
    assert "a3" not in {m.anchor_id for m in matches}
    assert [m.grid_index for m in matches] == sorted({m.grid_index for m in matches})
    assert [m.original_time_sec for m in matches] == sorted(m.original_time_sec for m in matches)
    assert matches[0].target_time_sec == pytest.approx(0.0)
    assert matches[0].error_ms == pytest.approx(10.0)
    assert all(isinstance(m, AlignmentMatch) for m in matches)
    json.dumps([m.to_dict() for m in matches], allow_nan=False)

    duck_anchor = SimpleNamespace(
        id="duck", source_time_sec=0.01, confidence=0.9, importance=1.0, protected=False
    )
    duck_grid = SimpleNamespace(index=5, time_sec=0.0, strength=1.0)
    duck_matches = match_anchors_to_grid([duck_anchor], [duck_grid])
    assert len(duck_matches) == 1
    assert duck_matches[0].grid_index == 5

    hi = _anchor("hi", 0.01, confidence=0.9, importance=0.8)
    lo = _anchor("lo", 0.02, confidence=0.5, importance=0.8)
    one_grid = [GridPoint(index=0, time_sec=0.0)]
    single = match_anchors_to_grid([hi, lo], one_grid)
    assert len(single) == 1
    assert single[0].anchor_id == "hi"
    banded = match_anchors_to_grid(anchors, grid, band=0)
    assert [m.grid_index for m in banded] == sorted({m.grid_index for m in banded})
    assert match_anchors_to_grid([], grid) == []
    assert match_anchors_to_grid(anchors, []) == []
    assert match_anchors_to_grid([anchors[0]], [GridPoint(0, 5.0)]) == []
    summary = evaluate_timing(matches)
    assert summary["count"] == 4
    assert summary["median_absolute_ms"] == pytest.approx(15.0)


def test_groove_quantize_formula_deadband_clip_and_presets():
    assert adaptive_quantize(1.0, 1.01, 0.8, deadband_ms=20.0) == 1.0
    assert adaptive_quantize(
        1.0, 1.1, 0.8, strength=0.5, deadband_ms=20.0, max_shift_ms=30.0
    ) == pytest.approx(1.03)
    assert adaptive_quantize(
        1.0, 0.9, 0.8, strength=0.5, deadband_ms=20.0, max_shift_ms=30.0
    ) == pytest.approx(0.97)
    assert adaptive_quantize(
        1.0, 1.025, 0.5, strength=0.5, deadband_ms=20.0, max_shift_ms=50.0
    ) == pytest.approx(1.00625)

    for name, params in GROOVE_PRESETS.items():
        cfg = AlignmentConfig.from_preset(name)
        assert params["strength"] == pytest.approx(cfg.strength)
        assert params["deadband_ms"] == pytest.approx(cfg.timing_deadband_ms)
        assert params["max_shift_ms"] == pytest.approx(cfg.max_local_shift_ms)
        assert params["strength"] == pytest.approx(STRENGTH_PRESETS[name])

    cfg = AlignmentConfig.from_preset("pop")
    assert quantize_matches([1.1], [1.0], [0.8], cfg) == [pytest.approx(1.04)]
    match = AlignmentMatch(
        anchor_id="a",
        grid_index=0,
        original_time_sec=0.5,
        target_time_sec=0.51,
        error_ms=-10.0,
        confidence=0.8,
        cost=0.1,
    )
    assert quantize_matches([match], config=cfg) == [0.5]
    assert quantize_matches([], []) == []
    with pytest.raises(ValueError):
        adaptive_quantize(1.0, 1.1, 1.5)
    with pytest.raises(ValueError):
        adaptive_quantize(1.0, 1.1, 0.5, max_shift_ms=-1.0)


def test_downbeat_tempo_candidates_and_fit_grid():
    anchors: list[VocalAnchor] = []
    for bar in range(3):
        bar_start = bar * 2.0
        anchors.append(
            _anchor(
                f"p{bar}",
                bar_start,
                confidence=0.9,
                importance=1.0,
                kind="phrase_start",
            )
        )
        for beat in range(4):
            t = bar_start + beat * 0.5
            anchors.append(
                _anchor(
                    f"s{bar}-{beat}",
                    t,
                    confidence=0.8,
                    importance=0.95,
                    kind="stressed_syllable",
                )
            )
    candidates = estimate_downbeat_candidates(anchors, 120.0, meter=4, subdivision=16)
    assert len(candidates) >= 3
    assert candidates[0]["time_sec"] == pytest.approx(0.0, abs=0.02)
    assert candidates[0]["score"] > candidates[1]["score"]
    assert {"time_sec", "score", "bar_index"} <= set(candidates[0])

    pulse = [_anchor(f"o{i}", i * 0.5, confidence=1.0, importance=1.0) for i in range(8)]
    tempo = estimate_tempo_candidates(pulse, 60.0, 180.0)
    assert tempo[0]["bpm"] == pytest.approx(120.0, abs=2.0)
    assert len(tempo) > 1
    assert tempo[0]["score"] >= tempo[1]["score"]
    assert estimate_tempo_candidates([], 60.0, 180.0) == []

    features = _grid_features([0.1 + 0.5 * i for i in range(8)])
    fit = fit_grid_to_vocal(features, bpm=120.0, meter=4)
    assert fit["bpm"] == pytest.approx(120.0)
    assert fit["meter"] == 4
    assert fit["phase"] == pytest.approx(0.1, abs=0.02)
    assert fit["onset_count"] == 8
    assert 0.0 <= fit["confidence"] <= 1.0
    assert fit["confidence"] >= 0.70
    assert fit["ambiguous"] is False
    assert fit["recommended_action"] == "use_candidate"
    assert len(fit["downbeat_candidates"]) >= 3
    assert fit["warnings"] == []
    json.dumps(fit, allow_nan=False)

    estimated = fit_grid_to_vocal(features, bpm=None, meter=4)
    assert estimated["bpm"] == pytest.approx(120.0, abs=2.0)
    assert "bpm estimated from vocal anchors" in estimated["warnings"]

    silent = fit_grid_to_vocal(AudioBuffer.silence(0.3, sr=8000, channels=1), bpm=120.0)
    assert silent["onset_count"] == 0
    assert silent["ambiguous"] is True
    assert silent["recommended_action"] == "manual_review"
    assert "no vocal onsets detected" in silent["warnings"]
    json.dumps(silent, allow_nan=False)
