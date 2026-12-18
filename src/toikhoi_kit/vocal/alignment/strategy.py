"""Timing metrics and alignment strategy selection."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from .config import AlignmentConfig

_MISSING = object()
_NOOP_P95_LIMIT_MS = 50.0
_DIAGNOSIS_STRATEGY = {
    "global_offset": "SHIFT_REGION",
    "tempo_drift": "GLOBAL_STRETCH",
    "local_timing_error": "LOCAL_WARP",
    "mixed": "COMPOSITE",
}


def calculate_timing_metrics(errors_ms: Sequence[float] | np.ndarray) -> dict[str, float]:
    """Return robust signed/absolute timing-error summary statistics."""
    if isinstance(errors_ms, np.ndarray):
        arr = np.asarray(errors_ms, dtype=np.float64).reshape(-1)
    else:
        arr = np.asarray(list(errors_ms), dtype=np.float64).reshape(-1)
    if arr.size == 0:
        raise ValueError("errors_ms must not be empty")
    abs_err = np.abs(arr)
    median_signed = float(np.median(arr))
    mad = float(np.median(np.abs(arr - median_signed)))
    return {
        "median_signed_ms": median_signed,
        "median_absolute_ms": float(np.median(abs_err)),
        "p95_absolute_ms": float(np.percentile(abs_err, 95)),
        "mad_ms": mad,
    }


def _get(obj: Any, key: str, default: Any = _MISSING) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _sequence(value: Any) -> list[Any] | None:
    if value is _MISSING or value is None:
        return None
    if isinstance(value, np.ndarray):
        return list(value.reshape(-1))
    if isinstance(value, (str, bytes, Mapping)):
        return None
    if isinstance(value, Sequence):
        return list(value)
    return None


def _extract_errors_ms(report: Any) -> list[float]:
    explicit = _sequence(_get(report, "errors_ms"))
    if explicit:
        return [float(value) for value in explicit]

    matches = _get(report, "matches", _MISSING)
    if matches is _MISSING or matches is None:
        timing = _get(report, "timing", None)
        if timing is not None and timing is not _MISSING:
            matches = _get(timing, "matches", _MISSING)
    match_list = _sequence(matches)
    if match_list:
        errors: list[float] = []
        for match in match_list:
            value = _get(match, "error_ms", _MISSING)
            if value is _MISSING or value is None:
                original = _get(match, "original_time_sec", _MISSING)
                target = _get(match, "target_time_sec", _MISSING)
                if (
                    original is not _MISSING
                    and original is not None
                    and target is not _MISSING
                    and target is not None
                ):
                    value = (float(original) - float(target)) * 1000.0
            if value is not _MISSING and value is not None:
                errors.append(float(value))
        if errors:
            return errors

    phase = _get(report, "phase", None)
    secs: Any = _MISSING
    if (
        phase is not None
        and phase is not _MISSING
        and not isinstance(phase, (int, float, np.floating, np.integer))
    ):
        secs = _get(phase, "errors_seconds", _MISSING)
    if secs is _MISSING or secs is None:
        secs = _get(report, "errors_seconds", _MISSING)
    seconds_list = _sequence(secs)
    if seconds_list:
        return [float(value) * 1000.0 for value in seconds_list]
    if phase is not None and phase is not _MISSING:
        phase_ms = _sequence(_get(phase, "errors_ms", _MISSING))
        if phase_ms:
            return [float(value) for value in phase_ms]
    return []


def _extract_confidence(report: Any) -> float:
    value = _get(report, "confidence", _MISSING)
    if value is _MISSING or value is None:
        phase = _get(report, "phase", None)
        if (
            phase is not None
            and phase is not _MISSING
            and not isinstance(phase, (int, float, np.floating, np.integer))
        ):
            value = _get(phase, "confidence", _MISSING)
    if value is _MISSING or value is None:
        value = _get(report, "phase_confidence", _MISSING)
    if value is _MISSING or value is None:
        return 1.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 1.0


def _extract_anchor_count(report: Any, errors: list[float]) -> int:
    value = _get(report, "anchor_count", _MISSING)
    if value is not _MISSING and value is not None:
        return int(value)
    for key in ("onsets", "anchors"):
        seq = _sequence(_get(report, key, _MISSING))
        if seq is not None:
            return len(seq)
    return len(errors)


def _extract_diagnosis(report: Any) -> str:
    value = _get(report, "diagnosis", _MISSING)
    if value is _MISSING or value is None:
        timing = _get(report, "timing", None)
        if timing is not None and timing is not _MISSING:
            drift = _get(timing, "drift", None)
            if drift is not None and drift is not _MISSING:
                value = _get(drift, "diagnosis", "")
    if value is _MISSING or value is None:
        return ""
    return str(value).strip().lower().replace(" ", "_").replace("-", "_")


def _extract_phase_ambiguous(report: Any) -> bool:
    value = _get(report, "phase_ambiguous", _MISSING)
    if value is _MISSING or value is None:
        value = _get(report, "ambiguous", _MISSING)
    if value is _MISSING or value is None:
        return False
    return bool(value)


def select_strategy(report: Any, config: AlignmentConfig | None = None) -> str:
    """Pick MANUAL_REVIEW, NOOP, SHIFT_REGION, GLOBAL_STRETCH, LOCAL_WARP or COMPOSITE."""
    cfg = config or AlignmentConfig()
    confidence = _extract_confidence(report)
    errors = _extract_errors_ms(report)
    anchor_count = _extract_anchor_count(report, errors)
    phase_ambiguous = _extract_phase_ambiguous(report)
    diagnosis = _extract_diagnosis(report)

    if confidence < cfg.min_confidence or anchor_count < cfg.min_anchor_count or phase_ambiguous:
        return "MANUAL_REVIEW"
    if not errors:
        return "NOOP" if diagnosis in {"", "on_grid", "none"} else "MANUAL_REVIEW"

    metrics = calculate_timing_metrics(errors)
    if (
        metrics["median_absolute_ms"] <= cfg.timing_deadband_ms
        and metrics["p95_absolute_ms"] <= _NOOP_P95_LIMIT_MS
    ):
        return "NOOP"
    return _DIAGNOSIS_STRATEGY.get(diagnosis, "MANUAL_REVIEW")


__all__ = ["calculate_timing_metrics", "select_strategy"]
