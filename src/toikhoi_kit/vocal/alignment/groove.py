"""Adaptive groove quantization helpers."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from .config import AlignmentConfig

PRESETS: dict[str, dict[str, float]] = {
    "natural": {"strength": 0.35, "deadband_ms": 30.0, "max_shift_ms": 50.0},
    "bedroom-pop": {"strength": 0.50, "deadband_ms": 25.0, "max_shift_ms": 65.0},
    "indie-pop": {"strength": 0.60, "deadband_ms": 20.0, "max_shift_ms": 80.0},
    "rnb": {"strength": 0.45, "deadband_ms": 30.0, "max_shift_ms": 65.0},
    "pop": {"strength": 0.75, "deadband_ms": 15.0, "max_shift_ms": 100.0},
    "tight": {"strength": 0.90, "deadband_ms": 10.0, "max_shift_ms": 120.0},
}


def adaptive_quantize(
    original_sec: float,
    target_sec: float,
    confidence: float,
    strength: float = 0.65,
    deadband_ms: float = 20.0,
    max_shift_ms: float = 80.0,
) -> float:
    """Move a vocal time toward its grid target with a deadband and shift clamp."""
    original = float(original_sec)
    target = float(target_sec)
    if not math.isfinite(original) or not math.isfinite(target):
        raise ValueError("times must be finite")
    if not math.isfinite(strength) or not 0.0 <= strength <= 1.0:
        raise ValueError("strength must be between 0 and 1")
    if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
        raise ValueError("confidence must be between 0 and 1")
    if not math.isfinite(deadband_ms) or deadband_ms < 0.0:
        raise ValueError("deadband_ms must be non-negative")
    if not math.isfinite(max_shift_ms) or max_shift_ms < 0.0:
        raise ValueError("max_shift_ms must be non-negative")

    error = target - original
    if abs(error) * 1000.0 <= deadband_ms:
        return original
    effective = strength * confidence
    max_shift = max_shift_ms / 1000.0
    correction = float(np.clip(error * effective, -max_shift, max_shift))
    return original + correction


def _match_fields(item: Any) -> tuple[float, float, float]:
    if isinstance(item, Mapping):
        original = item.get("original_time_sec", item.get("onset_seconds"))
        target = item.get("target_time_sec", item.get("target_seconds"))
        confidence = item.get("confidence", 1.0)
    else:
        original = getattr(item, "original_time_sec", getattr(item, "onset_seconds", None))
        target = getattr(item, "target_time_sec", getattr(item, "target_seconds", None))
        confidence = getattr(item, "confidence", 1.0)
    if original is None or target is None:
        raise ValueError("match item needs original and target times")
    return float(original), float(target), float(confidence)


def _is_match_like(item: Any) -> bool:
    if isinstance(item, Mapping):
        return ("original_time_sec" in item and "target_time_sec" in item) or (
            "onset_seconds" in item and "target_seconds" in item
        )
    if hasattr(item, "original_time_sec") and hasattr(item, "target_time_sec"):
        return True
    return hasattr(item, "onset_seconds") and hasattr(item, "target_seconds")


def quantize_matches(
    matches_or_times: Sequence[Any],
    targets: Sequence[float] | float | None = None,
    confidence: Sequence[float] | float | None = None,
    config: AlignmentConfig | None = None,
    *,
    strength: float | None = None,
    deadband_ms: float | None = None,
    max_shift_ms: float | None = None,
) -> list[float]:
    """Quantize match objects or parallel original/target/confidence sequences."""
    cfg = config or AlignmentConfig()
    use_strength = cfg.strength if strength is None else strength
    use_deadband = cfg.timing_deadband_ms if deadband_ms is None else deadband_ms
    use_max_shift = cfg.max_local_shift_ms if max_shift_ms is None else max_shift_ms

    items = list(matches_or_times)
    if not items:
        return []
    if targets is None and items and all(_is_match_like(item) for item in items):
        out: list[float] = []
        for item in items:
            original, target, conf = _match_fields(item)
            out.append(
                adaptive_quantize(
                    original,
                    target,
                    conf,
                    strength=use_strength,
                    deadband_ms=use_deadband,
                    max_shift_ms=use_max_shift,
                )
            )
        return out

    if targets is None:
        raise ValueError("targets are required when matching times to grid targets")
    if isinstance(targets, (int, float)):
        target_list = [float(targets)] * len(items)
    else:
        target_list = [float(t) for t in targets]
        if len(target_list) != len(items):
            raise ValueError("targets length must match times length")
    if confidence is None:
        confidence_list = [1.0] * len(items)
    elif isinstance(confidence, (int, float)):
        confidence_list = [float(confidence)] * len(items)
    else:
        confidence_list = [float(c) for c in confidence]
        if len(confidence_list) != len(items):
            raise ValueError("confidence length must match times length")

    return [
        adaptive_quantize(
            float(original),
            target,
            conf,
            strength=use_strength,
            deadband_ms=use_deadband,
            max_shift_ms=use_max_shift,
        )
        for original, target, conf in zip(items, target_list, confidence_list, strict=True)
    ]


__all__ = ["PRESETS", "adaptive_quantize", "quantize_matches"]
