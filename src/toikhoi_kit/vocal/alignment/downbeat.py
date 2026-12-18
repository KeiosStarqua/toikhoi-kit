"""Downbeat and tempo candidate estimation from vocal anchors."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from .config import AlignmentConfig
from .grid import grid_step_seconds, validate_bpm, validate_subdivision


def _get_field(anchor: Any, name: str, default: Any = None) -> Any:
    if isinstance(anchor, Mapping):
        return anchor.get(name, default)
    return getattr(anchor, name, default)


def _anchor_time(anchor: Any, *, timeline: bool) -> float | None:
    keys = (
        ("timeline_time_sec", "source_time_sec", "time_sec", "time")
        if timeline
        else ("source_time_sec", "time_sec", "time")
    )
    for key in keys:
        value = _get_field(anchor, key)
        if value is not None:
            return float(value)
    return None


def _anchor_arrays(
    anchors: Sequence[Any], *, timeline: bool
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    times: list[float] = []
    weights: list[float] = []
    kinds: list[str] = []
    importances: list[float] = []
    for anchor in anchors:
        time = _anchor_time(anchor, timeline=timeline)
        if time is None or not math.isfinite(time):
            continue
        confidence = float(_get_field(anchor, "confidence", 1.0))
        importance = float(_get_field(anchor, "importance", 1.0))
        kind = str(_get_field(anchor, "kind", "weak_syllable"))
        if not math.isfinite(confidence) or not math.isfinite(importance):
            continue
        weight = max(0.0, confidence) * max(0.0, importance)
        if weight <= 0.0:
            continue
        times.append(time)
        weights.append(weight)
        kinds.append(kind)
        importances.append(importance)
    return (
        np.asarray(times, dtype=np.float64),
        np.asarray(weights, dtype=np.float64),
        np.asarray(kinds, dtype=object),
        np.asarray(importances, dtype=np.float64),
    )


def _weighted_kernel_mean(offsets: np.ndarray, weights: np.ndarray, sigma: float) -> float:
    total = float(np.sum(weights))
    if total <= 1e-12:
        return 0.0
    distances = np.abs(offsets)
    kernel = np.exp(-0.5 * (distances / max(sigma, 1e-6)) ** 2)
    return float(np.clip(np.sum(weights * kernel) / total, 0.0, 1.0))


def estimate_downbeat_candidates(
    anchors: Sequence[Any],
    bpm: float,
    meter: int = 4,
    subdivision: int = 16,
    *,
    max_candidates: int | None = None,
) -> list[dict[str, float | int]]:
    """Score downbeat phases across one bar: 0.45 Sp + 0.30 Sa + 0.25 Sr.

    ``Sp`` is phrase-start alignment, ``Sa`` stressed-anchor alignment and
    ``Sr`` phase periodicity of all weighted anchors at the bar period. The
    first phrase start is not privileged; every phase in the bar is scored.
    """
    bpm_value = validate_bpm(bpm)
    subdivision_value = validate_subdivision(subdivision)
    if isinstance(meter, bool) or int(meter) != meter or int(meter) < 1:
        raise ValueError("meter must be a positive integer")
    meter_value = int(meter)
    if max_candidates is not None and max_candidates < 1:
        raise ValueError("max_candidates must be positive")

    times, weights, kinds, importances = _anchor_arrays(anchors, timeline=True)
    if times.size == 0:
        return []
    beat_period = 60.0 / bpm_value
    bar_period = beat_period * meter_value
    step = grid_step_seconds(bpm_value, subdivision_value)
    steps_per_bar = max(1, round(bar_period / step))
    step = bar_period / steps_per_bar
    phases = np.arange(steps_per_bar, dtype=np.float64) * step

    is_phrase = np.array(
        [
            kind == "phrase_start" or importance >= 0.999
            for kind, importance in zip(kinds, importances, strict=True)
        ],
        dtype=bool,
    )
    is_stressed = np.array(
        [
            kind == "stressed_syllable" or (importance >= 0.95 and kind != "phrase_start")
            for kind, importance in zip(kinds, importances, strict=True)
        ],
        dtype=bool,
    )
    phrase_times = times[is_phrase]
    phrase_weights = weights[is_phrase]
    stressed_times = times[is_stressed]
    stressed_weights = weights[is_stressed]
    total_weight = float(np.sum(weights))
    sigma_phrase = max(0.03, beat_period * 0.20)
    sigma_stressed = max(0.03, beat_period * 0.18)

    def wrapped_offset(values: np.ndarray, phase: float) -> np.ndarray:
        return ((values - phase + bar_period / 2.0) % bar_period) - bar_period / 2.0

    candidates: list[dict[str, float | int]] = []
    for phase in phases:
        if phrase_times.size:
            sp = _weighted_kernel_mean(
                wrapped_offset(phrase_times, float(phase)),
                phrase_weights,
                sigma_phrase,
            )
        else:
            sp = 0.0
        if stressed_times.size:
            sa = _weighted_kernel_mean(
                wrapped_offset(stressed_times, float(phase)),
                stressed_weights,
                sigma_stressed,
            )
        else:
            sa = 0.0
        if total_weight > 1e-12:
            angles = 2.0 * np.pi * (times - float(phase)) / bar_period
            sr = float(
                np.clip(
                    abs(np.sum(weights * np.exp(1j * angles))) / total_weight,
                    0.0,
                    1.0,
                )
            )
        else:
            sr = 0.0
        score = float(0.45 * sp + 0.30 * sa + 0.25 * sr)
        candidates.append(
            {
                "time_sec": float(phase),
                "score": score,
                "phrase_start_score": float(sp),
                "stressed_score": float(sa),
                "periodicity_score": float(sr),
                "bar_index": 0,
            }
        )
    candidates.sort(key=lambda item: (-float(item["score"]), float(item["time_sec"])))
    if max_candidates is not None:
        return candidates[:max_candidates]
    return candidates


def _grid_coherence(times: np.ndarray, weights: np.ndarray, step: float) -> float:
    total = float(np.sum(weights))
    if times.size == 0 or total <= 1e-12 or step <= 0.0:
        return 0.0
    phase_grid = np.linspace(0.0, step, 32, endpoint=False)
    signed = ((times[:, None] - phase_grid[None, :] + step / 2.0) % step) - step / 2.0
    sigma = max(0.005, 0.12 * step)
    kernel = np.exp(-0.5 * (signed / sigma) ** 2)
    scores = (weights @ kernel) / total
    return float(np.clip(np.max(scores), 0.0, 1.0))


def _tempo_templates(subdivision: int) -> list[tuple[float, float]]:
    templates: list[tuple[float, float]] = [
        (1.0, 1.0),
        (2.0, 0.35),
        (3.0, 0.20),
        (4.0, 0.12),
    ]
    if subdivision >= 8:
        templates.append((0.5, 0.55))
    if subdivision >= 16:
        templates.append((0.25, 0.30))
    if subdivision >= 32:
        templates.append((0.125, 0.15))
    return templates


def estimate_tempo_candidates(
    anchors: Sequence[Any],
    bpm_min: float = 60.0,
    bpm_max: float = 180.0,
    *,
    resolution_bpm: float = 1.0,
    max_candidates: int | None = None,
    subdivision: int = 16,
) -> list[dict[str, float]]:
    """Deterministic tempo candidates from grid coherence and weighted IOIs."""
    lo = float(bpm_min)
    hi = float(bpm_max)
    resolution = float(resolution_bpm)
    if not math.isfinite(lo) or not math.isfinite(hi) or lo <= 0.0 or hi <= 0.0:
        raise ValueError("bpm range must be positive")
    if hi < lo:
        raise ValueError("bpm_max must be >= bpm_min")
    if not math.isfinite(resolution) or resolution <= 0.0:
        raise ValueError("resolution_bpm must be positive")
    subdivision_value = validate_subdivision(subdivision)
    if max_candidates is not None and max_candidates < 1:
        raise ValueError("max_candidates must be positive")

    times, weights, _kinds, _importances = _anchor_arrays(anchors, timeline=False)
    if times.size < 2:
        return []
    order = np.argsort(times, kind="stable")
    times = times[order]
    weights = weights[order]
    n = times.size

    pairs: list[tuple[float, float]] = []
    for i in range(n):
        stop = min(n, i + 9)
        for j in range(i + 1, stop):
            dt = float(times[j] - times[i])
            if dt <= 1e-9:
                continue
            pair_weight = float(weights[i] * weights[j]) / float(j - i)
            if pair_weight > 0.0:
                pairs.append((dt, pair_weight))
    if not pairs:
        return []
    pair_array = np.asarray(pairs, dtype=np.float64)
    dts = pair_array[:, 0]
    pair_weights = pair_array[:, 1]
    total_pair_weight = float(np.sum(pair_weights))
    if total_pair_weight <= 1e-12:
        return []
    templates = _tempo_templates(subdivision_value)
    steps_per_beat = subdivision_value // 4

    if hi == lo:
        bpms = np.array([lo], dtype=np.float64)
    else:
        count = math.floor((hi - lo) / resolution + 1e-9) + 1
        bpms = lo + np.arange(count, dtype=np.float64) * resolution
        if float(bpms[-1]) < hi - 1e-9:
            bpms = np.append(bpms, hi)

    results: list[dict[str, float]] = []
    for candidate in bpms:
        bpm = float(candidate)
        beat_period = 60.0 / bpm
        step = beat_period / steps_per_beat
        coherence = _grid_coherence(times, weights, step)
        sigma_primary = max(0.012, 0.08 * beat_period)
        primary = float(
            np.sum(pair_weights * np.exp(-0.5 * ((dts - beat_period) / sigma_primary) ** 2))
            / total_pair_weight
        )
        best_template = np.zeros_like(dts)
        for multiple, template_weight in templates:
            target = multiple * beat_period
            sigma = max(0.012, 0.05 * min(multiple, 2.0) * beat_period)
            contribution = template_weight * np.exp(-0.5 * ((dts - target) / sigma) ** 2)
            best_template = np.maximum(best_template, contribution)
        template_score = float(np.sum(pair_weights * best_template) / total_pair_weight)
        score = float(
            np.clip(
                0.55 * coherence + 0.25 * primary + 0.20 * template_score,
                0.0,
                1.0,
            )
        )
        results.append({"bpm": bpm, "score": score})
    results.sort(key=lambda item: (-item["score"], item["bpm"]))
    if max_candidates is not None:
        return results[:max_candidates]
    return results


def _empty_fit(
    *,
    bpm: float | None,
    meter: int,
    subdivision: int,
    warnings: list[str],
) -> dict[str, Any]:
    return {
        "bpm": None if bpm is None else float(bpm),
        "meter": int(meter),
        "subdivision": int(subdivision),
        "phase": 0.0,
        "offset": 0.0,
        "offset_seconds": 0.0,
        "phase_estimate": None,
        "downbeat": None,
        "downbeat_time_sec": None,
        "downbeat_candidates": [],
        "tempo_candidates": [],
        "onset_count": 0,
        "anchor_count": 0,
        "confidence": 0.0,
        "ambiguous": True,
        "recommended_action": "manual_review",
        "warnings": warnings,
        "anchors": [],
    }


def fit_grid_to_vocal(
    audio: Any,
    bpm: float | None = None,
    meter: int = 4,
    lyrics: Sequence[Any] | None = None,
    config: AlignmentConfig | None = None,
) -> dict[str, Any]:
    """Fit a vocal-derived grid candidate without assuming the first phrase is beat 1."""
    cfg = config or AlignmentConfig()
    if isinstance(meter, bool) or int(meter) != meter or int(meter) < 1:
        raise ValueError("meter must be a positive integer")
    meter_value = int(meter)
    if bpm is not None:
        bpm = validate_bpm(bpm)
    validate_subdivision(cfg.subdivision)

    from .anchors import extract_vocal_anchors
    from .phase import estimate_phase

    anchors = extract_vocal_anchors(audio, cfg, lyrics=lyrics)
    warnings: list[str] = []
    onset_count = sum(1 for anchor in anchors if anchor.kind != "word_start")
    if not anchors:
        warnings.append("no vocal onsets detected")
        return _empty_fit(
            bpm=bpm,
            meter=meter_value,
            subdivision=cfg.subdivision,
            warnings=warnings,
        )

    tempo_candidates = estimate_tempo_candidates(
        anchors,
        max_candidates=5,
        subdivision=cfg.subdivision,
    )
    estimated_bpm = bpm is None
    if bpm is None:
        if not tempo_candidates:
            warnings.append("unable to estimate tempo from vocal anchors")
            return _empty_fit(
                bpm=None,
                meter=meter_value,
                subdivision=cfg.subdivision,
                warnings=warnings,
            )
        bpm = validate_bpm(float(tempo_candidates[0]["bpm"]))
        warnings.append("bpm estimated from vocal anchors")

    usable = [
        anchor
        for anchor in anchors
        if not anchor.protected and anchor.importance > 0.0 and anchor.confidence > 0.0
    ]
    phase_estimate = None
    phase_offset = 0.0
    phase_confidence = 0.0
    if usable:
        try:
            phase_estimate = estimate_phase(
                np.array([a.timeline_time_sec for a in usable], dtype=np.float64),
                bpm,
                cfg.subdivision,
                confidence=np.array([a.confidence for a in usable], dtype=np.float64),
            )
            phase_offset = float(phase_estimate.offset_seconds)
            phase_confidence = float(phase_estimate.confidence)
        except ValueError:
            warnings.append("unable to estimate grid phase from vocal anchors")
    else:
        warnings.append("no usable (unprotected) vocal anchors for phase estimation")

    downbeat_candidates = estimate_downbeat_candidates(
        anchors,
        bpm,
        meter=meter_value,
        subdivision=cfg.subdivision,
    )
    top_downbeat = downbeat_candidates[0] if downbeat_candidates else None
    top_downbeat_score = float(top_downbeat["score"]) if top_downbeat is not None else 0.0
    confidence = float(np.clip(0.5 * phase_confidence + 0.5 * top_downbeat_score, 0.0, 1.0))

    anchor_count = len(anchors)
    ambiguous = False
    if anchor_count < cfg.min_anchor_count:
        ambiguous = True
        warnings.append(
            f"few vocal anchors detected ({anchor_count} < {cfg.min_anchor_count}); "
            "downbeat is low confidence"
        )
    if confidence < cfg.min_confidence:
        ambiguous = True
        warnings.append(f"low downbeat confidence ({confidence:.2f} < {cfg.min_confidence:.2f})")
    if len(downbeat_candidates) >= 2:
        top_score = float(downbeat_candidates[0]["score"])
        second_score = float(downbeat_candidates[1]["score"])
        if top_score <= 0.0 or (top_score - second_score) < 0.05:
            ambiguous = True
            warnings.append("top downbeat candidates are close; manual review recommended")
    elif len(downbeat_candidates) == 1 and float(downbeat_candidates[0]["score"]) <= 0.0:
        ambiguous = True
        warnings.append("no distinguishing downbeat candidate found")
    if estimated_bpm and len(tempo_candidates) >= 2:
        top_tempo = float(tempo_candidates[0]["score"])
        second_tempo = float(tempo_candidates[1]["score"])
        if top_tempo <= 0.0 or (top_tempo - second_tempo) / max(top_tempo, 1e-9) < 0.05:
            ambiguous = True
            warnings.append("tempo estimate is ambiguous")

    recommended_action = "manual_review" if ambiguous else "use_candidate"
    return {
        "bpm": float(bpm),
        "meter": meter_value,
        "subdivision": int(cfg.subdivision),
        "phase": float(phase_offset),
        "offset": float(phase_offset),
        "offset_seconds": float(phase_offset),
        "phase_estimate": None if phase_estimate is None else phase_estimate.to_dict(),
        "downbeat": top_downbeat,
        "downbeat_time_sec": (None if top_downbeat is None else float(top_downbeat["time_sec"])),
        "downbeat_candidates": downbeat_candidates,
        "tempo_candidates": tempo_candidates,
        "onset_count": int(onset_count),
        "anchor_count": int(anchor_count),
        "confidence": confidence,
        "ambiguous": bool(ambiguous),
        "recommended_action": recommended_action,
        "warnings": warnings,
        "anchors": [anchor.to_dict() for anchor in anchors],
    }


__all__ = [
    "estimate_downbeat_candidates",
    "estimate_tempo_candidates",
    "fit_grid_to_vocal",
]
